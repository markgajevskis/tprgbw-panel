"""The RADIO tab in a real browser."""

import asyncio

import pytest

from .helpers import MISFITS, QUARTER, Clock, fake_home, open_admin, run_async, running_panel, soon

QUIET = [5] * 16


def noise(**channels):
    """What the pretend stick measures: noise(c15=80) is 80 percent on channel 15 and little elsewhere."""
    return [channels.get(f"c{n}", 5) for n in range(11, 27)]


async def scan(tab, fake, percent):
    fake.noise = percent
    before = await tab.eval("document.querySelector('#noise').innerHTML")
    await tab.until("!document.querySelector('#scan-noise').disabled")
    await tab.tap("#scan-noise")
    await tab.until(f"document.querySelector('#noise').innerHTML != {before!r} && document.querySelector('#noise .now')")


@run_async
async def test_a_scan_draws_the_noise_on_every_channel(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await tab.until("document.querySelector('#radio-title').innerText == 'CHANNEL 15'")
        assert "hasn't been measured" in await tab.text("#radio-text")
        await scan(tab, fake, [62, 78, 81, 55, 24, 58, 83, 88, 71, 33, 12, 8, 10, 9, 6, 100])
        heights = await tab.eval("[...document.querySelectorAll('#noise .now')].map(e => e.getBoundingClientRect().height)")
        assert [round(height / heights[-1] * 100) for height in heights] == pytest.approx(fake.noise, abs=1)
        assert await tab.eval("document.querySelector('#noise .own').dataset.channel") == "15"
        assert await tab.eval("[...document.querySelectorAll('#noise .channel text.number')].map(e => e.textContent).join()") \
            == ",".join(map(str, range(11, 27)))
        assert await tab.text("#radio-title") == "CHANNEL 15 IS QUIET"
        await tab.until("document.querySelector('#radio-text').innerText.startsWith('Measured')")
        assert "24 %" in await tab.eval("document.querySelector('#noise .own').textContent")
        assert (await tab.text("#scan-noise")).startswith("SCAN (")  # the next one has to wait


@run_async
async def test_the_average_is_marked_and_a_touch_tells_all_values(tmp_path, chromium):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await scan(tab, fake, noise(c20=90))
        clock.ahead += 31
        await scan(tab, fake, noise(c20=30))
        await tab.tap("#noise [data-channel='20'] .hit")
        await tab.until("document.querySelector('#radio-text').innerText == "
                        "'Channel 20: 30 % now, 60 % on average, 90 % at most.'")
        now, average = await tab.eval("""['.now', '.average'].map(part =>
            document.querySelector(`#noise [data-channel='20'] ${part}`).getBoundingClientRect().top)""")
        assert now - 60 < average < now - 40
        assert "24 h average" in await tab.text("#noise-key")
        assert await tab.text("#radio-title") == "CHANNEL 15 IS MOSTLY QUIET"
        await tab.tap("#noise [data-channel='20'] .hit")
        await tab.until("document.querySelector('#radio-text').innerText.startsWith('Measured')")


@run_async
async def test_the_average_shows_even_if_the_noise_stays_the_same(tmp_path, chromium):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await scan(tab, fake, QUIET)
        clock.ahead += 31
        home.panel.scan_noise()
        await tab.until("document.querySelector('#average-key').checkVisibility()")
        assert await tab.eval("getComputedStyle(document.querySelector('#noise .average')).display") != "none"


@run_async
async def test_the_own_lamps_are_told_apart_from_noise(tmp_path, chromium):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await scan(tab, fake, noise(c14=30, c15=94, c16=40))
        assert await tab.text("#radio-title") == "CHANNEL 15 IS QUIET"
        solid, dashed, label = [await tab.eval(f"(r => [r.top, r.bottom])(document.querySelector('#noise .own {part}').getBoundingClientRect())")
                                for part in (".now", ".lamps", ".value")]
        assert (dashed[1] - solid[1]) == pytest.approx(solid[0] - solid[1], abs=2) and label[1] <= dashed[0]
        assert (solid[1] - dashed[0]) / (solid[1] - solid[0]) == pytest.approx(94 / 35, abs=.1)
        assert "94 %" in await tab.eval("document.querySelector('#noise .own').textContent")
        assert await tab.text("#noise-key") == "noise now lamp messages"
        await tab.tap("#noise [data-channel='15'] .hit")
        await tab.until("document.querySelector('#radio-text').innerText == 'Channel 15: 94 % now, with the messages of your own "
                        "lamps. Without them about 35 % now and 35 % on average.'")
        assert await tab.eval(MISFITS) == []
        clock.ahead += 31
        await scan(tab, fake, noise(c14=30, c15=7, c16=40))  # none of them has talked
        assert await tab.eval("document.querySelector('#noise .lamps')") is None
        assert "messages" not in await tab.text("#noise-key")


@run_async
async def test_a_touch_never_brings_back_old_values(tmp_path, chromium):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await scan(tab, fake, QUIET)
        await tab.until("document.querySelector('#scan-noise').innerText.startsWith('SCAN (')")
        clock.ahead += 95
        await tab.until("document.querySelector('#scan-noise').innerText == 'SCAN'")
        await tab.tap("#noise [data-channel='20'] .hit")
        assert (await tab.text("#radio-text")).startswith("Channel 20")
        assert await tab.text("#scan-noise") == "SCAN"


@pytest.mark.parametrize("percent, title, text", [
    (noise(c14=80, c15=80, c16=80, c25=20, c20=60), "CHANNEL 15 IS LOUD", "Channel 25 is clearly better"),
    (noise(c14=80, c15=80, c16=80, c25=70, c20=70), "CHANNEL 15 IS LOUD", "No other channel is clearly better"),
    (noise(c14=50, c15=50, c16=50), "CHANNEL 15 HAS SOME NOISE", "Zigbee copes with that"),
])
@run_async
async def test_a_noisy_channel(tmp_path, chromium, percent, title, text):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await scan(tab, fake, percent)
        await tab.until(f"document.querySelector('#radio-title').innerText == '{title}'")
        assert text in await tab.text("#radio-text")
        assert await tab.eval(MISFITS) == []


# --- the noise over time

def pixel(column, channel, columns=96):
    """The colour in the middle of a field."""
    width = 672 / columns
    return f"[...document.querySelector('#history').getContext('2d').getImageData({30 + (column + .5) * width}, " \
           f"{(channel - 11) * 17 + 8}, 1, 1).data].slice(0, 3).join()"


async def slide(tab, *places, columns=96):
    """Put a finger on a field of the graph, and move it on to others."""
    box = await tab.eval("(r => [r.x, r.y])(document.querySelector('#history').getBoundingClientRect())")
    await tab._touch([(box[0] + 30 + (column + .5) * 672 / columns, box[1] + (channel - 11) * 17 + 8) for column, channel in places])


def write_log(tmp_path, *scans):
    (tmp_path / "noise.csv").write_text("".join(f"x,{at},{','.join(map(str, values))}\n" for at, values in scans))


@run_async
async def test_the_noise_over_time_is_a_map(tmp_path, chromium):
    write_log(tmp_path, *((QUARTER - 900 * n, noise(c20=10 * n, c25=100)) for n in range(9, 0, -1)))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await tab.tap("#open-history")
        await tab.until(f"{pixel(94, 25)} == '227,245,216'")
        assert await tab.eval("document.querySelector('[data-tab=radio]').getAttribute('aria-pressed')") == "true"
        assert await tab.eval("document.querySelector('[data-days=\"1\"]').getAttribute('aria-pressed')") == "true"
        shades = [sum(map(int, (await tab.eval(pixel(95 - n, 20))).split(","))) for n in range(1, 10)]
        assert shades == sorted(shades) and shades[0] < shades[4] - 60 < shades[8] - 120  # the noisier, the brighter
        assert await tab.eval(pixel(95, 25)) == await tab.eval(pixel(50, 25)) == "3,18,2"  # nobody has measured then
        assert await tab.eval(MISFITS) == []


@run_async
async def test_a_finger_on_the_map_reads_the_value(tmp_path, chromium):
    write_log(tmp_path, (QUARTER - 1800, noise(c12=33)), (QUARTER - 900, noise(c15=44)))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        labels = home.panel.noise_over_time(1)["labels"]
        await open_admin(home, tab, "radio")
        await tab.tap("#open-history")
        await tab.until(f"{pixel(94, 15)} != '3,18,2'")
        text = "document.querySelector('#history-text').innerText"
        assert (await tab.eval(text)).startswith("Bright means noisy. On channel 15 your own lamps count, too.")
        await slide(tab, (93, 12))
        await tab.until(f"{text} == 'Channel 12, {labels[93]}: 33 %'")
        await slide(tab, (93, 12), (93, 14), (94, 15))  # it follows the finger
        await tab.until(f"{text} == 'Channel 15, {labels[94]}: 44 %'")
        await slide(tab, (20, 26))
        await tab.until(f"{text} == 'Channel 26, {labels[20]}: no scan'")
        await tab.tap("[data-days='7']")
        await tab.until(f"{text}.startsWith('Bright means noisy.')")
        await slide(tab, (167, 12), columns=168)
        await tab.until(f"/^Channel 12, \\w+ \\d\\d:00 to \\d\\d:00: \\d+ % on average$/.test({text})")
        await tab.tap("#history-back")
        await tab.until("document.querySelector('#tab-radio').checkVisibility() && !document.querySelector('#tab-history').checkVisibility()")


@run_async
async def test_a_new_scan_appears_on_the_open_map(tmp_path, chromium):
    clock = Clock()
    write_log(tmp_path, (QUARTER - 900, QUIET))
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await tab.tap("#open-history")
        await tab.until(f"{pixel(94, 25)} != '3,18,2'")
        assert await tab.eval(pixel(95, 25)) == "3,18,2"
        home.panel.scan_noise()
        await tab.until(f"{pixel(95, 25)} != '3,18,2'")


@run_async
async def test_the_map_moves_on_without_new_scans(tmp_path, chromium):
    write_log(tmp_path, (QUARTER - 900, QUIET))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await tab.tap("#open-history")
        await tab.until(f"{pixel(94, 25)} != '3,18,2'")
        wall = home.panel.wall
        home.panel.wall = lambda: wall() + 900
        await tab.eval("Date.now = (now => () => now() + 900_000)(Date.now)")
        await tab.until(f"{pixel(93, 25)} != '3,18,2' && {pixel(94, 25)} == '3,18,2'")


@run_async
async def test_an_empty_log_says_so(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await tab.tap("#open-history")
        await tab.until("document.querySelector('#history-text').innerText.startsWith('Nothing recorded yet.')")
        assert await tab.eval(MISFITS) == []


@run_async
async def test_a_stick_that_cant_measure(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        fake.noise = [-0.4] * 16  # the pretend stick adds 0.4
        await tab.until("!document.querySelector('#scan-noise').disabled")
        await tab.tap("#scan-noise")
        await tab.until("document.querySelector('#radio-text').innerText.includes('Some sticks can')")
        assert await tab.eval("document.querySelectorAll('#noise .now').length") == 0


@run_async
async def test_while_it_measures(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        fake.noise_delay = 1.0
        await open_admin(home, tab, "radio")
        await tab.until("!document.querySelector('#scan-noise').disabled")
        await tab.tap("#scan-noise")
        await tab.until("document.querySelector('#scan-noise').innerText == 'SCANNING'")
        assert "hold still" in await tab.text("#radio-text")
        assert await tab.eval("document.querySelector('#scan-noise').disabled")


@run_async
async def test_the_health_of_every_lamp(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        row = "document.querySelector('#radio-lamps > :nth-child(%d)').innerText.replace(/\\s+/g, ' ').trim()"
        await tab.until(f"{row % 1} == 'Lamp 1 fair 0 0'")
        fake.lamps[0].rssi = -61  # some sticks tell it
        await tab.until(f"{row % 1} == 'Lamp 1 −61 dBm 0 0'")
        await soon(lambda: home.panel._lamps.has_spoken(fake.lamps[1].ieee), 5)  # else it was gone from the start
        fake.lamps[1].available = False
        await tab.until(f"{row % 2} == 'Lamp 2 OFFLINE 1 0'")
        home.panel._radio._failed_updates[fake.lamps[2].ieee] = 2
        await tab.until(f"/ 0 2$/.test({row % 3})")
        assert await tab.eval("getComputedStyle(document.querySelector('#radio-lamps > :nth-child(2)')).color") \
            == "rgb(242, 137, 49)"


@run_async
async def test_a_long_list_scrolls_and_isnt_replaced_meanwhile(tmp_path, chromium):
    async with fake_home(20) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab, "radio")
        await tab.swipe("#radio-lamps", -200)
        await tab.until("document.querySelector('#radio-lamps').scrollTop > 100")
        await asyncio.sleep(2.3)  # new data arrived
        assert await tab.eval("document.querySelector('#radio-lamps').scrollTop") > 100
