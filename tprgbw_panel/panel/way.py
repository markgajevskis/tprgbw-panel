"""Which way to the lamps the panel takes: over Zigbee or over the RS485 cable."""

from math import inf

WAYS = ("auto", "zigbee", "cable")
PATIENCE = 10.0  # seconds that the other way has to be the better one before the panel takes it by itself
# Zigbee notices an unplugged lamp about a minute later than the cable, and until then it seems to reach more lamps
# than it does. So its number doesn't count until this many seconds after the cable has lost a lamp.
LATE = 90.0
REST = 3.0  # seconds between two changes. Each one may bring all lamps new colours at once, and nobody wants a strobe


class Way:
    def __init__(self, wanted: str = "auto"):
        self.wanted = wanted
        self.active = "zigbee"  # until the lamps on the cable are found
        self._tapped = False    # somebody has just chosen a way, and looks at the lamps now
        self._better_since: float | None = None
        self._changed = self._lost = -inf  # the last change, and the last time that the cable lost a lamp
        self._cable = 0

    def want(self, wanted: str) -> None:
        self.wanted, self._tapped = wanted, True

    def choose(self, zigbee: int, cable: int, now: float) -> bool:
        """Decide with the number of lamps that each way reaches. Returns whether the way has changed."""
        if cable < self._cable:
            self._lost = now
        self._cable = cable
        best = self._best(zigbee, cable)
        if best == self.active:
            self._better_since, self._tapped = None, False
            return False
        if self._better_since is None:
            self._better_since = now
        # A cable without lamps isn't worth waiting for. Zigbee without lamps is: after a start it has none for a moment.
        at_once = self._tapped or best == self.wanted or best == "zigbee" and not cable
        sure = now - self._better_since >= PATIENCE and (best == "cable" or now - self._lost >= LATE)
        if now - self._changed < REST or not at_once and not sure:
            return False
        self.active, self._better_since, self._changed, self._tapped = best, None, now, False
        return True

    def _best(self, zigbee: int, cable: int) -> str:
        """The chosen way, but only if it reaches a lamp. Nobody may be left in the dark by a wrong choice."""
        if not zigbee and not cable:
            return self.active
        if {"zigbee": zigbee, "cable": cable}.get(self.wanted):
            return self.wanted
        return "cable" if cable >= zigbee else "zigbee"
