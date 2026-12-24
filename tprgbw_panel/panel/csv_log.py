"""Files that grow by a line whenever something happens. Spreadsheets can open them."""

import logging
import math
import os
from collections.abc import Iterable
from pathlib import Path

log = logging.getLogger(__name__)


class CsvLog:
    def __init__(self, path: Path, header: str, limit: float = math.inf):
        """A file that has reached `limit` bytes is renamed to "...-old.csv", in place of the one before it."""
        self._path, self._header, self._limit = path, header, limit
        self._old = path.with_stem(f"{path.stem}-old")

    def tail(self, size: int) -> list[str]:
        """The newest lines, at most `size` bytes of them."""
        new = _end(self._path, size)
        return (_end(self._old, size - len(new)) + new).decode("utf-8", "replace").splitlines()

    def add(self, lines: Iterable[str]) -> None:
        try:
            if self._path.exists() and self._path.stat().st_size >= self._limit:
                self._path.replace(self._old)
            with self._path.open("a+b") as file:
                if end := file.seek(0, os.SEEK_END):
                    file.seek(end - 1)
                    before = "" if file.read(1) == b"\n" else "\n"  # a power cut has ended the last line early
                else:
                    before = self._header + "\n"
                file.write((before + "".join(f"{line}\n" for line in lines)).encode())
                file.flush()
                os.fsync(file.fileno())
        except OSError as error:
            log.warning("could not write to %s: %s", self._path, error)


def _end(path: Path, size: int) -> bytes:
    """The last bytes of a file, from the start of a line on."""
    if size <= 0:
        return b""
    try:
        with path.open("rb") as file:
            start = max(0, file.seek(0, os.SEEK_END) - size)
            file.seek(max(0, start - 1))
            content = file.read()
    except OSError:
        return b""
    return content[content.find(b"\n") + 1:] if start else content
