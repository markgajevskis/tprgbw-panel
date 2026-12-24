"""The admin area in a real browser."""

import asyncio

import pytest

from .helpers import MISFITS, MISLEADING, fake_home, open_admin, run_async, running_panel, soon

SCREEN = "document.querySelector('.screen:not([hidden])').id"
TABS = ("status", "mesh", "radio", "cable", "modes", "manual")


@run_async
async def test_status(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        fake.lamps[7].available = False
        await open_admin(home, tab)
        await tab.until("document.querySelector('#connected').innerText == '9 / 10'")
        await tab.until("document.querySelector('#address').innerText == '192.0.2.10'")
        assert await tab.text("#hostname") == "homeassistant.local"
        assert (await tab.text("#connected-title"), await tab.text("#over")) == ("LAMPS CONNECTED", "9 over Zigbee")
        assert (await tab.text("#lamp-list > :nth-child(8)")).startswith("Lamp 8 OFFLINE")
        await tab.until("/^Lamp 1 \\d+ s ago 29 °C ›$/.test(document.querySelector('#lamp-list > *').innerText.replace(/\\s+/g, ' ').trim())")


@run_async
async def test_a_long_address_keeps_its_distance_from_the_name(tmp_path, chromium):
    async with fake_home(1) as fake:
        fake.address = "255.255.255.255"
        async with running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
            await open_admin(home, tab)
            await tab.until("document.querySelector('#address').innerText == '255.255.255.255'")
            await tab.eval("document.fonts.ready")
            address, name = [await tab.eval(f"""(range => (range.selectNodeContents(document.querySelector('{selector}')),
                r = range.getBoundingClientRect(), [r.left, r.top, r.right, r.bottom]))(document.createRange())""")
                for selector in ("#address", "#hostname")]
            assert address[0] >= name[2] + 12 or address[2] + 12 <= name[0] or address[1] >= name[3] or address[3] <= name[1]
            assert await tab.eval(MISFITS) == []


@pytest.mark.parametrize("lamps", [1, 10, 20])
@run_async
async def test_all_tabs_fit(tmp_path, chromium, lamps):
    async with fake_home(lamps) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        for lamp in fake.lamps[:3]:
            fake.remove_lamp(lamp.ieee)
        for n in range(min(lamps, 3)):
            fake.add_lamp(f"TPRGBW HW v0.3 0{n}AA")  # the longest names: lamps nobody has named
        await open_admin(home, tab)
        await tab.eval("document.fonts.ready")
        for name in TABS:
            await tab.tap(f"[data-tab={name}]")
            await tab.until(f"document.querySelector('#tab-{name}').checkVisibility()")
            await asyncio.sleep(0.15)
            assert await tab.eval(MISFITS) == [], name
            assert await tab.eval("[...document.querySelectorAll('.tab')].filter(e => e.checkVisibility()).length") == 1


@run_async
async def test_no_lamps_at_all(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        fake.remove_lamp(fake.lamps[0].ieee)
        await tab.until("document.querySelector('#connected').innerText == '0 / 0'")
        for name in TABS:
            await tab.tap(f"[data-tab={name}]")
            assert await tab.eval(MISFITS) == [], name


@pytest.mark.parametrize("lamps", [1, 10, 20])
@run_async
async def test_mesh_shows_every_lamp_once_without_overlaps(tmp_path, chromium, lamps):
    async with fake_home(lamps) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=mesh]")
        await soon(lambda: fake.scans == 1)
        assert await tab.eval("document.querySelectorAll('#mesh .node').length") == lamps + 1
        assert not await tab.eval("document.querySelector('#mesh-key').checkVisibility()")  # there is only one kind of line
        overlaps = await tab.eval("""(() => {
            const boxes = [...document.querySelectorAll('#mesh .node .dot, #mesh .node text')].map(e => e.getBoundingClientRect());
            return boxes.flatMap((a, i) => boxes.slice(i + 1).filter(b =>
                a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)).length;
        })()""")
        assert overlaps == 0
        assert await tab.eval("document.querySelectorAll('#mesh .link').length") == lamps  # the way to each one
        assert (await tab.text("#mesh-text")).startswith("Lines show how the stick reaches each lamp.")
        await tab.tap("#mesh .node:nth-child(2) .hit")
        await tab.until("document.querySelector('#mesh-title').innerText == 'LAMP 1'")
        assert await tab.eval("document.querySelectorAll('#mesh .link').length") == lamps  # everything it hears
        assert await tab.eval("document.querySelectorAll('#mesh .link.way').length") == 1
        others = {1: "Hears the stick.", 10: "Hears the stick and 9 lamps.", 20: "Hears the stick and 19 lamps."}[lamps]
        assert await tab.text("#mesh-text") == f"{others} The stick reaches it directly."


@run_async
async def test_a_tap_finds_the_right_one_of_many_lamps(tmp_path, chromium):
    async with fake_home(40) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "mesh")
        for number in (1, 2, 10, 11, 12, 21, 31):
            await tab.tap(f"#mesh .node:nth-child({number + 1}) .hit")
            await tab.until(f"document.querySelector('#mesh-title').innerText == 'LAMP {number}'")


@run_async
async def test_between_two_of_very_many_lamps_a_tap_finds_the_nearer_one(tmp_path, chromium):
    async with fake_home(61) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "mesh")
        await tab.until("document.querySelectorAll('#mesh .node.lamp').length == 61")
        assert await tab.eval("""(() => {
            const lamps = [...document.querySelectorAll("#mesh .node.lamp")];
            const middle = lamp => (box => [box.x + box.width / 2, box.y + box.height / 2])(lamp.querySelector(".hit").getBoundingClientRect());
            return lamps.filter((lamp, i) => {
              const [x, y] = middle(lamp), [u, v] = middle(lamps[(i + 1) % lamps.length]);
              return document.elementFromPoint(x + (u - x) * .3, y + (v - y) * .3)?.closest(".node") !== lamp;
            }).map(lamp => lamp.textContent);
        })()""") == []


@run_async
async def test_mesh_shows_the_way_of_a_lamp_through_others(tmp_path, chromium):
    async with fake_home(12) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        fake.lamps[11].available = False
        await open_admin(home, tab)
        await tab.tap("[data-tab=mesh]")
        lines = "[...document.querySelectorAll('#mesh .link%s')].map(e => e.dataset.ends).sort().join()"
        stick, lamp = "00:12:4b:00:00:00:00:01", [lamp.ieee for lamp in fake.lamps]
        await tab.until("document.querySelectorAll('#mesh .link').length == 11")
        assert f"{lamp[10]} {lamp[6]}" in await tab.eval(lines % "")
        assert await tab.eval(MISLEADING) == []
        assert await tab.text("#mesh-title") == "WAYS TO THE LAMPS" and "only likely" not in await tab.text("#mesh-text")
        await tab.tap("#mesh .node:nth-child(12) .hit")  # the stick gives its messages for lamp 11 to lamp 3, and that one to lamp 7
        await tab.until("document.querySelector('#mesh-title').innerText == 'LAMP 11'")
        assert await tab.text("#mesh-text") == "Hears the stick and 10 lamps. The stick reaches it through Lamp 3 and Lamp 7."
        assert await tab.eval(lines % ".way") == ",".join(sorted((f"{lamp[10]} {lamp[6]}", f"{lamp[6]} {lamp[2]}", f"{lamp[2]} {stick}")))
        assert await tab.eval(MISLEADING) == []
        await tab.tap("#mesh .node:nth-child(1) .hit")
        await tab.until("document.querySelector('#mesh-text').innerText == 'Hears 11 lamps. Reaches 6 of them directly.'")
        await tab.tap("#mesh .node:nth-child(13) .hit")
        await tab.until("document.querySelector('#mesh-text').innerText == 'Offline.'")


@run_async
async def test_mesh_names_three_stations_like_people_do(tmp_path, chromium):
    async with fake_home(16) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "mesh")
        await tab.until("document.querySelectorAll('#mesh .link').length == 16")
        await tab.tap("#mesh .node:nth-child(16) .hit")
        await tab.until("document.querySelector('#mesh-title').innerText == 'LAMP 15'")
        assert (await tab.text("#mesh-text")).endswith("The stick reaches it through Lamp 3, Lamp 7 and Lamp 11.")


@run_async
async def test_mesh_only_guesses_if_nobody_knows_the_ways(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        fake.stick_tells_ways = False
        await open_admin(home, tab)
        await tab.tap("[data-tab=mesh]")
        await tab.until("document.querySelectorAll('#mesh .link.guess').length == 3")
        assert await tab.eval("document.querySelectorAll('#mesh .link').length") == 3
        assert "Faint ones are only likely." in await tab.text("#mesh-text")
        assert float(await tab.eval("getComputedStyle(document.querySelector('#mesh .guess')).opacity")) <= 0.5
        await tab.tap("#mesh .node:nth-child(2) .hit")
        await tab.until("document.querySelector('#mesh-title').innerText == 'LAMP 1'")
        assert await tab.text("#mesh-text") == ("Hears the stick and 2 lamps. Nobody knows which way leads to it. A scan may help.")
        assert await tab.eval("document.querySelectorAll('#mesh .way, #mesh .guess').length") == 0
        await tab.tap("#mesh .node:nth-child(1) .hit")
        await tab.until("document.querySelector('#mesh-text').innerText == 'Hears 3 lamps.'")
        fake.stick_tells_ways = True
        await tab.until("document.querySelector('#mesh-text').innerText == 'Hears 3 lamps. Reaches 3 of them directly.'")
        assert await tab.eval("document.querySelectorAll('#mesh .way').length") == 3


@run_async
async def test_scan_button_waits(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=mesh]")
        await tab.until("document.querySelector('#scan').disabled")
        assert (await tab.text("#scan")).startswith("SCAN")
        assert fake.scans == 1


@run_async
async def test_mode_settings(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=modes]")
        await tab.tap("#mode-list [data-mode=solid]")
        assert not await tab.eval("document.querySelector('#tab-modes .speed').checkVisibility()")
        await tab.tap("#start-mode")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        await tab.drag("#tab-modes .brightness", 1)
        await soon(lambda: all(lamp.level == 254 for lamp in fake.lamps))
        await tab.drag("#tab-modes .hue", 0.667)
        await soon(lambda: home.panel.admin()["modes"]["solid"]["colour"].endswith("00FF"))  # some kind of blue
        await tab.tap("#reset-mode")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        await tab.tap("#mode-list [data-mode=rainbow]")
        assert not await tab.eval("document.querySelector('#tab-modes .hue').checkVisibility()")
        await tab.tap("#tab-modes .speed [data-step='5']")
        await tab.until("document.querySelector('#tab-modes .speed [aria-pressed=true]').dataset.step == '5'")
        assert home.panel.admin()["modes"]["rainbow"]["step"] == 5


@pytest.mark.parametrize("mode, before, note", [
    ("rainbow", "White off", False), ("solid", "White off", False), ("putzlicht", "RGB 10 %", True)])
@run_async
async def test_every_mode_can_switch_on_the_other_leds_too(tmp_path, chromium, mode, before, note):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        label = "document.querySelector('#tab-modes .slider:has(.extra) span').innerText.trim().replace(/\\s+/g, ' ')"
        await open_admin(home, tab, "modes")
        await tab.eval("document.fonts.ready")
        await tab.tap(f"#mode-list [data-mode={mode}]")
        assert await tab.eval(label) == before
        assert await tab.eval("document.querySelector('#tab-modes .power').checkVisibility()") == note
        assert await tab.eval(MISFITS) == []
        assert await tab.eval("document.querySelector('#start-mode').getBoundingClientRect().bottom") <= 468.5
        for share, extra, after in ((1, 100, "100 %"), (0, 0, "off")):
            await tab.drag("#tab-modes .extra", share)
            await soon(lambda: home.panel.admin()["modes"][mode]["extra"] == extra)
            await tab.until(f"{label} == '{before.split()[0]} {after}'")


@run_async
async def test_the_left_side_of_modes_scrolls(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        chosen = "document.querySelector('#mode-list [aria-pressed=true]').dataset.mode"
        edges = lambda selector: tab.eval(f"(r => [r.top, r.bottom])(document.querySelector('{selector}').getBoundingClientRect())")
        await open_admin(home, tab, "modes")
        assert (await edges("#calming-on"))[0] <= 480 - 24  # enough of the last row to see that there is more
        start = await edges("#start-mode")
        await tab.swipe("#mode-list [data-mode=putzlicht]", -150)
        await tab.until("document.querySelector('#calming-on').getBoundingClientRect().bottom <= 468.5")
        await asyncio.sleep(0.5)  # a touch while it is still moving only stops it
        assert await tab.eval(chosen) == "rainbow" and await edges("#start-mode") == start  # nothing else has happened
        await tab.tap("#calming-off")
        await soon(lambda: not home.panel.calming)
        await tab.tap("#mode-list [data-mode=off]")
        await tab.until(f"{chosen} == 'off'")
        await tab.tap("[data-tab=mesh]")
        await tab.tap("[data-tab=modes]")
        assert await tab.eval("document.querySelector('#mode-side').scrollTop") == 0  # the next one finds the first modes again


@run_async
async def test_no_scroll_bar_covers_anything(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        scrolling = "[...document.querySelectorAll('#stage *')].filter(e => ['auto', 'scroll'].includes(getComputedStyle(e).overflowY))"
        assert await tab.eval(f"{scrolling}.length") == 5
        assert await tab.eval(f"{scrolling}.filter(e => getComputedStyle(e).scrollbarWidth !== 'none').map(e => e.id)") == []


@pytest.mark.parametrize("name, button", [("modes", "#mode-list [data-mode=solid]"), ("manual", "#targets :nth-child(3)")])
@run_async
async def test_a_button_that_scrolls_does_not_light_up_before_it_counts(tmp_path, chromium, name, button):
    async with fake_home(40) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        colour = f"getComputedStyle(document.querySelector('{button}')).backgroundColor"
        await open_admin(home, tab, name)
        dark = await tab.eval(colour)
        press = asyncio.create_task(tab.press(button, 0.4))
        await asyncio.sleep(0.2)
        assert await tab.eval(f"document.querySelector('{button}').matches(':active')") and await tab.eval(colour) == dark
        await press
        assert await tab.eval(colour) != dark


@run_async
async def test_a_finger_may_rest_on_a_button_that_scrolls(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "modes")
        await tab.eval("window.clicks = []; addEventListener('click', e => clicks.push(e.target.dataset.mode ?? e.target.id), true)")
        await tab.hold("#mode-list [data-mode=solid]", 0.8)
        await tab.press("#mode-list [data-mode=blahaj]", button="right")  # the kiosk's browser reports a resting finger like this
        await tab.press("#start-mode", button="right")  # a mouse, on something that doesn't scroll
        await tab.press("#calming-off", button="right")
        await soon(lambda: not home.panel.calming)
        assert await tab.eval("clicks.join()") == "solid,blahaj,calming-off"
        assert await tab.eval("document.querySelector('#mode-list [aria-pressed=true]').dataset.mode") == "blahaj"


@run_async
async def test_manual_control(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=manual]")
        await tab.until("document.querySelector('#switch-off').getAttribute('aria-pressed') == 'true'")
        await tab.tap("#switch-on")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        await tab.until("document.querySelector('#switch-on').getAttribute('aria-pressed') == 'true'")
        assert await tab.eval("document.querySelector('#switch-off').getAttribute('aria-pressed')") == "false"
        await tab.tap("#targets > :nth-child(3)")  # all, lamp 1, lamp 2
        await tab.drag("#manual-white", 0.5)
        await soon(lambda: [lamp.white for lamp in fake.lamps] == [0, 127, 0])
        await tab.tap("#switch-off")
        await soon(lambda: [lamp.level for lamp in fake.lamps] == [203, 0, 203])
        await tab.tap("#lock")
        await tab.until(f"{SCREEN} == 'start'")
        assert (await tab.text("#note")).startswith("MANUAL CONTROL")


@run_async
async def test_a_value_for_a_lamp_that_leaves_meanwhile_changes_no_other_one(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "manual")
        await tab.tap("#targets > :nth-child(3)")  # all, lamp 1, lamp 2
        x, y = await tab._middle("#manual-white")
        finger = {"x": x, "y": y, "id": 2}
        await tab.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[finger])
        fake.remove_lamp(fake.lamps[1].ieee)
        await tab.until("document.querySelectorAll('#targets > *').length == 3")
        await tab.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[finger])
        await asyncio.sleep(0.5)
        assert [lamp.white for lamp in fake.lamps] == [0, 0] and home.panel.state()["mode"] != "manual"
        await tab.until("document.querySelector('#targets > *').getAttribute('aria-pressed') == 'true'")


@run_async
async def test_it_closes_by_itself_and_stays_open_over_a_reload(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=mesh]")
        await tab.reload()
        await tab.until(f"{SCREEN} == 'admin' && document.querySelector('#tab-mesh').checkVisibility()")
        next(iter(home.panel.pages))._session.lock()
        await tab.until(f"{SCREEN} == 'start'")
        await tab.reload()
        await tab.until("document.querySelector('.tile')")
        assert await tab.eval(SCREEN) == "start"


@run_async
async def test_it_stays_open_while_somebody_uses_it(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=50) as tab:
        await open_admin(home, tab)
        session, touched = next(iter(home.panel.pages))._session, []
        session.touch = touched.append
        await tab.eval("performance.now = () => 1e9")  # the app hears of a touch every five seconds at most
        for n in range(16):  # longer than the 2.4 seconds that two minutes last here
            await tab.tap(f"[data-tab={TABS[n % 4]}]")
            await asyncio.sleep(0.2)
        assert await tab.eval(SCREEN) == "admin" and touched


@run_async
async def test_touches_count_while_another_finger_rests(tmp_path, chromium):
    async with fake_home(4) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=modes]")
        await tab.tap("#mode-list [data-mode=solid]")
        await tab.rest(740, 102)  # beside the title, far from any button
        await tab.drag("#tab-modes .brightness", 0.25)  # follows its own finger, not the first one on the screen
        await soon(lambda: 25 <= home.panel.admin()["modes"]["solid"]["brightness"] <= 40)
        await tab.tap("[data-tab=mesh]")
        await tab.tap("#mesh .node:nth-child(2) .hit")
        await tab.until("document.querySelector('#mesh-title').innerText == 'LAMP 1'")


@run_async
async def test_a_long_list_of_lamps_scrolls(tmp_path, chromium):
    async with fake_home(40) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.tap("[data-tab=manual]")
        chosen = "document.querySelector('#targets [aria-pressed=true]').innerText"
        await tab.swipe("#targets button:nth-child(14)", -150)
        await tab.until("document.querySelector('#targets').scrollTop > 60")
        await asyncio.sleep(0.5)  # a touch while it is still moving only stops it
        assert await tab.eval(chosen) == "ALL LAMPS"
        await tab.tap("#targets button:nth-child(33)")
        await tab.until(f"{chosen} == 'LAMP 32'")
