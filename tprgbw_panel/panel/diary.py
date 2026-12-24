"""What becomes of every lamp: its link quality, temperature and supply over time, and a log of what has happened to it.

It only looks at what the panel knows anyway, so nothing of it takes time on the radio. Times are in seconds
since 1970.
"""

import csv
import io
import time
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator, Sequence
from contextlib import suppress
from math import inf
from pathlib import Path
from typing import NamedTuple

from .axis import DAY, HOUR, time_axis
from .csv_log import CsvLog

LOOK_EVERY = 5         # seconds between two looks at the lamps, at least. The cable measures every ten
SLOT = 300             # seconds whose average is kept, the same as in Home Assistant's own statistics
SPANS = {1: (10, 360), 24: (SLOT, 288), 168: (HOUR, 168)}  # hours: seconds per column, and how many of them
KEEP = 7.1 * DAY       # seconds that rows are remembered
WEEK = 3_000_000       # bytes at the end of the file that are read after a start, enough for a week with 15 lamps
FULL, FULL_LOG = 5_000_000, 1_000_000  # bytes until a new file is started. With the old one, that is three weeks or more
LOW = 11.5             # volts. The lamps switch their light off below 10.8
RESTART = 5.0          # seconds that a lamp's own clock has to go back until that counts as a restart
SHOWN, REMEMBERED = 10, 50  # entries of the log
ROUTE = "route: "      # begins entries that are only for the file. There are too many of them for the page


class Row(NamedTuple):
    at: int
    online: float              # the part of the time that the lamp was connected
    quality: float | None      # of the link over Zigbee, 0-255
    temperature: float | None
    supply: float | None       # the lowest volts, because short dips matter


class Diary:
    def __init__(self, folder: Path):
        self._file = CsvLog(folder / "lamps.csv", "time,unix_time,id,lamp,connected,link_quality,temperature,supply", FULL)
        self._log_file = CsvLog(folder / "events.csv", "time,unix_time,id,lamp,event", FULL_LOG)
        self._fine: dict[str, deque[Row]] = defaultdict(lambda: deque(maxlen=HOUR // LOOK_EVERY + 1))
        self._slots: dict[str, list[Row]] = defaultdict(list)  # one row for every five minutes
        self._now: dict[str, list[Row]] = defaultdict(list)    # what the next one is made of
        self._log: dict[str, deque[tuple[int, str]]] = defaultdict(lambda: deque(maxlen=REMEMBERED))
        self._known: dict[str, dict] = {}                      # what was last known about each lamp
        self._slot = -inf
        self._rows: list[str] = []                             # lines that aren't in the files yet
        self._entries: list[str] = []

    # --- keeping it

    def load(self, clock: float) -> None:
        for _, at, id, _, online, *values in _lines(self._file.tail(WEEK), 8):
            try:
                row = Row(int(at), int(online) / 100, *(float(value) if value else None for value in values))
            except ValueError:
                continue
            if clock - row.at < KEEP:
                self._slots[id].append(row)
        for _, at, id, _, what in _lines(self._log_file.tail(FULL_LOG), 5):
            with suppress(ValueError, OverflowError, OSError):
                time.localtime(int(at))  # two lines in one can make a time that doesn't exist
                self._remember(id, int(at), what)

    def note(self, lamps: Sequence[dict], clock: float) -> None:
        """Take in all lamps as the admin area shows them. Called every few seconds."""
        first = not self._known
        for lamp in lamps:
            was = self._known.get(lamp["id"])
            for what in _news(was, lamp, first):
                self._remember(lamp["id"], int(clock), what)
                self._entries.append(_line(clock, lamp["id"], lamp["name"], what))
            self._known[lamp["id"]] = (was or lamp) | {key: value for key, value in lamp.items() if value is not None}
        if (slot := int(clock // SLOT) * SLOT) != self._slot:
            self.finish()
            self._slot = slot
        for lamp in lamps:
            if lamp["zigbee"] is None and not lamp["wired"]:
                continue  # nobody knows how it does
            row = Row(int(clock), int(lamp["online"]), lamp["lqi"] if lamp["zigbee"] else None,
                      lamp["temperature"] if lamp["online"] else None, lamp["volts"])
            self._fine[lamp["id"]].append(row)
            self._now[lamp["id"]].append(row)

    def _remember(self, id: str, at: int, what: str) -> None:
        if not what.startswith(ROUTE):
            self._log[id].append((at, what))

    def finish(self) -> None:
        """Turn what has gathered in the last five minutes into rows."""
        for id, rows in self._now.items():
            row = _summary(self._slot, rows)
            self._slots[id] = [old for old in self._slots[id] if row.at - old.at < KEEP] + [row]
            self._rows.append(_line(row.at, id, self._known[id]["name"], round(row.online * 100), *row[2:]))
        self._now.clear()

    def unsaved(self) -> tuple[list[str], list[str]]:
        """What save() has to write. It is handed out once."""
        lines, self._rows, self._entries = (self._rows, self._entries), [], []
        return lines

    def save(self, rows: Sequence[str], entries: Sequence[str]) -> None:
        if rows:
            self._file.add(rows)
        if entries:
            self._log_file.add(entries)

    # --- looking into it

    def history(self, id: str, hours: int, clock: float, older: Iterable[tuple[float, float]] = ()) -> dict:
        """The last hours of a lamp as columns of a graph. `older` are temperatures from Home Assistant, each with the
        start of its five minutes, or of its hour for a week. They fill the time before this diary."""
        width, count = SPANS[hours]
        first, labels, ticks = time_axis(width, count, clock)
        found: list[list[Row]] = [[] for _ in range(count)]
        latest = [_summary(self._slot, rows)] if (rows := self._now.get(id)) else []
        for row in self._fine.get(id, ()) if hours == 1 else (*self._slots.get(id, ()), *latest):
            if 0 <= (column := row.at // width - first) < count:
                found[column].append(row)
        columns = [_summary(0, rows) if rows else None for rows in found]
        if hours == 1:  # from before the last start, only the averages are left
            slots = {row.at: row for row in self._slots.get(id, ())}
            columns = [column or slots.get((first + i) * width // SLOT * SLOT) for i, column in enumerate(columns)]
        step = max(width, SLOT)
        before = {int(at // step): round(value, 1) for at, value in older}
        temperatures = [column and column.temperature for column in columns]
        return {"hours": hours, "labels": labels, "ticks": ticks,
                "online": [column and column.online for column in columns],
                "quality": [column and column.quality for column in columns],
                "temperature": [before.get((first + i) * width // step) if value is None else value
                                for i, value in enumerate(temperatures)],
                "supply": [column and column.supply for column in columns]}

    def events(self, id: str, clock: float) -> list[dict]:
        """The newest entries of a lamp's log, the last one first."""
        entries = list(self._log.get(id, ()))[-SHOWN:]
        return [{"when": _when(at, clock), "what": what} for at, what in reversed(entries)]


def _news(was: dict | None, lamp: dict, first: bool) -> Iterator[str]:
    """What is different from what was last known about a lamp."""
    if was is None:
        yield "panel started" if first else "new lamp"
        was = lamp | {"wired": False, "lowest": None}
    changed = {key for key, value in lamp.items() if value is not None and was[key] is not None and value != was[key]}
    if "zigbee" in changed:
        yield "back over Zigbee" if lamp["zigbee"] else "lost over Zigbee"
    if "wired" in changed:
        yield "answers on the cable" if lamp["wired"] else "silent on the cable"
    if "running" in changed and lamp["running"] < was["running"] - RESTART:
        yield "restarted"
    if (lamp["lowest"] or inf) < min(was["lowest"] or inf, LOW):
        yield f"supply down to {lamp['lowest']:.1f} V"
    if "updating" in changed and lamp["updating"]:
        yield "update started"
    if "firmware" in changed:
        yield f"firmware {lamp['firmware']}, was {was['firmware']}"
    if lamp["failed_updates"] > was["failed_updates"]:
        yield "update failed"
    if "stops" in changed:
        yield ROUTE + (", ".join(lamp["stops"]) or "direct")


def _summary(at: int, rows: Sequence[Row]) -> Row:
    """Several rows as one."""
    def average(values: Iterable[float | None], digits: int | None) -> float | None:
        known = [value for value in values if value is not None]
        return round(sum(known) / len(known), digits) if known else None

    return Row(at, average((row.online for row in rows), 2), average((row.quality for row in rows), None),
               average((row.temperature for row in rows), 1),
               min((row.supply for row in rows if row.supply is not None), default=None))


def _when(at: int, clock: float) -> str:
    then, now = time.localtime(at), time.localtime(clock)
    today = then[:3] == now[:3]
    return time.strftime("%H:%M" if today else "%a %H:%M" if 0 <= clock - at < 6 * DAY else "%-d %b", then)


def _line(at: float, *values: object) -> str:
    text = io.StringIO()
    moment = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at))
    csv.writer(text, lineterminator="").writerow((moment, int(at), *values))
    return " ".join(text.getvalue().splitlines())


def _lines(lines: Iterable[str], parts: int) -> Iterator[list[str]]:
    """The lines that have as many parts as they should. A power cut can damage one."""
    for line in lines:
        try:
            values = next(csv.reader([line]), [])
        except csv.Error:
            continue
        if len(values) == parts:
            yield values
