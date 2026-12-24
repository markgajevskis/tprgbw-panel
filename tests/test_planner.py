"""The planner against pretend lamps. No waiting: the simulator owns the clock."""

from bisect import bisect_left
from dataclasses import replace
from itertools import pairwise
from random import Random

import pytest

from panel.colour import seen
from panel.modes import BY_ID, defaults
from panel.planner import TICK, Look, Planner
from panel.zigbee import Groups, service_call

ON = 203  # 80 % of 254


class SimLamp:
    def __init__(self, ieee):
        self.ieee, self.level, self.white, self.colour = ieee, 0, 0, "#ABCDEF"
        self.colour_changes = []  # (time, colour)

    def apply(self, channel, value, now):
        if channel == "colour":
            if self.level and value != self.colour:  # a lamp that is off ignores colours
                self.colour = value
                self.colour_changes.append((now, value))
        else:
            setattr(self, channel, value)

    def power_cycle(self):
        self.level, self.white, self.colour = 0, 0, "#ABCDEF"

    def colour_gaps(self, after=0.0):
        times = [t for t, _ in self.colour_changes if t >= after]
        return [b - a for a, b in zip(times, times[1:])]


class Sim:
    def __init__(self, n, groups=True, delays=(0.05,)):
        self.planner, self.delays, self.luck = Planner(Random(7)), delays, Random(4)
        self.planner.set_groups(groups)
        self.lamps, self.ticks = [SimLamp(f"lamp{i}") for i in range(n)], 0
        self.offline, self.dead = set(), set()  # positions: known to be gone / silently not answering
        self.sent, self.answers, self.failures, self.settings = [], [], [], None
        self.answered = {}  # when the answer to a command came
        self.update_lamps()

    @property
    def now(self):
        return self.ticks * TICK

    def update_lamps(self):
        self.planner.set_lamps([(l.ieee, i not in self.offline) for i, l in enumerate(self.lamps)], self.now)

    def add_lamp(self):
        self.lamps.append(SimLamp(f"lamp{len(self.lamps)}"))
        self.update_lamps()

    def start(self, mode, **changes):
        self.settings = replace(defaults(BY_ID[mode]), **changes)
        self.planner.start_mode(mode, self.settings)

    def run(self, seconds):
        for _ in range(round(seconds / TICK)):
            self.ticks += 1
            for answer in [a for a in self.answers if a[0] <= self.now]:
                self.answers.remove(answer)
                _, command, ok = answer
                self.answered[command] = self.now
                if not ok:
                    self.failures.append((self.now, command.ieee))
                self.planner.result(command, ok, self.now)
            for command in self.planner.tick(self.now):
                self.sent.append((self.now, command))
                self.deliver(command)

    def deliver(self, command):
        for i, lamp in enumerate(self.lamps):
            if command.ieee in (None, lamp.ieee) and i not in self.dead | self.offline:
                lamp.apply(command.channel, command.value, self.now)
        if command.ieee is not None:
            dead = command.ieee in {self.lamps[i].ieee for i in self.dead}
            self.answers.append((self.now + (5 if dead else self.luck.choice(self.delays)), command, not dead))

    @property
    def singles(self):
        return [t for t, c in self.sent if c.ieee is not None]

    @property
    def group_commands(self):
        return [t for t, c in self.sent if c.ieee is None]

    def sent_after(self, start):
        return [(t, c) for t, c in self.sent if t > start]


def max_in_window(times, width):
    """The most events in any stretch of time of this width."""
    return max((bisect_left(times, t + width - 1e-6) - i for i, t in enumerate(times)), default=0)


@pytest.mark.parametrize("n", [1, 3, 10, 20])
@pytest.mark.parametrize("groups", [True, False])
@pytest.mark.parametrize("mode, level, white", [
    ("rainbow", ON, 0), ("solid", ON, 0), ("putzlicht", 25, 254), ("off", 0, 0)])
def test_mode_reaches_every_lamp(n, groups, mode, level, white):
    sim = Sim(n, groups)
    for lamp in sim.lamps:
        lamp.level, lamp.white = 90, 90  # somebody left them on
    sim.start(mode)
    sim.run(8)
    assert [(l.level, l.white) for l in sim.lamps] == [(level, white)] * n
    if mode == "solid":
        assert {l.colour for l in sim.lamps} == {sim.settings.colour}
    if mode == "putzlicht":  # red, green and blue help the white LEDs
        assert {l.colour for l in sim.lamps} == {"#FFFFFF"}


def test_nothing_happens_before_somebody_picks_a_mode():
    sim = Sim(10)
    sim.run(120)
    assert sim.sent == []
    assert sim.planner.colours() == [None] * 10


def test_no_lamps_is_fine():
    sim = Sim(0)
    sim.start("rainbow")
    sim.run(10)
    assert sim.sent == [] and sim.planner.colours() == []


@pytest.mark.parametrize("mode", ["rainbow", "citizens", "fireside", "blahaj", "blinkenlights"])
def test_pace_with_ten_lamps_at_full_speed(mode):
    sim = Sim(10)
    sim.start(mode, step=1)
    sim.run(120)
    assert max_in_window(sim.singles, 1.0) <= 12
    assert max_in_window(sim.group_commands, 1.0) <= 1
    gaps = [gap for lamp in sim.lamps for gap in lamp.colour_gaps()]
    assert gaps and min(gaps) >= 0.999


def test_rainbow_keeps_its_speed():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(121)
    assert all(55 <= len(lamp.colour_changes) <= 62 for lamp in sim.lamps)  # one every 2 s


def test_messages_are_spread_and_not_sent_in_bursts():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(60)
    sent = [t for t in sim.singles if t > 20]
    assert max_in_window(sent, 0.5) <= 5


@pytest.mark.parametrize("n", [3, 10, 20])
@pytest.mark.parametrize("mode, step", [("rainbow", 2), ("citizens", 1), ("fireside", 2), ("blahaj", 3)])
def test_no_colour_reaches_a_lamp_that_is_still_fading(n, mode, step):
    """It could stay dark for a second. In a busy network a colour may arrive only just before its answer."""
    sim = Sim(n, delays=(0.05, 0.1, 0.4, 2.5))
    sim.start(mode, step=step)
    sim.run(120)
    for lamp in sim.lamps:
        colours = [(t, c) for t, c in sim.sent if c.ieee == lamp.ieee and c.channel == "colour"]
        assert len(colours) > 20
        for (_, last), (t, _) in pairwise(colours):
            fade = service_call(last, Groups(None, None))[1]["params"]["transition_time"] / 10
            assert t >= sim.answered[last] + fade - 1e-6


def test_lamps_are_told_a_colour_again_only_after_the_fade_of_the_group():
    sim = Sim(10)
    sim.start("solid")
    sim.run(10)
    tap = sim.now
    sim.start("solid", colour="#FF0000")
    sim.run(5)
    colours = [(t, c) for t, c in sim.sent_after(tap) if c.channel == "colour"]
    assert [c.ieee is None for _, c in colours] == [True] + [False] * 10
    assert colours[1][0] >= colours[0][0] + colours[0][1].fade


def test_a_tap_doesnt_wait_for_the_end_of_a_fade():
    sim = Sim(10)
    sim.start("blahaj", step=8)
    sim.run(30)
    tap = sim.now
    sim.start("citizens")
    sim.run(3)
    assert max(next(t for t, _ in lamp.colour_changes if t > tap) for lamp in sim.lamps) - tap <= 1.5


def test_reaction_time():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(20)
    tap = sim.now
    sim.start("citizens")
    sim.run(3)
    assert sim.sent_after(tap)[0][0] - tap <= 0.5
    firsts = [next(t for t, _ in lamp.colour_changes if t > tap) for lamp in sim.lamps]
    assert max(firsts) - tap <= 1.5


def test_lamps_with_the_same_colour_change_together():
    sim = Sim(10)
    sim.start("solid")
    sim.run(10)
    sim.start("solid", colour="#FF0000")
    sim.run(3)
    assert len({lamp.colour_changes[-1] for lamp in sim.lamps}) == 1  # same moment, same colour


def test_fast_tapping_changes_the_mode_once_per_second_and_the_last_tap_wins():
    sim = Sim(10)
    for k in range(50):
        sim.start(["putzlicht", "off"][k % 2])
        sim.run(0.1)
    assert max_in_window(sim.group_commands, 1.0) <= 1
    sim.run(8)
    assert [(l.level, l.white) for l in sim.lamps] == [(0, 0)] * 10


def test_silent_lamp_is_left_out_for_a_minute():
    sim = Sim(10)
    sim.dead.add(4)
    sim.start("rainbow")
    sim.run(90)
    third = [t for t, ieee in sim.failures if ieee == "lamp4"][2]
    assert [t for t, c in sim.sent if c.ieee == "lamp4" and third < t < third + 60 - TICK] == []
    assert max(sim.lamps[5].colour_gaps(after=5)) < 2.5  # the others carry on


def test_silent_lamp_is_tried_again_and_can_come_back():
    sim = Sim(10)
    sim.dead.add(4)
    sim.start("solid")
    sim.run(30)
    sim.dead.clear()
    sim.run(60)
    assert (sim.lamps[4].level, sim.lamps[4].colour) == (ON, sim.settings.colour)


@pytest.mark.parametrize("mode", ["rainbow", "solid"])
def test_lamp_that_lost_power_rejoins_within_a_minute(mode):
    sim = Sim(10)
    sim.start(mode)
    sim.run(20)
    sim.lamps[3].power_cycle()
    sim.run(65)
    assert sim.lamps[3].level == ON
    assert sim.lamps[3].colour != "#ABCDEF"


def test_offline_lamp_gets_nothing_and_everything_when_it_returns():
    sim = Sim(10)
    sim.start("solid")
    sim.run(10)
    sim.offline.add(6)
    sim.update_lamps()
    sim.lamps[6].power_cycle()
    gone = sim.now
    sim.run(100)
    assert [c for t, c in sim.sent_after(gone) if c.ieee == "lamp6"] == []
    sim.offline.clear()
    sim.update_lamps()
    sim.run(2)
    assert (sim.lamps[6].level, sim.lamps[6].colour) == (ON, sim.settings.colour)


def test_new_lamp_joins_the_running_mode():
    sim = Sim(9)
    sim.start("solid")
    sim.run(10)
    sim.add_lamp()
    sim.run(3)
    assert (sim.lamps[9].level, sim.lamps[9].colour) == (ON, sim.settings.colour)


def test_removed_lamp_is_forgotten():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(10)
    del sim.lamps[4]
    sim.update_lamps()
    removed = sim.now
    sim.run(10)
    assert {c.ieee for _, c in sim.sent_after(removed)} == {l.ieee for l in sim.lamps}
    assert len(sim.planner.colours()) == 9


def test_off_then_leaves_the_lamps_alone():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(10)
    sim.start("off")
    sim.run(10)
    count = len(sim.sent)
    sim.run(600)
    assert len(sim.sent) == count


def test_off_reaches_a_lamp_that_was_offline_but_only_once():
    sim = Sim(10)
    sim.start("solid")
    sim.run(10)
    sim.offline.add(2)
    sim.update_lamps()
    sim.start("off")
    sim.run(10)
    assert sim.lamps[2].level == ON
    sim.offline.clear()
    sim.update_lamps()
    sim.run(5)
    assert sim.lamps[2].level == 0
    # Later somebody uses HA to switch it on, and it drops out for a moment.
    sim.lamps[2].level = 120
    sim.offline.add(2)
    sim.update_lamps()
    sim.offline.clear()
    sim.update_lamps()
    sim.run(60)
    assert sim.lamps[2].level == 120


@pytest.mark.parametrize("gone", [False, True])
def test_off_for_lamps_that_return_late_leaves_alone_what_home_assistant_has_switched_on(gone):
    sim = Sim(4)
    sim.start("solid")
    sim.run(10)
    sim.offline = {1, 2, 3}
    sim.update_lamps()
    sim.start("off")
    sim.run(5)
    sim.lamps[0].level = 120
    sim.offline, start = {0} if gone else set(), sim.now
    sim.update_lamps()
    sim.run(5)
    assert [lamp.level for lamp in sim.lamps] == [120, 0, 0, 0]
    assert all(command.ieee for _, command in sim.sent_after(start))  # a message to the group may reach it even if it is gone


@pytest.mark.parametrize("n", [1, 10])
@pytest.mark.parametrize("by_hand", [False, True])
def test_after_off_nothing_stays_from_what_home_assistant_has_set_meanwhile(n, by_hand):
    sim = Sim(n)
    sim.start("solid")
    sim.run(10)
    sim.start("off")
    sim.run(5)
    for lamp in sim.lamps:
        lamp.level, lamp.white, lamp.colour = 90, 120, "#123456"
    sim.start("solid")
    if by_hand:
        sim.planner.set_manual({lamp.ieee: Look(ON, 0, sim.settings.colour) for lamp in sim.lamps})
    sim.run(6)
    assert {(lamp.level, lamp.white, lamp.colour) for lamp in sim.lamps} == {(ON, 0, sim.settings.colour)}


def test_another_tap_on_off_switches_off_what_home_assistant_has_switched_on():
    sim = Sim(4)
    sim.start("rainbow")
    sim.run(5)
    sim.start("off")
    sim.run(30)
    sim.lamps[2].level = sim.lamps[3].white = 120
    sim.run(30)
    assert (sim.lamps[2].level, sim.lamps[3].white) == (120, 120)
    sim.start("off")
    sim.run(5)
    assert (sim.lamps[2].level, sim.lamps[3].white) == (0, 0)


def test_off_also_reaches_lamps_that_appear_before_it_is_done():
    sim = Sim(0)
    sim.start("off")
    sim.run(2)
    for _ in range(3):
        sim.add_lamp()
        sim.lamps[-1].level = ON
    sim.run(5)
    assert [lamp.level for lamp in sim.lamps] == [0, 0, 0]


def test_a_lamp_that_is_new_after_off_belongs_to_home_assistant():
    sim = Sim(3)
    sim.start("solid")
    sim.run(5)
    sim.start("off")
    sim.run(5)
    sim.add_lamp()
    sim.lamps[-1].level = 120
    sim.run(60)
    assert sim.lamps[-1].level == 120


def test_off_after_a_restart_touches_nothing():
    sim = Sim(10)
    sim.planner.start_mode("off", defaults(BY_ID["off"]), resume=True)
    sim.run(120)
    assert sim.sent == []


def test_nothing_is_sent_while_paused_and_the_last_tap_starts_afterwards():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(5)
    sim.planner.set_paused(True)
    count = len(sim.sent)
    sim.start("citizens")
    sim.start("putzlicht")
    sim.run(60)
    assert len(sim.sent) == count
    sim.planner.set_paused(False)
    sim.run(5)
    assert all(lamp.white == 254 for lamp in sim.lamps)


def test_no_burst_after_a_pause():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(5)
    sim.planner.set_paused(True)
    sim.run(300)
    sim.planner.set_paused(False)
    resumed = sim.now
    sim.run(20)
    assert max_in_window([t for t, c in sim.sent_after(resumed) if c.ieee], 1.0) <= 12
    assert all(min(lamp.colour_gaps(after=resumed)) >= 0.999 for lamp in sim.lamps)


def test_twenty_lamps_stretch_the_step():
    sim = Sim(20)
    sim.start("rainbow", step=1)
    sim.run(60)
    assert max_in_window(sim.singles, 1.0) <= 12
    assert all(1.8 <= gap <= 2.3 for gap in sim.lamps[7].colour_gaps(after=5))


def test_brightness_change_keeps_the_pattern_running():
    sim = Sim(10)
    sim.start("rainbow")
    sim.run(20)
    before = [lamp.colour for lamp in sim.lamps]
    sim.start("rainbow", brightness=50)
    sim.run(0.5)
    assert [lamp.level for lamp in sim.lamps] == [127] * 10
    assert sum(a != lamp.colour for a, lamp in zip(before, sim.lamps)) <= 4  # only lamps whose turn it was


@pytest.mark.parametrize("groups", [True, False])
def test_white_joins_the_running_colours(groups):
    sim = Sim(10, groups)
    sim.start("rainbow")
    sim.run(20)
    sim.start("rainbow", extra=50)
    sim.run(20)
    assert {(l.level, l.white) for l in sim.lamps} == {(ON, 127)}
    gaps = [gap for lamp in sim.lamps for gap in lamp.colour_gaps(after=5)]
    assert max(gaps) < 3  # the colours went on as if nothing had happened
    sim.start("rainbow")
    sim.run(3)
    assert {(l.level, l.white) for l in sim.lamps} == {(ON, 0)}


@pytest.mark.parametrize("groups", [True, False])
def test_putzlicht_never_gets_darker_on_its_way(groups):
    """It dims the colours, but only after the white LEDs are on."""
    sim = Sim(10, groups)
    sim.start("rainbow")
    sim.run(10)
    sim.start("putzlicht")
    for _ in range(round(5 / TICK)):
        sim.run(TICK)
        assert min(max(l.level, l.white) for l in sim.lamps) >= ON
    assert {(l.level, l.white, l.colour) for l in sim.lamps} == {(25, 254, "#FFFFFF")}


def test_rgb_joins_putzlicht_in_white_and_not_in_the_last_colour():
    sim = Sim(10)
    sim.start("solid", colour="#FF0000")
    sim.run(8)
    sim.start("off")
    sim.run(8)
    sim.start("putzlicht", extra=100)
    red = dict.fromkeys((lamp.ieee for lamp in sim.lamps), 0)
    for _ in range(round(8 / TICK)):
        sim.run(TICK)
        for lamp in sim.lamps:
            red[lamp.ieee] += bool(lamp.level) and lamp.colour != "#FFFFFF"
    assert max(red.values()) * TICK < 0.5


def test_putzlicht_can_do_without_rgb():
    sim = Sim(10)
    sim.start("putzlicht", extra=0)
    sim.run(8)
    assert {(l.level, l.white) for l in sim.lamps} == {(0, 254)}
    assert not [c for _, c in sim.sent if c.channel == "colour"]


def test_manual_change_of_one_lamp_leaves_the_others():
    sim = Sim(10)
    sim.start("solid")
    sim.run(10)
    looks = sim.planner.looks()
    looks["lamp2"] = Look(100, 30, "#FF0000")
    changed = sim.now
    sim.planner.set_manual(looks)
    sim.run(3)
    assert (sim.lamps[2].level, sim.lamps[2].white, sim.lamps[2].colour) == (100, 30, "#FF0000")
    assert all((l.level, l.white, l.colour) == (ON, 0, sim.settings.colour) for l in sim.lamps if l.ieee != "lamp2")
    assert {c.ieee for _, c in sim.sent_after(changed) if c.value in (100, 30, "#FF0000")} == {"lamp2"}


def test_manual_takes_over_what_the_mode_showed():
    sim = Sim(3)
    sim.start("rainbow")
    sim.run(10)
    looks = sim.planner.looks()
    sim.planner.set_manual(looks)
    sim.run(60)
    assert [Look(l.level, l.white, l.colour) for l in sim.lamps] == list(looks.values())


def test_everything_is_sent_again_after_ha_was_gone():
    sim = Sim(10)
    sim.start("solid")
    sim.run(10)
    for lamp in sim.lamps:
        lamp.power_cycle()
    sim.planner.forget()
    sim.run(4)
    assert [(l.level, l.colour) for l in sim.lamps] == [(ON, sim.settings.colour)] * 10


def test_live_colours_match_the_lamps():
    sim = Sim(4)
    sim.offline.add(1)
    sim.update_lamps()
    sim.start("solid")
    sim.run(5)
    colour = sim.settings.colour
    assert sim.planner.colours() == [colour, None, colour, colour]
    sim.start("solid", extra=50)
    sim.run(5)
    assert sim.planner.colours()[1:3] == [None, seen(colour, ON, 127)]
    sim.start("putzlicht")
    sim.run(5)
    assert sim.planner.colours() == ["#FFFFFF", None, "#FFFFFF", "#FFFFFF"]
    sim.start("off")
    sim.run(5)
    assert sim.planner.colours() == [None] * 4


@pytest.mark.parametrize("mode", ["rainbow", "blahaj"])
def test_tapping_the_running_mode_again_and_again_changes_nothing(mode):
    sim = Sim(10)
    sim.start(mode)
    sim.run(10)
    begin = sim.now
    while sim.now < begin + 60:
        sim.start(mode)
        sim.run(0.7)
    changes = [sum(at > begin for at, _ in lamp.colour_changes) for lamp in sim.lamps]
    usual = 60 / sim.settings.step
    assert min(changes) >= usual * 0.8 and max(changes) <= usual * 1.2
