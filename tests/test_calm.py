"""When somebody taps one mode after the other, a cat asks for a break."""

import asyncio
import json

import pytest

from panel.calm import TAPS, WITHIN, Taps

from .helpers import MISFITS, fake_home, run_async, running_panel, soon
from .test_admin_page import open_admin
from .test_gag_page import force

ACTIVE = "document.querySelector('.tile.active')?.dataset.mode"
OPEN = "document.querySelector('#relax').checkVisibility()"
MODES = ("rainbow", "citizens", "fireside", "blahaj", "blinkenlights", "solid", "putzlicht", "off")


# --- when

@pytest.mark.parametrize("pause, hectic", [(0.1, True), (WITHIN / TAPS, True), (1, False), (3, False)])
def test_only_fast_tapping_counts(pause, hectic):
    taps = Taps()
    assert any([taps.hectic(100 + n * pause) for n in range(50)]) is hectic


def test_after_a_break_the_count_starts_again():
    taps = Taps()
    assert [taps.hectic(0.2 * n) for n in range(2 * TAPS)] == ([False] * (TAPS - 1) + [True]) * 2


@run_async
async def test_the_last_mode_still_starts_and_no_popup_comes_on_top(tmp_path):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home:
        force(home, "kontrolle")
        page, other = await home.page(), await home.page()
        for mode in MODES[:TAPS - 1]:
            await page.send("mode", id=mode)
        await soon(lambda: page.count("gag") == TAPS - 1)
        page.forget()
        await page.send("mode", id=MODES[TAPS - 1])
        await soon(lambda: "relax" in page.last)
        await soon(lambda: other.state["mode"] == MODES[TAPS - 1])
        await asyncio.sleep(0.2)
        assert page.count("relax") == 1 and "gag" not in page.last and other.count("relax") == 0


@run_async
async def test_two_visitors_on_two_pages_are_not_one_hectic_visitor(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        pages = [await home.page(), await home.page()]
        for n in range(2 * TAPS - 2):
            await pages[n % 2].send("mode", id=MODES[n % 8])
        await asyncio.sleep(0.3)
        assert not any(page.count("relax") for page in pages)


@run_async
async def test_the_switch_belongs_to_the_admin_area_and_survives_a_restart(tmp_path):
    async def tap_fast(page):
        for n in range(TAPS):
            await page.send("mode", id=MODES[n])
        await asyncio.sleep(0.3)
        return page.count("relax")

    async with fake_home(1) as fake:
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.send("calming", on=False)  # nobody has solved the captcha yet
            assert await tap_fast(page) == 1
            await page.solve(home)
            await soon(lambda: page.admin.get("calming") is True)
            for odd in (None, 0, "no", []):
                await page.send("calming", on=odd)
            await asyncio.sleep(0.2)
            assert page.admin["calming"] is True
            await page.send("calming", on=False)
            await soon(lambda: page.admin["calming"] is False)
            page.forget()
            assert await tap_fast(page) == 0
        assert json.loads((tmp_path / "state.json").read_text())["calming"] is False
        async with running_panel(fake, tmp_path) as home:
            assert await tap_fast(await home.page()) == 0


# --- how it looks, in a real browser

async def tap_fast(tab, until=OPEN):
    await tab.until("document.querySelectorAll('.tile').length == 8")
    for mode in MODES[:TAPS]:
        await tab.tap(f"[data-mode={mode}]")
    await tab.until(until)


@run_async
async def test_the_cat_takes_a_few_seconds_and_then_everything_is_as_before(tmp_path, chromium):
    async with fake_home(20) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.eval("document.fonts.ready")
        chosen, real = [], home.panel.visitor_selects_mode
        home.panel.visitor_selects_mode = lambda mode: (chosen.append(mode), real(mode))[1]
        await tap_fast(tab)
        began = asyncio.get_running_loop().time()
        assert "...relax..." in (await tab.text("#relax")).lower()
        assert await tab.eval(MISFITS) == []
        assert await tab.eval("(r => [r.x, r.y, r.width, r.height])(document.querySelector('#relax').getBoundingClientRect())"
                              ) == [0, 0, 800, 480]
        for x, y in ((105, 180), (300, 380), (744, 42)):  # two tiles and the ADMIN button lie underneath
            assert await tab.eval(f"document.elementFromPoint({x}, {y}).closest('#relax') != null")
            await tab._touch([(x, y)])
        await tab.until(f"!{OPEN}", seconds=8)
        assert 3 <= asyncio.get_running_loop().time() - began <= 6
        assert chosen == list(MODES[:TAPS]) and await tab.eval(ACTIVE) == MODES[TAPS - 1]
        await tab.tap("[data-mode=rainbow]")  # calm again
        await tab.until(ACTIVE + " == 'rainbow'")
        assert not await tab.eval(OPEN)


@run_async
async def test_the_cat_moves(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tap_fast(tab)
        look = """[...document.querySelectorAll('#relax svg g')].map(e => (s => s.transform + s.opacity + s.visibility)
                  (getComputedStyle(e))).join()"""
        seen = set()
        for _ in range(20):
            seen.add(await tab.eval(look))
            await asyncio.sleep(0.1)
        assert len(seen) >= 4


@run_async
async def test_a_slow_computer_still_shows_only_one_tail_at_the_end(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tap_fast(tab)
        await tab.eval("document.getAnimations().forEach(animation => animation.finish())")
        for parts in (".tail", ".eyes", "p b"):
            visible = f"[...document.querySelectorAll('#relax {parts}')].filter(e => getComputedStyle(e).visibility == 'visible')"
            assert await tab.eval(f"{visible}.length") == 1, parts


@run_async
async def test_the_admin_area_switches_the_cat_off(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelector('.tile')")
        await open_admin(home, tab)
        await tab.tap("[data-tab=modes]")
        await tab.until("document.querySelector('#calming-on').getAttribute('aria-pressed') == 'true'")
        await tab.tap("#calming-off")
        await tab.until("document.querySelector('#calming-off').getAttribute('aria-pressed') == 'true'")
        assert await tab.eval("document.querySelector('#calming-on').getAttribute('aria-pressed')") == "false"
        await tab.tap("#lock")
        await tap_fast(tab, until=f"{ACTIVE} == '{MODES[TAPS - 1]}'")
        await asyncio.sleep(0.3)
        assert not await tab.eval(OPEN)
