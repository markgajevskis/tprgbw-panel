"""Keeps every noise scan for good."""

import time
from collections.abc import Sequence
from pathlib import Path

from .csv_log import CsvLog
from .radio import CHANNELS

HEADER = f"time,unix_time,{','.join(map(str, CHANNELS))}"
RECENT = 500_000  # bytes at the end of the file that are read after a start. A week has about 50,000


class NoiseLog:
    def __init__(self, path: Path):
        self._file = CsvLog(path, HEADER)

    def load(self) -> list[tuple[int, list[int]]]:
        """The newest scans, more than a week of them: seconds since 1970 and 16 values each."""
        return [scan for line in self._file.tail(RECENT) if (scan := _parse(line))]

    def add(self, scan: tuple[int, Sequence[int]]) -> None:
        at, values = scan
        self._file.add([f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(at))},{at},{','.join(map(str, values))}"])


def _parse(line: str) -> tuple[int, list[int]] | None:
    """None for the first line, and for one that a power cut has damaged."""
    try:
        _, at, *values = line.split(",")
        scan = int(at), [int(value) for value in values]
    except ValueError:
        return None
    return scan if len(values) == len(CHANNELS) else None
