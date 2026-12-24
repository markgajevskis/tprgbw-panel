"""What one lamp on the cable shows. Over Zigbee the lamps fade by themselves, here the panel does it for them."""

from collections.abc import Sequence
from dataclasses import dataclass

from .colour import Colour, to_light

FULL = 65535  # the most a register of the lamp holds


@dataclass(frozen=True)
class _Fade:
    """Numbers on their way from one point to another."""
    start: tuple[float, ...]
    end: tuple[float, ...]
    begin: float = 0.0
    seconds: float = 0.0

    def moving(self, now: float) -> bool:
        return self.start != self.end and now < self.begin + self.seconds

    def at(self, now: float) -> tuple[float, ...]:
        if not self.moving(now):
            return self.end
        done = (now - self.begin) / self.seconds
        return tuple(a + (b - a) * done for a, b in zip(self.start, self.end))


def _still(*values: float) -> _Fade:
    return _Fade(values, values)


class Light:
    def __init__(self):
        self._fades = {"colour": _still(1.0, 1.0, 1.0), "level": _still(0.0), "white": _still(0.0)}

    def take_over(self, registers: Sequence[int]) -> None:
        """Start from what the lamp shows: red, green, blue and white."""
        *colour, white = (value / FULL for value in registers)
        level = max(colour)
        if level:
            self._fades["colour"] = _still(*(part / level for part in colour))
        self._fades["level"], self._fades["white"] = _still(level), _still(white)

    def turn(self, channel: str, value: Colour | int, seconds: float, now: float) -> None:
        """Fade to a new colour, or to a new level of the colour or the white light (0-254)."""
        end = to_light(value) if channel == "colour" else (value / 254,)
        if end != self._fades[channel].end:
            self._fades[channel] = _Fade(self._colour(now) if channel == "colour" else self._fades[channel].at(now),
                                         end, now, seconds)

    def moving(self, now: float) -> bool:
        colour, level, white = (fade.moving(now) for fade in self._fades.values())
        return level or white or colour and any(self._fades["level"].at(now))  # nobody sees the colour of a dark light

    def registers(self, now: float) -> tuple[int, int, int, int]:
        """Red, green, blue and white for the lamp at this moment."""
        [level], [white] = self._fades["level"].at(now), self._fades["white"].at(now)
        return tuple(round(part * FULL) for part in (*(part * level for part in self._colour(now)), white))

    def _colour(self, now: float) -> tuple[float, ...]:
        """Halfway between two colours the light would get darker. Over Zigbee it doesn't, so it doesn't here."""
        parts = self._fades["colour"].at(now)
        return tuple(part / max(parts) for part in parts)
