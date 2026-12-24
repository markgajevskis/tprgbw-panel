"""What becomes of every lamp: values over time, and a log."""

import csv
import time

import pytest

from panel.diary import Diary

from .helpers import QUARTER

NOW = QUARTER + 3 * 86_400  # 26 December 2026, 05:30 in Berlin


@pytest.fixture(autouse=True)
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def lamp(id="a", name="BAR1", **fields):
    return {"id": id, "name": name, "online": True, "zigbee": True, "wired": False, "lqi": 160, "temperature": 30.0,
            "volts": None, "lowest": None, "firmware": 9, "updating": False, "running": None, "stops": [],
            "failed_updates": 0} | fields


@pytest.fixture
def folder(tmp_path):
    return tmp_path


def opened(folder, clock=NOW):
    diary = Diary(folder)
    diary.load(clock)
    return diary


def write(diary):
    diary.save(*diary.unsaved())


def run(diary, begin, seconds, step=5, **fields):
    """The panel looks again and again. A field can be a function of the time."""
    for clock in range(begin, begin + seconds, step):
        diary.note([lamp(**{name: value(clock) if callable(value) else value for name, value in fields.items()})], clock)


def log(diary, clock, id="a"):
    return [entry["what"] for entry in diary.events(id, clock)]


def news(diary):
    """What has been added to the log since the last time."""
    return [what for *_, what in csv.reader(diary.unsaved()[1])]


# --- values

def test_the_last_hour_has_a_value_every_ten_seconds(folder):
    diary = opened(folder)
    run(diary, NOW, 60, lqi=lambda clock: 160 - (clock - NOW) // 10)
    history = diary.history("a", 1, NOW + 59)
    assert history["quality"] == [None] * 354 + [160, 159, 158, 157, 156, 155]
    assert history["temperature"][-6:] == [30.0] * 6 and history["online"][-7:] == [None] + [1] * 6
    assert history["supply"] == [None] * 360
    assert history["labels"][-1] == "05:30:50" and history["labels"][0] == "04:31:00"
    assert [label for _, label in history["ticks"]] == ["04:40", "04:50", "05:00", "05:10", "05:20", "05:30"]
    assert all(history["labels"][column] == f"{label}:00" for column, label in history["ticks"])


def test_a_day_has_averages_of_five_minutes_but_the_lowest_supply(folder):
    diary = opened(folder)
    run(diary, NOW, 600, lqi=lambda clock: 150 if clock < NOW + 150 else 170, temperature=lambda clock: 30 + (clock - NOW) / 300,
        volts=lambda clock: 11.2 if clock == NOW + 95 else 11.9)
    history = diary.history("a", 24, NOW + 599)
    assert history["quality"][-3:] == [None, 160, 170]
    assert history["temperature"][-2:] == [30.5, 31.5]
    assert history["supply"][-2:] == [11.2, 11.9]
    assert len(history["labels"]) == 288 and history["labels"][-1] == "Sat 05:35"
    assert [label for _, label in history["ticks"]] == ["06:00", "09:00", "12:00", "15:00", "18:00", "21:00", "00:00", "03:00"]


def test_a_week_has_hours(folder):
    diary = opened(folder, NOW - 7200)
    run(diary, NOW - 7200, 7200, step=60, lqi=lambda clock: 80 if clock < NOW - 5400 else 40)
    history = diary.history("a", 168, NOW)
    assert len(history["quality"]) == 168 and history["quality"][-4:] == [None, 80, 40, 40]
    assert [label for _, label in history["ticks"]] == ["Sun 20", "Mon 21", "Tue 22", "Wed 23", "Thu 24", "Fri 25", "Sat 26"]


def test_the_last_minutes_dont_outweigh_the_rest_of_their_hour(folder):
    diary = opened(folder)
    run(diary, NOW - 1800, 1500, lqi=100)
    run(diary, NOW - 300, 240, lqi=160)
    assert diary.history("a", 168, NOW - 61)["quality"][-1] == 110  # five of six parts had 100


def test_a_lost_lamp_has_no_values(folder):
    diary = opened(folder)
    run(diary, NOW, 300)
    run(diary, NOW + 300, 300, online=False, zigbee=False)
    history = diary.history("a", 24, NOW + 599)
    assert history["online"][-2:] == [1, 0]
    assert history["quality"][-2:] == [160, None] and history["temperature"][-2:] == [30.0, None]


def test_a_lamp_that_only_the_cable_reaches_has_no_link_quality(folder):
    diary = opened(folder)
    run(diary, NOW, 60, zigbee=False, wired=True, volts=11.8)
    history = diary.history("a", 1, NOW + 59)
    assert (history["quality"][-1], history["supply"][-1], history["online"][-1]) == (None, 11.8, 1)


def test_values_survive_a_restart(folder):
    diary = opened(folder)
    run(diary, NOW, 700, volts=11.8)
    before = diary.history("a", 24, NOW + 699)
    diary.finish()
    write(diary)
    again = opened(folder, NOW + 710)
    assert again.history("a", 24, NOW + 710) == before
    hour = again.history("a", 1, NOW + 710)  # only averages are left of the time before
    assert hour["quality"][-71:-1] == [160] * 70 and hour["quality"][-73] is None


def test_every_row_is_a_line_that_a_spreadsheet_understands(folder):
    diary = opened(folder)
    run(diary, NOW, 301, name='Bar, "left"', volts=11.8)
    write(diary)
    assert (folder / "lamps.csv").read_text().splitlines() == [
        "time,unix_time,id,lamp,connected,link_quality,temperature,supply",
        f'2026-12-26 05:30:00,{NOW},a,"Bar, ""left""",100,160,30.0,11.8']
    assert opened(folder, NOW + 301).history("a", 24, NOW + 301)["supply"][-2:] == [11.8, None]


def test_nothing_is_written_twice(folder):
    diary = opened(folder)
    run(diary, NOW, 301)
    write(diary)
    assert diary.unsaved() == ([], [])
    before = (folder / "lamps.csv").read_text()
    write(diary)
    assert (folder / "lamps.csv").read_text() == before


@pytest.mark.parametrize("line", ["2026-12-26 05:3", "x,y,a,b,100,160,30,", "2026-12-26 05:30:00,1,a", "\0\0\0", '1,1,"a'])
def test_damaged_lines_are_skipped(folder, line):
    (folder / "lamps.csv").write_text(f"{line}\n2026-12-26 05:30:00,{NOW},a,BAR1,100,160,30.0,\n{line}")
    (folder / "events.csv").write_text(f"{line}\n2026-12-26 05:30:00,{NOW},a,BAR1,restarted\n{line}")
    diary = opened(folder, NOW + 60)
    assert diary.history("a", 24, NOW + 60)["quality"][-1] == 160
    assert log(diary, NOW + 60) == ["restarted"]


def test_only_a_week_is_remembered(folder):
    (folder / "lamps.csv").write_text("".join(
        f"x,{NOW - 300 * n},a,BAR1,100,160,30.0,\n" for n in range(20 * 288, 0, -1)))
    diary = opened(folder)
    assert len(diary._slots["a"]) < 7.2 * 288
    assert None not in diary.history("a", 168, NOW - 1)["quality"]


def test_home_assistants_temperatures_fill_the_time_before(folder):
    diary = opened(folder)
    run(diary, NOW, 300, temperature=30.0)
    older = [(NOW - 600, 25.04), (NOW - 300, 26.0), (NOW, 99.0)]  # every five minutes
    assert diary.history("a", 24, NOW + 299, older)["temperature"][-4:] == [None, 25.0, 26.0, 30.0]
    assert diary.history("a", 1, NOW + 299, older)["temperature"][-91:] == [None] + [25.0] * 30 + [26.0] * 30 + [30.0] * 30
    hours = [(NOW - 1800 - 3600, 24.0), (NOW - 1800, 28.0)]
    assert diary.history("a", 168, NOW + 299, hours)["temperature"][-3:] == [None, 24.0, 30.0]


def test_an_unknown_lamp_has_an_empty_history(folder):
    history = opened(folder).history("nobody", 24, NOW)
    assert set(history["quality"]) == set(history["online"]) == {None}


def test_a_clock_that_jumps_loses_nothing(folder):
    # A Raspberry Pi has no clock of its own. It starts with an old time and corrects it after a while.
    diary = opened(folder)
    run(diary, NOW - 5000, 60)
    run(diary, NOW, 60)
    run(diary, NOW - 1000, 60)
    values = diary.history("a", 24, NOW + 59)["quality"]
    assert [i - 287 for i, value in enumerate(values) if value is not None] == [-17, -4, 0]


# --- the log

def test_what_happens_to_a_lamp_is_written_down(folder):
    diary, seen = opened(folder), []
    states = [{}, {"zigbee": False, "online": False}, {}, {"wired": True, "running": 100.0, "volts": 11.9, "lowest": 11.9},
              {"wired": True, "running": 3.0, "volts": 11.4, "lowest": 11.4}, {"wired": True, "running": 9.0, "volts": 11.8, "lowest": 11.4},
              {"wired": True, "running": 14.0, "volts": 11.3, "lowest": 11.3}, {"running": None}, {"updating": True},
              {"firmware": None}, {"firmware": 10}, {"firmware": 10, "failed_updates": 1}, {"firmware": 10, "stops": ["BAR8"]},
              {"firmware": 10, "stops": ["BAR8", "BAR2"]}, {"firmware": 10}]
    for n, state in enumerate(states):
        diary.note([lamp(**state)], NOW + n)
        seen.append(news(diary))
    assert seen == [["panel started"], ["lost over Zigbee"], ["back over Zigbee"], ["answers on the cable"],
                    ["restarted", "supply down to 11.4 V"], [], ["supply down to 11.3 V"], ["silent on the cable"], ["update started"],
                    [], ["firmware 10, was 9"], ["update failed"], ["route: BAR8"], ["route: BAR8, BAR2"], ["route: direct"]]


def test_other_ways_from_the_stick_are_only_in_the_file(folder):
    # In a real network they change with almost every scan. The log on the page would soon hold nothing else.
    diary = opened(folder)
    for n in range(80):
        diary.note([lamp(stops=["BAR8"] if n % 2 else [])], NOW + n)
    assert log(diary, NOW + 80) == ["panel started"]
    diary.save(*diary.unsaved())
    assert (folder / "events.csv").read_text().count("route: BAR8") == 40
    assert log(opened(folder), NOW + 80) == ["panel started"]


def test_a_supply_that_is_far_from_its_limit_is_no_news(folder):
    diary = opened(folder)
    for n, lowest in enumerate([12.1, 11.9, 11.7, 11.5]):
        diary.note([lamp(wired=True, volts=lowest, lowest=lowest)], NOW + n)
    assert log(diary, NOW + 9) == ["answers on the cable", "panel started"]


def test_a_lamp_that_was_gone_before_the_start_hasnt_got_lost(folder):
    diary = opened(folder)
    diary.note([lamp(zigbee=None)], NOW)  # nobody knows yet
    diary.note([lamp(zigbee=False, online=False)], NOW + 40)
    assert log(diary, NOW + 40) == ["panel started"]
    diary.note([lamp()], NOW + 50)
    assert log(diary, NOW + 50) == ["back over Zigbee", "panel started"]


def test_new_lamps_are_told_apart_from_a_start(folder):
    diary = opened(folder)
    diary.note([lamp()], NOW)
    diary.note([lamp(), lamp("b", "BAR2"), lamp("cable-3", "Lamp 3", zigbee=None, wired=True)], NOW + 1)
    assert (log(diary, NOW, "a"), log(diary, NOW, "b")) == (["panel started"], ["new lamp"])
    assert log(diary, NOW, "cable-3") == ["answers on the cable", "new lamp"]


def test_the_log_survives_a_restart_and_tells_when(folder):
    diary = opened(folder, NOW - 9 * 86_400)
    for clock, zigbee in ((NOW - 9 * 86_400, True), (NOW - 2 * 86_400, False), (NOW - 60, True)):
        diary.note([lamp(zigbee=zigbee, online=zigbee)], clock)
    write(diary)
    assert opened(folder).events("a", NOW) == [
        {"when": "05:29", "what": "back over Zigbee"}, {"when": "Thu 05:30", "what": "lost over Zigbee"},
        {"when": "17 Dec", "what": "panel started"}]
    assert (folder / "events.csv").read_text().splitlines()[:2] == [
        "time,unix_time,id,lamp,event", f"2026-12-17 05:30:00,{NOW - 9 * 86_400},a,BAR1,panel started"]


def test_only_the_newest_entries_are_shown(folder):
    diary = opened(folder)
    for n in range(41):
        diary.note([lamp(zigbee=n % 2 == 0)], NOW + n)
    assert len(diary.events("a", NOW)) == 10 and log(diary, NOW)[0] == "back over Zigbee"


def test_two_events_that_a_power_cut_has_merged_do_no_harm(folder):
    line = f"2026-12-26 05:00:00,{NOW - 1800},a,BAR1,restarted\n"
    merged = f"2026-12-26 05:00:00,{NOW - 1800}{NOW - 1200}{NOW - 600},a,BAR1,restarted\n"  # a time in billions of years
    (folder / "events.csv").write_text("time,unix_time,id,lamp,event\n" + line + merged + line)
    assert [entry["what"] for entry in opened(folder).events("a", NOW)] == ["restarted"] * 2
