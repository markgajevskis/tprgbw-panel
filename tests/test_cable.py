"""Finding lamps on the RS485 cable, keeping an eye on them, and showing colours on them."""

import asyncio
import re
import time
from collections import Counter
from contextlib import asynccontextmanager, suppress
from itertools import cycle

import pytest

from dev.fake_cable import FakeCable, WiredLamp
from panel import cable, port
from panel.cable import Cable
from panel.planner import Command
from panel.port import find_adapter
from tests.helpers import run_async, soon

ORANGE = "#FF5A00"  # 0x5A of 0xFF on a screen is about a tenth of the light
FULL = 65535


pytestmark = pytest.mark.usefixtures("quick_cable")


@asynccontextmanager
async def on_the_cable(tmp_path, lamps=3, plugged=True, ready=True):
    fake = FakeCable(tmp_path, lamps)
    if plugged:
        fake.plug_in()
    wired = Cable(lambda: find_adapter(fake.names, fake.stick_path), time.monotonic)
    task = asyncio.create_task(wired.run())
    try:
        if plugged and ready:
            await soon(lambda: online(wired) == [lamp.address for lamp in fake.lamps] and wired.searched)
        yield fake, wired
        assert not task.done(), task.exception()
        assert not fake.stick_touched
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        fake.close()


def online(wired):
    return [address for address, lamp in wired.lamps(time.monotonic()).items() if lamp.online]


def lost(wired):
    return {lamp["address"]: lamp["lost"] for lamp in wired.about()["lamps"]}


def show(wired, channel, value, fade=0.0, address=None, final=False):
    wired.show(Command(channel, address and f"cable-{address}", value, fade, final), time.monotonic())


# --- finding lamps

@run_async
async def test_lamps_are_found_by_their_addresses(tmp_path):
    async with on_the_cable(tmp_path, lamps=0, ready=False) as (fake, wired):
        fake.lamps = [WiredLamp(12), WiredLamp(2), WiredLamp(61)]
        await soon(lambda: online(wired) == [2, 12, 61])
        lamps = wired.lamps(time.monotonic())
        assert [lamp.name for lamp in lamps.values()] == ["Lamp 2", "Lamp 12", "Lamp 61"]
        await soon(lambda: wired.lamps(time.monotonic())[2].temperature == 31.5)
        about = wired.about()
        assert about["adapter"] == "1a86 USB Serial"
        assert about["lamps"][0] | {"lost": 0} == {"address": 2, "online": True, "temperature": 31.5, "volts": 11.9, "lowest": 11.9,
                                                   "lost": 0, "firmware": 11}


@run_async
async def test_other_devices_on_the_cable_are_no_lamps(tmp_path):
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        stranger = WiredLamp(5)
        stranger.identity = 0x1234
        fake.lamps.append(stranger)
        await asyncio.sleep(1.5)
        assert online(wired) == [1, 2]


@run_async
async def test_an_older_board_without_measurements_is_a_lamp_too(tmp_path):
    async with on_the_cable(tmp_path, lamps=0, ready=False) as (fake, wired):
        fake.lamps = [WiredLamp(1)]
        fake.lamps[0].measures = False
        await soon(lambda: online(wired) == [1])
        await asyncio.sleep(0.8)
        assert online(wired) == [1]
        assert wired.lamps(time.monotonic())[1].temperature is None


@run_async
async def test_the_lowest_voltage_is_remembered(tmp_path, monkeypatch, caplog):
    """A lamp switches off for two seconds when its supply gives in, so this helps to find out why one goes dark."""
    monkeypatch.setattr(cable, "MEASURE_EVERY", 0.05)
    caplog.set_level("INFO")
    async with on_the_cable(tmp_path, lamps=1) as (fake, wired):
        def volts():
            return [(lamp["volts"], lamp["lowest"]) for lamp in wired.about()["lamps"]]
        await soon(lambda: volts() == [(11.9, 11.9)])
        for now, lowest in ((12.1, 11.9), (10.9, 10.9), (11.5, 10.9)):
            fake.lamps[0].volts = now
            await soon(lambda: volts() == [(now, lowest)])
        assert caplog.text.count("lamp 1 on the cable is down to 10.9 V") == caplog.text.count("down to") == 1
        fake.lamps[0].powered = False  # its last value may come from a supply that was being switched off
        await soon(lambda: online(wired) == [])
        assert volts() == [(None, None)]
        fake.lamps[0].powered = True
        await soon(lambda: volts() == [(11.5, 11.5)])


def running(wired):
    now = time.monotonic()
    return wired.lamps(now)[1].running


@run_async
async def test_a_single_lamp_is_measured_while_it_fades(tmp_path):
    """With a high address it gets messages of its own then, 15 in a second."""
    async with on_the_cable(tmp_path, lamps=0, ready=False) as (fake, wired):
        fake.lamps = [WiredLamp(10)]
        await soon(lambda: online(wired) == [10])
        show(wired, "level", 254, fade=60.0)
        fake.lamp(10).volts = 11.2
        await soon(lambda: wired.lamps(time.monotonic())[10].volts == 11.2)


@run_async
async def test_a_restart_that_nobody_has_seen_shows_in_the_time_a_lamp_has_been_running(tmp_path):
    async with on_the_cable(tmp_path, lamps=1, ready=False) as (fake, wired):
        month = 30 * 86_400
        fake.lamps[0].started -= month
        await soon(lambda: online(wired) == [1])
        assert running(wired) == pytest.approx(month, abs=1)
        await asyncio.sleep(1)
        assert running(wired) == pytest.approx(month + 1, abs=1)
        fake.lamps[0].restart()
        await soon(lambda: running(wired) < 2)


@run_async
async def test_a_lamp_that_was_silent_for_a_moment_is_asked_at_once_whether_it_has_restarted(tmp_path, monkeypatch):
    monkeypatch.setattr(cable, "TIME_EVERY", 60)
    async with on_the_cable(tmp_path, lamps=1, ready=False) as (fake, wired):
        fake.lamps[0].started -= 5000
        await soon(lambda: online(wired) == [1])
        fake.lamps[0].powered = False
        await soon(lambda: wired._lamps[1].missed)
        fake.lamps[0].restart()
        await soon(lambda: running(wired) < 2, 1.0)


@run_async
async def test_the_clock_of_a_lamp_starts_again_after_50_days_but_the_lamp_does_not(tmp_path):
    async with on_the_cable(tmp_path, lamps=1, ready=False) as (fake, wired):
        fake.lamps[0].started -= 2 ** 32 / 1000 - 1
        await soon(lambda: online(wired) == [1])
        await asyncio.sleep(2.5)
        assert running(wired) == pytest.approx(2 ** 32 / 1000 + 1.5, abs=1)


@run_async
async def test_an_unplugged_lamp_leaves_and_comes_back_with_its_colour(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        show(wired, "colour", "#00FF00")
        show(wired, "level", 254)
        await soon(lambda: fake.lamp(2).rgbw == [0, FULL, 0, 0])
        fake.lamp(2).powered = False
        await soon(lambda: online(wired) == [1, 3])
        assert len(wired.lamps(time.monotonic())) == 3  # it still counts, as missing
        fake.lamp(2).restart()
        await soon(lambda: online(wired) == [1, 2, 3])
        await soon(lambda: fake.lamp(2).rgbw == [0, FULL, 0, 0])


@run_async
async def test_a_lamp_that_stays_away_is_forgotten(tmp_path, monkeypatch):
    monkeypatch.setattr(cable, "FORGET_AFTER", 0.5)
    async with on_the_cable(tmp_path) as (fake, wired):
        fake.lamp(3).powered = False
        await soon(lambda: len(wired.lamps(time.monotonic())) == 2)


@run_async
async def test_one_lost_answer_is_no_lost_lamp(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        for _ in range(6):
            fake.lamp(1).powered = False
            await asyncio.sleep(0.03)
            fake.lamp(1).powered = True
            await asyncio.sleep(0.3)
            assert online(wired) == [1, 2, 3]


@run_async
async def test_two_lamps_with_the_same_address_are_noticed(tmp_path):
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        fake.lamps += [WiredLamp(4), WiredLamp(4)]
        fake.lamps[-1].started -= 99
        await soon(lambda: wired.about()["unclear"] == [4])
        del fake.lamps[-1]
        await soon(lambda: online(wired) == [1, 2, 4])
        await soon(lambda: wired.about()["unclear"] == [])


@run_async
async def test_two_lamps_that_agree_on_some_values_are_noticed_too(tmp_path):
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        fake.lamps.append(WiredLamp(2))
        fake.lamps[-1].temperature = 20  # but both show the same colour
        await soon(lambda: wired.about()["unclear"] == [2])


@run_async
async def test_an_unreadable_answer_now_and_then_is_no_second_lamp(tmp_path):
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        unclear = set()
        for _ in range(4):
            fake.lamps.append(WiredLamp(2))
            fake.lamps[-1].temperature = 20
            frames = len(fake.frames)
            await soon(lambda: any(frame[0] == 2 and frame[2:4] == b"\x01\x20" for frame in fake.frames[frames:]))
            fake.lamps.pop()
            for _ in range(20):
                await asyncio.sleep(0.03)
                unclear.update(wired.about()["unclear"])
        assert not unclear and online(wired) == [1, 2]


@run_async
async def test_silence_in_between_speaks_against_a_second_lamp(tmp_path):
    """Two lamps with one address answer every time. A loose plug doesn't let everything through."""
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        plug, unclear = cycle(["broken", "silent"]), set()
        fake.lamp(2).fault = lambda frame: next(plug) if frame[2:4] == b"\x01\x20" else ""
        for _ in range(150):
            await asyncio.sleep(0.02)
            unclear.update(wired.about()["unclear"])
        assert not unclear


@run_async
async def test_a_loose_plug_shows_in_the_share_of_lost_messages(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        assert max(lost(wired).values()) < 10  # a slow computer may lose one, too
        wired.summary()
        plug = cycle(["", "", "broken", "", "silent"])
        fake.lamp(2).fault = lambda frame: next(plug)
        await soon(lambda: 35 <= lost(wired)[2] <= 45, 12)
        assert max(lost(wired)[1], lost(wired)[3]) < 10 and online(wired) == [1, 2, 3]
        said = wired.summary()
        asked, unanswered = re.match(r"(\d+) messages on the cable, (\d+) without an answer: ", said).groups()
        where = {(how, lamp): int(times) for times, how, lamp in re.findall(r"(\d+)x (unreadable|silent) at lamp (\d)", said)}
        assert int(asked) > int(unanswered) == sum(where.values())
        assert min(where["unreadable", "2"], where["silent", "2"]) >= 4 > sum(times for (_, lamp), times in where.items() if lamp != "2")

        fake.lamp(2).powered, fake.lamp(2).fault = False, lambda frame: ""
        await soon(lambda: online(wired) == [1, 3])
        fake.lamp(2).powered = True  # somebody has put the plug in again
        await soon(lambda: online(wired) == [1, 2, 3])
        assert lost(wired)[2] < 10
        wired.summary()
        await asyncio.sleep(0.3)
        await soon(lambda: re.fullmatch(r"\d+ messages on the cable, 0 without an answer", wired.summary() or ""))


@run_async
async def test_a_new_lamp_is_asked_again_soon_if_only_its_first_answer_arrives(tmp_path):
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        before, plug = len(fake.frames), iter(["", "silent"])
        fake.lamps.append(WiredLamp(40))
        fake.lamps[-1].fault = lambda frame: next(plug, "")
        await soon(lambda: online(wired) == [1, 2, 40], 5)
        asked = [frame[0] for frame in fake.frames[before:] if frame[2:4] == b"\x01\x00"]
        first = asked.index(40)
        assert 40 in asked[first + 1:first + 8] and len(set(asked[first + 1:first + 5])) > 1  # but others have their turn


@run_async
async def test_a_second_lamp_joins_with_an_address_that_is_taken(tmp_path):
    async with on_the_cable(tmp_path, lamps=2) as (fake, wired):
        show(wired, "level", 254)
        fake.lamps.append(WiredLamp(2))
        fake.lamps[-1].temperature = 20
        await soon(lambda: wired.about()["unclear"] == [2])


@run_async
async def test_a_lamp_with_unreadable_answers_doesnt_hold_up_the_others(tmp_path):
    async with on_the_cable(tmp_path, lamps=4) as (fake, wired):
        fake.lamp(1).unreadable = True
        show(wired, "level", 254)
        await soon(lambda: all(lamp.rgbw[0] == FULL for lamp in fake.lamps), 2)
        before = len(fake.frames)
        await asyncio.sleep(1.5)
        asked = Counter(frame[0] for frame in fake.frames[before:])
        assert all(asked[address] >= 4 for address in (2, 3, 4)), asked


@run_async
async def test_a_lamp_whose_answers_nobody_can_read_isnt_reached(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        fake.lamp(2).unreadable = True
        await soon(lambda: online(wired) == [1, 3])
        fake.lamp(2).unreadable = False
        await soon(lambda: online(wired) == [1, 2, 3])


@run_async
async def test_noise_isnt_taken_for_lamps(tmp_path, caplog):
    async with on_the_cable(tmp_path) as (fake, wired):
        assert not wired.about()["noisy"]
        fake.stray = bytes(range(0x90, 0xB0))
        for lamp in fake.lamps:
            lamp.unreadable = True
        await soon(lambda: wired.about()["noisy"] and online(wired) == [])
        await asyncio.sleep(1)
        assert caplog.text.count("or two lamps with this address") <= 3 and caplog.text.count("noise on the cable") == 1
        fake.stray = b""
        for lamp in fake.lamps:
            lamp.unreadable = False
        await soon(lambda: online(wired) == [1, 2, 3])
        await soon(lambda: not wired.about()["unclear"], 8)


@run_async
async def test_a_busy_cable_forgets_nobody(tmp_path):
    async with on_the_cable(tmp_path, lamps=20) as (fake, wired):  # with such quick checks they are as busy as 30
        show(wired, "level", 254, fade=60.0)
        fake.lamp(3).powered = False
        await soon(lambda: 3 not in online(wired), 10)
        fake.lamp(3).restart()
        await soon(lambda: 3 in online(wired), 10)
        before = len(fake.frames)
        await asyncio.sleep(3)
        asked = Counter(frame[0] for frame in fake.frames[before:])
        assert any(address > 20 for address in asked)  # looks for new lamps
        assert all(asked[address] for address in range(1, 21)), asked


# --- the adapter

@run_async
async def test_the_adapter_can_be_pulled_and_plugged_in_at_any_time(tmp_path):
    async with on_the_cable(tmp_path, plugged=False) as (fake, wired):
        await asyncio.sleep(0.2)
        assert wired.about()["adapter"] is None
        fake.plug_in()
        await soon(lambda: online(wired) == [1, 2, 3])
        fake.pull_out()
        await soon(lambda: online(wired) == [])
        assert wired.about()["adapter"] is None
        fake.plug_in()
        await soon(lambda: online(wired) == [1, 2, 3])


@run_async
async def test_an_adapter_that_hears_itself_works_too(tmp_path):
    async with on_the_cable(tmp_path, plugged=False) as (fake, wired):
        fake.echo = True
        fake.plug_in()
        await soon(lambda: online(wired) == [1, 2, 3])
        show(wired, "white", 254)
        await soon(lambda: all(lamp.rgbw[3] == FULL for lamp in fake.lamps))
        await asyncio.sleep(0.5)
        assert online(wired) == [1, 2, 3] and wired.about()["unclear"] == []


@run_async
async def test_an_adapter_that_hears_a_byte_too_many(tmp_path):
    async with on_the_cable(tmp_path, plugged=False) as (fake, wired):
        fake.stray = b"\0"
        fake.plug_in()
        await soon(lambda: online(wired) == [1, 2, 3] and wired.searched, 8)
        assert wired.about()["unclear"] == []
        fake.lamp(3).powered = False
        await soon(lambda: online(wired) == [1, 2])


# --- showing something

@run_async
async def test_a_colour_becomes_the_same_light_as_over_zigbee(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        show(wired, "level", 127)
        show(wired, "colour", ORANGE)
        await soon(lambda: fake.lamp(3).rgbw[0] == round(127 / 254 * FULL))
        await soon(lambda: all(lamp.rgbw == fake.lamp(3).rgbw for lamp in fake.lamps))
        red, green, blue, white = fake.lamp(3).rgbw
        assert abs(green / red - 0.1022) < 0.001 and blue == white == 0  # 0x5A as an amount of light


@run_async
async def test_a_fade_moves_in_small_steps_and_ends_exactly(tmp_path):
    async with on_the_cable(tmp_path, lamps=10) as (fake, wired):
        show(wired, "colour", "#FF0000")
        show(wired, "level", 254)
        await soon(lambda: all(lamp.rgbw == [FULL, 0, 0, 0] for lamp in fake.lamps))
        await asyncio.sleep(0.3)
        fake.frames.clear()
        seen = []
        show(wired, "level", 0, fade=1.0)
        while fake.lamp(7).rgbw[0]:
            seen.append(fake.lamp(7).rgbw[0])
            await asyncio.sleep(0.01)
        steps = sorted(set(seen), reverse=True)
        assert seen == sorted(seen, reverse=True)       # never back
        assert 10 <= len(steps) <= 18                   # about 15 per second
        assert max(a - b for a, b in zip(steps, steps[1:])) < 0.2 * FULL
        await soon(lambda: all(lamp.rgbw == [0, 0, 0, 0] for lamp in fake.lamps))
        to_all = [frame for frame in fake.frames if frame[0] == 0]
        assert 10 <= len(to_all) <= 18 and all(len(frame) == 49 for frame in to_all)  # one message for ten lamps


@run_async
async def test_a_lamp_that_nobody_can_hear_shows_colours_too(tmp_path):
    """It gets every message, only its answers don't arrive. Then it shows the same as the next lamp."""
    async with on_the_cable(tmp_path, ready=False) as (fake, wired):
        fake.lamp(2).unreadable = True
        await soon(lambda: online(wired) == [1, 3] and wired.searched)
        show(wired, "level", 254, 0.5)
        show(wired, "level", 100, 0.5, address=1)
        await soon(lambda: fake.lamp(3).rgbw[0] == FULL)
        assert fake.lamp(2).rgbw[0] > 0.8 * FULL > fake.lamp(1).rgbw[0]


@run_async
async def test_a_change_of_colour_passes_through_full_colours(tmp_path):
    async with on_the_cable(tmp_path, lamps=1) as (fake, wired):
        show(wired, "colour", "#FF0000")
        show(wired, "level", 254)
        await soon(lambda: fake.lamp(1).rgbw == [FULL, 0, 0, 0])
        show(wired, "colour", "#00FF00", fade=0.6)
        while fake.lamp(1).rgbw != [0, FULL, 0, 0]:
            assert max(fake.lamp(1).rgbw) == FULL  # like over Zigbee: the brightness stays
            await asyncio.sleep(0.01)


@run_async
async def test_a_single_lamp_is_set_without_touching_the_others(tmp_path):
    async with on_the_cable(tmp_path, lamps=4) as (fake, wired):
        for lamp in fake.lamps:
            lamp.rgbw = [100, 200, 300, 400]
        before = len(fake.frames)
        await soon(lambda: {frame[0] for frame in fake.frames[before:] if frame[1:4] == b"\x03\x01\x10"} == {1, 2, 3, 4})
        await asyncio.sleep(0.05)  # for the last answer
        show(wired, "white", 254, fade=0.3, address=2)
        await soon(lambda: fake.lamp(2).rgbw[3] == FULL)
        await asyncio.sleep(0.4)
        assert all(fake.lamp(n).rgbw == [100, 200, 300, 400] for n in (1, 3, 4))
        assert fake.lamp(2).rgbw[:3] == [100, 200, 300]  # its colour stays, too


@run_async
async def test_a_lamp_that_restarts_unnoticed_gets_its_colour_again(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        show(wired, "white", 254)
        await soon(lambda: fake.lamp(1).rgbw[3] == FULL)
        fake.lamp(1).restart()
        await soon(lambda: fake.lamp(1).rgbw[3] == FULL, 1.0)


@run_async
async def test_off_reaches_a_released_lamp_that_was_switched_on_a_moment_ago(tmp_path):
    async with on_the_cable(tmp_path, lamps=1) as (fake, wired):
        show(wired, "level", 0, final=True)
        await soon(lambda: not wired.holds_lamps())
        fake.lamp(1).rgbw = [FULL, 0, 0, 0]  # in Home Assistant, and nobody has asked the lamp since
        show(wired, "level", 0, final=True)
        await soon(lambda: fake.lamp(1).rgbw == [0, 0, 0, 0])


@run_async
async def test_off_doesnt_wait_for_the_end_of_a_long_fade(tmp_path):
    async with on_the_cable(tmp_path, lamps=1) as (fake, wired):
        show(wired, "level", 254)
        show(wired, "colour", "#0000FF", fade=30.0)
        await soon(lambda: fake.lamp(1).rgbw[2])
        show(wired, "level", 0, fade=0.2, final=True)
        await soon(lambda: fake.lamp(1).rgbw == [0, 0, 0, 0] and not wired.holds_lamps())


@run_async
async def test_a_released_lamp_belongs_to_home_assistant(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        show(wired, "white", 254, final=True)  # like in the mode OFF
        await soon(lambda: all(lamp.rgbw[3] == FULL for lamp in fake.lamps))
        await asyncio.sleep(0.4)
        for lamp in fake.lamps:
            lamp.rgbw = [1, 2, 3, 4]  # somebody uses Home Assistant
        await asyncio.sleep(0.6)
        assert all(lamp.rgbw == [1, 2, 3, 4] for lamp in fake.lamps)


@run_async
async def test_after_letting_go_nothing_is_changed_any_more(tmp_path):
    async with on_the_cable(tmp_path) as (fake, wired):
        show(wired, "colour", "#0000FF")
        show(wired, "level", 254, fade=5.0)
        await soon(lambda: fake.lamp(1).rgbw[2] > 0)
        wired.let_go()
        await asyncio.sleep(0.1)
        fake.frames.clear()
        await asyncio.sleep(0.5)
        assert fake.frames and all(frame[1] == 3 for frame in fake.frames)  # only questions
        assert online(wired) == [1, 2, 3]
