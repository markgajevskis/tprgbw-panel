"""A pretend Home Assistant with ZHA and lamps, for tests and for trying the panel out.

It answers the same messages with the same field names as the real one (Home Assistant
2026.12, read from its source), as far as the panel uses them.
"""

import asyncio
import json
import math
import time
from contextlib import suppress
from datetime import datetime

from aiohttp import WSMsgType, web

TOKEN = "pretend-token"
STICK = "00:12:4b:00:00:00:00:01"
# Noise in percent on the channels 11 to 26, like next to a busy Wi-Fi on its channels 1 and 6.
NOISE = [62, 78, 81, 55, 24, 58, 83, 88, 71, 33, 12, 8, 10, 9, 6, 4]


class FakeLamp:
    def __init__(self, number: int, name: str | None = None):
        self.ieee = f"54:0f:57:ff:fe:00:{number >> 8:02x}:{number & 255:02x}"
        self.nwk = 0xA000 + number     # its short address in the network
        self.hop: FakeLamp | None = None  # passes on the stick's messages to it
        self.name = name or f"Lamp {number}"
        self.powered = True
        self.available = True  # what ZHA says, False = given up
        self.level = self.white = 0
        self.xy = (21168, 21561)
        self.fade = 0.0
        self.in_group: set[int] = set()   # endpoints that know they belong to a group
        self.seen = time.time() - 60  # ZHA tells whole seconds, so a new answer has to be one later
        self.lqi = 120 + number * 37 % 130
        self.rssi: int | None = None   # many sticks don't tell it
        self.temperature = 28 + number % 5
        self.firmware = 9                 # the number Home Assistant shows
        self.update: float | None = None  # percent while the firmware is being updated

    @property
    def slug(self) -> str:
        return self.name.lower().replace(" ", "_").replace(".", "_")

    def apply(self, endpoint: int, cluster: int, command: int, values: list) -> None:
        if (cluster, command) == (0x0008, 4):
            setattr(self, "level" if endpoint == 10 else "white", values[0])
        elif (cluster, command) == (0x0300, 7) and endpoint == 10:
            if self.level:  # a lamp that is off ignores colours
                self.xy = (values[0], values[1])
        else:
            raise ValueError(f"unexpected command {cluster:#06x}/{command} for endpoint {endpoint}")
        self.fade = values[-1] / 10

    def warmth(self, clock: float) -> float:
        """Its average temperature at some time in the past. Warmer in the evening, when it shines."""
        return self.temperature - 3 + 3 * math.sin(clock / 13_751 + self.nwk) + 0.4 * math.sin(clock / 700)

    def lose_power(self) -> None:
        self.powered, self.level, self.white = False, 0, 0

    def states(self) -> dict[str, dict]:
        def state(entity: str, value: str, **attributes) -> tuple[str, dict]:
            return entity, {"entity_id": entity, "state": value, "attributes": attributes,
                            "last_changed": "", "last_reported": "", "last_updated": "", "context": {}}
        return dict((
            state(f"light.{self.slug}_light", "on" if self.level else "off", friendly_name=self.name),
            state(f"light.{self.slug}_light_2", "on" if self.white else "off", friendly_name=self.name),
            state(f"sensor.{self.slug}_temperature", str(self.temperature), device_class="temperature",
                  unit_of_measurement="°C"),
            state(f"update.{self.slug}_firmware", "on" if self.update is not None else "off",
                  device_class="firmware", in_progress=self.update is not None, update_percentage=self.update,
                  installed_version=f"0x{self.firmware:08x}"),
        ))


class FakeHa:
    def __init__(self, lamps: int = 10):
        self.lamps = [FakeLamp(n + 1) for n in range(lamps)]
        for lamp, hop in zip(self.lamps[6:], self.lamps[2:]):  # the far ones are reached through nearer ones
            lamp.hop = hop
        self.groups: dict[int, dict] = {}
        self.calls: list[tuple[str, dict]] = []  # every service call: name and data
        self.scans = 0
        self.stick = "socket://192.0.2.9:6638"  # the port that ZHA uses
        self.address = "192.0.2.10"
        self.channel, self.noise = 15, NOISE
        self.noise_scans, self.noise_delay = 0, 0.05
        self.deaf = False        # the stick listens to other channels
        self.down = False        # refuse connections, like during a restart
        self.zha_ready = True    # ZHA loads a while after Home Assistant itself
        self.hangs_up_at = None  # closes the connection instead of answering such a message
        self.ignores = None      # never answers such a message
        self.stick_tells_ways = True  # some sticks keep their routing table to themselves
        self.services = {"app_restart", "addon_restart"}
        self.known_apps = {"abc_kiosk"}
        self.groups_work = True
        self.supervisor_works = True
        self.statistics_work, self.asked_for_statistics = True, 0
        self.wall = time.time    # tests have their own time of day
        self.answer_delay = 0.05
        self.failure_delay = 5.0
        self._sockets: dict[web.WebSocketResponse, int | None] = {}
        self._tasks: set[asyncio.Task] = set()
        self._runner: web.AppRunner | None = None
        self.port = 0

    # --- running it

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def websocket_url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/core/websocket"

    async def start(self, port: int = 0) -> int:
        app = web.Application()
        app.add_routes([
            web.get("/core/websocket", self._websocket), web.get("/network/info", self._network),
            web.get("/host/info", self._host), web.get("/", self._page), web.get("/lamps.json", self._lamps_json),
            web.get("/core/api/diagnostics/config_entry/{entry}", self._diagnostics),
            web.post("/do/{what}", self._do)])
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", port)
        await site.start()
        self.port = self._runner.addresses[0][1]
        return self.port

    async def listen_at(self, path: str) -> web.UnixSite:
        """Listen on a socket too, like the Supervisor does for every single app. There nobody has to show a token."""
        site = web.UnixSite(self._runner, path)
        await site.start()
        return site

    async def stop(self) -> None:
        await self.drop_connections()
        await self._runner.cleanup()

    async def drop_connections(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        for socket in list(self._sockets):
            await socket.close()

    # --- what happens to the lamps

    def add_lamp(self, name: str | None = None) -> FakeLamp:
        lamp = FakeLamp(max((int(l.ieee[-5:].replace(":", ""), 16) for l in self.lamps), default=0) + 1, name)
        self.lamps.append(lamp)
        for entity, state in lamp.states().items():
            self._announce(entity, state)
        return lamp

    def remove_lamp(self, ieee: str) -> None:
        lamp = self._lamp(ieee)
        self.lamps.remove(lamp)
        for entity in lamp.states():
            self._announce(entity, None)

    def set_update(self, ieee: str, percent: float | None) -> None:
        lamp = self._lamp(ieee)
        lamp.update = percent
        entity = f"update.{lamp.slug}_firmware"
        self._announce(entity, lamp.states()[entity])

    def _lamp(self, ieee: str) -> FakeLamp:
        return next(lamp for lamp in self.lamps if lamp.ieee == ieee)

    def _announce(self, entity: str, state: dict | None) -> None:
        event = {"event_type": "state_changed", "origin": "LOCAL", "time_fired": "", "context": {},
                 "data": {"entity_id": entity, "old_state": None, "new_state": state}}
        for socket, subscription in self._sockets.items():
            if subscription is not None and not socket.closed:
                self._spawn(self._send(socket, {"id": subscription, "type": "event", "event": event}))

    def _spawn(self, coroutine) -> None:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- the WebSocket interface

    async def _websocket(self, request: web.Request) -> web.StreamResponse:
        if self.down:
            raise web.HTTPBadGateway()
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        await socket.send_json({"type": "auth_required", "ha_version": "2026.12.3"})
        login = await socket.receive_json()
        if self.hangs_up_at == login["type"]:
            await socket.close()
            return socket
        if login["access_token"] != TOKEN and not self._came_through_socket(request):
            await socket.send_json({"type": "auth_invalid", "message": "Invalid access token or password"})
            await socket.close()
            return socket
        await socket.send_json({"type": "auth_ok", "ha_version": "2026.12.3"})
        self._sockets[socket] = None
        try:
            async for message in socket:
                if message.type is WSMsgType.TEXT:
                    self._spawn(self._answer(socket, json.loads(message.data)))
        finally:
            del self._sockets[socket]
        return socket

    @staticmethod
    async def _send(socket: web.WebSocketResponse, message: dict) -> None:
        with suppress(ConnectionResetError):  # a test may have cut the connection meanwhile
            await socket.send_json(message)

    async def _answer(self, socket: web.WebSocketResponse, message: dict) -> None:
        def reply(**fields):
            return self._send(socket, {"id": message["id"], "type": "result", **fields})

        if message["type"] == self.hangs_up_at:
            await socket.close()
        if message["type"] in (self.hangs_up_at, self.ignores):
            return
        try:
            if message["type"] == "zha/topology/update":
                self.scans += 1
                return  # the real one never answers this either
            if message["type"].startswith("zha/") and not self.zha_ready:
                raise FakeError("unknown_error", "No gateway object exists")
            if message["type"] == "subscribe_events":
                self._sockets[socket] = message["id"]
                result = None
            else:
                result = await self._handle(message)
            await reply(success=True, result=result)
        except FakeError as error:
            await reply(success=False, error={"code": error.code, "message": str(error)})

    async def _handle(self, message: dict):
        match message["type"]:
            case "get_states":
                other = {"entity_id": "sun.sun", "state": "below_horizon", "attributes": {}}
                return [other, *(s for lamp in self.lamps for s in lamp.states().values())]
            case "zha/devices":
                return self._devices()
            case "zha/network/settings":
                return {"radio_type": "znp", "device": {"path": self.stick, "baudrate": 115200, "flow_control": None},
                        "settings": {"version": 1, "node_info": {}, "network_info": {
                            "channel": self.channel, "network_key": {"key": "a-secret"}}}}
            case "config_entries/get" if message["domain"] == "zha":
                return [{"entry_id": "zha-entry", "domain": "zha", "title": "Sonoff", "state": "loaded"}]
            case kind if kind.startswith("zha/group") and not self.groups_work:
                raise FakeError("unknown_error", "groups are broken")
            case "zha/groups":
                return [self._group(group) for group in self.groups.values()]
            case "zha/group/add":
                number = max(self.groups, default=1) + 1
                self.groups[number] = {"name": message["group_name"], "group_id": number, "members": []}
                return self._group(self.groups[number])
            case "zha/group/members/add":
                if not (group := self.groups.get(message["group_id"])):
                    raise FakeError("not_found", "ZHA Group not found")
                for member in message["members"]:
                    lamp = self._lamp(member["ieee"])
                    if lamp.powered:
                        lamp.in_group.add(member["endpoint_id"])
                        if (key := (lamp.ieee, member["endpoint_id"])) not in group["members"]:
                            group["members"].append(key)
                return self._group(group)
            case "recorder/statistics_during_period" if self.statistics_work:
                return self._statistics(**message)
            case "zha/devices/clusters/attributes/value":
                await self._reach(message["ieee"])
                return "8"
            case "call_service":
                await self._service(message["domain"], message["service"], message["service_data"])
                return {"context": {}, "response": None}
        raise FakeError("unknown_command", "Unknown command.")

    def _statistics(self, start_time: str, statistic_ids: list[str], period: str, types: list[str], units: dict, **_) -> dict:
        """What Home Assistant's recorder has gathered about the temperatures."""
        self.asked_for_statistics += 1
        assert types == ["mean"] and units == {"temperature": "°C"}  # else it answers in the sensor's own unit
        step = {"5minute": 300, "hour": 3600}[period]
        first = math.ceil(datetime.fromisoformat(start_time).timestamp() / step) * step
        return {f"sensor.{lamp.slug}_temperature": [
            {"start": at * 1000, "end": (at + step) * 1000, "mean": lamp.warmth(at)}
            for at in range(first, int(self.wall()) - step + 1, step)]
            for lamp in self.lamps if f"sensor.{lamp.slug}_temperature" in statistic_ids}

    async def _reach(self, ieee: str) -> FakeLamp:
        lamp = self._lamp(ieee)
        await asyncio.sleep(self.answer_delay if lamp.powered else self.failure_delay)
        if not lamp.powered or self.deaf:
            raise FakeError("home_assistant_error", "Failed to send request: device did not respond")
        lamp.seen = time.time()
        return lamp

    async def _service(self, domain: str, service: str, data: dict) -> None:
        self.calls.append((f"{domain}.{service}", data))
        if domain == "hassio" and service in self.services:
            if not self.known_apps & set(data.values()):
                raise FakeError("home_assistant_error", "App is not installed")
            return
        if domain == "zha" and not self.zha_ready:
            raise FakeError("service_validation_error", "The ZHA gateway is not available")
        if (domain, service) == ("zha", "issue_zigbee_cluster_command"):
            if data["ieee"] not in {lamp.ieee for lamp in self.lamps}:
                raise FakeError("service_validation_error", "Device not found")
            lamp = await self._reach(data["ieee"])
            lamp.apply(data["endpoint_id"], data["cluster_id"], data["command"], list(data["params"].values()))
        elif (domain, service) == ("zha", "issue_zigbee_group_command"):
            if data["group"] not in self.groups:
                raise FakeError("service_validation_error", "Group not found")
            group = self.groups[data["group"]]
            for ieee, endpoint in group["members"]:
                lamp = next((l for l in self.lamps if l.ieee == ieee), None)
                if lamp and lamp.powered and endpoint in lamp.in_group:
                    lamp.apply(endpoint, data["cluster_id"], data["command"], data["args"])
        else:
            raise FakeError("not_found", f"Service {domain}.{service} not found.")

    def _devices(self) -> list[dict]:
        return [self._device(None), *map(self._device, self.lamps)]

    def _device(self, lamp: FakeLamp | None) -> dict:
        if lamp and lamp.powered:
            lamp.seen = time.time()
        others = [o for o in self.lamps if o is not lamp]
        neighbors = [{
            "device_type": "Router", "rx_on_when_idle": "On", "relationship": "Sibling",
            "extended_pan_id": "00:00:00:00:00:00:00:01", "ieee": o.ieee, "nwk": f"0x{o.nwk:04X}", "permit_joining": "Unknown",
            "depth": "15", "lqi": str(self._quality(lamp, o)),
        } for o in others if o.powered and (not lamp or lamp.powered)]
        base = {"nwk": lamp.nwk if lamp else 0, "quirk_applied": False, "quirk_class": "zigpy.device.Device", "exposes_features": [],
                "manufacturer_code": 4660, "power_source": "Mains", "rssi": None, "signature": {},
                "routes": [{"dest_nwk": f"0x{to:04X}", "route_status": "Active", "memory_constrained": False, "many_to_one": True,
                            "route_record_required": True, "next_hop": f"0x{station:04X}"} for to, station in self._routes(lamp)],
                "endpoint_names": [], "area_id": None, "device_reg_id": "x"}
        if lamp is None:
            return base | {"ieee": STICK, "manufacturer": "Silicon Labs", "model": "EZSP", "name": "Silicon Labs EZSP",
                           "user_given_name": None, "device_type": "Coordinator", "active_coordinator": True,
                           "available": True, "lqi": None, "last_seen": self._local(time.time()), "entities": [],
                           "neighbors": neighbors}
        return base | {"ieee": lamp.ieee, "manufacturer": "TPRGBW", "model": "TPRGBW HW v0.3",
                       "name": "TPRGBW TPRGBW HW v0.3", "user_given_name": lamp.name, "device_type": "Router",
                       "active_coordinator": False, "available": lamp.available, "lqi": lamp.lqi, "rssi": lamp.rssi,
                       "last_seen": self._local(lamp.seen), "neighbors": neighbors,
                       "entities": [{"entity_id": e, "name": "TPRGBW TPRGBW HW v0.3"} for e in lamp.states()]}

    def _routes(self, device: FakeLamp | None) -> list[tuple[int, int]]:
        """Who gets a device's messages for another one, as short addresses. None is the stick. Like in a real
        network, two lamps name each other when it comes to the way back."""
        routes = []
        for lamp in self.lamps:
            way = [lamp]
            while (hop := way[0].hop) and hop.powered and hop in self.lamps and hop not in way:
                way.insert(0, hop)
            way.insert(0, None)
            if lamp.powered and device in way[:-1] and (device or self.stick_tells_ways):
                routes.append((lamp.nwk, way[way.index(device) + 1].nwk))
        if device in self.lamps:
            twin = self.lamps.index(device) ^ 1
            routes.append((0, self.lamps[twin].nwk if twin < len(self.lamps) else 0))
        return routes

    @staticmethod
    def _quality(one: FakeLamp | None, other: FakeLamp) -> int:
        """Good to the lamps next in line, weak to the far ones, and a little different each way."""
        a, b = int(one.ieee[-2:], 16) if one else 0, int(other.ieee[-2:], 16)
        return max(12, 250 - abs(a - b) * 28 - (a * 13 + b * 7) % 40)

    @staticmethod
    def _local(moment: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(moment))

    def _group(self, group: dict) -> dict:
        devices = {lamp.ieee: lamp for lamp in self.lamps}
        return {**group, "members": [{"endpoint_id": endpoint, "device": self._device(devices[ieee]), "entities": []}
                                     for ieee, endpoint in group["members"] if ieee in devices]}

    # --- the Supervisor's HTTP interface

    def _check(self, request: web.Request) -> None:
        if request.headers.get("Authorization") != f"Bearer {TOKEN}" and not self._came_through_socket(request):
            raise web.HTTPForbidden()
        if not self.supervisor_works:
            raise web.HTTPBadGateway()

    @staticmethod
    def _came_through_socket(request: web.Request) -> bool:
        return isinstance(request.transport.get_extra_info("sockname"), str)

    async def _network(self, request: web.Request) -> web.Response:
        self._check(request)
        return web.json_response({"result": "ok", "data": {"interfaces": [
            {"interface": "wlan0", "type": "wireless", "primary": False, "ipv4": {"address": ["198.51.100.7/24"]}},
            {"interface": "end0", "type": "ethernet", "primary": True, "ipv4": {"address": [f"{self.address}/24"]}},
        ], "docker": {}, "host_internet": True, "supervisor_internet": True}})

    async def _host(self, request: web.Request) -> web.Response:
        self._check(request)
        return web.json_response({"result": "ok", "data": {"hostname": "homeassistant"}})

    async def _diagnostics(self, request: web.Request) -> web.Response:
        """ZHA measures the noise for this, and hears no lamp meanwhile."""
        self._check(request)
        if request.match_info["entry"] != "zha-entry":
            raise web.HTTPNotFound()
        self.noise_scans, self.deaf = self.noise_scans + 1, True
        await asyncio.sleep(self.noise_delay)
        self.deaf = False
        return web.json_response({"home_assistant": {}, "data": {
            "config": {}, "application_state": {"network_info": {"channel": self.channel}},
            "energy_scan": self.noise and {str(11 + i): percent + 0.4 for i, percent in enumerate(self.noise)}}})

    # --- a page that shows the lamps

    async def _lamps_json(self, request: web.Request) -> web.Response:
        return web.json_response([
            {"ieee": l.ieee, "name": l.name, "powered": l.powered, "level": l.level, "white": l.white,
             "x": l.xy[0] / 65535, "y": l.xy[1] / 65535, "fade": l.fade, "update": l.update} for l in self.lamps])

    async def _do(self, request: web.Request) -> web.Response:
        ieee = request.query.get("ieee")
        match request.match_info["what"]:
            case "power" if ieee:
                lamp = self._lamp(ieee)
                if lamp.powered:
                    lamp.lose_power()
                else:
                    lamp.powered = True
            case "add":
                self.add_lamp()
            case "remove" if self.lamps:
                self.remove_lamp(self.lamps[-1].ieee)
            case "update" if self.lamps:
                lamp = self.lamps[0]
                self.set_update(lamp.ieee, None if lamp.update is not None else 30)
        return web.Response()

    async def _page(self, request: web.Request) -> web.Response:
        return web.Response(text=PAGE, content_type="text/html")


class FakeError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


PAGE = """<!doctype html><meta charset="utf-8"><title>Pretend lamps</title>
<style>
  body { background: #0b0b0b; color: #ccc; font: 14px sans-serif; margin: 24px }
  #lamps { display: flex; flex-wrap: wrap; gap: 18px; margin: 24px 0 }
  .lamp { width: 96px; text-align: center; cursor: pointer }
  .light { height: 180px; border: 1px solid #333; transition: background-color .2s linear }
  .off { opacity: .35 } button { margin-right: 8px; padding: 8px 12px }
</style>
<h1>Pretend lamps</h1>
<p>Tap a lamp to pull its plug. The panel notices after about a minute.</p>
<button data-do="add">Add a lamp</button><button data-do="remove">Remove the last lamp</button>
<button data-do="update">Start or stop a firmware update</button>
<div id="lamps"></div>
<script>
const box = document.getElementById("lamps");
document.querySelectorAll("button").forEach(b => b.onclick = () => fetch("do/" + b.dataset.do, {method: "POST"}));
function rgb(x, y) {                                     // the lamp's own conversion, for the screen
  const X = x / y, Z = (1 - x - y) / y;
  let c = [X * 1.656492 - 0.354851 - Z * 0.255038, -X * 0.707196 + 1.655397 + Z * 0.036152,
           X * 0.051713 - 0.121364 + Z * 1.011530].map(v => Math.max(0, v));
  const top = Math.max(...c);
  return c.map(v => v / top).map(v => v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);
}
async function draw() {
  const lamps = await (await fetch("lamps.json")).json();
  while (box.children.length > lamps.length) box.lastChild.remove();
  lamps.forEach((l, i) => {
    let e = box.children[i];
    if (!e) {
      e = document.createElement("div"); e.className = "lamp";
      e.innerHTML = '<div class="light"></div><div class="name"></div>'; box.append(e);
    }
    e.onclick = () => fetch("do/power?ieee=" + l.ieee, {method: "POST"});
    const colour = rgb(l.x, l.y).map(v => v * (l.level / 254) ** 0.6 + l.white / 254).map(v => Math.min(1, v));
    const light = e.firstChild;
    light.style.transitionDuration = l.fade + "s";
    light.style.backgroundColor = l.powered ? `rgb(${colour.map(v => Math.round(v * 255))})` : "#000";
    e.classList.toggle("off", !l.powered);
    e.lastChild.textContent = l.name + (l.powered ? "" : " (unplugged)") + (l.update != null ? " (update)" : "");
  });
}
setInterval(draw, 150);
</script>
"""
