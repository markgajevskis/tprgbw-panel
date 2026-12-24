from random import Random

import pytest

from panel.gag import CHANCE, POPUPS, Gag
from panel.options import POPUP_RATES

from .helpers import fake_home, run_async, running_panel, soon


def test_every_option_has_a_chance():
    assert set(CHANCE) == set(POPUP_RATES)


@pytest.mark.parametrize("rate, chance", [("off", 0), ("rare", 1 / 20), ("normal", 1 / 8), ("often", 1 / 3)])
def test_how_often_it_appears(rate, chance):
    gag, changes = Gag(rate, Random(1)), 100_000
    shown = sum(gag.after_mode_change(200.0 * n) is not None for n in range(changes))
    assert shown == pytest.approx(chance * changes, rel=0.1)


def test_never_twice_within_three_minutes():
    gag = Gag("often", Random(2))
    times = [now for now in range(0, 100_000) if gag.after_mode_change(float(now))]
    assert len(times) > 100 and min(b - a for a, b in zip(times, times[1:])) >= 180


def test_all_popups_appear_and_never_the_same_twice_in_a_row():
    gag = Gag("often", Random(3))
    shown = [popup for n in range(3000) if (popup := gag.after_mode_change(200.0 * n))]
    assert set(shown) == set(POPUPS) and all(a != b for a, b in zip(shown, shown[1:]))


@run_async
async def test_only_the_tapped_page_gets_it_and_the_mode_has_started(tmp_path):
    async with fake_home(4) as fake, running_panel(fake, tmp_path) as home:
        home.panel.gag.after_mode_change = lambda now: "kontrolle"
        fake.lamps[1].available = False
        one, two = await home.page(), await home.page()
        await soon(lambda: one.state["online"] == 3)
        await one.send("mode", id="solid")
        await soon(lambda: "gag" in one.last)
        await soon(lambda: fake.lamps[0].level == 203)
        gag = one.last["gag"]
        assert gag["popup"] == "kontrolle" and gag["receipt"] == ["ONE COLOUR"] and isinstance(gag["control"], bool)
        assert [(lamp["name"], lamp["online"]) for lamp in gag["lamps"]] == [
            ("Lamp 1", True), ("Lamp 2", False), ("Lamp 3", True), ("Lamp 4", True)]
        assert two.count("gag") == 0


@run_async
async def test_the_same_mode_again_or_a_paused_panel_does_not_count(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        asked = []
        home.panel.gag.after_mode_change = asked.append
        page = await home.page()
        for mode in ("solid", "solid", "solid"):
            await page.send("mode", id=mode)
        await soon(lambda: page.state["mode"] == "solid")
        assert len(asked) == 1
        fake.set_update(fake.lamps[0].ieee, 10)
        await soon(lambda: page.state["status"] == "update")
        await page.send("mode", id="rainbow")
        await soon(lambda: page.state["mode"] == "rainbow")
        assert len(asked) == 1


@run_async
async def test_the_receipt_lists_the_last_modes(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        for mode in ("rainbow", "citizens", "off", "solid", "blahaj", "putzlicht", "fireside"):
            await page.send("mode", id=mode)
        home.panel.gag.after_mode_change = lambda now: "kassenbon"
        await page.send("mode", id="blinkenlights")
        await soon(lambda: "gag" in page.last)
        assert page.last["gag"]["receipt"] == ["OFF", "ONE COLOUR", "BLÅHAJ", "PUTZLICHT", "FIRESIDE.MP4", "BLINKENLIGHTS"]
