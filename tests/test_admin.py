"""The captcha lock, and everything behind it, as a page sees it."""

import asyncio
import json
import os
import time

from panel.colour import seen

from .helpers import Clock, fake_home, run_async, running_panel, soon


def lamp_in(page, number):
    return page.admin["lamps"][number]


# --- the lock

@run_async
async def test_nothing_of_the_admin_area_works_before_the_captcha(tmp_path):
    (tmp_path / "state.json").write_text('{"holding": false}')
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: fake.lamps[0].level == 203)
        await page.send("settings", mode="solid", brightness=50)
        await page.send("holding", on=True)
        await page.send("manual", lamps="all", on=False)
        await page.send("scan")
        await page.send("mesh_open")
        await page.send("touch")
        await asyncio.sleep(1.3)
        assert fake.lamps[0].level == 203 and fake.scans == 0 and page.state["mode"] == "solid"
        assert page.state["settings"] is None
        assert page.count("admin") == 0
        await page.solve(home)
        await soon(lambda: page.admin)


@run_async
async def test_solving_unlocks_only_this_page(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        one, two = await home.page(), await home.page()
        await one.solve(home)
        await soon(lambda: one.admin)
        await asyncio.sleep(0.2)
        assert two.count("admin") == 0


@run_async
async def test_a_hint_after_two_misses_and_no_lockout(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("captcha_new")
        await soon(lambda: "captcha" in page.last)
        assert (page.last["captcha"]["wrong"], page.last["captcha"]["hint"]) == (None, None)
        types = [page.last["captcha"]["puzzle"]["type"]]
        session = home.panel.sessions.get(page.session)
        for miss in range(1, 51):
            topic = session.puzzle.topic
            await page.send("captcha_answer", tiles=[])
            await soon(lambda: page.count("captcha") == miss + 1)
            answer = page.last["captcha"]
            assert answer["wrong"] == topic and bool(answer["hint"]) == (miss >= 2)
            types.append(answer["puzzle"]["type"])
        assert all(a != b for a, b in zip(types, types[1:]))
        assert "right" not in str(page.last["captcha"])
        await page.solve(home)


@run_async
async def test_a_page_that_comes_back_gets_the_same_puzzle(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("captcha_again")  # the app has restarted and doesn't know this visitor
        await soon(lambda: "captcha" in page.last)
        assert page.last["captcha"]["again"] is False
        for _ in range(2):
            await page.send("captcha_answer", tiles=[])
        await soon(lambda: page.count("captcha") == 3)
        before = page.last["captcha"]
        back = await home.page(session=page.session)
        await back.send("captcha_again")
        await soon(lambda: "captcha" in back.last)
        assert back.last["captcha"] == before | {"wrong": None, "again": True}
        assert before["again"] is False and before["hint"]


@run_async
async def test_odd_captcha_answers_are_ignored(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("captcha_answer", tiles=[1])  # before there is a puzzle
        await page.send("captcha_new")
        await soon(lambda: "captcha" in page.last)
        for tiles in (None, "all", {"0": 1}, ["0"], [True], [[1]], [0.5]):
            await page.send("captcha_answer", tiles=tiles)
        await asyncio.sleep(0.2)
        assert page.count("captcha") == 1 and page.count("unlocked") == 0
        await page.solve(home)


@run_async
async def test_a_disputed_tile_is_an_objection(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        for _ in range(200):
            page.forget()
            await page.send("captcha_new")
            await soon(lambda: "captcha" in page.last)
            tiles = home.panel.sessions.get(page.session).puzzle.tiles
            if any(tile.right is None for tile in tiles):
                break
        await page.send("captcha_answer", tiles=[i for i, tile in enumerate(tiles) if tile.right is not False])
        await soon(lambda: page.last.get("unlocked", {}).get("objection") is True)


@run_async
async def test_it_locks_after_two_minutes_without_a_touch(tmp_path):
    clock = Clock()
    async with fake_home() as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await page.solve(home)
        clock.ahead += 100
        await page.send("touch")
        await asyncio.sleep(0.1)
        clock.ahead += 100
        await page.send("ping")  # the page itself says this, not a visitor
        await asyncio.sleep(0.1)
        assert page.count("locked") == 0
        clock.ahead += 25
        await soon(lambda: page.count("locked") == 1)
        page.forget()
        await page.send("manual", lamps="all", on=False)
        await asyncio.sleep(0.2)
        assert not page.admin and page.count("locked") == 0 and home.panel.state()["mode"] is None


@run_async
async def test_the_lock_button(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        await page.send("lock")
        await soon(lambda: page.count("locked") == 1)
        page.forget()
        await asyncio.sleep(0.2)
        assert not page.admin


@run_async
async def test_a_reload_keeps_the_admin_area_open(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        assert page.last["session"]["unlocked"] is False
        await page.solve(home)
        await page.socket.close()
        again = await home.page(session=page.session)
        assert again.session == page.session and again.last["session"]["unlocked"] is True
        await soon(lambda: again.admin)
        stranger = await home.page(session="made-up")
        assert stranger.session != "made-up" and stranger.last["session"]["unlocked"] is False


# --- status

@run_async
async def test_status(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        fake.lamps[1].available = False
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.admin and page.admin["ip"])
        assert (page.admin["ip"], page.admin["hostname"]) == ("192.0.2.10", "homeassistant.local")
        await soon(lambda: [(lamp["name"], lamp["online"]) for lamp in page.admin["lamps"]]
                   == [("Lamp 1", True), ("Lamp 2", False), ("Lamp 3", True)])
        lamps = page.admin["lamps"]
        assert lamps[0]["lqi"] == fake.lamps[0].lqi and lamps[0]["temperature"] == fake.lamps[0].temperature
        await soon(lambda: 0 <= lamp_in(page, 0)["seen"] < 5)


@run_async
async def test_unknown_address(tmp_path):
    async with fake_home(1) as fake:
        fake.supervisor_works = False
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.solve(home)
            await soon(lambda: page.admin)
            assert (page.admin["ip"], page.admin["hostname"]) == (None, None) and len(page.admin["lamps"]) == 1


# --- mode settings

@run_async
async def test_settings_apply_at_once_and_survive_a_restart(tmp_path):
    async with fake_home() as fake:
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.send("mode", id="solid")
            await page.solve(home)
            await page.send("settings", mode="solid", brightness=50, colour="#ff0000")
            await soon(lambda: all(lamp.level == 127 for lamp in fake.lamps))
            await soon(lambda: page.admin["modes"]["solid"] == {"brightness": 50, "step": 0, "colour": "#FF0000", "extra": 0})
            await soon(lambda: len({lamp.xy for lamp in fake.lamps}) == 1 and fake.lamps[0].xy[0] > 40000)
            await page.send("settings", mode="rainbow", step=5)  # one that isn't running
            await soon(lambda: page.admin["modes"]["rainbow"]["step"] == 5)
            assert page.state["mode"] == "solid"
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.solve(home)
            await soon(lambda: page.admin)
            assert page.admin["modes"]["solid"]["brightness"] == 50 and page.admin["modes"]["rainbow"]["step"] == 5
            await page.send("settings_reset", mode="solid")
            await soon(lambda: page.admin["modes"]["solid"]["brightness"] == 80)
            await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))


@run_async
async def test_white_shines_along_with_the_colours_and_rgb_with_putzlicht(tmp_path):
    async with fake_home(3) as fake:
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.solve(home)
            await page.send("mode", id="solid")
            await soon(lambda: all((lamp.level, lamp.white) == (203, 0) for lamp in fake.lamps))
            await page.send("settings", mode="solid", extra=50)
            await soon(lambda: all((lamp.level, lamp.white) == (203, 127) for lamp in fake.lamps))
            await page.send("settings", mode="putzlicht", extra=40)
            await soon(lambda: page.admin["modes"]["putzlicht"]["extra"] == 40)
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            assert page.state["settings"]["solid"]["extra"] == 50
            await page.send("mode", id="putzlicht")
            await soon(lambda: all((lamp.level, lamp.white) == (102, 254) for lamp in fake.lamps))
            await page.send("settings_reset", mode="putzlicht")
            await soon(lambda: all((lamp.level, lamp.white) == (25, 254) for lamp in fake.lamps))


@run_async
async def test_the_tiles_show_what_is_set(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        before = page.state["samples"]
        assert {len(sample) for sample in before.values()} == {10} and set(before["off"]) == {None}
        assert set(before["solid"]) == {"#3CFF14"} and set(before["putzlicht"]) == {"#FFFFFF"}
        await page.send("settings", mode="solid", colour="#FF0000")
        await soon(lambda: set(page.state["samples"]["solid"]) == {"#FF0000"})
        await page.send("settings", mode="rainbow", brightness=100, extra=50)
        await soon(lambda: page.state["samples"]["rainbow"] == [seen(colour, 100, 50) for colour in before["rainbow"]])


@run_async
async def test_out_of_range_settings_are_ignored(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.admin)
        before = page.admin["modes"]
        for fields in ({"brightness": 5}, {"brightness": 101}, {"brightness": "80"}, {"brightness": True}, {"step": 4},
                       {"step": 0}, {"colour": "red"}, {"colour": "#12345"}, {"colour": None}, {"extra": -1}, {"extra": 101},
                       {"extra": "50"}, {"extra": True}, {"extra": 9.5}):
            for mode in ("rainbow", "solid"):
                await page.send("settings", mode=mode, **fields)
        for mode in ("nope", None, ["rainbow"], {}):
            await page.send("settings", mode=mode, brightness=50)
            await page.send("settings_reset", mode=mode)
        await page.send("settings", mode="off", brightness=50, extra=50)
        await page.send("settings", mode="solid", step=2)       # doesn't move
        await page.send("settings", mode="rainbow", colour="#FF0000")  # has no colour of its own
        page.forget()
        await soon(lambda: page.admin)
        assert page.admin["modes"] == before


@run_async
async def test_visitors_can_change_settings_without_the_captcha(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        assert page.state["settings"]["solid"] == {"brightness": 80, "step": 0, "colour": "#3CFF14", "extra": 0}
        await page.send("mode", id="solid")
        await page.send("settings", mode="solid", brightness=50, colour="#FF0000")
        await soon(lambda: all(lamp.level == 127 for lamp in fake.lamps))
        await soon(lambda: page.state["settings"]["solid"] == {"brightness": 50, "step": 0, "colour": "#FF0000", "extra": 0})
        await page.send("settings_reset", mode="solid")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        assert page.count("admin") == 0


@run_async
async def test_the_admin_area_can_forbid_that(tmp_path):
    async with fake_home(1) as fake:
        async with running_panel(fake, tmp_path) as home:
            visitor, admin = await home.page(), await home.page()
            await admin.solve(home)
            await soon(lambda: admin.admin.get("holding") is True)
            await admin.send("settings", mode="rainbow", step=5)
            for odd in (None, 0, "false", []):
                await admin.send("holding", on=odd)
            await soon(lambda: visitor.state["settings"]["rainbow"]["step"] == 5)
            await admin.send("holding", on=False)
            await soon(lambda: visitor.state["settings"] is None and admin.admin["holding"] is False)
            await visitor.send("settings", mode="rainbow", brightness=50)
            await visitor.send("settings_reset", mode="rainbow")
            await asyncio.sleep(0.2)
            await admin.send("settings", mode="rainbow", brightness=60)  # still possible behind the captcha
            await soon(lambda: admin.admin["modes"]["rainbow"] == {"brightness": 60, "step": 5, "colour": "#3CFF14", "extra": 0})
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            assert page.state["settings"] is None
            await page.solve(home)
            await page.send("holding", on=True)
            await soon(lambda: page.state["settings"])
            assert page.state["settings"]["rainbow"]["brightness"] == 60


# --- manual control

@run_async
async def test_manual_control_of_one_lamp(tmp_path):
    async with fake_home(4) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        await page.solve(home)
        await page.send("manual", lamps=fake.lamps[1].ieee, level=20, white=50)
        await soon(lambda: (fake.lamps[1].level, fake.lamps[1].white) == (51, 127))
        await soon(lambda: page.state["mode"] == "manual")
        await soon(lambda: lamp_in(page, 1)["look"] == {"level": 20, "white": 50, "colour": "#3CFF14"})
        assert [lamp.level for lamp in fake.lamps] == [203, 51, 203, 203]
        await page.send("mode", id="putzlicht")  # any mode takes over again
        await soon(lambda: all((lamp.level, lamp.white) == (25, 254) for lamp in fake.lamps))


@run_async
async def test_manual_off_and_on_brings_back_the_look(tmp_path):
    async with fake_home(4) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        await page.send("manual", lamps="all", colour="#0000FF")  # picking a colour also switches on
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        await page.send("manual", lamps=fake.lamps[0].ieee, level=10, white=20)
        await soon(lambda: fake.lamps[0].white == 51)
        await page.send("manual", lamps="all", on=False)
        await soon(lambda: all((lamp.level, lamp.white) == (0, 0) for lamp in fake.lamps))
        await page.send("manual", lamps="all", on=True)
        await soon(lambda: [(l.level, l.white) for l in fake.lamps] == [(25, 51), (203, 0), (203, 0), (203, 0)])


@run_async
async def test_manual_control_after_a_fresh_start_leaves_the_other_lamps(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        fake.lamps[2].level = 99  # somebody switched it on in Home Assistant
        page = await home.page()
        await page.solve(home)
        for mode in (None, "off"):
            if mode:
                await page.send("mode", id=mode)
                await soon(lambda: all(lamp.level == 0 for lamp in fake.lamps))
                await asyncio.sleep(0.5)
                fake.lamps[2].level = 99
            await page.send("manual", lamps=fake.lamps[0].ieee, on=True)
            await soon(lambda: fake.lamps[0].level == 203)
            await asyncio.sleep(1)
            assert fake.lamps[2].level == 99


@run_async
async def test_manual_control_survives_a_restart(tmp_path):
    async with fake_home(2) as fake:
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.solve(home)
            await page.send("manual", lamps=fake.lamps[0].ieee, colour="#FF0000", level=50)
            await soon(lambda: fake.lamps[0].level == 127)
        fake.lamps[0].level = 0  # power cut
        async with running_panel(fake, tmp_path) as home:
            assert (await home.page()).state["mode"] == "manual"
            await soon(lambda: fake.lamps[0].level == 127)


@run_async
async def test_odd_manual_messages_are_ignored(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        ieee = fake.lamps[0].ieee
        for fields in ({"lamps": "nobody", "on": True}, {"lamps": [ieee], "on": True}, {"on": True}, {"lamps": ieee},
                       {"lamps": ieee, "level": 101}, {"lamps": ieee, "level": -1}, {"lamps": ieee, "level": "5"},
                       {"lamps": ieee, "white": True}, {"lamps": ieee, "colour": "blue"}, {"lamps": ieee, "on": "yes"}):
            await page.send("manual", **fields)
        await asyncio.sleep(0.3)
        assert home.panel.state()["mode"] is None and not fake.calls


# --- mesh

@run_async
async def test_scans_are_limited(tmp_path):
    clock = Clock()
    async with fake_home(3) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        home.panel._first_scan_at = float("inf")  # no noise scans, they would keep the stick busy
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.admin)
        assert page.admin["mesh"]["scan_wait"] == 0
        await page.send("mesh_open")  # we don't know how old the data is
        await soon(lambda: fake.scans == 1)
        await page.send("scan")
        await page.send("mesh_open")
        await asyncio.sleep(0.2)
        assert fake.scans == 1
        await soon(lambda: 50 < page.admin["mesh"]["scan_wait"] <= 60)
        clock.ahead += 61
        await page.send("touch")
        await page.send("mesh_open")  # fresh enough
        await asyncio.sleep(0.2)
        assert fake.scans == 1
        await page.send("scan")
        await soon(lambda: fake.scans == 2)
        for _ in range(7):
            clock.ahead += 90
            await page.send("touch")
            await asyncio.sleep(0.05)
        await page.send("mesh_open")
        await soon(lambda: fake.scans == 3)


@run_async
async def test_the_next_scan_waits_until_the_last_one_is_through(tmp_path):
    # Another one would cancel it, and the lamps at the end of the list would never be asked.
    clock = Clock()
    async with fake_home(4) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        home.panel._first_scan_at = float("inf")
        fake.lamps[1].available = fake.lamps[2].available = False
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.state["online"] == 2)
        await page.send("scan")
        await soon(lambda: fake.scans == 1 and 140 < page.admin["mesh"]["scan_wait"] <= 150)
        for wait in (90, 58):
            clock.ahead += wait
            await page.send("touch")
            await page.send("scan")
            await asyncio.sleep(0.2)
            assert fake.scans == 1
        clock.ahead += 3
        await page.send("scan")
        await soon(lambda: fake.scans == 2)


@run_async
async def test_the_panel_scans_the_network_once_after_its_start(tmp_path, leaps):
    # After a cold start ZHA only knows how the stick reached the lamps last time, for up to four hours.
    clock = Clock()
    async with fake_home(2) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        await soon(lambda: home.panel.state()["online"] == 2)
        clock.ahead += 290
        await asyncio.sleep(0.3)
        assert fake.scans == 0  # first the lamps need time to find their ways
        fake.set_update(fake.lamps[0].ieee, 10)
        await soon(lambda: home.panel.state()["status"] == "update")
        clock.ahead += 20
        await asyncio.sleep(0.3)
        assert fake.scans == 0
        fake.set_update(fake.lamps[0].ieee, None)
        await soon(lambda: fake.scans == 1)
        clock.ahead += 3600
        await asyncio.sleep(0.3)
        assert fake.scans == 1


@run_async
async def test_the_panel_scans_again_some_minutes_after_lamps_have_come_or_gone(tmp_path, leaps):
    clock = Clock()
    async with fake_home(3) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        async def scans_after(seconds):
            clock.ahead += seconds
            await asyncio.sleep(0.3)
            return fake.scans

        async def online(lamps):
            await soon(lambda: home.panel.state()["online"] == lamps)
        await online(3)
        assert await scans_after(310) == 1
        fake.lamps[0].available = False
        await online(2)
        assert await scans_after(290) == 1
        fake.add_lamp()
        await online(3)
        assert await scans_after(290) == 1  # the network has to calm down first
        assert await scans_after(20) == 2
        fake.lamps[0].available = True
        await online(4)
        assert await scans_after(400) == 2  # a lamp with a loose contact doesn't keep the network busy
        assert await scans_after(210) == 3
        assert await scans_after(3600) == 3


@run_async
async def test_a_scan_from_the_admin_area_is_enough_after_the_start(tmp_path, leaps):
    clock = Clock()
    async with fake_home(2) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        await soon(lambda: home.panel.state()["online"] == 2)
        page = await home.page()
        await page.solve(home)
        await page.send("mesh_open")
        await soon(lambda: fake.scans == 1)
        clock.ahead += 700
        await asyncio.sleep(0.3)
        assert fake.scans == 1


@run_async
async def test_no_scan_during_a_lamp_update(tmp_path):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        fake.set_update(fake.lamps[0].ieee, 10)
        await soon(lambda: page.state["status"] == "update")
        await page.send("scan")
        await page.send("mesh_open")
        await asyncio.sleep(0.2)
        assert fake.scans == 0


@run_async
async def test_mesh_data(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.admin)
        mesh = page.admin["mesh"]
        assert [node["kind"] for node in mesh["nodes"]] == ["stick", "lamp", "lamp", "lamp"]
        assert len(mesh["links"]) == 6 and all(0 < link["lqi"] < 256 for link in mesh["links"])


# --- saving

@run_async
async def test_a_stop_while_saving_loses_nothing(tmp_path, monkeypatch):
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda number: (time.sleep(0.3), real(number)))  # a slow SD card
    async with fake_home(1) as fake:
        for step in (3, 5, 10, 1):
            async with running_panel(fake, tmp_path) as home:
                page = await home.page()
                await page.solve(home)
                await page.send("settings", mode="rainbow", brightness=33)
                await asyncio.sleep(0.05)  # this one is being written now
                await page.send("settings", mode="rainbow", step=step)
                await soon(lambda: page.admin.get("modes", {}).get("rainbow", {}).get("step") == step)
            saved = json.loads((tmp_path / "state.json").read_text())["settings"]["rainbow"]
            assert (saved["step"], saved["brightness"]) == (step, 33)


@run_async
async def test_a_full_disk_does_not_stop_the_panel(tmp_path, monkeypatch):
    def full(number):
        raise OSError(28, "No space left on device")
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        monkeypatch.setattr(os, "fsync", full)
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        await page.send("mode", id="putzlicht")
        await soon(lambda: all(lamp.white == 254 for lamp in fake.lamps))
