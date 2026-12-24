"""The panel controls the lamps over Zigbee or over the RS485 cable."""

import asyncio
import json

import pytest

from dev.fake_cable import ADAPTER, FakeCable
from dev.fake_ha import NOISE
from panel import way
from tests.helpers import QUARTER, Clock, both_ways, fake_home, run_async, running_panel, soon

FULL = 65535
pytestmark = pytest.mark.usefixtures("quick_cable", "quick_way")


def used(home):
    return home.panel._way.active


def glows(cable):
    return all(sum(lamp.rgbw[:3]) for lamp in cable.lamps)


@run_async
async def test_the_cable_takes_over_and_the_mode_goes_on(tmp_path):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="rainbow")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        cable.plug_in()
        await soon(lambda: used(home) == "cable")
        await soon(lambda: glows(cable))
        await soon(lambda: len({tuple(lamp.rgbw) for lamp in cable.lamps}) == 3)  # neighbours differ in RAINBOW
        await asyncio.sleep(0.5)
        fake.calls.clear()
        before = [list(lamp.rgbw) for lamp in cable.lamps]
        await asyncio.sleep(1.5)
        assert not [call for call in fake.calls if call[0].startswith("zha.")]  # Zigbee stays quiet
        assert before != [lamp.rgbw for lamp in cable.lamps]
        assert (page.state["online"], page.state["total"], page.state["mode"]) == (3, 3, "rainbow")


@run_async
async def test_without_home_assistant_the_cable_is_enough(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: not home.panel._ha.connected)
        await page.send("mode", id="putzlicht")
        some = round(25 / 254 * FULL)  # the colours help the white LEDs a little
        await soon(lambda: all(lamp.rgbw == [some, some, some, FULL] for lamp in cable.lamps))
        assert page.state["status"] == "ok"


@run_async
async def test_after_a_power_cut_the_cable_works_before_home_assistant_does(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):  # this time it learns which port the stick has
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: used(home) == "cable" and glows(cable))
    again = FakeCable(tmp_path / "dev", 3)
    again.plug_in()
    try:
        async with fake_home(3) as fake:
            fake.down = True
            async with running_panel(fake, tmp_path, cable=again, ready=False) as home:
                await soon(lambda: glows(again))
                assert home.panel.state()["status"] == "ok" and home.panel.state()["mode"] == "solid"
    finally:
        again.close()


@run_async
async def test_no_port_is_opened_before_zha_has_named_its_own(tmp_path):
    cable = FakeCable(tmp_path / "dev", 3)
    cable.plug_in()
    try:
        async with fake_home(3) as fake:
            fake.zha_ready = False
            async with running_panel(fake, tmp_path, cable=cable, ready=False) as home:
                await asyncio.sleep(0.6)
                assert not cable.frames and home.panel.state()["status"] == "starting"
                fake.zha_ready = True
                await soon(lambda: used(home) == "cable")
        assert not cable.stick_touched
    finally:
        cable.close()


@run_async
async def test_a_port_that_is_only_a_number_has_to_be_named_again_after_a_start(tmp_path):
    """After a power cut, ttyUSB0 may be the adapter and ttyUSB1 the stick."""
    (tmp_path / "state.json").write_text(json.dumps({"stick": "/dev/ttyUSB0"}))
    cable = FakeCable(tmp_path / "dev", 3)
    cable.plug_in()
    try:
        async with fake_home(3) as fake:
            fake.zha_ready = False
            async with running_panel(fake, tmp_path, cable=cable, ready=False) as home:
                await asyncio.sleep(0.6)
                assert not cable.frames
                fake.zha_ready = True
                await soon(lambda: used(home) == "cable")
    finally:
        cable.close()


@run_async
async def test_a_port_that_turns_out_to_be_the_stick_is_left_at_once(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        fake.stick = str(cable.names / ADAPTER)  # somebody has replaced the stick
        await soon(lambda: home.panel._cable.about()["adapter"] is None)
        cable.frames.clear()
        await asyncio.sleep(0.5)
        assert not cable.frames and used(home) == "zigbee"


@run_async
async def test_zigbee_takes_over_when_the_adapter_is_pulled(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: used(home) == "cable" and glows(cable))
        fake.calls.clear()
        cable.pull_out()
        await soon(lambda: used(home) == "zigbee")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        assert page.state["total"] == 3 and page.state["status"] == "ok"


@run_async
async def test_zigbee_takes_over_when_the_cable_only_carries_noise(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: home.panel._way.active == "cable")
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: all(any(lamp.rgbw) for lamp in cable.lamps))
        for lamp in cable.lamps:
            lamp.unreadable = True
        await soon(lambda: home.panel._way.active == "zigbee")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))


@run_async
async def test_a_cable_with_fewer_lamps_is_left_alone(tmp_path):
    async with both_ways(tmp_path, zigbee=4, wired=3) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        await soon(lambda: home.panel._cable.searched)
        await asyncio.sleep(1.0)
        assert used(home) == "zigbee" and page.state["total"] == 4
        assert cable.frames and all(frame[1] == 3 for frame in cable.frames)  # only questions


@run_async
async def test_the_admin_decides(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: used(home) == "cable" and glows(cable))
        await page.send("way", way="zigbee")  # still locked
        await asyncio.sleep(0.2)
        assert used(home) == "cable"
        await page.solve(home)
        await page.send("way", way="nonsense")
        await page.send("way", way="zigbee")
        await soon(lambda: used(home) == "zigbee" and all(lamp.level for lamp in fake.lamps))
        about = page.admin["cable"]
        assert (about["wanted"], about["active"], about["over_zigbee"], about["on_cable"]) == ("zigbee", "zigbee", 3, 3)
        await page.send("way", way="cable")
        await soon(lambda: used(home) == "cable")


@run_async
async def test_after_every_tap_all_lamps_of_the_new_way_follow_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(way, "PATIENCE", 60)  # so only the tap can bring the change
    async with both_ways(tmp_path, zigbee=9, wired=1) as (fake, cable, home):
        page = await home.page()
        await page.solve(home)
        await page.send("mode", id="citizens")
        await soon(lambda: home.panel._cable.searched and page.state["online"] == 9)
        for wanted, active in (("cable", "cable"), ("auto", "zigbee"), ("cable", "cable"), ("zigbee", "zigbee"),
                               ("cable", "cable"), ("auto", "zigbee"), ("zigbee", "zigbee"), ("auto", "zigbee")):
            changes = used(home) != active
            if changes:  # nobody may rely on what a lamp was told before
                cable.lamps[0].rgbw = [0, 0, 0, 0]
                for lamp in fake.lamps:
                    lamp.level, lamp.xy = 0, None
            await page.send("way", way=wanted)
            await soon(lambda: page.admin["cable"]["wanted"] == wanted and used(home) == active)
            if active == "cable":
                await soon(lambda: glows(cable), 3)
                assert not any(lamp.level for lamp in fake.lamps)
            else:
                if changes:
                    await asyncio.sleep(0.05)  # for a message that was on its way
                    cable.lamps[0].rgbw = [0, 0, 0, 0]
                await soon(lambda: all(lamp.level and lamp.xy for lamp in fake.lamps), 3)
                assert not changes or not any(cable.lamps[0].rgbw)
            await soon(lambda: page.state["online"] == (1 if active == "cable" else 9))


@run_async
async def test_choosing_a_cable_that_isnt_there_harms_nobody(tmp_path):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home):
        page = await home.page()
        await page.solve(home)
        await page.send("way", way="cable")
        await soon(lambda: page.admin["cable"]["wanted"] == "cable")
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        assert page.state["status"] == "ok" and used(home) == "zigbee"
        cable.plug_in()
        await soon(lambda: used(home) == "cable" and glows(cable))
        cable.pull_out()
        await soon(lambda: used(home) == "zigbee" and page.state["online"] == 3)


@run_async
async def test_the_choice_survives_a_restart(tmp_path):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home):
        page = await home.page()
        await page.solve(home)
        await page.send("way", way="cable")
        await soon(lambda: page.admin["cable"]["wanted"] == "cable")
        await asyncio.sleep(0.2)
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        assert home.panel._way.wanted == "cable"


@run_async
async def test_the_cable_isnt_used_before_all_its_lamps_are_found(tmp_path):
    (tmp_path / "state.json").write_text('{"mode": "solid", "way": "cable"}')
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        assert home.panel._cable.searched  # else the search would share the cable with the show
        await soon(lambda: glows(cable))


@run_async
async def test_off_switches_off_what_zigbee_couldnt_reach(tmp_path):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home):
        page = await home.page()
        for lamp in cable.lamps:
            lamp.rgbw = [FULL, 0, 0, 0]
        await soon(lambda: home.panel._stick is not None)
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: page.state["status"] == "starting")
        await page.send("mode", id="off")
        cable.plug_in()
        await soon(lambda: used(home) == "cable")
        await soon(lambda: all(lamp.rgbw == [0, 0, 0, 0] for lamp in cable.lamps))


@run_async
async def test_off_over_the_cable_later_reaches_the_lamps_without_one(tmp_path):
    async with both_ways(tmp_path, zigbee=4, wired=2) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: used(home) == "cable" and glows(cable))
        await page.send("mode", id="off")
        await soon(home.panel._planner.all_off)
        assert all(lamp.level for lamp in fake.lamps)
        fake.down = False
        await soon(lambda: used(home) == "zigbee")
        await soon(lambda: not any(lamp.level for lamp in fake.lamps))


@run_async
async def test_off_isnt_forgotten_if_the_panel_restarts_while_the_lamps_fade(tmp_path):
    cable = FakeCable(tmp_path / "dev", 2)
    cable.plug_in()
    try:
        async with fake_home(2) as fake:
            async with running_panel(fake, tmp_path, cable=cable) as home:
                page = await home.page()
                await page.send("mode", id="solid")
                await soon(lambda: used(home) == "cable" and all(max(lamp.rgbw) > FULL / 2 for lamp in cable.lamps))
                await page.send("mode", id="off")
                await soon(home.panel._planner.all_off)
                await asyncio.sleep(0.2)
            assert glows(cable)
            fake.calls.clear()
            async with running_panel(fake, tmp_path, cable=cable):
                await soon(lambda: any(name.startswith("zha.") for name, _ in fake.calls))  # OFF again, over Zigbee at first
    finally:
        cable.close()


@run_async
async def test_lamps_that_home_assistant_uses_in_off_stay_as_they_are(tmp_path):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        await page.send("mode", id="off")
        await soon(lambda: not any(lamp.level for lamp in fake.lamps), 8)
        for lamp in cable.lamps:
            lamp.rgbw = [0, 500, 0, 0]
        cable.plug_in()
        await soon(lambda: used(home) == "cable")
        await asyncio.sleep(1.0)
        assert all(lamp.rgbw == [0, 500, 0, 0] for lamp in cable.lamps)


@run_async
async def test_single_lamps_by_hand_over_the_cable(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        await page.solve(home)
        await soon(lambda: [lamp["name"] for lamp in page.admin["lamps"]] == ["Lamp 1", "Lamp 2", "Lamp 3"])
        await page.send("manual", lamps="cable-2", white=100)
        await soon(lambda: cable.lamp(2).rgbw[3] == FULL)
        await asyncio.sleep(0.5)
        assert cable.lamp(1).rgbw == cable.lamp(3).rgbw == [0, 0, 0, 0]


@run_async
async def test_the_admin_sees_every_lamp_once_and_by_the_same_name(tmp_path):
    async with both_ways(tmp_path, zigbee=4, wired=2, plugged=False) as (fake, cable, home):
        fake.lamps[1].name, fake.lamps[2].name = "BAR2", "BAR3"
        page = await home.page()
        await page.solve(home)
        await soon(lambda: [(l["name"], l["wired"]) for l in page.admin["everyone"]] == [
            ("BAR2", False), ("BAR3", False), ("Lamp 1", False), ("Lamp 4", False)])
        assert not any(node["kind"] == "cable" for node in page.admin["mesh"]["nodes"])
        cable.plug_in()
        await soon(lambda: [(l["name"], l["wired"]) for l in page.admin["everyone"]] == [
            ("BAR2", True), ("BAR3", False), ("Lamp 1", True), ("Lamp 4", False)])
        wires = [link["b"] for link in page.admin["mesh"]["links"] if link["a"] == "cable"]
        assert sorted(wires) == sorted(lamp.ieee for lamp in fake.lamps[:2])
        await page.send("way", way="cable")
        await soon(lambda: used(home) == "cable" and [lamp["name"] for lamp in page.admin["lamps"]] == ["Lamp 1", "BAR2"])


@run_async
async def test_by_hand_right_after_off_leaves_the_other_lamps_to_home_assistant(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        await page.solve(home)
        await page.send("mode", id="solid")
        await soon(lambda: glows(cable))
        await asyncio.sleep(1.0)  # the next mode starts a second later at the earliest
        await page.send("mode", id="off")
        await asyncio.sleep(0.3)  # they are still fading
        await page.send("manual", lamps="cable-1", white=100)
        await soon(lambda: cable.lamp(1).rgbw[3] == FULL and not any(cable.lamp(2).rgbw + cable.lamp(3).rgbw))
        await asyncio.sleep(0.5)
        cable.lamp(2).rgbw = [0, FULL, 0, 0]  # switched on in Home Assistant
        await asyncio.sleep(1.0)
        assert cable.lamp(2).rgbw == [0, FULL, 0, 0]


@run_async
async def test_off_after_everything_was_switched_off_by_hand(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        await page.solve(home)
        await page.send("manual", lamps="all", level=100)
        await soon(lambda: glows(cable))
        await page.send("manual", lamps="all", on=False)
        await soon(lambda: not any(any(lamp.rgbw) for lamp in cable.lamps))
        await page.send("mode", id="off")
        await soon(home.panel._planner.all_off)
        await asyncio.sleep(0.5)
        cable.lamp(2).rgbw = [0, FULL, 0, 0]
        await asyncio.sleep(1.0)
        assert cable.lamp(2).rgbw == [0, FULL, 0, 0]


@run_async
async def test_what_was_set_by_hand_doesnt_come_back_with_the_old_way(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        await page.solve(home)
        await page.send("manual", lamps="all", colour="#0000FF", level=100)
        await soon(lambda: all(lamp.rgbw[2] == FULL for lamp in cable.lamps))
        await page.send("way", way="zigbee")
        await soon(lambda: used(home) == "zigbee")
        await asyncio.sleep(0.5)
        assert not any(call[0].startswith("zha.") and "group" not in call[0] for call in fake.calls)  # they stay blue
        await page.send("manual", lamps="all", colour="#FF0000", level=100)
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        for lamp in cable.lamps:
            lamp.rgbw = [FULL, 0, 0, 0]  # in reality it is the same lamp
        await page.send("way", way="cable")
        await soon(lambda: used(home) == "cable")
        await asyncio.sleep(1.0)
        assert all(lamp.rgbw == [FULL, 0, 0, 0] for lamp in cable.lamps)


@run_async
async def test_a_lamp_update_over_zigbee_doesnt_stop_the_cable(tmp_path, caplog):
    caplog.set_level("INFO", logger="panel.app")
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        fake.set_update(fake.lamps[0].ieee, 30)
        await asyncio.sleep(0.3)
        assert page.state["status"] == "ok"
        await page.send("mode", id="putzlicht")
        await soon(lambda: all(lamp.rgbw[3] == FULL for lamp in cable.lamps))
        assert "a Zigbee device is being updated" in caplog.messages


@run_async
async def test_a_lamp_lost_during_an_update_doesnt_stop_the_cable(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        await soon(lambda: used(home) == "cable")
        page = await home.page()
        fake.set_update(fake.lamps[0].ieee, 30)  # Zigbee's count stands still from now on
        cable.lamp(2).powered = False
        await soon(lambda: page.state["online"] == 2)
        await asyncio.sleep(1.5)
        assert used(home) == "cable" and page.state["status"] == "ok"
        fake.set_update(fake.lamps[0].ieee, None)
        await soon(lambda: used(home) == "zigbee")  # now it counts again, and reaches one lamp more


@run_async
async def test_a_lamp_without_power_leaves_the_count_and_comes_back(tmp_path):
    async with both_ways(tmp_path) as (fake, cable, home):
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: used(home) == "cable" and glows(cable))
        cable.lamp(2).powered = False
        await soon(lambda: page.state["online"] == 2)
        cable.lamp(2).restart()
        await soon(lambda: page.state["online"] == 3 and glows(cable))


# --- noise

@run_async
async def test_a_scan_shows_the_noise_and_holds_the_modes_still(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        fake.noise_delay = 1.0
        page = await home.page()
        await page.send("mode", id="blinkenlights")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))
        await page.send("noise")  # still locked
        await page.solve(home)
        await soon(lambda: page.admin["radio"]["channel"] == 15)
        assert page.admin["radio"]["noise"] is None and fake.noise_scans == 0
        await page.send("noise")
        await soon(lambda: fake.deaf)
        assert page.admin["radio"]["scanning"]
        fake.calls.clear()
        await soon(lambda: not fake.deaf)
        assert not fake.calls  # nobody would have heard them
        await soon(lambda: page.admin["radio"]["noise"] == fake.noise)
        assert page.admin["radio"]["verdict"] == "quiet" and page.admin["radio"]["wait"] > 25
        await soon(lambda: fake.calls)
        await page.send("noise")
        await asyncio.sleep(0.2)
        assert fake.noise_scans == 1  # too early
        assert "a-secret" not in str(page.got)


@run_async
async def test_nothing_else_uses_the_stick_during_a_scan(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        fake.noise_delay = 1.5
        fake.lamps[2].available = False
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.state["online"] == 2)
        await page.send("noise")
        await soon(lambda: fake.deaf)
        scans = fake.scans
        fake.lamps[2].in_group.clear()
        fake.lamps[2].available = True  # when it comes back, it is put into the groups again
        await page.send("scan")
        await soon(lambda: page.state["online"] == 3)
        await asyncio.sleep(0.3)
        assert fake.deaf and not fake.lamps[2].in_group and fake.scans == scans
        await soon(lambda: fake.lamps[2].in_group)
        assert not fake.deaf


@run_async
async def test_a_failed_scan_is_told_and_the_modes_go_on(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        fake.supervisor_works = False
        await page.send("noise")
        await soon(lambda: page.admin["radio"]["failed"])
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))


@pytest.mark.parametrize("answer", [None, [float("nan")] * 16])
@run_async
async def test_an_odd_answer_to_a_scan_doesnt_stop_the_panel(tmp_path, answer):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        fake.noise = answer  # nobody knows what the next version of Home Assistant answers
        await page.send("noise")
        await soon(lambda: page.admin["radio"]["failed"])
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level for lamp in fake.lamps))


@run_async
async def test_no_scan_during_a_lamp_update(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        fake.set_update(fake.lamps[0].ieee, 30)
        await soon(lambda: page.state["status"] == "update")
        await page.send("noise")
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 0


def logged(tmp_path):
    """The scans in the file, without their times."""
    lines = (tmp_path / "noise.csv").read_text().splitlines()[1:] if (tmp_path / "noise.csv").exists() else []
    return [list(map(int, line.split(",")[2:])) for line in lines]


@run_async
async def test_the_noise_is_written_down_every_quarter_of_an_hour(tmp_path, no_network_scans):
    clock = Clock()
    async with fake_home(3) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 0  # first the lamps
        clock.ahead += 61
        await soon(lambda: len(logged(tmp_path)) == 1)
        clock.ahead += 700
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 1
        fake.noise = [7] * 16
        clock.ahead += 200
        await soon(lambda: len(logged(tmp_path)) == 2)
        assert logged(tmp_path) == [NOISE, [7] * 16]
    async with fake_home(3) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        clock.ahead += 61
        await asyncio.sleep(0.4)
        assert fake.noise_scans == 0  # the one from before the restart counts
        clock.ahead += 900
        await soon(lambda: len(logged(tmp_path)) == 3)
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.admin["radio"]["scans"] == 3)


@run_async
async def test_a_scan_waits_until_nobody_touches_the_panel_but_not_forever(tmp_path, no_network_scans):
    clock = Clock()
    async with fake_home(3) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        clock.ahead += 61
        await page.send("mode", id="solid")
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 0  # a mode that starts five seconds late would look broken
        await page.send("ping")       # this isn't a finger
        clock.ahead += 31
        await soon(lambda: len(logged(tmp_path)) == 1)
        clock.ahead += 900 - 92
        for _ in range(6):
            await page.send("touch")
            await asyncio.sleep(0.05)
        assert fake.noise_scans == 1
        clock.ahead += 600
        await page.send("touch")
        await soon(lambda: len(logged(tmp_path)) == 2)  # on a busy evening


@run_async
async def test_a_stick_that_cant_measure_isnt_asked_again_and_again(tmp_path, no_network_scans):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        fake.noise = [-0.4] * 16  # the pretend stick adds 0.4
        clock.ahead += 61
        await soon(lambda: fake.noise_scans == 1)
        for _ in range(4):
            clock.ahead += 60
            await asyncio.sleep(0.1)
        assert fake.noise_scans == 1 and logged(tmp_path) == []


@run_async
async def test_no_scan_while_zha_asks_the_lamps_who_hears_whom(tmp_path):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        clock.ahead += 58
        await soon(lambda: home.panel.state()["online"] == 1)  # heard again after this leap in time
        home.panel.scan_mesh()
        clock.ahead += 40
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 0
        clock.ahead += 21
        await soon(lambda: fake.noise_scans == 1)


@run_async
async def test_the_admin_has_to_wait_too_while_zha_asks_the_lamps(tmp_path):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        home.panel._first_scan_at = float("inf")  # none by itself
        page = await home.page()
        await page.solve(home)
        await page.send("scan")
        await soon(lambda: fake.scans == 1 and 50 < page.admin["radio"]["wait"] <= 60)
        await page.send("noise")
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 0
        clock.ahead += 61
        await soon(lambda: page.admin["radio"]["wait"] == 0)
        assert fake.noise_scans == 0
        await page.send("noise")
        await soon(lambda: fake.noise_scans == 1)


@run_async
async def test_the_noise_waits_longer_if_zha_has_to_wait_for_missing_lamps(tmp_path):
    clock = Clock()
    async with fake_home(2) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        fake.lamps[1].available = False
        await soon(lambda: home.panel.state()["online"] == 1)
        clock.ahead += 58
        await soon(lambda: home.panel.state()["online"] == 1)  # heard again after this leap in time
        home.panel.scan_mesh()
        clock.ahead += 75
        await asyncio.sleep(0.3)
        assert fake.noise_scans == 0
        clock.ahead += 6
        await soon(lambda: fake.noise_scans == 1)


@run_async
async def test_the_noise_over_time_is_only_for_the_admin(tmp_path):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        clock.ahead += 61
        await soon(lambda: logged(tmp_path))
        page = await home.page()
        await page.send("noise_log", days=1)
        await asyncio.sleep(0.2)
        assert "noise_log" not in page.last
        await page.solve(home)
        for days in (2, "1", None):
            await page.send("noise_log", days=days)
        await page.send("noise_log", days=7)
        await soon(lambda: "noise_log" in page.last)
        assert page.count("noise_log") == 1 and page.last["noise_log"]["days"] == 7
        assert page.last["noise_log"]["columns"][-1] == NOISE and len(page.last["noise_log"]["columns"]) == 168


@run_async
async def test_a_lamp_that_was_never_there_hasnt_dropped_out(tmp_path):
    clock = Clock()
    async with fake_home(2) as fake:
        fake.lamps[1].powered = False  # ZHA doesn't know that yet
        async with running_panel(fake, tmp_path, clock=clock) as home:
            page = await home.page()
            await page.solve(home)
            for _ in range(8):
                clock.ahead += 9
                await asyncio.sleep(0.3)
            await page.solve(home)
            await soon(lambda: [lamp["online"] for lamp in page.admin["radio"]["lamps"]] == [True, False])
            assert [lamp["dropouts"] for lamp in page.admin["radio"]["lamps"]] == [0, 0]
            fake.lamps[0].powered = False
            for _ in range(8):
                clock.ahead += 9
                await asyncio.sleep(0.3)
            await page.solve(home)
            await soon(lambda: [lamp["dropouts"] for lamp in page.admin["radio"]["lamps"]] == [1, 0])


@run_async
async def test_signal_dropouts_and_failed_updates_of_each_lamp(tmp_path):
    clock = Clock()
    async with fake_home(2) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await page.solve(home)
        await soon(lambda: home.panel._lamps.has_spoken(fake.lamps[1].ieee))
        fake.lamps[1].available = False
        await soon(lambda: page.state["online"] == 1)
        fake.lamps[1].available = True
        await soon(lambda: page.state["online"] == 2)
        fake.set_update(fake.lamps[0].ieee, 50)
        await soon(lambda: page.state["status"] == "update")
        fake.set_update(fake.lamps[0].ieee, None)
        await soon(lambda: page.state["status"] == "ok")
        clock.ahead += 601
        await page.solve(home)
        await soon(lambda: page.admin["radio"]["lamps"][0]["failed_updates"] == 1)
        first, second = page.admin["radio"]["lamps"]
        assert (first["name"], first["rssi"], first["lqi"]) == ("Lamp 1", fake.lamps[0].rssi, fake.lamps[0].lqi)
        assert second["dropouts"] >= 1 and second["failed_updates"] == 0
