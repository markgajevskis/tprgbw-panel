"""The checkout gag: decides when a popup appears after a mode change, and which one."""

from math import inf
from random import Random

CHANCE = {"off": 0.0, "rare": 1 / 20, "normal": 1 / 8, "often": 1 / 3}
PAUSE = 180.0  # seconds between two popups
POPUPS = ("angesteuert", "kontrolle", "ablagebereich", "kassenbon", "altersfreigabe")  # texts: www/gag.js


class Gag:
    def __init__(self, rate: str, rng: Random):
        self._chance, self._rng = CHANCE[rate], rng
        self._shown_at = -inf
        self._last: str | None = None

    def after_mode_change(self, now: float) -> str | None:
        """The popup to show now, or None."""
        if now - self._shown_at < PAUSE or self._rng.random() >= self._chance:
            return None
        self._shown_at = now
        self._last = self._rng.choice([popup for popup in POPUPS if popup != self._last])
        return self._last

    def control_follows(self) -> bool:
        """Whether honest visitors are inspected all the same."""
        return self._rng.random() < 1 / 3
