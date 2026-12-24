"""Holding a tile to change the settings of its mode, in a real browser."""

import asyncio

import pytest

from .helpers import MISFITS, fake_home, run_async, running_panel, soon
from .test_admin_page import open_admin
from .test_gag_page import force

ACTIVE = "document.querySelector('.tile.active')?.dataset.mode"
OPEN = "document.querySelector('#sheet').checkVisibility()"
SHOWN = """[...document.querySelectorAll('#sheet .slider, #sheet .speed')].filter(e => e.checkVisibility())
           .map(e => e.querySelector('span').innerText.trim().split(/\\s+/)[0]).join(' ')"""


def settings(home, mode):
    return home.panel.admin()["modes"][mode]


@run_async
async def test_a_tap_starts_a_mode_and_holding_also_opens_its_settings(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        chosen, real = [], home.panel.visitor_selects_mode
        home.panel.visitor_selects_mode = lambda mode: (chosen.append(mode), real(mode))[1]
        await tab.hold("[data-mode=rainbow]", 0.3)  # some people take their time
        await asyncio.sleep(0.6)
        assert not await tab.eval(OPEN) and chosen == ["rainbow"]
        await tab.hold("[data-mode=solid]", 0.8)
        assert await tab.eval(OPEN) and await tab.text("#sheet h2") == "ONE COLOUR"
        assert await tab.eval(ACTIVE) == "solid" and chosen == ["rainbow", "solid"]
        await tab.tap("#sheet .main")
        assert not await tab.eval(OPEN)
        await tab.tap("[data-mode=rainbow]")  # the first tap after holding counts, too
        await soon(lambda: chosen == ["rainbow", "solid", "rainbow"])


@run_async
async def test_changes_show_on_the_lamps_at_once(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.hold("[data-mode=solid]", 0.8)
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        assert await tab.text("#sheet .slider b") == "80 %"
        await tab.drag("#sheet .brightness", 1)
        await soon(lambda: all(lamp.level == 254 for lamp in fake.lamps))
        await tab.drag("#sheet .hue", 0.667)
        await soon(lambda: settings(home, "solid")["colour"].endswith("00FF"))  # some kind of blue
        await soon(lambda: all(lamp.xy[0] < 15000 for lamp in fake.lamps))
        await tab.drag("#sheet .extra", 1)
        await soon(lambda: all((lamp.level, lamp.white) == (254, 254) for lamp in fake.lamps))  # both at the same time
        await tab.tap("#sheet .reset")
        await tab.until("document.querySelector('#sheet .slider b').innerText == '80 %'")
        await soon(lambda: all((lamp.level, lamp.white) == (203, 0) for lamp in fake.lamps))
        await tab.tap("#sheet .main")
        await tab.hold("[data-mode=rainbow]", 0.8)
        await tab.tap("#sheet [data-step='5']")
        await tab.until("document.querySelector('#sheet [aria-pressed=true]').dataset.step == '5'")
        assert settings(home, "rainbow")["step"] == 5 and home.panel.admin()["type"] == "admin"


@pytest.mark.parametrize("mode, shown", [
    ("rainbow", "Brightness White A"), ("solid", "Brightness White Colour"), ("putzlicht", "Brightness RGB")])
@run_async
async def test_it_fits_and_shows_only_what_the_mode_has(tmp_path, chromium, mode, shown):
    async with fake_home(20) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.eval("document.fonts.ready")
        await tab.hold(f"[data-mode={mode}]", 0.8)
        assert await tab.eval(SHOWN) == shown
        assert await tab.eval(MISFITS) == []
        top, bottom = await tab.eval("(r => [r.top, r.bottom])(document.querySelector('#sheet').getBoundingClientRect())")
        assert top >= 86 and bottom <= 468.5  # below the title, and with a gap to the edge


@run_async
async def test_off_has_nothing_to_set(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.hold("[data-mode=off]", 0.8)
        assert not await tab.eval(OPEN) and await tab.eval(ACTIVE) == "off"


@run_async
async def test_a_tile_next_to_the_sheet_still_works(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.hold("[data-mode=citizens]", 0.8)
        await tab.tap("[data-mode=rainbow]")
        assert not await tab.eval(OPEN) and await tab.eval(ACTIVE) == "rainbow"
        await tab.hold("[data-mode=citizens]", 0.8)
        await tab.tap("#admin-button")
        await tab.tap("#captcha-back")
        assert not await tab.eval(OPEN)


@run_async
async def test_it_closes_by_itself(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=20) as tab:
        await tab.hold("[data-mode=rainbow]", 0.8)
        for n in range(18):  # longer than the 1.5 seconds that half a minute lasts here
            await tab.tap(f"#sheet [data-step='{'52'[n % 2]}']")
            await asyncio.sleep(0.1)
        assert await tab.eval(OPEN)
        await tab.until(f"!{OPEN}")
        assert await tab.eval(ACTIVE) == "rainbow"


@run_async
async def test_no_popup_gets_in_the_way(tmp_path, chromium):
    popup = "document.querySelector('#gag').checkVisibility()"
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelector('.tile')")
        force(home, "ablagebereich")
        for way in (tab.hold, tab.press):
            await way("[data-mode=rainbow]", 0.8)
            for _ in range(10):
                await asyncio.sleep(0.05)
                assert await tab.eval(OPEN) and not await tab.eval(popup)
            await tab.tap("[data-mode=off]")
            await tab.until(popup)


@run_async
async def test_it_works_with_a_mouse(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.press("[data-mode=rainbow]")
        assert not await tab.eval(OPEN) and await tab.eval(ACTIVE) == "rainbow"
        await tab.press("[data-mode=blahaj]", 0.8)
        assert await tab.eval(OPEN) and await tab.eval(ACTIVE) == "blahaj"
        await tab.press("#sheet .main")
        assert not await tab.eval(OPEN)
        await tab.press("[data-mode=rainbow]")
        assert await tab.eval(ACTIVE) == "rainbow"


@run_async
async def test_another_finger_does_not_disturb(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelectorAll('.tile').length == 8")
        await tab.rest(300, 45)  # on the title
        await tab.hold("[data-mode=solid]", 0.8)
        assert await tab.eval(OPEN)


@run_async
async def test_the_admin_area_switches_it_off(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        hint = "document.querySelector('#hold-hint').checkVisibility()"
        await tab.until(hint)
        await open_admin(home, tab)
        await tab.tap("[data-tab=modes]")
        await tab.until("document.querySelector('#holding-on').getAttribute('aria-pressed') == 'true'")
        await tab.tap("#holding-off")
        await tab.until("document.querySelector('#holding-off').getAttribute('aria-pressed') == 'true'")
        assert await tab.eval("document.querySelector('#holding-on').getAttribute('aria-pressed')") == "false"
        await tab.tap("#lock")
        await tab.hold("[data-mode=solid]", 0.8)
        assert not await tab.eval(OPEN) and not await tab.eval(hint) and await tab.eval(ACTIVE) == "solid"


@run_async
async def test_an_open_sheet_closes_when_it_is_switched_off(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.hold("[data-mode=solid]", 0.8)
        assert await tab.eval(OPEN)
        home.panel.allow_holding(False)
        await tab.until(f"!{OPEN}")
