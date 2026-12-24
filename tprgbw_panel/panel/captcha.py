"""The captcha in front of the admin area: nine tiles, of which three to five are right.

It is a joke for people who like electronics, not protection.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import product
from random import Random

Pool = Sequence[tuple[str, dict]]  # what can be on a tile: the kind of drawing, and its data


@dataclass(frozen=True)
class Tile:
    kind: str           # which drawing, see www/parts.js
    data: dict
    right: bool | None  # None = disputed, counts either way


@dataclass(frozen=True)
class Puzzle:
    type: str
    title: str
    note: str
    hint: str
    tiles: tuple[Tile, ...]
    topic: str = "components"  # what model citizens know


def new_puzzle(rng: Random, previous: str | None = None) -> Puzzle:
    """A random puzzle of another type than the previous one."""
    return PUZZLES[rng.choice([name for name in PUZZLES if name != previous])](rng)


def check(puzzle: Puzzle, picked: set[int]) -> tuple[bool, bool]:
    """Whether the puzzle is solved, and whether a disputed tile was picked."""
    right = {i for i, tile in enumerate(puzzle.tiles) if tile.right}
    disputed = {i for i, tile in enumerate(puzzle.tiles) if tile.right is None}
    solved = right <= picked <= right | disputed
    return solved, solved and picked != right


def public(puzzle: Puzzle) -> dict:
    """What the page may see: everything but the answers."""
    return {"type": puzzle.type, "title": puzzle.title, "note": puzzle.note,
            "tiles": [{"kind": tile.kind, **tile.data} for tile in puzzle.tiles]}


def _deal(rng: Random, right: Pool, wrong: Pool, disputed: Pool = ()) -> tuple[Tile, ...]:
    count, extra = rng.randint(3, 5), int(bool(disputed) and rng.random() < 0.5)
    # Right tiles only repeat if there aren't enough different ones.
    chosen = [*rng.sample(right, len(right)), *rng.choices(right, k=count)][:count]
    tiles = [Tile(kind, data, True) for kind, data in chosen]
    tiles += [Tile(kind, data, None) for kind, data in rng.sample(disputed, extra)]
    tiles += [Tile(kind, data, False) for kind, data in rng.sample(wrong, 9 - count - extra)]
    rng.shuffle(tiles)
    return tuple(tiles)


def _pool(kind: str, values: Iterable[dict]) -> Pool:
    return [(kind, value) for value in values]


def _ohms(value: float) -> str:
    return f"{value / 1000:g} kΩ" if value >= 1000 else f"{value:g} Ω"


# --- resistors with colour bands

_BANDS = "black brown red orange yellow green blue violet grey white".split()
_E12 = [10, 12, 15, 18, 22, 27, 33, 39, 47, 56, 68, 82]


def _bands(value: int) -> list[str]:
    digits, zeros = str(value)[:2], len(str(value)) - 2
    return [_BANDS[int(digits[0])], _BANDS[int(digits[1])], _BANDS[zeros]]


def _resistors(rng: Random) -> Puzzle:
    target = rng.choice([150, 220, 330, 470, 1000, 2200, 4700, 10000])
    values = [base * 10 ** power for power in range(5) for base in _E12]
    place = values.index(target)
    # The traps: ten times more or less, and the next values in the series.
    traps = {values[k] for k in (place - 12, place + 12, place - 1, place + 1, place - 2, place + 2, place - 11, place + 11)}

    def looks(value: int) -> Pool:
        return _pool("resistor", ({"bands": [*_bands(value), tolerance], "flipped": flipped}
                                  for tolerance, flipped in product(("gold", "silver"), (False, True))))

    wrong = [rng.choice(looks(value)) for value in sorted(traps)]
    return Puzzle("resistors", f"{_ohms(target)} RESISTORS", "Gold or silver is the last band.",
                  "Black 0, brown 1, red 2, orange 3, yellow 4, green 5, blue 6, violet 7, grey 8, white 9. "
                  "The third band says how many zeros follow.",
                  _deal(rng, looks(target), wrong))


# --- SMD resistors with printed codes

SMD_CODES: dict[str, float] = {
    "R100": 0.1, "R220": 0.22, "R470": 0.47, "4R7": 4.7, "10R": 10, "10R0": 10, "100": 10, "22R": 22, "22R0": 22,
    "220": 22, "47R": 47, "47R0": 47, "470": 47, "101": 100, "100R": 100, "1000": 100, "221": 220, "220R": 220,
    "2200": 220, "471": 470, "470R": 470, "4700": 470, "102": 1000, "1K0": 1000, "1001": 1000, "222": 2200,
    "2K2": 2200, "2201": 2200, "472": 4700, "4K7": 4700, "4701": 4700, "103": 10000, "10K": 10000, "1002": 10000,
    "223": 22000, "2202": 22000, "473": 47000, "4702": 47000, "104": 100000, "1003": 100000,
}


def _smd(rng: Random) -> Puzzle:
    target = rng.choice([100, 220, 470, 1000, 2200, 4700, 10000])
    first = str(target)[:2].rstrip("0")
    alike = [code for code, value in SMD_CODES.items() if value != target and code.strip("R0").startswith(first)]
    return Puzzle("smd", f"SMD RESISTORS WITH {_ohms(target)}", "",
                  "The last digit says how many zeros follow, so 220 is 22 and no zero. "
                  "R or K stands in place of the decimal point.",
                  _deal(rng, _pool("smd", ({"code": c} for c, value in SMD_CODES.items() if value == target)),
                        _pool("smd", ({"code": code} for code in alike))))


# --- capacitors for a mains filter

def _mains(rng: Random) -> Puzzle:
    right = [("box", "X2", "0.1 µF", "275 V~"), ("box", "X2", "0.47 µF", "310 V~"), ("box", "X1", "0.22 µF", "440 V~"),
             ("box", "X1", "33 nF", "480 V~"), ("disc", "Y2", "2.2 nF", "250 V~"), ("disc", "Y2", "4.7 nF", "300 V~"),
             ("disc", "Y1", "1 nF", "400 V~")]
    wrong = [("box", "MKT", "0.1 µF", "400 V DC"), ("box", "MKP", "0.22 µF", "630 V DC"), ("box", "MKS", "1 µF", "63 V DC"),
             ("can", "470 µF", "400 V"), ("can", "1000 µF", "25 V"), ("can", "22 µF", "450 V"),
             ("drop", "10 µF", "35 V"), ("drop", "4.7 µF", "16 V"),
             ("disc", "X7R", "100 nF", "50 V"), ("disc", "Y5V", "220 nF", "50 V"), ("disc", "X5R", "10 µF", "25 V")]
    pools = [_pool("cap", ({"style": style, "lines": lines} for style, *lines in group)) for group in (right, wrong)]
    return Puzzle("mains", "CAPACITORS FOR A MAINS FILTER", "230 V, no compromises.",
                  "Look for safety class X1, X2, Y1 or Y2 and a voltage with ~ behind it. "
                  "X7R and Y5V are only names of ceramic materials.", _deal(rng, *pools))


# --- chips that can boot Linux

def _linux(rng: Random) -> Puzzle:
    right = [("BCM2711", "bga"), ("RK3588", "bga"), ("AM3358", "bga"), ("i.MX 6ULL", "bga"), ("STM32MP157", "bga"),
             ("JH7110", "bga"), ("Allwinner H3", "bga")]
    wrong = [("ESP32-C6", "qfn"), ("ATmega328P", "dip"), ("RP2040", "qfn"), ("nRF52840", "qfn"), ("STM32F030", "qfp"),
             ("NE555", "dip")]
    disputed = [("ESP32-S3", "qfn"), ("RP2350", "qfn"), ("STM32F429", "qfp")]
    pools = [_pool("chip", ({"name": name, "package": package} for name, package in group))
             for group in (right, wrong, disputed)]
    return Puzzle("linux", "CHIPS THAT CAN BOOT LINUX", "Natively. Yes, we have seen the CH32V003.",
                  "Linux likes megabytes of memory and a memory management unit. "
                  "Microcontrollers have neither, and the ESP32-C6 in our lamps is one of them.", _deal(rng, *pools), "chips")


# --- logic gates

_OUTPUT: dict[str, Callable[[int, int], int]] = {
    "AND": lambda a, b: a & b, "OR": lambda a, b: a | b, "XOR": lambda a, b: a ^ b,
    "NAND": lambda a, b: 1 - (a & b), "NOR": lambda a, b: 1 - (a | b)}


def _gates(rng: Random) -> Puzzle:
    pools: tuple[list, list] = [], []
    for gate, a, b in product(_OUTPUT, (0, 1), (0, 1)):
        pools[_OUTPUT[gate](a, b)].append(("gate", {"gate": gate, "inputs": [a, b]}))
    return Puzzle("gates", "GATES WITH OUTPUT 1", "",
                  "The flat one is AND, the pointed one is OR, the one with a double line is XOR. "
                  "A small circle at the output turns the result around.", _deal(rng, pools[1], pools[0]), "logic")


# --- private IP addresses

def _private_ip(rng: Random) -> Puzzle:
    def any_of(*choices: str) -> str:
        return rng.choice(choices).format(*(rng.randint(1, 254) for _ in range(3)))

    right = {any_of("10.{}.{}.{}"), any_of("10.0.{}.{}"), any_of("172.16.{}.{}"), f"172.{rng.randint(17, 30)}.0.1",
             any_of("172.31.{}.{}"), any_of("192.168.{}.{}"), "192.168.178.1"}
    wrong = {"172.32.0.1", "192.169.1.1", "100.64.0.1", any_of("169.254.{}.{}"), any_of("172.15.{}.{}"), "11.0.0.1",
             any_of("193.168.{}.{}"), "127.0.0.1", "192.0.2.1", any_of("151.217.{}.{}"), "198.18.0.1"}
    return Puzzle("private_ip", "PRIVATE IP ADDRESSES", "RFC 1918, to be precise.",
                  "10.0.0.0/8, 172.16.0.0/12 and 192.168.0.0/16. The /12 ends at 172.31.255.255.",
                  _deal(rng, _pool("ip", ({"address": a} for a in sorted(right))),
                        _pool("ip", ({"address": a} for a in sorted(wrong)))), "subnets")


# --- LED circuits

def _leds(rng: Random) -> Puzzle:
    pools: dict[bool | None, list] = {True: [], False: [], None: []}
    sides, choice = ("top", "bottom"), (True, False)  # where plus is, for the battery and for the LED
    for battery, led, resistor, gap, short in product(sides, sides, choice, choice, choice):
        if gap and short:
            continue  # one fault at a time is enough
        current = battery == led and not gap and not short
        pools[current if resistor or not current else None].append(
            ("led", {"battery": battery, "led": led, "resistor": resistor, "gap": gap, "short": short}))
    return Puzzle("leds", "LEDS THAT LIGHT UP", "",
                  "The long line of the battery is plus. Current flows in the direction of the LED's arrow, "
                  "through a closed circuit, and takes the shortcut if there is one.",
                  _deal(rng, pools[True], pools[False], pools[None]), "circuits")


PUZZLES: dict[str, Callable[[Random], Puzzle]] = {
    "resistors": _resistors, "smd": _smd, "mains": _mains, "linux": _linux, "gates": _gates,
    "private_ip": _private_ip, "leds": _leds}
