"""The health of the Zigbee network: noise, lamps that drop out, and updates that fail."""

import time

import pytest

from panel.radio import Radio

NOW = 5000.0
WALL = 1_798_000_200  # Wednesday, 23 December 2026, 05:30 in Berlin, the start of a quarter of an hour


def scan(**channels):
    """Noise in percent, 5 where nothing else is said: scan(c15=80)"""
    return {n: channels.get(f"c{n}", 5) for n in range(11, 27)}


def wide(percent, **channels):
    """Noise that isn't only on channel 15, like Wi-Fi."""
    return scan(c14=percent, c15=percent, c16=percent, **channels)


def radio(*scans, channel=15):
    health = Radio([], NOW)
    health.channel = channel
    for number, noise in enumerate(scans):
        health.add(noise, WALL + number)
    return health


def test_before_the_first_scan_there_is_no_verdict():
    about = radio().about(NOW, WALL)
    assert about["noise"] is about["average"] is about["highest"] is about["at"] is about["verdict"] is None
    assert about["channel"] == 15


def test_the_newest_scan_and_the_average_and_highest_of_a_day():
    about = radio(scan(c12=90, c15=30), scan(c12=20, c26=61.4), channel=20).about(NOW, WALL + 61)
    assert about["noise"] == [5, 20] + [5] * 13 + [61]
    assert about["average"] == [5, 55, 5, 5, 18] + [5] * 10 + [33]
    assert about["highest"] == [5, 90, 5, 5, 30] + [5] * 10 + [61]
    assert about["ago"] == 60 and about["scans"] == 2 and about["at"] == WALL + 1


def test_older_scans_dont_count_for_the_verdict():
    health = radio(wide(90), wide(90))
    health.add(wide(20), WALL + 25 * 3600)
    about = health.about(NOW, WALL + 30 * 3600)
    assert (about["scans"], about["verdict"], about["average"][4], about["highest"][4]) == (1, "quiet", 20, 20)


@pytest.mark.parametrize("percent, verdict", [(0, "quiet"), (39, "quiet"), (40, "some"), (74, "some"), (75, "loud"), (100, "loud")])
def test_the_verdict_on_the_own_channel(percent, verdict):
    assert radio(wide(percent)).about(NOW, 0)["verdict"] == verdict


def test_the_lamps_own_messages_are_no_noise():
    """The stick can't tell them apart from it. During the last of these scans, no lamp happened to talk."""
    scans = [scan(c19=32, c20=60, c21=40), scan(c19=44, c20=85, c21=50), scan(c19=30, c20=90, c21=46), scan(c19=26, c20=6, c21=34)]
    about = radio(*scans, channel=20).about(NOW, WALL)
    assert (about["verdict"], about["better"], about["average"][9]) == ("quiet", None, 32)
    assert about["noise"][9] == about["with_lamps"] == 6
    about = radio(*scans[:3], channel=20).about(NOW, WALL)
    assert (about["noise"][9], about["with_lamps"]) == (38, 90)
    assert (about["noise"][8], about["noise"][10]) == (30, 46)  # the others stay as they were measured


@pytest.mark.parametrize("channel, beside", [(11, {"c12": 60}), (18, {"c17": 40, "c19": 80}), (26, {"c25": 60})])
def test_noise_on_the_channels_beside_it_counts(channel, beside):
    about = radio(scan(**{f"c{channel}": 90}, **beside), channel=channel).about(NOW, WALL)
    assert (about["noise"][channel - 11], about["with_lamps"]) == (60, 90)


def test_a_clearly_quieter_channel_is_recommended():
    assert radio(wide(80, c20=50, c25=30)).about(NOW, 0)["better"] == 25
    assert radio(wide(80, c20=50, c25=30), wide(80, c25=90)).about(NOW, 0)["better"] == 20  # 25 changes a lot
    assert radio(wide(80, c20=65, c25=65)).about(NOW, 0)["better"] is None  # not worth the trouble
    assert radio(wide(74, c20=0, c25=0)).about(NOW, 0)["better"] is None    # good enough, and a change can lose lamps
    assert radio(scan(c11=95, c12=95, c15=50, c20=60, c25=55), channel=11).about(NOW, 0)["better"] == 15


def test_a_stick_that_cant_measure():
    health = radio({n: 0 for n in range(11, 27)})
    assert health.about(NOW, 0)["noise"] is None and health.about(NOW, 0)["failed"]


def test_scans_need_a_pause():
    health = radio(scan(c15=33))
    assert health.may_scan(NOW)
    health.begin(WALL)
    assert not health.may_scan(NOW + 100)  # it is running
    health.end(NOW + 6)
    assert not health.may_scan(NOW + 35) and health.about(NOW + 26, 0)["wait"] == 10
    assert health.may_scan(NOW + 37)


def test_a_scan_is_due_once_in_every_quarter_of_an_hour():
    health = Radio([], NOW)
    assert health.due(WALL + 10)
    health.begin(WALL + 10)
    health.end(NOW)  # without values. Trying again and again would only disturb the lamps
    assert not health.due(WALL + 899) and health.due(WALL + 900)
    health.begin(WALL + 900 + 600)
    health.end(NOW)
    assert not health.due(WALL + 1799) and health.due(WALL + 1800)
    assert health.due(WALL - 5000)  # somebody has set the clock back


def test_scans_from_before_a_restart_go_on():
    health = Radio([(WALL + 60, [33] * 16)], NOW)
    assert health.about(NOW, WALL + 70)["noise"] == [33] * 16 and health.may_scan(NOW)
    assert not health.due(WALL + 899) and health.due(WALL + 900)


@pytest.mark.parametrize("saved", [None, {}, [1], [[1, 2]], [[1, [5] * 15]], [["x", [5] * 16]], [[1, ["a"] * 16]], [[1, [True] * 16]]])
def test_damaged_data_is_ignored(saved):
    assert Radio(saved, NOW).scans == []


# --- the noise over time

@pytest.fixture
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def over_time(*scans, days, clock):
    return Radio([(at, [value] * 16) for at, value in scans], NOW).history(days, clock)


def test_a_day_has_a_column_for_every_quarter_of_an_hour(berlin):
    history = over_time((WALL - 86400, 1), (WALL - 85500, 2), (WALL - 900, 3), (WALL, 4), days=1, clock=WALL + 5)
    values = [column and column[0] for column in history["columns"]]
    assert len(values) == 96 and values[0] == 2 and values[-2:] == [3, 4]  # the last one is now
    assert values[1:-2] == [None] * 93
    assert history["columns"][0] == [2] * 16
    assert (history["labels"][0], history["labels"][-1]) == ("Tue 05:45", "Wed 05:30")
    assert history["ticks"] == [[1, "06:00"], [13, "09:00"], [25, "12:00"], [37, "15:00"], [49, "18:00"], [61, "21:00"],
                                [73, "00:00"], [85, "03:00"]]


def test_a_week_has_a_column_for_every_hour(berlin):
    history = over_time((WALL - 1800, 10), (WALL - 900, 21), (WALL, 30), (WALL + 900, 41), days=7, clock=WALL + 1000)
    values = [column and column[0] for column in history["columns"]]
    assert len(values) == 168 and values[-1] == 26 and set(values[:-1]) == {None}  # the average
    assert history["labels"][-1] == "Wed 05:00"
    assert history["ticks"] == [[18, "Thu 17"], [42, "Fri 18"], [66, "Sat 19"], [90, "Sun 20"], [114, "Mon 21"],
                                [138, "Tue 22"], [162, "Wed 23"]]


def test_a_week_is_remembered_and_no_more():
    health = Radio([(WALL + 900 * n, [5] * 16) for n in range(2000)], NOW)
    health.add(scan(), WALL + 900 * 2000)
    assert 7 * 96 <= len(health.scans) <= 8 * 96
    assert None not in health.history(7, WALL + 900 * 2000)["columns"]


def test_dropouts_are_counted_per_lamp():
    health = radio()
    for ieee in ("a", "b", "a"):
        health.lost(ieee)
    assert [health.lamp(ieee)["dropouts"] for ieee in ("a", "b", "c")] == [2, 1, 0]


def failed(health):
    return health.lamp("a")["failed_updates"]


def test_an_update_that_brings_a_new_version_is_fine():
    health = radio()
    for seconds, *state in ((0, False, "9"), (1, True, "9"), (1500, False, "9"), (1560, False, None), (1620, False, "10"), (2520, False, "10")):
        health.follow_updates({"a": state}, NOW + seconds)
    assert failed(health) == 0


def test_an_update_that_leaves_the_old_version_has_failed():
    health = radio()
    health.follow_updates({"a": (True, "9")}, NOW)
    health.follow_updates({"a": (False, "9")}, NOW + 100)
    health.follow_updates({"a": (False, "9")}, NOW + 600)
    assert failed(health) == 0  # the lamp may still restart with the new one
    health.follow_updates({"a": (False, "9")}, NOW + 701)
    health.follow_updates({"a": (False, "9")}, NOW + 900)
    assert failed(health) == 1


def test_a_second_attempt_means_that_the_first_one_failed():
    health = radio()
    for seconds, state in ((0, (True, "9")), (100, (False, "9")), (200, (True, "9")), (300, (False, "9")), (400, (False, "10")), (2000, (False, "10"))):
        health.follow_updates({"a": state}, NOW + seconds)
    assert failed(health) == 1


def test_nobody_is_blamed_if_the_version_was_never_known():
    health = radio()
    for seconds, state in ((0, (True, None)), (100, (False, None)), (5000, (False, "9")), (9000, (False, "9"))):
        health.follow_updates({"a": state}, NOW + seconds)
    assert failed(health) == 0
