"""What the panel writes down about every lamp, and what the page of a lamp gets to see of it."""

import asyncio
import csv
import json

from dev.fake_cable import STICK
from panel.lamps import each_once

from .helpers import QUARTER, Clock, both_ways, fake_home, run_async, running_panel, soon


def written(folder, name, *columns):
    """Some columns of one of the files."""
    path = folder / name
    return [tuple(row[column] for column in columns) for row in csv.DictReader(path.open())] if path.exists() else []


async def ask(page, lamp, hours=24):
    page.last.pop("lamp", None)
    await page.send("lamp", id=lamp, hours=hours)
    await soon(lambda: "lamp" in page.last)
    return page.last["lamp"]


def about(page, name):
    return next(lamp for lamp in page.admin["everyone"] if lamp["name"] == name)


@run_async
async def test_the_page_of_a_lamp_gets_its_values_and_its_log(tmp_path):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home:
        page, lamp = await home.page(), fake.lamps[1]
        await page.solve(home)
        await soon(lambda: home.panel._diary.events(lamp.ieee, home.panel.wall()))
        await soon(lambda: home.panel._diary.history(lamp.ieee, 1, home.panel.wall())["quality"][-1])
        for hours, columns in ((1, 360), (24, 288), (168, 168)):
            got = await ask(page, lamp.ieee, hours)
            assert (got["id"], got["hours"]) == (lamp.ieee, hours)
            assert {len(got[key]) for key in ("labels", "online", "quality", "temperature", "supply")} == {columns}
            assert (got["online"][-1], got["quality"][-1], got["temperature"][-1], got["supply"][-1]) == (1, lamp.lqi, lamp.temperature, None)
            assert [entry["what"] for entry in got["log"]] == ["panel started"]


@run_async
async def test_only_the_admin_gets_it(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        page, lamp = await home.page(), fake.lamps[0].ieee
        await page.send("lamp", id=lamp, hours=24)
        await asyncio.sleep(0.2)
        assert "lamp" not in page.last
        await page.solve(home)
        for wrong in ({"id": lamp, "hours": 2}, {"id": lamp, "hours": "24"}, {"id": lamp, "hours": True}, {"id": lamp},
                      {"id": "nobody", "hours": 24}, {"id": None, "hours": 24}, {"id": [lamp], "hours": 24}, {"hours": 24}):
            await page.send("lamp", **wrong)
        await asyncio.sleep(0.2)
        assert "lamp" not in page.last
        assert (await ask(page, lamp))["id"] == lamp


@run_async
async def test_home_assistant_knows_the_temperatures_from_before(tmp_path):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page, lamp = await home.page(), fake.lamps[0]
        await page.solve(home)
        day = (await ask(page, lamp.ieee))["temperature"]
        assert None not in day[:-1]
        assert day[100] == round(lamp.warmth(QUARTER - 187 * 300), 1)  # 187 columns before the one that is now
        week = (await ask(page, lamp.ieee, 168))["temperature"]
        assert None not in week[:-1] and week[0] == round(lamp.warmth(QUARTER // 3600 * 3600 - 167 * 3600), 1)
        for hours in (1, 24, 168, 1):
            await ask(page, lamp.ieee, hours)
        assert fake.asked_for_statistics == 2  # not every time
        clock.ahead += 301
        await page.solve(home)
        await ask(page, lamp.ieee)
        assert fake.asked_for_statistics == 3


@run_async
async def test_without_home_assistants_help_there_are_only_the_own_values(tmp_path, caplog):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        fake.statistics_work = False
        page, lamp = await home.page(), fake.lamps[0]
        await page.solve(home)
        await soon(lambda: home.panel._diary.history(lamp.ieee, 1, home.panel.wall())["quality"][-1])
        got = await ask(page, lamp.ieee)
        assert [value for value in got["temperature"] if value is not None] == [lamp.temperature]
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: page.state["status"] == "starting")
        assert (await ask(page, lamp.ieee, 168))["quality"][-1] == lamp.lqi
        assert "Traceback" not in caplog.text


@run_async
async def test_everything_is_written_down_and_survives_a_restart(tmp_path):
    clock = Clock()
    async with fake_home(2) as fake:
        async with running_panel(fake, tmp_path, clock=clock) as home:
            lamp = fake.lamps[0]
            await soon(lambda: home.panel._lamps.has_spoken(lamp.ieee))
            await asyncio.sleep(0.3)
            clock.ahead += 300
            await soon(lambda: written(tmp_path, "lamps.csv", "lamp"))
            assert (f"{QUARTER}", lamp.ieee, "Lamp 1", "100", f"{lamp.lqi}", f"{lamp.temperature:.1f}", "") in written(
                tmp_path, "lamps.csv", "unix_time", "id", "lamp", "connected", "link_quality", "temperature", "supply")
            await soon(lambda: home.panel._diary.history(lamp.ieee, 1, clock.wall())["online"][-1] is not None)
        rows = written(tmp_path, "lamps.csv", "unix_time", "lamp")
        assert (f"{QUARTER + 300}", "Lamp 2") in rows  # also the minutes before it stops
        async with running_panel(fake, tmp_path, clock=clock) as home:
            page = await home.page()
            await page.solve(home)
            await soon(lambda: written(tmp_path, "events.csv", "event").count(("panel started",)) == 4)
            got = await ask(page, lamp.ieee)
            assert got["online"][-2] == 1
            assert got["log"][0]["what"] == got["log"][-1]["what"] == "panel started"


@run_async
async def test_what_happens_over_zigbee_is_in_the_log(tmp_path):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home:
        lamp, other = fake.lamps

        def log():
            return [what for name, what in written(tmp_path, "events.csv", "lamp", "event") if name == "Lamp 1"]
        await soon(lambda: home.panel._lamps.has_spoken(lamp.ieee) and log() == ["panel started"])
        await asyncio.sleep(0.2)
        lamp.available = False
        await soon(lambda: log()[1:] == ["lost over Zigbee"])
        lamp.available = True
        await soon(lambda: log()[2:] == ["back over Zigbee"])
        lamp.hop = other
        await soon(lambda: log()[3:] == ["route: Lamp 2"])
        fake.set_update(lamp.ieee, 5)
        await soon(lambda: log()[4:] == ["update started"])
        lamp.firmware = 10
        fake.set_update(lamp.ieee, None)
        await soon(lambda: log()[5:] == ["firmware 10, was 9"])


@run_async
async def test_a_lamp_on_the_cable_has_more_to_tell(tmp_path, quick_cable, quick_way):
    async with both_ways(tmp_path, zigbee=2, wired=2) as (fake, cable, home):
        page, lamp = await home.page(), fake.lamps[0]
        await page.solve(home)
        await soon(lambda: about(page, "Lamp 1")["wired"] and about(page, "Lamp 1")["volts"])
        shown = about(page, "Lamp 1")
        assert (shown["zigbee"], shown["address"], shown["firmware"], shown["volts"], shown["lowest"]) == (True, 1, 11, 11.9, 11.9)
        assert 0 < shown["running"] < 60 and shown["stops"] == [] and shown["lqi"] == lamp.lqi
        assert (shown["dropouts"], shown["failed_updates"], shown["updating"]) == (0, 0, False)
        cable.lamp(1).volts = 11.1
        await soon(lambda: home.panel._diary.history(lamp.ieee, 1, home.panel.wall())["supply"][-1] == 11.1)
        got = await ask(page, lamp.ieee, 1)
        assert "supply down to 11.1 V" in [entry["what"] for entry in got["log"]]


@run_async
async def test_wired_lamps_wait_for_zha_to_tell_who_they_are(tmp_path, quick_cable, quick_way):
    clock = Clock()
    # The panel has started before, so it knows which port isn't its business.
    (tmp_path / "state.json").write_text(json.dumps({"stick": str(tmp_path / "dev" / "by-id" / STICK)}))
    async with both_ways(tmp_path, zigbee=2, wired=2, clock=clock, ready=False) as (fake, cable, home):
        fake.zha_ready = False
        await soon(lambda: home.panel.state()["status"] == "ok")
        await asyncio.sleep(0.3)
        assert written(tmp_path, "events.csv", "id") == []
        clock.ahead += 61  # maybe there is no Zigbee at all
        await soon(lambda: ("cable-2", "panel started") in written(tmp_path, "events.csv", "id", "event"))


@run_async
async def test_nothing_is_said_about_lamps_while_home_assistant_is_away(tmp_path):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        await soon(lambda: home.panel._lamps.has_spoken(fake.lamps[0].ieee))
        await asyncio.sleep(0.3)
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: home.panel.state()["status"] == "starting")
        clock.ahead += 3600
        await asyncio.sleep(0.3)
        fake.down = False
        await soon(lambda: home.panel.state()["status"] == "ok")
        await asyncio.sleep(0.3)
        assert written(tmp_path, "events.csv", "event") == [("panel started",)]
        assert set(home.panel._diary.history(fake.lamps[0].ieee, 1, home.panel.wall())["online"]) == {None, 1}


@run_async
async def test_the_ways_to_the_lamps_are_logged_when_they_change(tmp_path, caplog):
    caplog.set_level("INFO")
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home:
        await soon(lambda: "ways from the stick: Lamp 1 direct, Lamp 2 direct" in caplog.text)
        await asyncio.sleep(0.3)
        assert caplog.text.count("ways from the stick") == 1
        fake.lamps[1].hop = fake.lamps[0]
        await soon(lambda: "ways from the stick: Lamp 1 direct, Lamp 2 through Lamp 1" in caplog.text)


@run_async
async def test_scans_of_the_noise_stay_in_their_file(tmp_path):
    (tmp_path / "noise.csv").write_text(f"time,unix_time\nx,{QUARTER - 900},{','.join(['9'] * 16)}\n")  # from version 0.3
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        assert home.panel._radio.scans == [(QUARTER - 900, [9] * 16)]


def test_each_once_has_everything_that_the_diary_reads():
    from panel.lamps import Lamp
    [lamp] = each_once([Lamp("a", "BAR1", True, 1.0, 200, None, 30.0)], {}, {})
    assert {"id", "name", "online", "zigbee", "wired", "lqi", "temperature", "volts", "lowest", "firmware", "updating",
            "running"} <= lamp.keys()
