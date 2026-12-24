"""The page of a single lamp in a real browser: what is known about it, how it has been doing, and its log."""

import asyncio
import re

import pytest

from .helpers import MISFITS, QUARTER, Clock, both_ways, fake_home, open_admin, run_async, running_panel, soon

LEFT, WIDTH = 40, 480  # where the graphs are, in the picture
OPEN = "document.querySelector('#tab-lamp').checkVisibility()"


def first_lamp(ending):
    return f"54:0f:57:ff:fe:00:00:{ending:02x}"


def write_past(tmp_path, *rows):
    """Rows of the file for lamp 1: how many times five minutes ago, connected in percent, link quality, temperature, supply."""
    (tmp_path / "lamps.csv").write_text("".join(
        f"x,{QUARTER - 300 * ago},{first_lamp(1)},Lamp 1,{','.join(map(str, values))}\n" for ago, *values in rows))


async def open_lamp(home, tab, number=1):
    await open_admin(home, tab)
    await tab.tap(f"#lamp-list > :nth-child({number})")
    await tab.until(OPEN)
    await tab.until("document.querySelector('#lamp-graphs .line')")


async def touch_graph(tab, *columns, of=288):
    """Put a finger on a column of the graphs, and move it on to others."""
    x, y = await tab.eval("(r => [r.x, r.y])(document.querySelector('#lamp-graphs').getBoundingClientRect())")
    await tab._touch([(x + LEFT + (column + .5) * WIDTH / of, y + 100) for column in columns])


def graph(name, part="value"):
    return f"document.querySelector('#lamp-graphs [data-graph={name}] .{part}')?.textContent"


@run_async
async def test_a_tap_on_a_lamp_opens_its_page(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_lamp(home, tab, 2)
        assert await tab.text("#lamp-name") == "LAMP 2"
        await tab.until("/^On Zigbee, heard \\d+ s ago$/.test(document.querySelector('#lamp-state').innerText)")
        assert await tab.eval("document.querySelector('[data-tab=status]').getAttribute('aria-pressed')") == "true"
        assert await tab.eval("document.querySelector('[data-hours=\"24\"]').getAttribute('aria-pressed')") == "true"
        facts = await tab.text("#lamp-facts")
        for fact in ("Signal good", "From the stick direct", "Firmware v9", "Drop-outs 0 in ", first_lamp(2)):
            assert fact in facts, facts
        assert "Supply" not in facts and "Cable" not in facts and "Failed" not in facts
        await tab.until("/^\\d\\d:\\d\\d panel started$/.test(document.querySelector('#lamp-log').innerText.replace(/\\s+/g, ' ').trim())")
        await tab.until(f"{graph('quality')} == '{fake.lamps[1].lqi} of 255'")
        assert await tab.eval(graph("temperature")) == "30.0 °C" and await tab.eval(graph("supply")) is None
        assert await tab.eval(MISFITS) == []
        await tab.tap("#lamp-back")
        await tab.until("document.querySelector('#tab-status').checkVisibility() && !document.querySelector('#tab-lamp').checkVisibility()")


@run_async
async def test_the_graphs_have_gaps_where_nothing_is_known(tmp_path, chromium):
    write_past(tmp_path, (9, 100, 160, 30.0, ""), (8, 100, 180, 31.0, ""), (7, 40, "", 31.5, ""), (6, 100, 170, 32.0, ""), (4, 0, "", "", ""))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        fake.statistics_work = False
        await open_lamp(home, tab)
        await tab.until("document.querySelectorAll('#lamp-graphs .band .on').length >= 2")
        line = await tab.eval("document.querySelector('#lamp-graphs [data-graph=quality] .line').getAttribute('d')")
        parts = [part.split() for part in line.split("M")[1:]]
        assert [len(part) for part in parts][:2] == [2, 1]  # two points, a single one, and what is measured now
        (x1, y1), (x2, y2), (x3, y3) = [tuple(map(float, point.replace("L", "").replace("h0", "").split(","))) for point in (*parts[0], *parts[1][:1])]
        assert x2 - x1 == pytest.approx(WIDTH / 288, abs=.1) and x3 - x2 == pytest.approx(2 * WIDTH / 288, abs=.1)
        assert y2 < y3 < y1  # a better link is higher up
        lost = await tab.eval("[...document.querySelectorAll('#lamp-graphs .band .lost')].map(e => e.getBoundingClientRect().width)")
        assert len(lost) == 2 and min(lost) >= 2
        await tab.until("document.querySelector('#lamp-graphs .share').textContent == '73.3 % of the time'", 13)  # also with the lamp's own value


@run_async
async def test_a_finger_on_the_graphs_reads_all_values_of_that_time(tmp_path, chromium):
    write_past(tmp_path, *((ago, 100, 240 - ago, 20 + ago / 10, "") for ago in range(1, 40)))
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=10) as tab:
        fake.statistics_work = False
        await open_lamp(home, tab)
        labels = home.panel._diary.history(first_lamp(1), 24, home.panel.wall())["labels"]
        await tab.until(f"{graph('quality', 'line')} !== undefined")
        await touch_graph(tab, 287 - 30)
        await tab.until(f"{graph('quality')} == '210 of 255' && {graph('temperature')} == '23.0 °C'")
        assert await tab.eval("document.querySelector('#lamp-graphs .cursor text').textContent") == labels[287 - 30]
        await touch_graph(tab, 287 - 30, 287 - 20, 287 - 10)  # it follows the finger
        await tab.until(f"{graph('quality')} == '230 of 255'")
        await touch_graph(tab, 3)
        await tab.until(f"{graph('quality')} == 'no data'")
        assert await tab.eval(MISFITS) == []
        await touch_graph(tab, -10)  # beside the graphs, so the first column
        await tab.until(f"document.querySelector('#lamp-graphs .cursor text').textContent == '{labels[0]}'")
        await tab.until("!document.querySelector('#lamp-graphs .cursor')", 4)  # lets go by itself, 15 seconds in reality
        await tab.until(f"{graph('quality')} == '{fake.lamps[0].lqi} of 255'")


@run_async
async def test_an_hour_a_day_and_a_week(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_lamp(home, tab)
        points = "document.querySelector('#lamp-graphs [data-graph=temperature] .line').getAttribute('d').split(' ').length"
        for hours, most, mark in ((168, 168, r"[A-Z][a-z]{2} \d+"), (1, 360, r"\d\d:\d0"), (24, 288, r"\d\d:00")):
            await tab.tap(f"[data-hours='{hours}']")
            await tab.until(f"document.querySelector('[data-hours=\"{hours}\"]').getAttribute('aria-pressed') == 'true'")
            await tab.until(f"document.querySelector('#lamp-graphs .line') && {points} > {most} * .9 && {points} <= {most}")
            marks = await tab.eval("[...document.querySelectorAll('#lamp-graphs .time')].map(e => e.textContent)")
            assert 5 <= len(marks) <= 9 and all(re.fullmatch(mark, text) for text in marks), marks
            assert await tab.eval(MISFITS) == []
            assert await tab.eval("""(boxes => boxes.some((box, i) => i && box.left < boxes[i - 1].right + 4))(
                [...document.querySelectorAll('#lamp-graphs .time')].map(e => e.getBoundingClientRect()))""") is False


@run_async
async def test_a_lamp_on_the_cable_shows_its_supply(tmp_path, chromium, quick_cable, quick_way):
    async with both_ways(tmp_path, zigbee=2, wired=3) as (fake, cable, home), chromium.tab(home.url) as tab:
        await soon(lambda: home.panel.state()["online"] == 3)
        await open_admin(home, tab)
        await tab.tap("#lamp-list > :nth-child(1)")
        await tab.until(f"{graph('supply')} == '11.9 V'")
        await tab.until("/^On Zigbee and cable, heard \\d+ s ago$/.test(document.querySelector('#lamp-state').innerText)")
        facts = await tab.text("#lamp-facts")
        for fact in ("Cable address 1", "Supply 11.9 V, min 11.9 V", "Switched on ", "Firmware v11"):
            assert fact in facts, facts
        assert "10.8 V" in await tab.eval(graph("supply", "title"))
        top, limit, bottom = await tab.eval("""[...document.querySelectorAll('#lamp-graphs [data-graph=supply] :is(.edge, .limit)')]
            .map(e => e.getBoundingClientRect().top).sort((a, b) => a - b)""")
        assert (bottom - limit) / (bottom - top) == pytest.approx(0.3 / 2, abs=.03)  # 10.8 between 10.5 and 12.5
        assert await tab.eval(MISFITS) == []
        await tab.tap("#lamp-back")
        await tab.tap("#lamp-list > :nth-child(3)")  # this one is only on the cable
        await tab.until("/^On the cable, heard \\d+ s ago$/.test(document.querySelector('#lamp-state').innerText)")
        facts = await tab.text("#lamp-facts")
        assert "Cable address 3" in facts and "stick" not in facts and "Zigbee" not in facts
        await tab.until(f"{graph('supply')} == '11.9 V'")
        assert await tab.eval(graph("quality")) is None
        assert await tab.eval(MISFITS) == []


@run_async
async def test_a_lamp_that_is_gone(tmp_path, chromium):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await soon(lambda: home.panel._lamps.has_spoken(fake.lamps[1].ieee))
        await open_lamp(home, tab, 2)
        fake.lamps[1].available = False
        await tab.until("/^OFFLINE for \\d+ s$/.test(document.querySelector('#lamp-state').innerText)")
        assert await tab.eval("getComputedStyle(document.querySelector('#lamp-state')).color") == "rgb(242, 137, 49)"
        facts = await tab.text("#lamp-facts")
        assert "Signal" not in facts and "stick" not in facts and "Drop-outs 1 in " in facts
        assert await tab.eval(graph("quality")) == "no data"
        fake.remove_lamp(fake.lamps[1].ieee)  # somebody deletes it in Home Assistant
        await tab.until("document.querySelector('#tab-status').checkVisibility() && !document.querySelector('#tab-lamp').checkVisibility()")


@run_async
async def test_the_page_stays_open_over_a_reload_and_keeps_up(tmp_path, chromium):
    clock = Clock()
    async with fake_home(2) as fake, running_panel(fake, tmp_path, clock=clock) as home, chromium.tab(home.url, hurry=10) as tab:
        await open_lamp(home, tab, 2)
        await tab.reload()
        await tab.until(f"{OPEN} && document.querySelector('#lamp-name').innerText == 'LAMP 2' && document.querySelector('#lamp-graphs .line')")
        home.panel._diary._log[fake.lamps[1].ieee].append((QUARTER, "restarted"))
        await tab.until("document.querySelector('#lamp-log').innerText.includes('restarted')", 13)
        await tab.tap("[data-tab=mesh]")
        await tab.tap("[data-tab=status]")
        await tab.until("document.querySelector('#tab-status').checkVisibility()")


@run_async
async def test_a_mouse_can_open_a_lamp_while_the_list_is_renewed(tmp_path, chromium):
    async with fake_home(2) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.press("#lamp-list > :nth-child(1)", 2.2)  # new data arrives before the button is released
        await tab.until(OPEN)


@run_async
async def test_a_very_long_list_scrolls_and_still_opens_a_lamp(tmp_path, chromium):
    async with fake_home(30) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await open_admin(home, tab)
        await tab.until("document.querySelectorAll('#lamp-list > *').length == 30")
        await tab.swipe("#lamp-list", -100)
        await tab.until("document.querySelector('#lamp-list').scrollTop > 40")
        assert not await tab.eval(OPEN)
        await asyncio.sleep(0.6)  # a touch while it is still moving only stops it
        await tab.tap("#lamp-list > :nth-child(12)")
        await tab.until(OPEN)
        assert await tab.text("#lamp-name") == "LAMP 12"


@pytest.mark.parametrize("cable", [False, True])
@run_async
async def test_everything_fits_with_the_longest_names_and_much_to_tell(tmp_path, chromium, quick_cable, quick_way, cable):
    async with both_ways(tmp_path, zigbee=9, wired=9, plugged=cable) as (fake, wires, home), chromium.tab(home.url) as tab:
        for lamp in list(fake.lamps):
            fake.remove_lamp(lamp.ieee)
        near, middle, far = [fake.add_lamp(f"TPRGBW HW v0.3 0AA{n}") for n in range(3)]
        middle.hop, far.hop, far.lqi, far.rssi = near, middle, 255, -100
        await soon(lambda: home.panel._lamps.has_spoken(far.ieee) and len(home.panel._lamps.lamps(home.panel.now())) == 3)
        if cable:
            await soon(lambda: home.panel._cable.about()["searched"])
        await soon(lambda: any(lamp["name"] == far.name and lamp["stops"] for lamp in home.panel.admin()["everyone"]))
        home.panel._radio._failed_updates[far.ieee], home.panel._radio._dropouts[far.ieee] = 12, 117
        for n in range(30):
            home.panel._diary._log[far.ieee].append((QUARTER - 90_000 * (30 - n), f"route: {near.name}, {middle.name}"))
        await open_admin(home, tab)
        number = await tab.eval(f"1 + [...document.querySelectorAll('#lamp-list > *')].findIndex(e => e.innerText.includes('0AA2'))")
        await tab.tap(f"#lamp-list > :nth-child({number})")
        await tab.until("document.querySelector('#lamp-log > *') && document.querySelector('#lamp-graphs .line')")
        await tab.eval("document.fonts.ready")
        await asyncio.sleep(0.1)
        assert await tab.eval(MISFITS) == []
        assert "From the stick via …0AA0, …0AA1" in await tab.text("#lamp-facts")
        shown, room = await tab.eval("""[document.querySelectorAll('#lamp-log > *').length,
            (r => r.bottom)(document.querySelector('#lamp-log > :last-child').getBoundingClientRect())]""")
        assert 5 <= shown <= 10 and room <= 468


@run_async
async def test_a_lamp_nobody_has_measured_yet(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        lamp = fake.lamps[0]
        lamp.lqi = None
        fake.statistics_work = False
        await open_admin(home, tab)
        await tab.until("document.querySelector('#lamp-list > *')")
        await tab.tap("#lamp-list > :nth-child(1)")
        await tab.until(f"{graph('quality')} == 'no data'")
        assert "null" not in await tab.eval("document.querySelector('#tab-lamp').textContent")
        assert await tab.eval(MISFITS) == []


# --- signal bars

@run_async
async def test_the_bars_can_be_told_apart_on_a_pale_display(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        for lamp, lqi in zip(fake.lamps, (40, 120, 250)):
            lamp.lqi = lqi
        await open_admin(home, tab)
        await tab.until("[...document.querySelectorAll('#lamp-list .bars')].map(bars => bars.dataset.level).join() == '1,2,3'")
        light = await tab.eval("""[...document.querySelectorAll('#lamp-list .bars')].map(bars => [...bars.children].map(bar => {
            const [r, g, b, a = 1] = getComputedStyle(bar).backgroundColor.match(/[\\d.]+/g).map(Number);
            const part = v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
            return a * (.2126 * part(r) + .7152 * part(g) + .0722 * part(b));
        }))""")
        assert [[value > 0.5 for value in bars] for bars in light] == [[True, False, False], [True, True, False], [True] * 3]
        lit, unlit = min(v for bars in light for v in bars if v > .5), max(v for bars in light for v in bars if v <= .5)
        assert (lit + .05) / (unlit + .05) > 10
