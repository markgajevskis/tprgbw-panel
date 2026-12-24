"""Which way to the lamps the panel takes: Zigbee or the cable."""

import pytest

from panel.way import Way


def after(way, *steps):
    """Take steps of (seconds later, lamps over Zigbee, lamps on the cable) and return the way in use after each one."""
    now, used = 1000.0, []
    for seconds, zigbee, cable in steps:
        now += seconds
        way.choose(zigbee, cable, now)
        used.append(way.active)
    return used


def test_zigbee_is_used_while_there_is_no_cable():
    assert after(Way(), (0, 10, 0), (500, 10, 0), (500, 0, 0)) == ["zigbee"] * 3


def test_the_cable_takes_over_when_it_reaches_as_many_lamps():
    assert after(Way(), (0, 10, 10), (9, 10, 10), (2, 10, 10)) == ["zigbee", "zigbee", "cable"]


def test_a_cable_with_fewer_lamps_is_not_used():
    assert after(Way(), (0, 10, 9), (60, 10, 9)) == ["zigbee", "zigbee"]


def test_the_cable_steps_in_when_zigbee_reaches_nobody():
    assert after(Way(), (0, 10, 4), (1, 0, 4), (9, 0, 4), (2, 0, 4)) == ["zigbee"] * 3 + ["cable"]


def test_a_cable_with_fewer_lamps_doesnt_win_while_zigbee_is_starting():
    assert after(Way(), (0, 0, 1), (1, 0, 3), (1, 10, 3), (60, 10, 3)) == ["zigbee"] * 4


def test_zigbee_steps_in_at_once_when_the_cable_reaches_nobody():
    assert after(Way(), (0, 0, 10), (11, 0, 10), (5, 10, 10), (1, 10, 0)) == ["zigbee", "cable", "cable", "zigbee"]


def test_an_unplugged_lamp_doesnt_change_the_way():
    # The cable notices it within seconds, Zigbee needs about a minute.
    assert after(Way(), (0, 0, 10), (100, 10, 10), (5, 10, 9), (60, 10, 9), (1, 9, 9), (100, 9, 9)) \
        == ["zigbee"] + ["cable"] * 5


def test_zigbee_takes_over_when_it_reaches_more_lamps_for_a_while():
    # Like after a start: the cable is ready long before Home Assistant.
    assert after(Way(), (0, 0, 1), (100, 0, 1), (1, 9, 1), (9, 9, 1), (2, 9, 1)) \
        == ["zigbee"] + ["cable"] * 3 + ["zigbee"]


def test_zigbee_has_to_wait_when_the_cable_has_just_lost_a_lamp():
    assert after(Way(), (0, 9, 9), (100, 9, 9), (100, 9, 8), (89, 9, 8), (2, 9, 8)) \
        == ["zigbee"] + ["cable"] * 3 + ["zigbee"]


def test_a_short_advantage_starts_counting_again():
    assert after(Way(), (0, 10, 10), (8, 10, 9), (1, 10, 10), (9, 10, 10), (2, 10, 10)) == ["zigbee"] * 4 + ["cable"]


def test_the_admin_can_decide():
    way = Way("cable")
    assert after(way, (0, 10, 2)) == ["cable"]  # at once, also with fewer lamps
    way.want("zigbee")
    assert after(way, (10, 2, 10), (500, 2, 10)) == ["zigbee", "zigbee"]


@pytest.mark.parametrize("before", ["zigbee", "cable"])
@pytest.mark.parametrize("wanted, zigbee, cable, used", [
    ("auto", 9, 1, "zigbee"), ("auto", 9, 9, "cable"), ("auto", 0, 1, "cable"), ("auto", 9, 0, "zigbee"),
    ("zigbee", 9, 1, "zigbee"), ("zigbee", 1, 9, "zigbee"), ("zigbee", 0, 1, "cable"),
    ("cable", 9, 1, "cable"), ("cable", 1, 9, "cable"), ("cable", 9, 0, "zigbee")])
def test_a_tap_decides_at_once(before, wanted, zigbee, cable, used):
    way = Way(before)
    way.active = before
    after(way, (0, zigbee, cable))
    way.want(wanted)
    assert after(way, (4, zigbee, cable)) == [used]


def test_after_a_tap_patience_counts_again():
    way = Way("cable")
    after(way, (0, 9, 1))
    way.want("auto")
    assert after(way, (4, 9, 1), (4, 9, 9), (9, 9, 9), (2, 9, 9)) == ["zigbee"] * 3 + ["cable"]
    way.want("auto")  # already right, so there is nothing to hurry for
    assert after(way, (30, 9, 9), (4, 10, 9), (9, 10, 9), (2, 10, 9)) == ["cable"] * 3 + ["zigbee"]


def test_a_chosen_way_without_lamps_leaves_nobody_in_the_dark():
    assert after(Way("cable"), (0, 10, 0), (500, 10, 0), (1, 10, 3), (1, 10, 3), (50, 10, 0)) \
        == ["zigbee", "zigbee", "cable", "cable", "zigbee"]
    # Home Assistant is away. That is normal for a moment after a start, so the cable waits.
    assert after(Way("zigbee"), (0, 0, 10), (9, 0, 10), (2, 0, 10), (60, 10, 10)) \
        == ["zigbee", "zigbee", "cable", "zigbee"]


def test_tapping_wildly_doesnt_make_the_lamps_flicker():
    way, now, changes = Way(), 1000.0, 0
    for tap in range(100):  # ten taps per second
        way.want(("zigbee", "cable")[tap % 2])
        changes += way.choose(10, 10, now + tap / 10)
    assert 1 <= changes <= 4
    way.want("cable")
    assert after(way, (100, 10, 10)) == ["cable"]  # the last tap counts


def test_choose_tells_when_the_way_changes():
    way = Way()
    assert [way.choose(3, 3, now) for now in (0, 5, 11, 12)] == [False, False, True, False]
