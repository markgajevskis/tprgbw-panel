"""Colours as "#RRGGBB" text, and their Zigbee x/y values."""

import colorsys
import re
from functools import lru_cache

Colour = str

# The 40C3 palette at high saturation. Pale colours look white on LED strips.
LAMP_PALETTE: dict[str, Colour] = {
    "green": "#3CFF14",
    "teal": "#00FFB4",
    "lavender": "#5A50FF",
    "orchid": "#B43CFF",
    "pink": "#FF1478",
    "coral": "#FF2828",
    "orange": "#FF5A00",
    "yellow": "#FFAA00",
    "white": "#FFFFFF",
    "blue": "#0096FF",
}


LEAST_Z = 0.006  # what x and y leave to 1. Nobody sees the difference: pure red gets 0.6 percent of blue


def is_colour(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value) is not None


def _channels(colour: Colour) -> tuple[float, float, float]:
    return tuple(int(colour[k:k + 2], 16) / 255 for k in (1, 3, 5))


def _amounts(colour: Colour) -> tuple[float, float, float]:
    """Red, green and blue as amounts of light. Screen values grow faster than the light they stand for."""
    return tuple(((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92 for c in _channels(colour))


def to_light(colour: Colour) -> tuple[float, float, float]:
    """The colour at full brightness, as amounts of light from 0 to 1. The lamps get to almost the same from `to_xy`."""
    amounts = _amounts(colour)
    strongest = max(amounts)
    return tuple(amount / strongest for amount in amounts) if strongest else (1.0, 1.0, 1.0)


@lru_cache(1024)
def seen(colour: Colour, level: int, white: int) -> Colour | None:
    """What a lamp looks like with its colour this bright and its white LEDs that bright. None = it is dark."""
    if not white:
        return colour if level else None
    amounts = [part * level + white for part in to_light(colour)]
    shares = [amount / max(amounts) for amount in amounts]
    return "#" + "".join(f"{round(255 * (1.055 * share ** (1 / 2.4) - 0.055)):02X}" for share in shares)


def to_xy(colour: Colour) -> tuple[int, int]:
    """Zigbee x and y (0-65535). Home Assistant's Wide RGB D65 formula, which the lamps reverse.

    Lamp firmware 0.1.0 shows nothing at all while x and y add up to more than 1. Pure red lies just below that, and
    in a fade the lamp changes x and y one after the other. So every colour gets a touch of blue here.
    """
    r, g, b = _amounts(colour)
    x = r * 0.664511 + g * 0.154324 + b * 0.162028
    y = r * 0.283881 + g * 0.668433 + b * 0.047685
    z = r * 0.000088 + g * 0.072310 + b * 0.986039
    total = x + y + z
    if total == 0:
        return to_xy("#FFFFFF")
    share = min(1 / total, (1 - LEAST_Z) / (x + y))
    return round(x * share * 65535), round(y * share * 65535)


def from_hue(degrees: float) -> Colour:
    """The fully saturated colour at this angle of the colour wheel."""
    r, g, b = colorsys.hsv_to_rgb(degrees % 360 / 360, 1, 1)
    return f"#{round(r * 255):02X}{round(g * 255):02X}{round(b * 255):02X}"


def hue(colour: Colour) -> float:
    """The angle of a colour on the colour wheel, 0-360."""
    return colorsys.rgb_to_hsv(*_channels(colour))[0] * 360
