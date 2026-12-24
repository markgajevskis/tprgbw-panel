"""Notices when somebody taps one mode after the other."""

from collections import deque

TAPS = 6      # so many taps on the tiles ...
WITHIN = 4.0  # ... in so many seconds call for a break


class Taps:
    """The taps of one page."""

    def __init__(self):
        self._times: deque[float] = deque(maxlen=TAPS)

    def hectic(self, now: float) -> bool:
        """Count a tap. Returns whether it is time for a break, and starts again after one."""
        self._times.append(now)
        if len(self._times) < TAPS or now - self._times[0] > WITHIN:
            return False
        self._times.clear()
        return True
