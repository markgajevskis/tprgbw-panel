"""How healthy the Zigbee network is: noise on the channels, lamps that drop out, and updates that fail."""

import math
from collections import Counter

from .axis import DAY, HOUR, time_axis

CHANNELS = range(11, 27)
USUAL = (15, 20, 25)   # the channels that suit most devices, between the busiest ones of Wi-Fi
KEEP = 7.1 * DAY       # seconds that scans are remembered
SLOT = 900             # seconds: one scan in every quarter of an hour, which are the columns of a day. A week has hours
PAUSE = 30.0           # seconds between two scans
QUIET, LOUD = 40, 75   # percent; ZHA's radio library warns from 75 on
WORTH_IT = 20          # percent that another channel has to be better before it is recommended
UPDATE_TIME = 600.0    # seconds a lamp may take after an update until it reports its new version


class Radio:
    def __init__(self, saved: object, now: float):
        self.channel: int | None = None   # the network's own
        self.scanning = False
        self.scans = list(filter(_is_scan, saved if isinstance(saved, list) else ()))  # time and 16 values each
        self._tried = self.scans[-1][0] // SLOT if self.scans else None  # the quarter of an hour of the last scan
        self._ended = -math.inf           # when it ended
        self._failed = False              # the last scan
        self._since = now
        self._dropouts: Counter[str] = Counter()
        self._failed_updates: Counter[str] = Counter()
        self._updating: dict[str, str | None] = {}                # the version before the update
        self._updated: dict[str, tuple[str | None, float]] = {}   # the same, and when the update ended

    # --- noise

    def due(self, clock: float) -> bool:
        """Whether nobody has tried a scan in this quarter of an hour."""
        return clock // SLOT != self._tried

    def may_scan(self, now: float) -> bool:
        return not self.scanning and now - self._ended >= PAUSE

    def begin(self, clock: float) -> None:
        self._tried = clock // SLOT
        self.scanning, self._failed = True, True  # until there are values

    def end(self, now: float) -> None:
        self.scanning, self._ended = False, now

    def add(self, noise: dict[int, float], clock: float) -> tuple[int, list[int]] | None:
        """Take over a scan: percent per channel, and the seconds since 1970. Returns it if it has values."""
        values = [round(noise.get(channel, 0)) for channel in CHANNELS]
        self._failed = not any(values)  # some sticks can't measure, ZHA reports zeros then
        if self._failed:
            return None
        self.scans = [scan for scan in self.scans if clock - scan[0] < KEEP] + [(round(clock), values)]
        return self.scans[-1]

    def about(self, now: float, clock: float) -> dict:
        """What the admin area shows about the noise."""
        at = noise = average = highest = with_lamps = ago = verdict = better = None
        day = []
        if self.scans:
            at, noise = self.scans[-1]
            ago = max(0, round(clock - at))
            day = [values for when, values in self.scans if at - DAY < when <= at]
            if known := self.channel in CHANNELS:
                with_lamps = noise[self.channel - 11]
                day = [_without_lamps(values, self.channel - 11) for values in day]
            noise, average, highest = day[-1], _average(day), [max(values) for values in zip(*day)]
            if known:
                here = average[self.channel - 11]
                verdict = "quiet" if here < QUIET else "some" if here < LOUD else "loud"
                best = min(USUAL, key=lambda channel: average[channel - 11])
                if verdict == "loud" and here - average[best - 11] >= WORTH_IT:
                    better = best
        return {"channel": self.channel, "at": at, "noise": noise, "average": average, "highest": highest,
                "with_lamps": with_lamps, "ago": ago, "scans": len(day), "verdict": verdict,
                "better": better, "limits": [QUIET, LOUD], "scanning": self.scanning,
                "failed": self._failed and not self.scanning, "since": now - self._since,
                "wait": max(0, math.ceil(self._ended + PAUSE - now)) if self._ended > -math.inf else 0}

    def history(self, days: int, clock: float) -> dict:
        """The noise over the last day or week as a table for a graph: a column per quarter of an hour or per hour,
        with the average of each channel, or None if there was no scan."""
        width = SLOT if days == 1 else HOUR
        count = days * DAY // width
        first, labels, ticks = time_axis(width, count, clock)
        found: list[list] = [[] for _ in range(count)]
        for at, values in self.scans:
            if 0 <= at // width - first < count:
                found[at // width - first].append(values)
        return {"days": days, "columns": [_average(scans) if scans else None for scans in found],
                "labels": labels, "ticks": ticks}

    # --- lamps

    def lost(self, ieee: str) -> None:
        """A lamp doesn't answer any more."""
        self._dropouts[ieee] += 1

    def follow_updates(self, firmware: dict[str, tuple[bool, str | None]], now: float) -> None:
        """Take in for each lamp whether it is being updated, and which version it reports."""
        for ieee, (running, version) in firmware.items():
            if ieee in self._updated:
                before, ended = self._updated[ieee]
                if version is not None and version != before:
                    del self._updated[ieee]  # it worked
                elif running or now - ended > UPDATE_TIME:
                    del self._updated[ieee]
                    self._failed_updates[ieee] += before is not None
            if running:
                self._updating.setdefault(ieee, version)
            elif ieee in self._updating:
                self._updated[ieee] = self._updating.pop(ieee), now

    def lamp(self, ieee: str) -> dict:
        return {"dropouts": self._dropouts[ieee], "failed_updates": self._failed_updates[ieee]}


def _without_lamps(values: list[int], own: int) -> list[int]:
    """A scan without what the lamps say to each other, roughly. A stick can't tell their messages from noise, but they
    only fill the network's own channel. Wi-Fi is four channels wide, so it would show beside it, too."""
    beside = values[max(0, own - 1):own] + values[own + 1:own + 2]
    return [*values[:own], min(values[own], round(sum(beside) / len(beside))), *values[own + 1:]]


def _average(scans: list[list[int]]) -> list[int]:
    return [round(sum(values) / len(values)) for values in zip(*scans)]


def _is_scan(saved: object) -> bool:
    match saved:
        case [int(), [*values]]:
            return len(values) == len(CHANNELS) and all(type(value) is int for value in values)
    return False
