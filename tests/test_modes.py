from collections import Counter
from itertools import pairwise
from random import Random

import pytest

from panel.colour import LAMP_PALETTE, from_hue, hue, seen, to_xy
from panel.modes import BY_ID, MODES, defaults, next_colour


def play(mode_id, n, steps):
    """Run a mode for n lamps and return one list of colours per step."""
    rng, settings = Random(1), defaults(BY_ID[mode_id])
    current, frames = [None] * n, []
    for step in range(steps):
        for i in range(n):
            current[i] = next_colour(mode_id, i, n, step, current, settings, rng)
        frames.append(list(current))
    return frames


# The expected values are the ones Home Assistant documents for its own conversion.
@pytest.mark.parametrize("colour, xy", [
    ("#00FF00", (0.172, 0.747)),
    ("#0000FF", (0.136, 0.040)), ("#FFFFFF", (0.323, 0.329)),
])
def test_to_xy_matches_home_assistant(colour, xy):
    assert to_xy(colour) == pytest.approx([v * 65535 for v in xy], abs=50)


def test_no_colour_comes_close_to_where_the_lamps_stay_dark():
    """That is where x and y add up to more than 1. In a fade the lamp changes one a moment after the other."""
    for degrees in range(360):
        x, y = to_xy(from_hue(degrees))
        assert 65535 - x - y >= 390, degrees
    assert to_xy("#FF0000") == pytest.approx((0.696 * 65535, 0.297 * 65535), abs=100)  # Home Assistant: 0.701, 0.299


def test_xy_ignores_brightness():
    assert to_xy("#800000") == pytest.approx(to_xy("#FF0000"), abs=2)


def test_white_makes_a_colour_paler_on_the_screen():
    assert (seen("#FF1478", 80, 0), seen("#FF1478", 0, 80), seen("#FF1478", 0, 0)) == ("#FF1478", "#FFFFFF", None)
    # Half as much white as red: a third of the red in the end, and the screen needs 61 percent to show a third.
    assert seen("#FF0000", 50, 25) == "#FF9C9C" and seen("#FF0000", 100, 50) == "#FF9C9C"
    assert seen("#FFFFFF", 10, 100) == "#FFFFFF"


@pytest.mark.parametrize("degrees, colour", [
    (0, "#FF0000"), (60, "#FFFF00"), (120, "#00FF00"), (240, "#0000FF"), (360, "#FF0000"), (-120, "#0000FF"),
])
def test_from_hue(degrees, colour):
    assert from_hue(degrees) == colour


def test_mode_list():
    assert [m.title for m in MODES] == [
        "RAINBOW", "MODEL CITIZENS", "FIRESIDE.MP4", "BLÅHAJ",
        "BLINKENLIGHTS", "ONE COLOUR", "PUTZLICHT", "OFF"]
    assert {m.id: m.step for m in MODES if m.animated} == {
        "rainbow": 2, "citizens": 2, "fireside": 2, "blahaj": 3, "blinkenlights": 1}
    assert {m.brightness for m in MODES if m.channel == "colour"} == {80}
    assert BY_ID["putzlicht"].brightness == 100
    # A lamp allows 22 W with its usual supply and dims everything above that. Full white takes 19 W, full RGB 28.9 W.
    assert {m.id: m.extra for m in MODES if m.extra} == {"putzlicht": 10}


def test_rainbow_takes_one_minute():
    frames = play("rainbow", 10, 31)
    assert len(set(frames[0])) == 10
    assert len(set(map(tuple, frames[:30]))) == 30
    assert frames[30] == frames[0]  # 30 steps of 2 s


def test_citizens_differ_from_neighbours_and_from_before():
    frames = play("citizens", 10, 200)
    assert all(a != b for frame in frames for a, b in pairwise(frame))
    assert all(a != b for old, new in pairwise(frames) for a, b in zip(old, new))


def test_fireside_is_warm_and_keeps_moving():
    frames = play("fireside", 10, 200)
    assert all(0 <= hue(c) <= 45 for frame in frames for c in frame)
    assert all(old != new for old, new in pairwise(frames))


def test_blahaj_wave_moves_by_one_lamp():
    frames = play("blahaj", 10, 6)
    assert set(frames[0]) == {LAMP_PALETTE[k] for k in ("blue", "pink", "white")}
    assert frames[1][:9] == frames[0][1:]


def test_blinkenlights_is_mostly_green():
    colours = Counter(c for frame in play("blinkenlights", 10, 300) for c in frame)
    assert set(colours) == {LAMP_PALETTE[k] for k in ("green", "yellow", "orange")}
    assert 0.5 < colours[LAMP_PALETTE["green"]] / colours.total() < 0.95


def test_one_colour_uses_the_chosen_colour():
    settings = defaults(BY_ID["solid"])
    assert next_colour("solid", 3, 10, 7, [None] * 10, settings, Random(1)) == settings.colour


@pytest.mark.parametrize("n", [0, 1, 2, 20])
def test_every_mode_works_with_any_number_of_lamps(n):
    for mode in MODES:
        assert all(len(frame) == n for frame in play(mode.id, n, 5))


def test_tiles_have_ten_sample_colours():
    assert all(len(m.sample) == 10 for m in MODES)
