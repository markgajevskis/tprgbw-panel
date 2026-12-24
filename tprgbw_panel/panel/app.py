"""Brings everything together: Home Assistant, the cable, the lamps, the planner and the open pages."""

import asyncio
import logging
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from random import Random

import aiohttp

from .cable import Cable
from .colour import LAMP_PALETTE, Colour, is_colour, seen
from .diary import Diary
from .engine import Engine
from .gag import Gag
from .ha import HaClient, HaError, channel_noise, host_info, past_values, zigbee_network
from .kiosk import KioskWatch
from .lamps import Lamp, LampList, each_once, with_cable
from .modes import BY_ID, MODES, clean, defaults, is_mode, lights
from .noise_log import NoiseLog
from .options import Options
from .page import Page
from .planner import Command, Look, Planner
from .port import find_adapter, is_only_a_number
from .radio import SLOT, Radio
from .sessions import Sessions
from .store import Store
from .way import WAYS, Way
from .zigbee import Groups, ensure_groups, service_call

log = logging.getLogger(__name__)

ZHA_REFUSED = {"service_validation_error", "unknown_error", "not_found"}  # says nothing about the lamp itself
LIST_OLD_AFTER = 20.0   # seconds after which ZHA's device list doesn't tell any more which lamps are silent
GROUP_RETRY = 60.0      # seconds until the groups are tried again after an error
SCAN_PAUSE = 60.0       # seconds between two scans of the Zigbee network, at least
SCAN_OLD_AFTER = 600.0  # after this, opening the mesh view starts a new scan
SCAN_AFTER = 300.0      # seconds after lamps have come or gone until the ways to them are looked up again
SUM_UP_AFTER = 600.0    # seconds between two log lines about a mode that keeps running
FIRST_SCAN = 60.0       # seconds after the start until the noise is measured, so that the lamps come first
UNUSED = 30.0           # seconds without a touch until the noise is measured, because the modes hold still for a while
AT_LATEST = 600.0       # seconds of a quarter of an hour after which it is measured anyway
LOOK_BACK = 300.0       # seconds between two questions to Home Assistant about older temperatures of a lamp
SWITCHED_ON = Look(level=203, white=0, colour=LAMP_PALETTE["green"])  # a lamp nobody has set yet


class Panel:
    def __init__(self, sessions: Sequence[aiohttp.ClientSession], options: Options, rng: Random,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 beat: float = 0.5, poll: float = 10.0, reconnect: float = 5.0):
        self._options, self._beat, self._poll = options, beat, poll
        self.now, self.wall, self.rng = clock, wall, rng  # `wall` is the time of day, in seconds since 1970
        self._ha = HaClient(sessions, options.ha_url, options.token, reconnect)
        self._ha.on_change = self._connection_changed
        self._planner = Planner(rng)
        self._engine = Engine(self._planner, self._send, clock)
        self._lamps = LampList()
        self._devices: list[dict] | None = None  # ZHA's device list, None until it has answered
        self._devices_at = -math.inf             # when it was read
        self._failed_polls = 0
        self._running = False                    # connected, and ZHA has answered
        self._cable = Cable(self._find_adapter, clock)
        self._stick: str | None = None           # the port that ZHA uses, so that the cable keeps away from it
        self._stick_at = -math.inf               # when ZHA was asked for it
        self._groups = Groups(None, None)
        self._groups_ready = False
        self._grouped: set[str] | None = None    # lamps that are in the groups, None before the first time
        self._groups_after = 0.0
        self._tasks: asyncio.TaskGroup | None = None
        self._host: tuple[str | None, str | None] = (None, None)  # IP address and network name
        self._scanned: float | None = None  # when the last scan of the network began
        self._scan_ends, self._scan_at = 0.0, math.inf
        self._summed_up = clock()
        self._logged: tuple[dict[str, str], bool] = {}, False  # connected lamps and whether one is updated
        self._first_scan_at = clock() + FIRST_SCAN
        self._touched = -math.inf                # when somebody last used a page
        self._kiosk = KioskWatch(clock())
        self.kiosk_address = "127.0.0.1"         # pages from here are on the touchscreen
        self.sessions = Sessions()
        self.gag = Gag(options.checkout_popup, rng)
        self._receipt: deque[str] = deque(maxlen=6)  # titles of the last modes
        self.pages: set[Page] = set()
        self._told: dict[str, dict] = {}         # the last message of each kind
        self._store = Store(options.data_dir / "state.json")
        self._noise_log = NoiseLog(options.logs / "noise.csv")
        self._diary = Diary(options.logs)
        self._diary.load(wall())
        self._older: dict[tuple[str, bool], tuple[float, list]] = {}  # temperatures from Home Assistant, and when it was asked
        self._ways: dict[str, str] = {}          # how the stick reaches each lamp, for the log
        self._unsaved = False
        self._restore(self._store.load())
        self._planner.set_groups(self._over_cable)

    async def run(self) -> None:
        try:
            async with asyncio.TaskGroup() as self._tasks:
                self._tasks.create_task(self._ha.run())
                self._tasks.create_task(self._engine.run())
                self._tasks.create_task(self._forever(self._keep_devices, self._poll / 5))
                self._tasks.create_task(self._forever(self._fill_groups, self._poll / 5))
                self._tasks.create_task(self._forever(self._read_host, self._poll * 6))
                self._tasks.create_task(self._forever(self._read_network, self._poll / 5))
                self._tasks.create_task(self._forever(self._cable.run, 1.0))
                self._tasks.create_task(self._forever(self._keep_diary, self._poll / 2))
                await self._forever(self._refresh, self._beat)
        finally:
            self._store.save(self._saved())  # waits for a save that is still running
            self._diary.finish()
            self._diary.save(*self._diary.unsaved())

    # --- what pages can ask for

    def state(self) -> dict:
        now = self.now()
        lamps = self._lamps_in_use(now) if self._running or self._over_cable else []
        if not self._running and not self._over_cable:
            status = "starting"
        elif self._lamps.updating(now) and not self._over_cable:
            status = "update"
        else:
            status = "ok" if lamps else "no_lamps"
        return {"type": "state", "mode": self._mode, "status": status,
                "online": sum(lamp.online for lamp in lamps), "total": len(lamps),
                "samples": self._samples(),
                "settings": self._all_settings() if self.holding else None}

    def colours(self) -> dict:
        return {"type": "colours", "colours": self._planner.colours()}

    @staticmethod
    def modes() -> list[dict]:
        return [{"id": m.id, "title": m.title, "art": m.art, "channel": m.channel, "has_colour": m.has_colour}
                for m in MODES]

    def select_mode(self, mode_id: str) -> None:
        if mode_id != self._mode:
            self._sum_up()
        self._mode, self._looks, self._before_off, self._off_reached = mode_id, {}, {}, 0
        self._planner.start_mode(mode_id, self._settings[mode_id])
        self._changed()

    def visitor_selects_mode(self, mode_id: str) -> dict | None:
        """A tap on a tile. Starts the mode, and sometimes returns a popup for this page."""
        new = mode_id != self._mode
        self.select_mode(mode_id)
        if not new:
            return None
        self._receipt.append(BY_ID[mode_id].title)
        if self.state()["status"] != "ok" or not (popup := self.gag.after_mode_change(self.now())):
            return None
        return {"type": "gag", "popup": popup, "control": self.gag.control_follows(), "receipt": list(self._receipt),
                "lamps": [{"name": lamp.name, "online": lamp.online} for lamp in self._lamps_in_use(self.now())]}

    def page_seen(self, address: str | None) -> None:
        """A page on this address has just said something."""
        if address == self.kiosk_address:
            self._kiosk.seen(self.now())

    def page_touched(self) -> None:
        """Somebody uses a page."""
        self._touched = self.now()

    # --- the admin area

    def admin(self) -> dict:
        now = self.now()
        looks = self._looks if self._mode == "manual" else self._planner.looks()
        wait = max(0, math.ceil(self._scan_ends - now))
        cable, mesh, radio = self._cable.about(), self._lamps.mesh(now), self._radio.about(now, self.wall())
        everyone = self._everyone(now, mesh)
        if cable["adapter"]:
            mesh = with_cable(mesh, everyone)
        return {
            "type": "admin", "ip": self._host[0], "hostname": self._host[1],
            "lamps": [vars(lamp) | {"look": self._shown(looks.get(lamp.ieee))} for lamp in self._lamps_in_use(now)],
            "everyone": everyone,
            "modes": self._all_settings(), "holding": self.holding, "calming": self.calming,
            "stick_free": self._zigbee_free(now),  # else no scan can start
            "mesh": mesh | {"scan_wait": wait},
            "radio": radio | {"wait": max(wait, radio["wait"]), "lamps": [
                {"name": lamp.name, "online": lamp.online, "lqi": lamp.lqi, "rssi": lamp.rssi} | self._radio.lamp(lamp.ieee)
                for lamp in self._lamps.lamps(now)]},
            "cable": cable | {
                "wanted": self._way.wanted, "active": self._way.active, "over_zigbee": self._reached(now, cable=False),
                "on_cable": self._reached(now, cable=True),
                "stick_unknown": self._stick is None and not self._options.rs485_adapter}}

    def change_settings(self, mode_id: str, wanted: dict | None) -> None:
        """Take over new settings for a mode, or go back to its defaults."""
        mode, before = BY_ID[mode_id], self._settings[mode_id]
        after = self._settings[mode_id] = defaults(mode) if wanted is None else clean(mode, before, wanted)
        if after == before:
            return
        if self._mode == mode_id:
            self._planner.start_mode(mode_id, after)
        self._changed()

    def allow_holding(self, on: bool) -> None:
        """Whether visitors can hold a tile to change the settings of its mode."""
        self.holding = on
        self._changed()

    def allow_calming(self, on: bool) -> None:
        """Whether visitors who tap one mode after the other get a break."""
        self.calming = on
        self._changed()

    def control_manually(self, wanted: dict) -> None:
        """Set one lamp or all of them by hand. This ends the running mode."""
        level, white, colour, on = (wanted.get(key) for key in ("level", "white", "colour", "on"))
        for value, valid in ((level, _is_percent(level)), (white, _is_percent(white)), (colour, is_colour(colour)),
                             (on, isinstance(on, bool))):
            if value is not None and not valid:
                return
        known = [lamp.ieee for lamp in self._lamps_in_use(self.now())]
        lamps = [ieee for ieee in known if wanted.get("lamps") in ("all", ieee)]
        if not lamps or (level, white, colour, on) == (None,) * 4:
            return
        if self._mode != "manual":
            self._sum_up()
            # Lamps that are off or were never touched belong to Home Assistant, leave them alone.
            self._looks = self._planner.looks() if self._mode not in (None, "off") else {}
            self._mode = "manual"
        # What was set over the other way is out of date from now on.
        self._looks = {ieee: look for ieee, look in self._looks.items() if ieee in known}
        for ieee in lamps:
            self._looks[ieee] = self._changed_look(ieee, level, white, colour, on)
        self._planner.set_manual(self._looks)
        self._changed()

    def scan_mesh(self, only_if_old: bool = False) -> None:
        """Ask ZHA to find out again which devices hear each other. A new scan would cancel one that is still running."""
        now = self.now()
        fresh = only_if_old and self._scanned is not None and now - self._scanned < SCAN_OLD_AFTER
        if not fresh and now >= self._scan_ends and self._zigbee_free(now):
            self._scanned, self._scan_ends = now, now + max(SCAN_PAUSE, self._lamps.scan_time(now))
            self._scan_at = math.inf
            self._start(self._scan())

    def scan_noise(self, asked: bool = True) -> None:
        """Let the stick measure the noise on all channels, because somebody has asked for it or because it is time."""
        now = self.now()
        if self._zigbee_free(now) and now >= self._scan_ends and self._radio.may_scan(now):  # else ZHA talks to the lamps
            self._radio.begin(self.wall())
            self._steer(now)  # the modes hold still
            self._start(self._listen(asked))

    def noise_over_time(self, days: int) -> dict:
        return {"type": "noise_log"} | self._radio.history(days, self.wall())

    def show_lamp(self, id: str, hours: int, send: Callable[[dict], None]) -> None:
        """Send the history of a lamp, once Home Assistant has added what it knows."""
        now = self.now()
        if any(lamp["id"] == id for lamp in self._everyone(now, self._lamps.mesh(now))):
            self._start(self._send_history(id, hours, send))

    async def _send_history(self, id: str, hours: int, send: Callable[[dict], None]) -> None:
        older = await self._older_temperatures(id, hours)
        clock = self.wall()
        send({"type": "lamp", "id": id, "log": self._diary.events(id, clock)} | self._diary.history(id, hours, clock, older))

    async def _older_temperatures(self, id: str, hours: int) -> list[tuple[float, float]]:
        """Home Assistant has kept them since the lamp joined, so also from before the first start of the panel."""
        now, days = self.now(), hours > 24
        asked, values = self._older.get((id, days), (-math.inf, []))
        if now - asked >= LOOK_BACK and (sensor := self._lamps.thermometer(id)):
            try:
                values = await past_values(self._ha, sensor, self.wall() - (8 if days else 1.1) * 86_400, hourly=days)
            except HaError as error:
                log.info("no older temperatures: %s", error)
            self._older[id, days] = now, values
        return values

    def choose_way(self, wanted: str) -> None:
        """Control the lamps over Zigbee, over the cable, or over whichever is better."""
        self._way.want(wanted)
        self._steer(self.now())
        self._changed()

    def _changed_look(self, ieee: str, level: int | None, white: int | None, colour: str | None, on: bool | None) -> Look:
        look = self._looks.get(ieee, replace(SWITCHED_ON, level=0))
        if on is False and (look.level or look.white):
            self._before_off[ieee] = look
            look = replace(look, level=0, white=0)
        elif on and not (look.level or look.white):
            look = self._before_off.get(ieee, replace(look, level=SWITCHED_ON.level))
        if colour is not None:  # picking a colour for a lamp without light switches it on
            look = replace(look, colour=colour.upper(), level=look.level or SWITCHED_ON.level)
        if level is not None:
            look = replace(look, level=round(level * 2.54))
        if white is not None:
            look = replace(look, white=round(white * 2.54))
        return look

    @staticmethod
    def _shown(look: Look | None) -> dict:
        look = look or replace(SWITCHED_ON, level=0)
        return {"level": round(look.level / 2.54), "white": round(look.white / 2.54), "colour": look.colour}

    # --- the two ways to the lamps

    @property
    def _over_cable(self) -> bool:
        return self._way.active == "cable"

    def _lamps_in_use(self, now: float) -> list[Lamp]:
        """The lamps on the way that the panel uses, in the order they hang."""
        lamps = self._lamps.lamps(now)
        if not self._over_cable:
            return lamps
        names, numbers = {lamp.ieee: lamp.name for lamp in lamps}, self._lamps.numbers()
        return [replace(lamp, name=names.get(numbers.get(address), lamp.name))
                for address, lamp in self._cable.lamps(now).items()]

    def _everyone(self, now: float, mesh: dict) -> list[dict]:
        """Every lamp once, whichever way it answers, with all that is known about it."""
        stops = {node["id"]: node["stops"] for node in mesh["nodes"]}
        return [lamp | self._radio.lamp(lamp["id"]) | {"stops": stops.get(lamp["id"])}
                for lamp in each_once(self._lamps.lamps(now), self._cable.lamps(now), self._lamps.numbers())]

    def _reached(self, now: float, cable: bool) -> int:
        """How many lamps answer on one of the two ways."""
        lamps = self._cable.lamps(now).values() if cable else self._lamps.lamps(now) if self._running else []
        return sum(lamp.online for lamp in lamps)

    def _zigbee_free(self, now: float) -> bool:
        """Whether lamps can hear us over Zigbee. They can't during an update or while the stick measures the noise."""
        return self._running and not self._lamps.updating(now) and not self._radio.scanning

    def _steer(self, now: float) -> bool:
        """Choose the way to the lamps, and tell the planner which lamps are there and whether it may talk to them.
        Returns whether the way has changed."""
        over_zigbee, on_cable = self._reached(now, cable=False), self._reached(now, cable=True)
        if not self._over_cable and not self._cable.searched:
            on_cable = 0  # a show would slow down the search, and the lamps would join one by one
        if self._over_cable and on_cable and self._lamps.updating(now):
            over_zigbee = min(over_zigbee, on_cable)  # its count stands still during an update, and the modes would pause
        changed = self._way.choose(over_zigbee, on_cable, now)
        if changed:
            log.info("controlling the lamps over %s now, %d answer over Zigbee and %d on the cable",
                     "the cable" if self._over_cable else "Zigbee", over_zigbee, on_cable)
            if not self._over_cable:
                self._cable.let_go()
            self._planner.set_groups(self._over_cable or self._groups_ready)
            if (on_cable if self._over_cable else over_zigbee) > self._off_reached:
                self._off_reached = 0  # the old way hasn't reached all of them, so some may still be lit
            if self._mode in BY_ID:
                self._planner.start_mode(self._mode, self._settings[self._mode], resume=self._off_reached > 0)
        if self._running or self._over_cable:
            self._planner.set_lamps([(lamp.ieee, lamp.online) for lamp in self._lamps_in_use(now)], now)
        self._planner.set_paused(not self._over_cable and not self._zigbee_free(now))
        return changed

    def _find_adapter(self) -> Path | None:
        return find_adapter(self._options.serial_names, self._stick, self._options.rs485_adapter)

    async def _read_network(self) -> None:
        """Ask ZHA which port its stick has, and which channel its network is on."""
        now = self.now()
        if not self._running or now - self._stick_at < self._poll * 6:
            return
        stick, self._radio.channel = await zigbee_network(self._ha)
        self._stick_at = now
        if stick != self._stick:
            self._stick, self._unsaved = stick, True
            self._cable.check_port()

    # --- keeping up with the lamps

    async def _forever(self, step: Callable[[], Awaitable[None]], pause: float) -> None:
        while True:
            await self._carefully(step())
            await asyncio.sleep(pause)

    def _start(self, step: Awaitable[None]) -> None:
        """Do something beside everything else."""
        self._tasks.create_task(self._carefully(step))

    @staticmethod
    async def _carefully(step: Awaitable[None]) -> None:
        """An error in one step must not stop the panel."""
        try:
            await step
        except HaError as error:
            log.info("%s", error)
        except Exception:
            log.exception("unexpected error, carrying on")

    def _connection_changed(self) -> None:
        if not self._ha.connected:
            self._start_over()

    def _start_over(self) -> None:
        """Home Assistant or ZHA is gone. Wait for it, then tell every lamp again what to do."""
        self._devices, self._failed_polls, self._running = None, 0, False
        self._groups_after, self._stick_at = 0.0, -math.inf
        self._planner.set_paused(not self._over_cable)

    async def _keep_devices(self) -> None:
        # Runs five times per poll, so the lamps don't wait long after a restart. Once ZHA has answered, every fifth
        # time is enough.
        if self._ha.connected and (self._devices is None or self.now() - self._devices_at >= self._poll):
            try:
                await self._read_devices()
            except HaError:
                self._failed_polls += 1
                if self._failed_polls > 1:  # once can happen, twice means ZHA is gone
                    self._devices = None
                raise

    async def _read_devices(self) -> None:
        self._devices = await self._ha.command("zha/devices", timeout=30)
        self._devices_at, self._failed_polls = self.now(), 0

    async def _refresh(self) -> None:
        now, was_running = self.now(), self._running
        self._running = self._ha.connected and self._devices is not None
        if self._running:
            if not was_running:
                self._lamps.resume(now)
                if not self._over_cable:
                    self._planner.forget()
            outdated = now - self._devices_at > LIST_OLD_AFTER
            self._lamps.update(self._devices, self._ha.states, now, deaf=outdated or self._radio.scanning)
            self._radio.follow_updates(self._lamps.firmware(), now)
            self._log_changes(now)
        new_way = self._steer(now)
        if self._planner.all_off() and not self._cable.holds_lamps():  # on the cable they fade for another second
            if (reached := self._reached(now, self._over_cable)) > self._off_reached:
                self._off_reached, self._unsaved = reached, True
        if self._zigbee_free(now):
            for ieee in self._lamps.silent(now):
                self._start(self._ask(ieee))
        if now >= self._scan_at:
            self.scan_mesh(only_if_old=True)
        if self._time_to_listen(now):
            self.scan_noise(asked=False)
        self._tell_pages()
        for page in list(self.pages):
            page.refresh(news=new_way)
        if self._unsaved:
            self._unsaved = False
            await asyncio.to_thread(self._store.save, self._saved())
        if now - self._summed_up >= SUM_UP_AFTER:
            self._sum_up()
        options = self._options
        if options.restart_kiosk and options.kiosk_app and self._ha.connected and self._kiosk.due(now):
            log.warning("the panel is missing from the touchscreen, restarting %s", options.kiosk_app)
            self._start(self._restart_kiosk(options.kiosk_app))

    async def _restart_kiosk(self, app: str) -> None:
        try:
            try:
                await self._ha.call_service("hassio", "app_restart", {"app": app}, timeout=60)
            except HaError as error:
                if error.code != "not_found":
                    raise
                # The name of this service before 2026.
                await self._ha.call_service("hassio", "addon_restart", {"addon": app}, timeout=60)
        except HaError as error:
            log.warning("could not restart %s: %s", app, error)

    def _log_changes(self, now: float) -> None:
        """Log which lamps came or went, and when an update holds up the modes. ZHA looks up the ways to the lamps only
        every four hours, and after a cold start it still has the ones of last time."""
        lamps, (before, was_updating) = self._lamps.lamps(now), self._logged
        online, updating = {lamp.ieee: lamp.name for lamp in lamps if lamp.online}, self._lamps.updating(now)
        new = [name for ieee, name in online.items() if ieee not in before]
        lost = [name for ieee, name in before.items() if ieee not in online]
        for ieee in before.keys() - online.keys():
            if self._lamps.has_spoken(ieee):  # others were gone before the panel started
                self._radio.lost(ieee)
        if new or lost:
            log.info("%d of %d lamps connected%s%s", len(online), len(lamps),
                     f", new: {', '.join(new)}" if new else "", f", lost: {', '.join(lost)}" if lost else "")
            self._scan_at = now + SCAN_AFTER
        if updating != was_updating:
            pause = "" if self._over_cable else ", the modes pause"
            log.info(f"a Zigbee device is being updated{pause}" if updating else "the update is over")
        self._logged = online, updating

    async def _keep_diary(self) -> None:
        """Write down how every lamp does. All of it is known anyway, so this takes no time on the radio."""
        now = self.now()
        if not self._running and now < self._first_scan_at:
            return  # ZHA is about to tell which lamps there are, and which of them are the ones on the cable
        mesh = self._lamps.mesh(now)
        self._diary.note(self._everyone(now, mesh), self.wall())
        ways = {node["name"]: f"through {' and '.join(stops)}" if stops else "direct"
                for node in mesh["nodes"] if node["kind"] == "lamp" and (stops := node["stops"]) is not None}
        if any(self._ways.get(name) != way for name, way in ways.items()):
            log.info("ways from the stick: %s", ", ".join(f"{name} {way}" for name, way in ways.items()))
            self._ways |= ways
        if any(lines := self._diary.unsaved()):
            await asyncio.to_thread(self._diary.save, *lines)

    def _sum_up(self) -> None:
        """Log how the lamps did since the last time."""
        now, over_zigbee, on_cable = self.now(), self._engine.summary(), self._cable.summary()
        if summary := on_cable if self._over_cable else over_zigbee:
            title = BY_ID[self._mode].title if self._mode in BY_ID else "MANUAL"
            log.info("%s ran for %.0f s: %s", title, now - self._summed_up, summary)
        self._summed_up = now

    async def _read_host(self) -> None:
        self._host = await host_info(self._ha.session, self._options.supervisor_url, self._options.token)

    async def _scan(self) -> None:
        with suppress(HaError):
            await self._ha.fire("zha/topology/update")

    def _time_to_listen(self, now: float) -> bool:
        """Once in every quarter of an hour, if possible while nobody uses the panel."""
        clock = self.wall()
        return (now >= self._first_scan_at and self._radio.due(clock)
                and (now - self._touched >= UNUSED or clock % SLOT >= AT_LATEST))

    async def _listen(self, asked: bool) -> None:
        scan = None
        try:
            await asyncio.sleep(self._beat)  # for commands that are on their way
            noise = await channel_noise(self._ha, self._ha.session, self._options.supervisor_url, self._options.token)
            scan = self._radio.add(noise, self.wall())
            if asked:
                log.info("noise in percent: %s", ", ".join(f"{n}: {noise[n]:.0f}" for n in sorted(noise)))
        except HaError as error:
            log.warning("%s", error)
        finally:
            self._radio.end(self.now())
        if scan:
            await asyncio.to_thread(self._noise_log.add, scan)

    async def _ask(self, ieee: str) -> None:
        """Read something from a quiet lamp. If it answers, ZHA notes that it was seen."""
        try:
            await self._ha.command("zha/devices/clusters/attributes/value", timeout=30, ieee=ieee, endpoint_id=10,
                                   cluster_id=0, cluster_type="in", attribute=0)
        except HaError as error:
            log.info("%s doesn't answer: %s", ieee, error)

    async def _fill_groups(self) -> None:
        """Put every connected lamp into the two groups, also lamps that come back."""
        now = self.now()
        if not self._running:
            return
        online = {lamp.ieee for lamp in self._lamps.lamps(now) if lamp.online}
        if self._grouped is not None:
            self._grouped &= online  # a lamp that is gone now has to be added again
        if not self._zigbee_free(now) or now < self._groups_after:
            return
        first = self._grouped is None
        new = online if first else online - self._grouped
        if new:
            self._groups_after = now + GROUP_RETRY
            self._groups = await ensure_groups(self._ha, sorted(online), again=() if first else new)
            self._groups_after, self._groups_ready = 0.0, True
            self._planner.set_groups(True)
        self._grouped = online

    async def _send(self, command: Command) -> None:
        if self._over_cable:
            self._cable.show(command, self.now())
            return
        try:
            await self._ha.call_service("zha", *service_call(command, self._groups))
        except HaError as error:
            if error.code in ZHA_REFUSED and self._running:
                # Somebody deleted the lamp or the group, or ZHA is reloading after a hiccup of the stick.
                try:
                    await self._read_devices()
                except HaError:
                    self._start_over()
            if not self._running:  # the lamp isn't to blame
                raise HaError("disconnected") from None
            if command.ieee is None:
                self._groups_ready = False
                self._planner.set_groups(self._over_cable)
                self._grouped, self._groups_after = None, self.now() + GROUP_RETRY
            raise

    # --- pages and disk

    def _changed(self) -> None:
        self._unsaved = True
        self._tell_pages()

    def _tell_pages(self) -> None:
        for message in (self.state(), self.colours()):
            if self._told.get(message["type"]) != message:
                self._told[message["type"]] = message
                for page in list(self.pages):
                    page.send(message)

    def _samples(self) -> dict[str, list[Colour | None]]:
        """What the tiles show while their modes aren't running."""
        samples = {}
        for mode in MODES:
            settings = self._settings[mode.id]
            colours = [settings.colour] * len(mode.sample) if mode.has_colour else mode.sample
            samples[mode.id] = [seen(colour, *lights(mode, settings)) for colour in colours]
        return samples

    def _all_settings(self) -> dict[str, dict]:
        return {mode: vars(settings) for mode, settings in self._settings.items()}

    def _restore(self, data: dict) -> None:
        saved = data.get("settings")
        saved = saved if isinstance(saved, dict) else {}
        self._settings = {mode.id: clean(mode, defaults(mode), saved.get(mode.id)) for mode in MODES}
        self.holding = data.get("holding") is not False
        self.calming = data.get("calming") is not False
        self._way = Way(data["way"] if data.get("way") in WAYS else "auto")
        stick = data.get("stick")
        self._stick = stick if isinstance(stick, str) and not is_only_a_number(stick) else None  # else ZHA has to name it
        self._radio = Radio(self._noise_log.load(), self.now())
        self._mode: str | None = None            # a mode's id, or "manual"
        self._looks: dict[str, Look] = {}        # what each lamp shows under manual control
        self._before_off: dict[str, Look] = {}   # and what it showed before it was switched off
        # How many lamps OFF has reached. From then on they belong to Home Assistant. 0 = it isn't done yet.
        reached = data.get("off_reached")
        self._off_reached = reached if type(reached) is int and data.get("mode") == "off" else 0
        if is_mode(data.get("mode")):
            self._mode = data["mode"]
            self._planner.start_mode(self._mode, self._settings[self._mode], resume=self._off_reached > 0)
        elif data.get("mode") == "manual":
            self._mode, self._looks = "manual", _looks_from(data.get("looks"))
            self._planner.set_manual(self._looks)

    def _saved(self) -> dict:
        return {"mode": self._mode, "off_reached": self._off_reached, "settings": self._all_settings(),
                "holding": self.holding, "calming": self.calming,
                "way": self._way.wanted, "stick": self._stick,
                "looks": {ieee: vars(look) for ieee, look in self._looks.items()}}


def _is_percent(value: object) -> bool:
    return type(value) is int and 0 <= value <= 100


def _looks_from(saved: object) -> dict[str, Look]:
    """The saved looks, without anything that is damaged."""
    looks = {}
    for ieee, look in saved.items() if isinstance(saved, dict) else ():
        if isinstance(look, dict) and is_colour(look.get("colour")) and all(
                type(look.get(key)) is int and 0 <= look[key] <= 254 for key in ("level", "white")):
            looks[ieee] = Look(look["level"], look["white"], look["colour"])
    return looks
