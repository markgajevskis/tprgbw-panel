"""The checkout popups in a real browser."""

import asyncio

import pytest

from panel.gag import POPUPS

from .helpers import MISFITS, fake_home, run_async, running_panel, soon

ACTIVE = "document.querySelector('.tile.active')?.dataset.mode"
OPEN = "document.querySelector('#gag').checkVisibility()"


def force(home, popup, control=False):
    home.panel.gag.after_mode_change = lambda now: popup
    home.panel.gag.control_follows = lambda: control


async def trigger(tab, mode="solid"):
    await tab.until("document.querySelector('.tile')")
    await tab.tap(f"[data-mode={mode}]")
    await tab.until(OPEN)


async def says(tab, text):
    await tab.until(f"document.querySelector('#gag').innerText.replace(/\\s+/g, ' ').includes({text!r})")


@pytest.mark.parametrize("popup", POPUPS)
@run_async
async def test_every_popup_fits_and_has_an_english_line(tmp_path, chromium, popup):
    async with fake_home(20) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.eval("document.fonts.ready")
        force(home, None)
        for mode in ("rainbow", "citizens", "fireside", "blinkenlights", "putzlicht", "off"):
            home.panel.visitor_selects_mode(mode)  # the longest receipt
        force(home, popup)
        await trigger(tab)
        await asyncio.sleep(0.3)
        assert await tab.eval(MISFITS) == []
        assert len(await tab.text("#gag small")) > 10
        for _ in range(2):  # and every step after it
            if await tab.eval("document.querySelector('#gag button')?.checkVisibility()"):
                await tab.tap("#gag button")
                await asyncio.sleep(0.4)
                assert await tab.eval(MISFITS) == []


@run_async
async def test_a_tile_next_to_the_popup_still_works(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        force(home, "ablagebereich")
        await trigger(tab, "blahaj")
        force(home, None)
        await tab.tap("[data-mode=rainbow]")
        assert not await tab.eval(OPEN) and await tab.eval(ACTIVE) == "rainbow"
        await soon(lambda: home.panel.state()["mode"] == "rainbow")


@run_async
async def test_it_closes_by_itself(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=10) as tab:
        force(home, "ablagebereich")
        await trigger(tab)
        for _ in range(14):  # longer than the 1.2 seconds that twelve last here
            await tab.tap("#gag h2")
            await asyncio.sleep(0.1)
        assert await tab.eval(OPEN)
        await tab.until(f"!{OPEN}")
        assert await tab.eval(ACTIVE) == "solid"


@run_async
async def test_it_leaves_with_the_start_screen(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        force(home, "altersfreigabe")
        await trigger(tab)
        await tab.tap("#admin-button")
        await tab.tap("#captcha-back")
        assert not await tab.eval(OPEN)


@pytest.mark.parametrize("missing, verdict", [(0, "5 VON 5 LAMPEN. VORBILDLICH."), (1, "4 VON 5 LAMPEN. WIR MÜSSEN REDEN.")])
@run_async
async def test_the_inspection_counts_the_real_lamps(tmp_path, chromium, missing, verdict):
    async with fake_home(5) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        for lamp in fake.lamps[:missing]:
            lamp.available = False
        await tab.until(f"document.querySelector('#lamps').innerText.startsWith('{5 - missing}')")
        force(home, "kontrolle")
        await trigger(tab)
        await says(tab, "Barbara ist gleich bei Ihnen")
        await says(tab, verdict)
        assert await tab.eval("document.querySelectorAll('#gag li').length") == 5
        assert await tab.eval("document.querySelectorAll('#gag li.gone').length") == missing


@run_async
async def test_an_inspection_of_very_many_lamps_fits(tmp_path, chromium):
    async with fake_home(61) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=5) as tab:
        await tab.until("document.querySelector('#lamps').innerText.startsWith('61')")
        force(home, "kontrolle")
        await trigger(tab)
        await says(tab, "61 VON 61 LAMPEN.")
        assert "+ 32 weitere" in await tab.text("#gag ul")
        assert await tab.eval(MISFITS) == []


@run_async
async def test_honesty(tmp_path, chromium):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        force(home, "angesteuert")
        await trigger(tab)
        await says(tab, "HABEN SIE ALLE LAMPEN ANGESTEUERT?")
        await tab.tap("#gag button:nth-of-type(2)")
        await says(tab, "DANN ABER ZÜGIG.")
        await tab.until(f"!{OPEN}")
        force(home, "angesteuert", control=True)
        await trigger(tab, "off")
        await tab.tap("#gag button")
        await says(tab, "DANKE FÜR IHRE EHRLICHKEIT.")
        await says(tab, "2 VON 2 LAMPEN. VORBILDLICH.")


@run_async
async def test_the_receipt(tmp_path, chromium):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.tap("[data-mode=putzlicht]")
        await soon(lambda: home.panel.state()["mode"] == "putzlicht")
        force(home, "kassenbon")
        await trigger(tab, "blahaj")
        await tab.tap("#gag button")
        await says(tab, "PUTZLICHT 0,00 € BLÅHAJ 0,00 €")
        await says(tab, "SUMME 0,00 €")
        await says(tab, "GEZAHLT MIT: SOCIAL CREDIT")


@run_async
async def test_old_enough(tmp_path, chromium):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        force(home, "altersfreigabe")
        await trigger(tab)
        await tab.tap("#gag button")
        await says(tab, "SIE SEHEN ALT GENUG AUS.")
        await tab.until(f"!{OPEN}")
