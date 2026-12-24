"""The captcha in a real browser."""

import asyncio

import pytest

from panel.captcha import PUZZLES

from .helpers import MISFITS, fake_home, run_async, running_panel, soon

SCREEN = "document.querySelector('.screen:not([hidden])').id"
PICKED = """[...document.querySelectorAll('#puzzle button')].flatMap(
            (tile, i) => tile.getAttribute('aria-pressed') == 'true' ? [i] : [])"""


def puzzle_of(home):
    """The puzzle the only open page is looking at."""
    page = next(iter(home.panel.pages))
    return page._session.puzzle


async def open_captcha(tab):
    await tab.until("document.querySelector('.tile')")
    await tab.tap("#admin-button")
    await tab.until(f"{SCREEN} == 'captcha' && document.querySelectorAll('#puzzle button').length == 9")


@pytest.mark.parametrize("name", PUZZLES)
@run_async
async def test_solving_every_kind_of_puzzle(tmp_path, chromium, monkeypatch, name):
    monkeypatch.setattr("panel.captcha.new_puzzle", lambda rng, previous=None: PUZZLES[name](rng))
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        puzzle = puzzle_of(home)
        assert puzzle.title.replace("Ω", "") in (await tab.text("#target")).replace("Ω", "")
        assert await tab.eval("[...document.querySelectorAll('#puzzle svg')].every(e => e.children.length)")
        assert await tab.eval(MISFITS) == []
        for i, tile in enumerate(puzzle.tiles):
            if tile.right:
                await tab.tap(f"#puzzle button:nth-child({i + 1})")
        assert await tab.eval("document.querySelectorAll('#puzzle [aria-pressed=true]').length") == sum(
            tile.right is True for tile in puzzle.tiles)
        await tab.tap("#verify")
        await tab.until("document.querySelector('#verdict').innerText.includes('CITIZEN VERIFIED')")
        await tab.until(f"{SCREEN} == 'admin'")


@run_async
async def test_a_wrong_answer_brings_a_new_puzzle_and_later_a_hint(tmp_path, chromium):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        assert not await tab.eval("document.querySelector('#hint').checkVisibility()")
        for miss in (1, 2):
            before = puzzle_of(home)
            await tab.tap("#verify")
            await soon(lambda: puzzle_of(home) is not before)
            await tab.until("document.querySelector('#verdict').checkVisibility()")
            assert await tab.text("#verdict") == f"MODEL CITIZENS KNOW THEIR {before.topic.upper()}"
            await tab.until(f"document.querySelector('#target').textContent == {puzzle_of(home).title!r}")
            assert await tab.eval("document.querySelector('#hint').checkVisibility()") is (miss == 2)
        assert await tab.text("#hint") == puzzle_of(home).hint
        assert await tab.eval(MISFITS) == []
        assert await tab.eval(SCREEN) == "captcha"


@pytest.mark.parametrize("name", PUZZLES)
@run_async
async def test_the_hint_fits(tmp_path, chromium, monkeypatch, name):
    monkeypatch.setattr("panel.captcha.new_puzzle", lambda rng, previous=None: PUZZLES[name](rng))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        for _ in range(2):
            await tab.tap("#verify")
            await asyncio.sleep(0.1)
        await tab.until("document.querySelector('#hint').checkVisibility()")
        assert await tab.eval(MISFITS) == []
        inside = "(h => h.scrollHeight <= h.clientHeight + 1)(document.querySelector('#hint'))"
        assert await tab.eval(inside), "the hint is cut off"


@run_async
async def test_a_tap_twice_takes_a_tile_back(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        await tab.tap("#puzzle button:nth-child(5)")
        assert await tab.eval("document.querySelectorAll('#puzzle [aria-pressed=true]').length") == 1
        await tab.tap("#puzzle button:nth-child(5)")
        assert await tab.eval("document.querySelectorAll('#puzzle [aria-pressed=true]').length") == 0


@run_async
async def test_new_puzzle_and_back(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        before = puzzle_of(home)
        await tab.tap("#puzzle button")
        await tab.tap("#new-puzzle")
        await soon(lambda: puzzle_of(home) is not before)
        await tab.until(f"{PICKED}.length == 0")
        assert await tab.eval("document.querySelector('#verdict').checkVisibility()") is False
        await tab.reload()  # what was picked in the old puzzle is forgotten for good
        await tab.until(f"{SCREEN} == 'captcha' && document.querySelectorAll('#puzzle button').length == 9")
        assert await tab.eval(PICKED) == []
        last = puzzle_of(home)
        await tab.tap("#captcha-back")
        assert await tab.eval(SCREEN) == "start"
        await open_captcha(tab)  # the next visitor gets another one
        assert puzzle_of(home).type != last.type


@run_async
async def test_an_abandoned_captcha_returns_to_the_start_screen(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=50) as tab:
        await open_captcha(tab)
        await tab.until(f"{SCREEN} == 'start'")


@run_async
async def test_a_reload_keeps_the_puzzle_and_what_was_picked(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        before = puzzle_of(home)
        for n in (2, 6):
            await tab.tap(f"#puzzle button:nth-child({n})")
        await tab.reload()
        await tab.until(f"{SCREEN} == 'captcha' && document.querySelectorAll('#puzzle button').length == 9")
        assert puzzle_of(home) is before
        assert await tab.eval("document.querySelector('#target').textContent") == before.title
        assert await tab.eval(PICKED) == [1, 5]


@run_async
async def test_a_break_in_the_connection_keeps_them_too(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        page, before = next(iter(home.panel.pages)), puzzle_of(home)
        await tab.tap("#puzzle button:nth-child(4)")
        for _ in range(500):
            page.send({"type": "too much"})  # makes the app close the connection
        await soon(lambda: home.panel.pages and page not in home.panel.pages)
        await asyncio.sleep(0.2)
        assert puzzle_of(home) is before and await tab.eval(PICKED) == [3]


@run_async
async def test_a_reload_right_after_solving_does_not_ask_again(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        for i, tile in enumerate(puzzle_of(home).tiles):
            if tile.right:
                await tab.tap(f"#puzzle button:nth-child({i + 1})")
        await tab.tap("#verify")
        await tab.until("document.querySelector('#verdict').innerText.includes('CITIZEN VERIFIED')")
        await tab.reload()
        await tab.until(f"{SCREEN} == 'admin'")


@run_async
async def test_the_verdict_fits_the_puzzle(tmp_path, chromium, monkeypatch):
    monkeypatch.setattr("panel.captcha.new_puzzle", lambda rng, previous=None: PUZZLES["private_ip"](rng))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_captcha(tab)
        await tab.tap("#verify")
        await tab.until("document.querySelector('#verdict').innerText == 'MODEL CITIZENS KNOW THEIR SUBNETS'")


@run_async
async def test_every_touch_counts_exactly_once(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelector('.tile')")
        await tab.tap("#admin-button")
        await tab.until("document.querySelectorAll('#puzzle button').length == 9")
        pressed = "document.querySelector('#puzzle button').getAttribute('aria-pressed')"
        await tab.tap("#puzzle button")
        assert await tab.eval(pressed) == "true"
        await tab.rest(700, 300)  # someone leans on the edge
        await tab.tap("#puzzle button")
        await tab.until(f"{pressed} == 'false'")
