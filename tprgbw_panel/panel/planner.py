"""Decides which Zigbee message goes out next.

Pure logic: the caller passes the time and sends what `tick` returns. Zigbee is slow, so
the planner keeps what each lamp should show apart from what it was last sent, and in every
tick picks the most useful single difference to send.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from math import inf
from random import Random

from .colour import LAMP_PALETTE, Colour, seen
from .modes import BY_ID, Mode, Settings, lights, next_colour

TICK = 1 / 12            # seconds between calls of tick(), so 12 single messages per second
COLOURS_PER_SECOND = 10  # the rest of the 12 is for everything else
MIN_GAP = 1.0            # seconds between two colours of a lamp, two group messages, two mode changes
GROUP_FROM = 3           # lamps that must need the same thing before the group is used
REFRESH = 60.0           # seconds after which a lamp is told again what it should show
MAX_FAILURES = 3         # unanswered commands in a row until a lamp is left out for a while
BENCH = 60.0             # seconds it is left out
QUICK = 0.5              # fade in seconds for everything that is not an animation
SETTLE = 0.2             # seconds before the next colour that a fade over Zigbee ends
EPSILON = 1e-6

CHANNELS = ("level", "white", "colour")


@dataclass(frozen=True, eq=False)
class Command:
    channel: str            # "colour", "level" or "white"
    ieee: str | None        # None = the whole group
    value: Colour | int     # a colour, or a level 0-254 where 0 means off
    fade: float             # seconds
    final: bool = False     # part of OFF: afterwards the lamp belongs to Home Assistant


def fade_over_zigbee(command: Command) -> float:
    """Seconds. A lamp may go dark for a while if a colour arrives in the middle of a fade: its Zigbee library changes
    x and y one after the other, and the new fade starts from the old x and the new y. So fades end a little early.
    """
    return command.fade - SETTLE if command.channel == "colour" and command.fade >= MIN_GAP else command.fade


@dataclass(frozen=True)
class Look:
    """What one lamp shows."""
    level: int
    white: int
    colour: Colour


@dataclass
class _Sent:
    value: Colour | int | None = None  # None = we don't know what the lamp shows
    at: float = -inf                   # when it was last sent
    answered: float = -inf             # when the lamp last confirmed it
    confirmed: bool = False


@dataclass
class _Lamp:
    ieee: str
    online: bool
    colour: Colour | None = None       # the colour it should show
    step: int = 0
    due: float = inf                   # when it is this lamp's turn to change colour
    turn: float = -inf                 # when its last turn began
    changed: float = -inf              # when it was last sent a new colour
    settled: float = -inf              # when its last fade is over for sure
    first: bool = True                 # first colour of a mode: sent at once, with a quick fade
    done: bool = False                 # has confirmed OFF, leave it alone
    pending: Command | None = None
    failures: int = 0
    benched_until: float = -inf
    sent: dict[str, _Sent] = field(default_factory=lambda: {c: _Sent() for c in CHANNELS})

    def reset(self) -> None:
        """Forget what the lamp was told, so it is told everything again."""
        self.sent = {c: _Sent() for c in CHANNELS}
        self.pending, self.failures, self.benched_until, self.first = None, 0, -inf, True


def _level(percent: int) -> int:
    return round(percent * 254 / 100)


class Planner:
    def __init__(self, rng: Random):
        self._rng = rng
        self._lamps: list[_Lamp] = []
        self._mode: Mode | None = None
        self._settings: Settings | None = None
        self._looks: dict[str, Look] | None = None  # manual control, instead of a mode
        self._waiting: tuple | None = None          # the newest tap that has not been applied yet
        self._changed = -inf
        self._off_over = False                      # OFF has reached every connected lamp
        self._groups = False
        self._last_group = -inf
        self._singles = 0
        self._paused = False

    # --- what the rest of the app tells the planner

    def set_groups(self, ready: bool) -> None:
        self._groups = ready

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def set_lamps(self, lamps: Sequence[tuple[str, bool]], now: float) -> None:
        """All known lamps as (ieee, online), in the order they hang."""
        known = {lamp.ieee: lamp for lamp in self._lamps}
        before = [lamp.ieee for lamp in self._lamps]
        self._lamps = []
        for ieee, online in lamps:
            lamp = known.get(ieee) or _Lamp(ieee, online, done=self._is_off and self._off_over)
            if online and not lamp.online and not (self._is_off and lamp.done):
                lamp.reset()
            lamp.online = online
            self._lamps.append(lamp)
        if [lamp.ieee for lamp in self._lamps] != before:
            self._join_new_lamps(now)
        self._note_off()

    def start_mode(self, mode_id: str, settings: Settings, resume: bool = False) -> None:
        self._waiting = ("mode", BY_ID[mode_id], settings, resume)

    def set_manual(self, looks: dict[str, Look]) -> None:
        self._waiting = ("manual", dict(looks))

    def forget(self) -> None:
        """Home Assistant was gone. Nothing we knew about the lamps is certain any more."""
        for lamp in self._lamps:
            lamp.reset()

    def result(self, command: Command, ok: bool, now: float) -> None:
        """The answer to a single command. Nobody answers a group command."""
        lamp = next((l for l in self._lamps if l.pending is command), None)
        if lamp is None:
            return
        lamp.pending = None
        sent = lamp.sent[command.channel]
        if not ok:
            lamp.failures += 1
            sent.value, sent.confirmed = None, False
            if lamp.failures >= MAX_FAILURES:
                lamp.benched_until = now + BENCH
            return
        lamp.failures = 0
        if sent.value == command.value:
            sent.confirmed, sent.answered = True, now
        if command.channel == "colour":  # the command itself may have taken long to get there
            lamp.settled = now + fade_over_zigbee(command)
        if self._is_off and all(lamp.sent[c].confirmed and lamp.sent[c].value == 0 for c in ("level", "white")):
            lamp.done = True
            self._note_off()

    # --- what the rest of the app asks

    def all_off(self) -> bool:
        """Whether OFF has reached every connected lamp. From then on they belong to Home Assistant."""
        return self._is_off and self._off_over and not self._waiting

    def looks(self) -> dict[str, Look]:
        """What every lamp should show now, as a starting point for manual control."""
        return {lamp.ieee: Look(self._want(lamp, "level") or 0, self._want(lamp, "white") or 0,
                                lamp.colour or LAMP_PALETTE["green"]) for lamp in self._lamps}

    def colours(self) -> list[Colour | None]:
        """The colour of each lamp for the screen. None = dark or offline."""
        return [seen(look.colour, look.level, look.white) if lamp.online else None
                for lamp, look in zip(self._lamps, self.looks().values())]

    def tick(self, now: float) -> list[Command]:
        """Call this every TICK seconds. Returns at most one group and one single command."""
        if self._paused:
            return []
        if self._waiting and now - self._changed >= MIN_GAP - EPSILON:
            self._apply(now)
        if self._mode is None and self._looks is None:
            return []
        self._take_turns(now)
        return [c for c in (self._group_command(now), self._single_command(now)) if c]

    # --- modes and turns

    @property
    def _is_off(self) -> bool:
        return self._mode is not None and self._mode.channel == "off"

    def _note_off(self) -> None:
        online = [lamp for lamp in self._lamps if lamp.online]
        self._off_over |= self._is_off and bool(online) and all(lamp.done for lamp in online)

    @property
    def _period(self) -> float:
        """Seconds between two colours of one lamp. Longer than asked for if there are many lamps."""
        return max(self._settings.step, sum(l.online for l in self._lamps) / COLOURS_PER_SECOND)

    def _apply(self, now: float) -> None:
        kind, *what = self._waiting
        self._waiting, self._changed = None, now
        for lamp in self._lamps:
            if lamp.done:  # Home Assistant may have changed it since, so it is told everything again soon
                for sent in lamp.sent.values():
                    sent.answered = -inf
        if kind == "manual":
            self._mode, self._settings, self._looks = None, None, what[0]
            for lamp in self._lamps:
                lamp.done, lamp.due = False, inf
                if look := self._looks.get(lamp.ieee):
                    lamp.first, lamp.colour = lamp.first or lamp.colour != look.colour, look.colour
            return
        mode, settings, resume = what
        same, changed = self._mode is mode, self._settings != settings
        self._mode, self._settings, self._looks = mode, settings, None
        self._off_over = resume and mode.channel == "off"
        if same and mode.animated:
            if changed:
                self._plan_turns(now, delay=0)
            return
        for lamp in self._lamps:
            lamp.done, lamp.step, lamp.first = self._off_over, 0, True
            if mode.channel == "off" and not resume:  # Home Assistant may have switched it on since we did anything
                lamp.sent = {c: _Sent() for c in CHANNELS}
        shown: list[Colour | None] = [None] * len(self._lamps)
        for i, lamp in enumerate(self._lamps):
            shown[i] = self._next(i, 0, shown)
        for lamp, colour in zip(self._lamps, shown):
            lamp.colour, lamp.turn = colour, now
        self._plan_turns(now, delay=max(self._period, MIN_GAP))

    def _join_new_lamps(self, now: float) -> None:
        step = max((lamp.step for lamp in self._lamps), default=0)
        for i, lamp in enumerate(self._lamps):
            if lamp.colour is None and self._mode:
                lamp.step, lamp.turn = step, now
                lamp.colour = self._next(i, step, [l.colour for l in self._lamps])
        if self._mode:
            self._plan_turns(now, delay=MIN_GAP)

    def _next(self, i: int, step: int, shown: Sequence[Colour | None]) -> Colour:
        return next_colour(self._mode.id, i, len(self._lamps), step, shown, self._settings, self._rng)

    def _plan_turns(self, now: float, delay: float) -> None:
        """Spread the lamps evenly over the period."""
        for i, lamp in enumerate(self._lamps):
            lamp.due = now + delay + i * self._period / len(self._lamps) if self._mode.animated else inf

    def _take_turns(self, now: float) -> None:
        for i, lamp in enumerate(self._lamps):
            if now < lamp.due - EPSILON:
                continue
            missed = int((now - lamp.due + EPSILON) // self._period)
            lamp.step += 1 + missed
            lamp.due += self._period * (1 + missed)
            lamp.turn = now
            lamp.colour = self._next(i, lamp.step, [l.colour for l in self._lamps])

    # --- choosing messages

    @property
    def _lights(self) -> tuple[str, str]:
        """The colours and the white LEDs, first those that the mode is made for. The others may have to get darker."""
        return ("white", "level") if self._mode and self._mode.channel == "white" else ("level", "white")

    def _want(self, lamp: _Lamp, channel: str) -> Colour | int | None:
        """What the lamp should show on this channel. None = we don't care."""
        if self._looks is not None:
            look = self._looks.get(lamp.ieee)
            if look is None or channel == "colour" and not look.level:
                return None
            return getattr(look, channel)
        if self._mode is None:
            return None
        level, white = lights(self._mode, self._settings)
        if channel == "colour":
            return lamp.colour if level else None
        return _level(level if channel == "level" else white)

    def _needs(self, lamp: _Lamp, channel: str) -> bool:
        if channel == "colour" and not lamp.sent["level"].value:
            return False  # not yet: a lamp that is off ignores colours
        want = self._want(lamp, channel)
        return want is not None and lamp.sent[channel].value != want

    def _stale(self, lamp: _Lamp, channel: str, now: float) -> bool:
        """Sent, but the lamp should be told once more."""
        want, sent = self._want(lamp, channel), lamp.sent[channel]
        if want is None or sent.value != want:
            return False
        if channel == "colour":
            if now < lamp.settled - EPSILON:
                return False
            # A lamp may ignore colours that arrive while it is off. In a moving mode its next
            # turn usually takes care of that.
            lit = lamp.sent["level"].answered
            wait = self._period if self._mode and self._mode.animated else 0
            return not sent.confirmed or sent.at < lit and now - lit >= wait
        return not sent.confirmed or not self._is_off and now - sent.answered > REFRESH

    def _group_value(self, channel: str) -> Colour | int | None:
        """The value a group command could bring to all lamps, or None."""
        online = [lamp for lamp in self._lamps if lamp.online]
        done = any(lamp.done for lamp in self._lamps)  # it would reach them, too
        if not self._groups or done or channel == "colour" and self._mode and self._mode.animated:
            return None
        wanted = {self._want(lamp, channel) for lamp in online}
        if len(wanted) != 1 or sum(self._needs(lamp, channel) for lamp in online) < GROUP_FROM:
            return None
        return wanted.pop()

    def _group_command(self, now: float) -> Command | None:
        if now - self._last_group < MIN_GAP - EPSILON:
            return None
        values = {channel: self._group_value(channel) for channel in CHANNELS}
        order = sorted(self._lights, key=lambda c: not values[c])  # switch on before switching off
        channel = next((c for c in (*order, "colour") if values[c] is not None), None)
        if channel is None:
            return None
        self._last_group = now
        for lamp in self._lamps:
            if lamp.online:
                lamp.sent[channel].value, lamp.sent[channel].at = values[channel], now
                lamp.sent[channel].confirmed = False
                if channel == "colour":
                    lamp.settled = now + 2 * self._quick  # nobody tells when a group command has arrived
        return Command(channel, None, values[channel], self._quick, self._is_off)

    @property
    def _quick(self) -> float:
        return 1.0 if self._is_off else QUICK

    def _single_command(self, now: float) -> Command | None:
        ready = [l for l in self._lamps if l.online and not l.done and l.pending is None and now >= l.benched_until]
        grouped = {c: self._group_value(c) is not None for c in ("level", "white")}
        needed = [(l, c) for l in ready for c in self._lights if self._needs(l, c)]
        switch_on = [(l, c) for l, c in needed if not grouped[c] and self._want(l, c)]
        switch_off = [(l, c) for l, c in needed if not grouped[c] and not self._want(l, c)]
        colours = sorted(((l, "colour") for l in ready if self._needs(l, "colour") and self._may_change(l, now)),
                         key=lambda item: item[0].turn)
        stale = sorted(((l, c) for l in ready for c in CHANNELS if self._stale(l, c, now)),
                       key=lambda item: item[0].sent[item[1]].at)
        if self._singles % 6 == 5:
            order = (switch_on, stale, colours, switch_off, needed)
        elif self._singles % 2:
            order = (switch_on, switch_off, colours, needed, stale)
        else:
            order = (switch_on, colours, switch_off, needed, stale)
        lamp, channel = next((items[0] for items in order if items), (None, None))
        if lamp is None:
            return None
        self._singles += 1
        return self._send(lamp, channel, now)

    def _may_change(self, lamp: _Lamp, now: float) -> bool:
        return lamp.first or now >= max(lamp.changed + MIN_GAP, lamp.settled) - EPSILON

    def _send(self, lamp: _Lamp, channel: str, now: float) -> Command:
        value, sent = self._want(lamp, channel), lamp.sent[channel]
        fade = self._quick
        if channel == "colour" and sent.value != value:
            if self._mode and self._mode.animated and not lamp.first:
                fade = self._mode.fade or self._period
            lamp.first, lamp.changed, lamp.due = False, now, max(lamp.due, now + MIN_GAP)
        sent.value, sent.at, sent.confirmed = value, now, False
        lamp.pending = Command(channel, lamp.ieee, value, fade, self._is_off)
        return lamp.pending
