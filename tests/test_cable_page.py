"""The CABLE tab in a real browser."""

import asyncio
from itertools import cycle

import pytest

from dev.fake_cable import WiredLamp

from .helpers import MISFITS, MISLEADING, both_ways, open_admin, run_async, soon

pytestmark = pytest.mark.usefixtures("quick_cable", "quick_way")
PRESSED = "document.querySelector('#ways [aria-pressed=true]').innerText"


@run_async
async def test_without_an_adapter_it_says_what_to_do(tmp_path, chromium):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        assert await tab.eval(PRESSED) == "AUTO"
        assert "Zigbee is in use and reaches 3 lamps" in await tab.text("#way-text")
        assert await tab.eval("document.querySelectorAll('#cable-steps li').length") == 3
        assert not await tab.eval("document.querySelector('#cable-lamps').checkVisibility()")
        assert await tab.eval(MISFITS) == []


@run_async
async def test_with_lamps_on_the_cable(tmp_path, chromium):
    async with both_ways(tmp_path) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#way-text').innerText.startsWith('The cable is in use and reaches 3 lamps')")
        assert await tab.text("#cable-title") == "ON THE CABLE 3 / 3"
        assert "1a86 USB Serial" in await tab.text("#cable-text")
        await tab.until("/^Lamp 1 32 °C 11.9 V min 11.9 V v11$/.test("
                        "document.querySelector('#cable-lamps > *').innerText.replace(/\\s+/g, ' ').trim())")
        assert not await tab.eval("document.querySelector('#cable-steps').checkVisibility()")
        cable.lamp(2).powered = False
        await tab.until("/^Lamp 2 OFFLINE$/.test("
                        "document.querySelector('#cable-lamps > :nth-child(2)').innerText.replace(/\\s+/g, ' ').trim())")
        assert await tab.text("#cable-title") == "ON THE CABLE 2 / 3"
        assert await tab.eval(MISFITS) == []


@run_async
async def test_a_loose_plug_shows_on_its_lamp(tmp_path, chromium):
    async with both_ways(tmp_path) as (fake, cable, home), chromium.tab(home.url) as tab:
        plug = cycle(["", "", "broken", ""])
        cable.lamp(2).fault = lambda frame: next(plug)
        await open_admin(home, tab, "cable")
        row = "document.querySelector('#cable-lamps > :nth-child(%d)').innerText.replace(/\\s+/g, ' ').trim()"
        await tab.until(f"/^Lamp 2 32 °C 11.9 V [12]\\d % lost v11$/.test({row % 2})", 8)
        await tab.until(f"{row % 3} == 'Lamp 3 32 °C 11.9 V min 11.9 V v11'")
        assert await tab.eval(MISFITS) == []


@run_async
async def test_the_switch_works_at_once(tmp_path, chromium):
    async with both_ways(tmp_path) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#way-text').innerText.startsWith('The cable is in use')")
        await tab.tap("#ways [data-way=zigbee]")
        await tab.until("document.querySelector('#way-text').innerText.startsWith('Zigbee is in use')", 1)
        assert await tab.eval(PRESSED) == "ZIGBEE"
        await tab.tap("#ways [data-way=cable]")
        await tab.until("document.querySelector('#way-text').innerText.startsWith('The cable is in use')", 1)


@pytest.mark.parametrize("in_use", ["zigbee", "cable"])
@run_async
async def test_a_lamp_on_the_cable_shows_no_signal_bars(tmp_path, chromium, in_use):
    async with both_ways(tmp_path, zigbee=9, wired=1) as (fake, cable, home), chromium.tab(home.url) as tab:
        fake.lamps[8].available = False
        home.panel.choose_way(in_use)
        await open_admin(home, tab)
        await tab.until("document.querySelector('#over').innerText.replace(/\\s+/g, ' ') == '7 over Zigbee 1 by cable'")
        assert (await tab.text("#connected-title"), await tab.text("#connected")) == ("LAMPS CONNECTED", "8 / 9")
        await tab.until("/^Lamp 1 \\d+ s ago 32 °C ›$/.test(document.querySelector('#lamp-list > *').innerText.replace(/\\s+/g, ' ').trim())")
        assert await tab.eval("""[...document.querySelectorAll('#lamp-list li')].map(row =>
            ['.bars', '.wire'].map(sign => Boolean(row.querySelector(sign)?.checkVisibility())).join()).join(' ')""") \
            == " ".join(["false,true"] + ["true,false"] * 7 + ["false,false"])
        assert await tab.eval(MISFITS) == []


@run_async
async def test_the_mesh_tells_zigbee_and_cable_apart(tmp_path, chromium):
    async with both_ways(tmp_path, zigbee=10, wired=2) as (fake, cable, home), chromium.tab(home.url) as tab:
        await soon(lambda: len(home.panel.admin()["cable"]["lamps"]) == 2)
        await open_admin(home, tab, "mesh")
        await tab.until("document.querySelectorAll('#mesh .link.wire').length == 2")
        assert await tab.eval("document.querySelectorAll('#mesh .link.radio').length") == 10
        dashes = "getComputedStyle(document.querySelector('#mesh .link.%s')).strokeDasharray"
        assert await tab.eval(dashes % "wire") == "none" != await tab.eval(dashes % "radio")
        assert "Zigbee" in await tab.text("#mesh-key") and "Cable" in await tab.text("#mesh-key")
        assert await tab.eval(MISFITS) == []
        overlaps = await tab.eval("""(() => {
            const boxes = [...document.querySelectorAll('#mesh .node .dot, #mesh .node text')].map(e => e.getBoundingClientRect());
            return boxes.flatMap((a, i) => boxes.slice(i + 1).filter(b =>
                a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)).length;
        })()""")
        assert overlaps == 0
        assert await tab.eval(MISLEADING) == []
        await tab.tap("#mesh .node.cable .hit")
        await tab.until("document.querySelector('#mesh-text').innerText == '2 lamps answer on the cable.'")
        assert await tab.eval("document.querySelectorAll('#mesh .link').length") == 2
        await tab.tap("#mesh .node.cable .hit")
        await tab.tap("#mesh .node:nth-child(3) .hit")  # after the stick and the cable
        await tab.until("document.querySelector('#mesh-title').innerText == 'LAMP 1'")
        assert (await tab.text("#mesh-text")).endswith("Also on the cable.")
        assert await tab.eval("[...document.querySelectorAll('#mesh .link.wire')].map(e => e.dataset.ends).join()") == f"{fake.lamps[0].ieee} cable"
        fake.lamps[0].available = False
        await tab.until("document.querySelector('#mesh-text').innerText == 'Only on the cable.'")


@run_async
async def test_a_way_without_lamps_is_told(tmp_path, chromium):
    async with both_ways(tmp_path, zigbee=0, plugged=False) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#way-text.missing')?.innerText.startsWith('Zigbee is in use, but it reaches no lamp')")


@run_async
async def test_a_chosen_way_without_lamps_is_explained(tmp_path, chromium):
    async with both_ways(tmp_path, plugged=False) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        await tab.tap("#ways [data-way=cable]")
        await tab.until("document.querySelector('#way-text').innerText == "
                        "'Zigbee is in use and reaches 3 lamps, because the cable reaches none.'")
        assert await tab.eval(PRESSED) == "CABLE"
        assert await tab.eval(MISFITS) == []


@run_async
async def test_an_adapter_without_lamps(tmp_path, chromium):
    async with both_ways(tmp_path, wired=0) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#cable-text').innerText.includes('No lamp answers')")
        assert "1a86 USB Serial" in await tab.text("#cable-text")
        assert await tab.eval("document.querySelectorAll('#cable-steps li').length") == 3
        assert await tab.eval(MISFITS) == []


@run_async
async def test_two_lamps_with_the_same_address(tmp_path, chromium):
    async with both_ways(tmp_path, wired=2) as (fake, cable, home), chromium.tab(home.url) as tab:
        await soon(lambda: home.panel._cable.searched)
        twin = WiredLamp(2)
        twin.temperature = 40.25
        cable.lamps.append(twin)
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#cable-text.missing')?.innerText == "
                        "\"Can't read the answers from address 2. Check its plug, then look for a second lamp with this address.\"")
        assert await tab.eval(MISFITS) == []


@run_async
async def test_noise_on_the_cable(tmp_path, chromium):
    async with both_ways(tmp_path, wired=0) as (fake, cable, home), chromium.tab(home.url) as tab:
        cable.stray = bytes(range(0x90, 0xB0))
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#cable-text.missing')?.innerText.includes('Only noise on the cable')")
        assert await tab.eval(MISFITS) == []


@run_async
async def test_a_stick_nobody_knows_yet(tmp_path, chromium):
    async with both_ways(tmp_path, zigbee=1) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        home.panel._stick, home.panel._stick_at = None, float("inf")  # Home Assistant hasn't told it yet
        cable.pull_out()
        await tab.until("document.querySelector('#cable-text').innerText.includes('which port the Zigbee stick uses')")


@run_async
async def test_scans_that_cant_run_now_arent_offered(tmp_path, chromium):
    async with both_ways(tmp_path) as (fake, cable, home), chromium.tab(home.url) as tab:
        await soon(lambda: home.panel._way.active == "cable")
        await open_admin(home, tab, "radio")
        await tab.until("!document.querySelector('#scan-noise').disabled")
        fake.set_update(fake.lamps[0].ieee, 40)  # over the cable the modes go on, but the stick is busy
        await tab.until("document.querySelector('#scan-noise').disabled")
        await tab.tap("[data-tab=mesh]")
        assert await tab.text("#scan") == "SCAN" and await tab.eval("document.querySelector('#scan').disabled")
        fake.set_update(fake.lamps[0].ieee, None)
        await tab.until("!document.querySelector('#scan').disabled")


@run_async
async def test_a_full_cable_fits(tmp_path, chromium):
    async with both_ways(tmp_path, wired=30) as (fake, cable, home), chromium.tab(home.url) as tab:
        await open_admin(home, tab, "cable")
        await tab.until("document.querySelector('#cable-title').innerText == 'ON THE CABLE 30 / 30'", 10)
        assert await tab.eval("document.querySelector('#cable-lamps').getBoundingClientRect().bottom") <= 480
        await tab.swipe("#cable-lamps", -200)
        await tab.until("document.querySelector('#cable-lamps').scrollTop > 100")
        await asyncio.sleep(2.3)
        assert await tab.eval("document.querySelector('#cable-lamps').scrollTop") > 100
