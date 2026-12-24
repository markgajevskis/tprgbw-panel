"""The connection to Home Assistant's WebSocket interface."""

import asyncio
import itertools
import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

import aiohttp

log = logging.getLogger(__name__)


class HaError(Exception):
    """Home Assistant refused a command, didn't answer in time, or is gone."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class HaClient:
    """Keeps one connection open and `states` up to date. Reconnects by itself, forever.

    There can be several sessions, each with a way of its own to the Supervisor, the best one first. `session` is the
    one in use."""

    def __init__(self, sessions: Sequence[aiohttp.ClientSession], url: str, token: str, reconnect: float = 5.0):
        self._url, self._token, self._reconnect = url, token, reconnect
        self._sessions, self.session = sessions, sessions[0]
        self._socket: aiohttp.ClientWebSocketResponse | None = None
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future] = {}
        self._early: dict[str, dict | None] | None = None  # changes that arrive while the states load
        self.connected = False
        self.states: dict[str, dict] = {}
        self.on_change: Callable[[], None] = lambda: None

    async def run(self) -> None:
        while True:
            try:
                await self._stay_connected()
            except (aiohttp.ClientError, OSError, TimeoutError, ValueError, TypeError, HaError) as error:
                log.warning("Home Assistant: %s", error)
                nobody_there = isinstance(error, aiohttp.ClientConnectorError)
                following = self._sessions.index(self.session) + 1 if nobody_there else 0
                self.session = self._sessions[following % len(self._sessions)]
            finally:
                self._disconnected()
            await asyncio.sleep(self._reconnect)

    async def command(self, type: str, timeout: float = 15, **fields) -> Any:
        """Send a command and return its result."""
        if self._socket is None:
            raise HaError("disconnected")
        number = next(self._ids)
        answer = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            await self._send(id=number, type=type, **fields)
            async with asyncio.timeout(timeout):
                return await answer
        except TimeoutError:
            raise HaError("timeout", f"no answer to {type}") from None
        finally:
            self._waiting.pop(number, None)

    async def fire(self, type: str, **fields) -> None:
        """Send a command that Home Assistant doesn't answer."""
        if self._socket is None:
            raise HaError("disconnected")
        await self._send(id=next(self._ids), type=type, **fields)

    async def call_service(self, domain: str, service: str, data: dict, timeout: float = 15) -> None:
        await self.command("call_service", timeout, domain=domain, service=service, service_data=data)

    async def _send(self, **message) -> None:
        try:
            await self._socket.send_json(message)
        except (aiohttp.ClientError, OSError) as error:
            raise HaError("disconnected", str(error)) from None

    async def _stay_connected(self) -> None:
        async with self.session.ws_connect(self._url, heartbeat=30, max_msg_size=0) as socket:
            await self._log_in(socket)
            self._socket, self._early = socket, {}
            reader = asyncio.create_task(self._read(socket))
            try:
                await self.command("subscribe_events", event_type="state_changed")
                states = {s["entity_id"]: s for s in await self.command("get_states", timeout=30)}
                early, self._early = self._early, None
                self.states = {e: s for e, s in (states | early).items() if s is not None}
                self.connected = True
                log.info("connected to Home Assistant")
                self.on_change()
                await reader
            finally:
                reader.cancel()

    async def _log_in(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        async with asyncio.timeout(15):
            await socket.receive_json()
            await socket.send_json({"type": "auth", "access_token": self._token})
            answer = await socket.receive_json()
        if answer["type"] != "auth_ok":
            raise HaError(answer["type"], answer.get("message", ""))

    async def _read(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        try:
            async for frame in socket:
                if frame.type is not aiohttp.WSMsgType.TEXT:
                    continue
                message = frame.json()
                if message["type"] == "result":
                    self._answered(message)
                elif message["type"] == "event":
                    self._state_changed(message["event"]["data"])
        finally:  # nobody answers any more
            for answer in self._waiting.values():
                if not answer.done():
                    answer.set_exception(HaError("disconnected"))

    def _answered(self, message: dict) -> None:
        answer = self._waiting.get(message["id"])
        if answer is None or answer.done():
            return
        if message["success"]:
            answer.set_result(message["result"])
        else:
            answer.set_exception(HaError(message["error"]["code"], message["error"]["message"]))

    def _state_changed(self, data: dict) -> None:
        entity, state = data["entity_id"], data["new_state"]
        if self._early is not None:
            self._early[entity] = state
        elif state is None:
            self.states.pop(entity, None)
            self.on_change()
        else:
            self.states[entity] = state
            self.on_change()

    def _disconnected(self) -> None:
        self._socket = None
        if self.connected:
            self.connected = False
            log.warning("lost the connection to Home Assistant")
            self.on_change()


async def _get(session: aiohttp.ClientSession, url: str, token: str, seconds: float) -> dict:
    """The data from an address of the Supervisor."""
    async with session.get(url, headers={"Authorization": f"Bearer {token}"},
                           timeout=aiohttp.ClientTimeout(total=seconds)) as response:
        response.raise_for_status()
        return (await response.json())["data"]


async def host_info(session: aiohttp.ClientSession, url: str, token: str) -> tuple[str | None, str | None]:
    """The IP address and network name of this Home Assistant, from the Supervisor."""
    try:
        interfaces = (await _get(session, f"{url}/network/info", token, 10))["interfaces"]
        name = (await _get(session, f"{url}/host/info", token, 10)).get("hostname")
    except (aiohttp.ClientError, OSError, TimeoutError, KeyError, ValueError) as error:
        log.warning("Supervisor: %s", error)
        return None, None
    addresses = [a for i in interfaces if i.get("primary") for a in (i.get("ipv4") or {}).get("address") or []]
    return addresses[0].split("/")[0] if addresses else None, f"{name}.local" if name else None


async def zigbee_network(ha: HaClient) -> tuple[str, int]:
    """The port of the Zigbee stick, and the channel of its network. The answer also holds the network's key."""
    settings = await ha.command("zha/network/settings")
    return settings["device"]["path"], settings["settings"]["network_info"]["channel"]


async def past_values(ha: HaClient, sensor: str, since: float, hourly: bool) -> list[tuple[float, float]]:
    """What a sensor has measured since then, from Home Assistant's own statistics: averages of five minutes or of an
    hour, each with the time when they began. All times are in seconds since 1970."""
    try:
        found = await ha.command("recorder/statistics_during_period", timeout=5, statistic_ids=[sensor], types=["mean"],
                                 units={"temperature": "°C"}, period="hour" if hourly else "5minute",
                                 start_time=datetime.fromtimestamp(since, UTC).isoformat())
        return [(row["start"] / 1000, row["mean"]) for row in found.get(sensor, []) if row["mean"] is not None]
    except (LookupError, TypeError, ValueError, AttributeError) as error:
        raise HaError("no_statistics", f"unexpected statistics: {type(error).__name__} {error}") from None


async def channel_noise(ha: HaClient, session: aiohttp.ClientSession, url: str, token: str) -> dict[int, float]:
    """The noise on every Zigbee channel in percent. The stick hears nothing else for some seconds meanwhile."""
    try:
        [entry, *_] = await ha.command("config_entries/get", domain="zha")
        data = await _get(session, f"{url}/core/api/diagnostics/config_entry/{entry['entry_id']}", token, 30)
        return {int(channel): float(percent) for channel, percent in data["energy_scan"].items()}
    except (aiohttp.ClientError, OSError, TimeoutError, LookupError, TypeError, ValueError, AttributeError) as error:
        raise HaError("no_scan", f"no noise scan: {type(error).__name__} {error}") from None
