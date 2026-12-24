"""The lamp list: which lamps exist, which are connected, how they hear each other, and how the stick reaches them.

Works on ZHA's device list. Times are the caller's; ZHA's own time texts are only compared
with each other, because clocks and time zones can differ.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence, Set
from contextlib import suppress
from dataclasses import dataclass
from itertools import pairwise

MANUFACTURER = "TPRGBW"
ONLINE_FOR = 55.0    # seconds without a sign of life until a lamp counts as offline
QUIET_AFTER = 20.0   # after this we ask it whether it is still there
ASK_EVERY = 10.0
STUCK_AFTER = 600.0  # a firmware update that hasn't moved for this long no longer counts
OUTDATED = 5.0       # seconds without news from ZHA until nobody knows any more who is connected
SCAN_STEP = 10.0     # seconds that a scan of the network needs at most to read the tables of one device
SCAN_MISSING = 60.0  # and to give up on one that doesn't answer


@dataclass(frozen=True)
class Lamp:
    ieee: str
    name: str
    online: bool
    seen: float                # seconds since it was last heard
    lqi: int | None            # link quality, 0-255
    rssi: int | None           # how strongly the stick hears it, in dBm
    temperature: float | None
    firmware: int | None = None    # the number of the file
    zigbee: bool | None = False    # whether it answers over Zigbee, None = nobody knows
    updating: bool = False
    address: int | None = None     # on the cable, like the rest of these
    volts: float | None = None     # its supply
    lowest: float | None = None    # the least of them since it was found
    running: float | None = None   # seconds since it was switched on


def natural_key(name: str) -> tuple:
    """Sorts "Lamp 2" before "Lamp 10"."""
    return tuple((0, int(part), "") if part.isdecimal() else (1, 0, part.casefold())
                 for part in re.split(r"(\d+)", name) if part)


def each_once(radio: Sequence[Lamp], wired: Mapping[int, Lamp], numbers: Mapping[int, str]) -> list[dict]:
    """The lamps over Zigbee and the ones on the cable, by address, as one list. `numbers` tells who is who."""
    wires = {numbers[address]: lamp for address, lamp in wired.items() if address in numbers}
    pairs = [(lamp, wires.get(lamp.ieee)) for lamp in radio]
    pairs += [(lamp, lamp) for address, lamp in wired.items() if address not in numbers]
    each = []
    for lamp, wire in pairs:
        on_cable = wire is not None and wire.online
        sources = ([wire] if on_cable else []) + ([lamp] if lamp is not wire else [])  # what the cable says is newer
        measured = {field: next((value for one in sources if (value := getattr(one, field)) is not None), None)
                    for field in ("temperature", "firmware", "volts", "lowest", "running")}
        each.append(measured | {
            "id": lamp.ieee, "name": lamp.name, "online": lamp.online or on_cable, "zigbee": lamp.zigbee, "wired": on_cable,
            "lqi": lamp.lqi, "rssi": lamp.rssi, "seen": min(lamp.seen, wire.seen) if wire else lamp.seen,
            "updating": lamp.updating, "address": wire.address if wire else None})
    return each


def with_cable(mesh: dict, lamps: Sequence[dict]) -> dict:
    """The Zigbee network together with the cable and the lamps on it. `lamps` comes from each_once()."""
    wired = {lamp["id"] for lamp in lamps if lamp["wired"]}
    known = {node["id"] for node in mesh["nodes"]}
    sticks = [node for node in mesh["nodes"] if node["kind"] == "stick"]
    others = [node | {"online": node["online"] or node["id"] in wired} for node in mesh["nodes"] if node["kind"] != "stick"]
    others += [{"id": lamp["id"], "name": lamp["name"], "kind": "lamp", "online": lamp["online"]}
               for lamp in lamps if lamp["id"] not in known]
    cable = {"id": "cable", "name": "CABLE", "kind": "cable", "online": True}
    links = [{"a": "cable", "b": lamp["id"], "lqi": None} for lamp in lamps if lamp["wired"]]
    return {"nodes": [*sticks, cable, *others], "links": [*mesh["links"], *links]}


def _known_ways(devices: Sequence[dict], online: Set[str]) -> dict[str, list[str]]:
    """The way of the stick's messages to each connected device, from the stick to the device itself.

    The stick's routing table tells who gets the messages for a device first, the table of that one who is next, and
    so on. What lamps tell about the other direction is no use, two of them often name each other.
    """
    stick = next((device["ieee"] for device in devices if device["active_coordinator"]), None)
    addresses = {f"0x{device['nwk']:04X}": device["ieee"] for device in devices}
    following = {(device["ieee"], addresses.get(route["dest_nwk"])): addresses.get(route["next_hop"])
                 for device in devices for route in device["routes"] if route["route_status"] == "Active"}
    ways = {}
    for device in sorted(online):
        way = [stick]
        while way[-1] != device and (station := following.get((way[-1], device))) in online and station not in way:
            way.append(station)
        if way[-1] == device:
            ways[device] = way
    return ways


def _likely_ways(known: Mapping[str, list[str]], links: Iterable[dict]) -> dict[str, list[str]]:
    """The same for all others that are connected: the direct way, or else the one through the best neighbour."""
    hears: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for link in links:
        hears[link["a"]].append((link["lqi"], link["b"]))
        hears[link["b"]].append((link["lqi"], link["a"]))
    ways, missing = dict(known), sorted(hears.keys() - known.keys())
    while likely := max(((len(ways[station]) == 1, lqi, station, device) for device in missing
                         for lqi, station in hears[device] if device not in ways.get(station, [device])), default=None):
        _, _, station, device = likely
        ways[device] = [*ways[station], device]
        missing.remove(device)
    return ways


def _name(device: dict) -> str:
    """The name given in Home Assistant, or the model with the end of the address."""
    return device.get("user_given_name") or f"{device['model']} {device['ieee'].replace(':', '')[-4:].upper()}"


def _is_thermometer(state: dict) -> bool:
    return state["attributes"].get("device_class") == "temperature"


def _number(version: str | None) -> int | None:
    """The number of a firmware file. Home Assistant writes it like 0x0000000b."""
    with suppress(TypeError, ValueError):
        return int(version, 0)
    return None


class LampList:
    def __init__(self):
        self._devices: list[dict] = []
        self._states: dict[str, dict] = {}
        self._texts: dict[str, str] = {}
        self._heard: dict[str, float] = {}
        self._spoken: set[str] = set()  # lamps that have given a sign of life since the start
        self._asked: dict[str, float] = {}
        self._progress: dict[str, tuple[float | None, float]] = {}  # update entity: percent, and since when
        self._looked = 0.0  # when update() was last called

    def update(self, devices: list[dict], states: dict[str, dict], now: float, deaf: bool = False) -> None:
        """Take in ZHA's device list and Home Assistant's states. `deaf`: the stick can't hear the lamps now."""
        def key(device: dict) -> tuple:
            return not device["active_coordinator"], not self._is_lamp(device), natural_key(_name(device)), device["ieee"]

        if deaf or self.updating(now):
            self.resume(now)  # nobody is asked during an update
        for device in devices:
            ieee, text = device["ieee"], device["last_seen"]
            if ieee not in self._texts:
                self._heard[ieee] = now - QUIET_AFTER  # unknown yet, so it is asked at once
            elif text != self._texts[ieee]:
                self._heard[ieee] = now
                self._spoken.add(ieee)
        self._texts = {device["ieee"]: device["last_seen"] for device in devices}
        self._devices, self._states = sorted(devices, key=key), states
        self._follow_updates(now)
        self._looked = now

    def resume(self, now: float) -> None:
        """Nobody could be asked since the last update(), so that time doesn't count as silence."""
        for ieee in self._heard:
            self._heard[ieee] += now - self._looked
        self._looked = now

    def lamps(self, now: float) -> list[Lamp]:
        """All our lamps in the order they hang, which is the order of their names."""
        firmware = self.firmware()
        return [Lamp(d["ieee"], _name(d), online := self._online(d, now), now - self._heard[d["ieee"]], d["lqi"], d["rssi"],
                     self._temperature(d), _number(firmware.get(d["ieee"], (False, None))[1]),
                     self._certainly(d["ieee"], online, now), firmware.get(d["ieee"], (False, None))[0])
                for d in self._devices if self._is_lamp(d)]

    def numbers(self) -> dict[int, str]:
        """Lamps by the number at the end of the name that somebody gave them. It should be their address on the cable."""
        found: dict[int, list[str]] = {}
        for device in self._devices:
            number = re.search(r"\d+$", device.get("user_given_name") or "", re.ASCII)
            if self._is_lamp(device) and number:
                found.setdefault(int(number[0]), []).append(device["ieee"])
        found.setdefault(10, found.pop(0, []))  # there is no address 0, so a lamp 0 is taken for the tenth
        return {number: ieees[0] for number, ieees in found.items() if len(ieees) == 1}

    def has_spoken(self, ieee: str) -> bool:
        """Whether a lamp has given a sign of life since the panel started."""
        return ieee in self._spoken

    def thermometer(self, ieee: str) -> str | None:
        """The name of the temperature sensor that Home Assistant has for a lamp."""
        return next((entity for device in self._devices if device["ieee"] == ieee
                     for entity, state in self._of_device(device) if _is_thermometer(state)), None)

    def silent(self, now: float) -> list[str]:
        """Lamps to ask for a sign of life now. Remembers that they were asked."""
        due = [d["ieee"] for d in self._devices if self._is_lamp(d)
               and QUIET_AFTER <= now - self._heard[d["ieee"]] <= ONLINE_FOR
               and now - self._asked.get(d["ieee"], -ASK_EVERY) >= ASK_EVERY]
        self._asked.update(dict.fromkeys(due, now))
        return due

    def updating(self, now: float) -> bool:
        """True while the firmware of any Zigbee device is being updated."""
        return any(now - since < STUCK_AFTER for _, since in self._progress.values())

    def firmware(self) -> dict[str, tuple[bool, str | None]]:
        """For each lamp whether it is being updated, and the version that Home Assistant shows."""
        return {device["ieee"]: (bool(state["attributes"].get("in_progress")), state["attributes"].get("installed_version"))
                for device in self._devices if self._is_lamp(device)
                for entity, state in self._of_device(device) if entity.startswith("update.")}

    def mesh(self, now: float) -> dict:
        """The Zigbee network as nodes and links, each link once with the better of both values. A node's "way" is the
        one from the stick to it, and "stops" are the names of all between them, or None if that way is only likely."""
        nodes = [{"id": d["ieee"], "name": "STICK" if d["active_coordinator"] else _name(d),
                  "kind": "stick" if d["active_coordinator"] else "lamp" if self._is_lamp(d) else "other",
                  "online": self._online(d, now)} for d in self._devices]
        online = {node["id"] for node in nodes if node["online"]}
        best: dict[frozenset, dict] = {}
        for device in self._devices:
            for neighbor in device["neighbors"]:
                a, b, lqi = device["ieee"], neighbor["ieee"], int(neighbor["lqi"])
                if a == b or not {a, b} <= online:
                    continue
                link = best.setdefault(frozenset((a, b)), {"a": a, "b": b, "lqi": lqi})
                link["lqi"] = max(link["lqi"], lqi)
        known = _known_ways(self._devices, online)
        for a, b in (step for way in known.values() for step in pairwise(way)):
            best.setdefault(frozenset((a, b)), {"a": a, "b": b, "lqi": 0})  # no neighbour table has told about it yet
        ways, names = _likely_ways(known, best.values()), {node["id"]: node["name"] for node in nodes}
        for node in nodes:
            node["way"] = ways.get(node["id"])
            node["stops"] = [names[id] for id in node["way"][1:-1]] if node["id"] in known else None
        return {"nodes": nodes, "links": list(best.values())}

    def scan_time(self, now: float) -> float:
        """How many seconds ZHA needs to ask every device whom it hears. It doesn't ask the ones with a battery."""
        return sum(SCAN_STEP if self._online(device, now) else SCAN_MISSING
                   for device in self._devices if device["device_type"] != "EndDevice")

    # ---

    @staticmethod
    def _is_lamp(device: dict) -> bool:
        return device["manufacturer"] == MANUFACTURER

    def _online(self, device: dict, now: float) -> bool:
        if not self._is_lamp(device):
            return device["available"]
        return device["available"] and now - self._heard[device["ieee"]] <= ONLINE_FOR

    def _certainly(self, ieee: str, online: bool, now: float) -> bool | None:
        """None while ZHA is away, and for a lamp that only hasn't had the time to answer since the start."""
        return None if now - self._looked > OUTDATED or online and ieee not in self._spoken else online

    def _of_device(self, device: dict) -> Iterable[tuple[str, dict]]:
        for entity in device["entities"]:
            if state := self._states.get(entity["entity_id"]):
                yield entity["entity_id"], state

    def _temperature(self, device: dict) -> float | None:
        for _, state in self._of_device(device):
            if _is_thermometer(state):
                try:
                    value = float(state["state"])
                except ValueError:  # "unavailable" or "unknown"
                    return None
                fahrenheit = state["attributes"].get("unit_of_measurement") == "°F"
                return round((value - 32) / 1.8, 1) if fahrenheit else value
        return None

    def _follow_updates(self, now: float) -> None:
        running = {}
        for device in self._devices:
            for entity, state in self._of_device(device):
                if entity.startswith("update.") and state["attributes"].get("in_progress"):
                    percent = state["attributes"].get("update_percentage")
                    before = self._progress.get(entity)
                    running[entity] = before if before and before[0] == percent else (percent, now)
        self._progress = running
