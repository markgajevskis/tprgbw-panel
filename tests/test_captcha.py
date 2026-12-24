"""The right answers are worked out here a second time, from the visible data only."""

import ipaddress
import json
import re
from random import Random

import pytest

from panel.captcha import PUZZLES, SMD_CODES, Puzzle, Tile, check, new_puzzle, public
from panel.sessions import Sessions

COLOURS = "black brown red orange yellow green blue violet grey white".split()
SEEDS = range(300)


def deals(name):
    return [PUZZLES[name](Random(seed)) for seed in SEEDS]


def ohms(text):
    number, unit = re.search(r"([\d.]+) (k?)Ω", text).groups()
    return round(float(number) * (1000 if unit else 1), 3)


@pytest.mark.parametrize("name", PUZZLES)
def test_shape(name):
    for puzzle in deals(name):
        right = sum(tile.right is True for tile in puzzle.tiles)
        assert puzzle.type == name and len(puzzle.tiles) == 9 and 3 <= right <= 5
        assert sum(tile.right is None for tile in puzzle.tiles) <= 1
        assert len({json.dumps(t.data, sort_keys=True) for t in puzzle.tiles if not t.right}) == 9 - right
        assert puzzle.title and puzzle.hint


@pytest.mark.parametrize("name", PUZZLES)
def test_the_page_never_gets_the_answers(name):
    puzzle = PUZZLES[name](Random(1))
    seen = public(puzzle)
    assert set(seen) == {"type", "title", "note", "tiles"}
    assert [tile for tile in seen["tiles"]] == [{"kind": t.kind, **t.data} for t in puzzle.tiles]
    assert "right" not in json.dumps(seen) and puzzle.hint not in json.dumps(seen, ensure_ascii=False)


@pytest.mark.parametrize("name", PUZZLES)
def test_right_tiles_are_not_always_in_the_same_place(name):
    places = [frozenset(i for i, tile in enumerate(p.tiles) if tile.right) for p in deals(name)]
    assert len(set(places)) > 50 and frozenset.union(*places) == frozenset(range(9))


def test_resistors():
    targets = set()
    for puzzle in deals("resistors"):
        targets.add(target := ohms(puzzle.title))
        for tile in puzzle.tiles:
            tens, ones, zeros, tolerance = tile.data["bands"]
            value = (COLOURS.index(tens) * 10 + COLOURS.index(ones)) * 10 ** COLOURS.index(zeros)
            assert tile.right is (value == target)
            assert tolerance in ("gold", "silver")
    assert 220 in targets and len(targets) > 4


def test_smd_codes():
    assert {code for code, ohm in SMD_CODES.items() if ohm == 220} == {"221", "220R", "2200"}
    assert (SMD_CODES["220"], SMD_CODES["R220"], SMD_CODES["2201"]) == (22, 0.22, 2200)
    for code, ohm in SMD_CODES.items():
        if letter := re.search("[RK]", code):
            value = float(code.replace(letter[0], ".")) * (1000 if letter[0] == "K" else 1)
        else:
            value = int(code[:-1]) * 10 ** int(code[-1])
        assert ohm == pytest.approx(value), code


def test_smd():
    for puzzle in deals("smd"):
        assert all(tile.right is (SMD_CODES[tile.data["code"]] == ohms(puzzle.title)) for tile in puzzle.tiles)


def test_mains():
    for puzzle in deals("mains"):
        for tile in puzzle.tiles:
            text = " ".join(tile.data["lines"])
            assert tile.right is bool(re.search(r"\b[XY][12]\b", text) and re.search(r"\d V~", text)), text


def test_linux():
    yes = {"BCM2711", "RK3588", "AM3358", "i.MX 6ULL", "STM32MP157", "JH7110", "Allwinner H3"}
    disputed = {"ESP32-S3", "RP2350", "STM32F429"}
    no = {"ESP32-C6", "ATmega328P", "RP2040", "nRF52840", "STM32F030", "NE555"}
    seen = {tile.data["name"]: tile.right for puzzle in deals("linux") for tile in puzzle.tiles}
    assert {name for name, right in seen.items() if right} == yes
    assert {name for name, right in seen.items() if right is None} == disputed
    assert {name for name, right in seen.items() if right is False} == no


def test_gates():
    output = {"AND": lambda a, b: a and b, "OR": lambda a, b: a or b, "XOR": lambda a, b: a != b,
              "NAND": lambda a, b: not (a and b), "NOR": lambda a, b: not (a or b)}
    for puzzle in deals("gates"):
        assert all(tile.right is bool(output[tile.data["gate"]](*tile.data["inputs"])) for tile in puzzle.tiles)


def test_private_addresses():
    networks = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    addresses = set()
    for puzzle in deals("private_ip"):
        for tile in puzzle.tiles:
            address = ipaddress.ip_address(tile.data["address"])
            assert tile.right is any(address in network for network in networks), address
            addresses.add(str(address))
    assert {"172.32.0.1", "192.169.1.1", "100.64.0.1"} <= addresses


def test_leds():
    for puzzle in deals("leds"):
        for tile in puzzle.tiles:
            d = tile.data
            current = d["battery"] == d["led"] and not d["gap"] and not d["short"]
            assert tile.right is (None if current and not d["resistor"] else current)


def test_disputed_tiles_count_either_way():
    tiles = tuple(Tile("chip", {}, right) for right in (True, True, True, None, *[False] * 5))
    puzzle = Puzzle("linux", "t", "", "h", tiles)
    assert check(puzzle, {0, 1, 2}) == (True, False)
    assert check(puzzle, {0, 1, 2, 3}) == (True, True)
    for picked in (set(), {0, 1}, {0, 1, 3}, {0, 1, 2, 8}, {0, 1, 2, 3, 4}, set(range(9)), {0, 1, 2, 9}, {-9, 1, 2}):
        assert check(puzzle, picked) == (False, False)


def test_never_the_same_type_twice_in_a_row():
    rng, last, seen = Random(2), None, set()
    for _ in range(300):
        puzzle = new_puzzle(rng, last)
        assert puzzle.type != last
        last = puzzle.type
        seen.add(last)
    assert seen == set(PUZZLES)


# --- who is unlocked

def test_a_session_locks_without_a_touch():
    session = Sessions(idle=120).get(None)
    assert not session.unlocked(0)
    session.unlock(10)
    assert session.unlocked(130) and not session.unlocked(131)
    session.unlock(200)
    session.touch(300)
    assert session.unlocked(420) and not session.unlocked(421)
    session.touch(500)  # too late, a touch doesn't open it again
    assert not session.unlocked(500)
    session.unlock(600)
    session.lock()
    assert not session.unlocked(600)


def test_sessions_are_found_again_but_not_made_up():
    sessions = Sessions()
    session = sessions.get(None)
    assert sessions.get(session.id) is session
    for wrong in ("", "guess", 5, ["x"], {}):
        assert sessions.get(wrong).id not in ("guess", session.id)
    assert len(session.id) > 15


def test_old_sessions_are_forgotten():
    sessions = Sessions()
    first = sessions.get(None)
    for _ in range(1200):
        sessions.get(None)
    assert sessions.get(first.id) is not first
    assert len(sessions) <= 1000
