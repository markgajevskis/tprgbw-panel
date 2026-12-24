"""Notices when the panel page is missing from the touchscreen, so the kiosk can be restarted."""

from math import inf

MISSING_AFTER = 60.0  # seconds without a sign of life from the page
START_TIME = 180.0    # seconds the kiosk may take after the app has started
PAUSE = 300.0         # seconds between two restarts


class KioskWatch:
    def __init__(self, now: float):
        self._seen = now + START_TIME - MISSING_AFTER
        self._restarted = -inf

    def seen(self, now: float) -> None:
        self._seen = max(self._seen, now)

    def due(self, now: float) -> bool:
        """Whether to restart the kiosk now. Remembers that it was."""
        if now - self._seen <= MISSING_AFTER or now - self._restarted <= PAUSE:
            return False
        self._restarted = now
        return True
