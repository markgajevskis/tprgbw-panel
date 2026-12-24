"""Keeps the chosen mode and settings on disk."""

import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger(__name__)


class Store:
    def __init__(self, path: Path):
        self._path = path
        self._lock = threading.Lock()

    def load(self) -> dict:
        """The saved data, or nothing if there is none or the file is damaged."""
        try:
            data = json.loads(self._path.read_text("utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            log.warning("starting with default settings, %s is damaged: %s", self._path.name, error)
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, data: dict) -> None:
        """Replace the file in one step, so pulling the plug leaves the old or the new version."""
        temporary = self._path.with_suffix(".tmp")
        try:
            with self._lock, temporary.open("w", encoding="utf-8") as file:
                json.dump(data, file)
                file.flush()
                os.fsync(file.fileno())
                temporary.replace(self._path)
        except OSError as error:
            log.warning("could not save the settings: %s", error)
