"""The modes people can pick, and which colour each lamp gets next."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from random import Random

from .colour import LAMP_PALETTE, Colour, from_hue, hue, is_colour

SPEEDS = (1, 2, 3, 5, 10)  # seconds between two colours of one lamp

_CITIZENS = [LAMP_PALETTE[k] for k in
             ("green", "teal", "lavender", "orchid", "pink", "coral", "orange", "yellow")]
_BLAHAJ = [LAMP_PALETTE[k] for k in ("blue", "pink", "white", "pink", "blue")]
_GREEN, _YELLOW, _ORANGE = (LAMP_PALETTE[k] for k in ("green", "yellow", "orange"))


@dataclass(frozen=True)
class Settings:
    brightness: int  # percent
    step: int        # one of SPEEDS, or 0 for modes that don't move
    colour: Colour   # only used by ONE COLOUR
    extra: int       # percent of the other LEDs: white for the colours, red, green and blue for PUTZLICHT


@dataclass(frozen=True)
class Mode:
    id: str
    title: str
    art: str                    # picture on the tile, a file in www/art
    channel: str                # "colour", "white" or "off"
    step: int = 0               # default speed, 0 = doesn't move
    brightness: int = 80        # default, percent
    fade: float | None = 1.0    # seconds; None = as long as the step, so the light never stands still
    has_colour: bool = False
    extra: int = 0              # default, percent
    sample: tuple[Colour, ...] = ()  # ten colours for the tile

    @property
    def animated(self) -> bool:
        return self.step > 0


def defaults(mode: Mode) -> Settings:
    return Settings(mode.brightness, mode.step, _GREEN, mode.extra)


def lights(mode: Mode, settings: Settings) -> tuple[int, int]:
    """How bright the colours and the white LEDs are, in percent."""
    levels = settings.brightness, settings.extra
    return levels[::-1] if mode.channel == "white" else levels


def next_colour(mode_id: str, i: int, n: int, step: int, current: Sequence[Colour | None],
                settings: Settings, rng: Random) -> Colour:
    """The next colour for lamp i of n. `current` holds what all lamps show now."""
    now = current[i]
    match mode_id:
        case "rainbow":
            return from_hue(i * 360 / n + step * 12)  # once around the wheel in 30 steps
        case "citizens":
            taken = {now, *current[max(i - 1, 0):i + 2]}
            return rng.choice([c for c in _CITIZENS if c not in taken])
        case "fireside":
            if now is None:
                return from_hue(rng.uniform(0, 45))
            return from_hue(min(45, max(0, hue(now) + rng.uniform(-25, 25))))
        case "blahaj":
            return _BLAHAJ[(i + step) % len(_BLAHAJ)]
        case "blinkenlights":
            if now in (_YELLOW, _ORANGE):
                return _GREEN if rng.random() < 0.6 else now
            return rng.choice((_YELLOW, _ORANGE)) if rng.random() < 0.2 else _GREEN
        case "solid":
            return settings.colour
        case "putzlicht":
            return "#FFFFFF"
        case _:
            return "#000000"


def _with_sample(mode: Mode) -> Mode:
    rng, settings = Random(40), defaults(mode)
    colours: list[Colour | None] = [None] * 10
    for step in range(3):
        for i in range(10):
            colours[i] = next_colour(mode.id, i, 10, step, colours, settings, rng)
    return Mode(**{**vars(mode), "sample": tuple(colours)})


MODES: tuple[Mode, ...] = tuple(map(_with_sample, (
    Mode("rainbow", "RAINBOW", "cat", "colour", step=2, fade=None),
    Mode("citizens", "MODEL CITIZENS", "bep", "colour", step=2, fade=None),
    Mode("fireside", "FIRESIDE.MP4", "tv", "colour", step=2, fade=None),
    Mode("blahaj", "BLÅHAJ", "blahaj", "colour", step=3, fade=None),
    Mode("blinkenlights", "BLINKENLIGHTS", "heart", "colour", step=1, fade=0.1),
    Mode("solid", "ONE COLOUR", "square", "colour", has_colour=True),
    # With the usual supply, a lamp allows its LEDs 22 W and dims all of them if they need more. Full white takes about
    # 19 W, and full RGB 29 W. So this much RGB fits beside full white.
    Mode("putzlicht", "PUTZLICHT", "star", "white", brightness=100, extra=10),
    Mode("off", "OFF", "crossed", "off", brightness=0),
)))
BY_ID: dict[str, Mode] = {mode.id: mode for mode in MODES}


def is_mode(value: object) -> bool:
    return isinstance(value, str) and value in BY_ID


def clean(mode: Mode, settings: Settings, wanted: object) -> Settings:
    """These settings with every valid value from `wanted` taken over. Anything else is ignored."""
    wanted = wanted if isinstance(wanted, dict) else {}
    changes = {}
    if type(value := wanted.get("brightness")) is int and 10 <= value <= 100 and mode.channel != "off":
        changes["brightness"] = value
    if type(value := wanted.get("extra")) is int and 0 <= value <= 100 and mode.channel != "off":
        changes["extra"] = value
    if type(value := wanted.get("step")) is int and value in SPEEDS and mode.animated:
        changes["step"] = value
    if is_colour(value := wanted.get("colour")) and mode.has_colour:
        changes["colour"] = value.upper()
    return replace(settings, **changes)
