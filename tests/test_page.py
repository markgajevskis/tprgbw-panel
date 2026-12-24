"""The start screen in a real browser."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

import aiohttp
import pytest
from aiohttp import web

from panel import web as web_server
from panel.web import make_app

from .helpers import MISFITS, fake_home, run_async, running_panel, soon

ACTIVE = "document.querySelector('.tile.active')?.dataset.mode"


@run_async
async def test_start_screen(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelectorAll('.tile').length == 8")
        titles = await tab.eval("[...document.querySelectorAll('.tile .title')].map(e => e.innerText)")
        assert titles == ["RAINBOW", "MODEL CITIZENS", "FIRESIDE.MP4", "BLÅHAJ", "BLINKENLIGHTS", "ONE COLOUR",
                          "PUTZLICHT", "OFF"]
        assert await tab.text("#lamps") == "10 LAMPS ONLINE"
        assert await tab.eval(ACTIVE) is None
        await tab.tap(".tile[data-mode=blahaj]")
        await tab.until(ACTIVE + " == 'blahaj'")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))


@run_async
async def test_a_tapped_tile_is_active_before_the_app_answers(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.tap(".tile[data-mode=rainbow]")
        await soon(lambda: home.panel.state()["mode"] == "rainbow")
        await tab.until(ACTIVE + " == 'rainbow'")
        assert await tab.eval(f"document.querySelector('[data-mode=off]').click(), {ACTIVE}") == "off"


@run_async
async def test_the_running_tile_shows_what_the_lamps_do(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.tap("[data-mode=putzlicht]")
        colours = "[...document.querySelectorAll('.tile.active .squares i')].map(e => getComputedStyle(e).backgroundColor)"
        await tab.until(f"{colours}.join() == Array(3).fill('rgb(255, 255, 255)').join()")
        await tab.tap("[data-mode=rainbow]")
        await tab.until(f"new Set({colours}).size == 3 && {ACTIVE} == 'rainbow'")
        assert await tab.eval("document.querySelectorAll('[data-mode=putzlicht] .squares i').length") == 10


@run_async
async def test_the_tile_of_one_colour_shows_the_colour_that_is_set(tmp_path, chromium):
    squares = """[...new Set([...document.querySelectorAll('[data-mode=solid] .squares i')]
                 .map(e => getComputedStyle(e).backgroundColor))].join(' ')"""
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until(f"{squares} == 'rgb(60, 255, 20)'")  # green, as long as nobody has changed it
        await tab.tap("[data-mode=solid]")
        home.panel.change_settings("solid", {"colour": "#FF00FF"})
        await tab.tap("[data-mode=rainbow]")
        await tab.until(ACTIVE + " == 'rainbow'")
        await tab.until(f"{squares} == 'rgb(255, 0, 255)'")
        home.panel.allow_holding(False)  # the admin area can still change it
        home.panel.change_settings("solid", {"colour": "#00FFFF"})
        await tab.until(f"{squares} == 'rgb(0, 255, 255)'")
        await tab.reload()
        await tab.until(f"{squares} == 'rgb(0, 255, 255)'")
        home.panel.change_settings("solid", {"extra": 50})  # white makes it paler
        await tab.until(f"{squares} == 'rgb(167, 255, 255)'")


@run_async
async def test_other_pages_follow(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelector('.tile')")
        await (await home.page()).send("mode", id="fireside")
        await tab.until(ACTIVE + " == 'fireside'")


@run_async
async def test_missing_lamps_are_counted(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        fake.lamps[3].available = False
        await tab.until("document.querySelector('#lamps').innerText == '9 / 10 LAMPS ONLINE'")
        while len(fake.lamps) > 1:
            fake.remove_lamp(fake.lamps[-1].ieee)
        await tab.until("document.querySelector('#lamps').innerText == '1 LAMP ONLINE'")


@run_async
async def test_notes_say_why_nothing_happens(tmp_path, chromium):
    async with fake_home(1) as fake:
        fake.zha_ready = False
        async with running_panel(fake, tmp_path, ready=False) as home, chromium.tab(home.url) as tab:
            await tab.until("document.querySelector('#note').innerText.startsWith('HOME ASSISTANT IS STARTING')")
            assert not await tab.eval("document.querySelector('#lamps').checkVisibility()")
            fake.zha_ready = True
            await tab.until("!document.querySelector('#note').checkVisibility()")
            assert await tab.text("#lamps") == "1 LAMP ONLINE"
            fake.set_update(fake.lamps[0].ieee, 40)
            await tab.until("document.querySelector('#note').innerText.startsWith('LAMP UPDATE RUNNING, MODES PAUSED')")
            fake.remove_lamp(fake.lamps[0].ieee)
            await tab.until("document.querySelector('#note').innerText.startsWith('NO LAMPS FOUND')")
            await tab.tap("[data-mode=rainbow]")  # modes can still be chosen
            await soon(lambda: home.panel.state()["mode"] == "rainbow")


@run_async
async def test_reconnects_after_an_app_restart(tmp_path, chromium):
    async with fake_home() as fake, AsyncExitStack() as stack:
        async with running_panel(fake, tmp_path) as home:
            port = int(home.url.rsplit(":", 1)[1])
            tab = await stack.enter_async_context(chromium.tab(home.url))
            await tab.tap("[data-mode=solid]")
            await soon(lambda: home.panel.state()["mode"] == "solid")
        await tab.until("document.querySelector('#note').innerText.startsWith('RECONNECTING')")
        async with running_panel(fake, tmp_path, port=port):
            await tab.until("!document.querySelector('#note').checkVisibility()")
            assert await tab.eval(ACTIVE) == "solid"
        tab.errors.clear()  # the browser reports every failed attempt


@run_async
async def test_an_update_of_the_app_reloads_the_page(tmp_path, chromium, monkeypatch):
    async with fake_home() as fake, AsyncExitStack() as stack:
        async with running_panel(fake, tmp_path) as home:
            port = int(home.url.rsplit(":", 1)[1])
            tab = await stack.enter_async_context(chromium.tab(home.url))
            await tab.until("document.querySelector('.tile')")
            await tab.eval("window.old = true")
        async with running_panel(fake, tmp_path, port=port):  # a restart without an update
            await tab.until("document.querySelector('#note').innerText.startsWith('RECONNECTING')")
            await tab.until("!document.querySelector('#note').checkVisibility()")
            assert await tab.eval("window.old")
        monkeypatch.setattr(web_server, "page_version", lambda: "newer")
        async with running_panel(fake, tmp_path, port=port):
            await tab.until("!window.old && document.querySelector('.tile')")
            await tab.eval("window.old = true")
            await asyncio.sleep(1.5)
            assert await tab.eval("window.old")  # once is enough
        tab.errors.clear()  # the browser reports every failed attempt


def test_the_version_changes_with_every_file_of_the_page(tmp_path):
    (tmp_path / "art").mkdir()
    for name in ("index.html", "art/cat.svg"):
        (tmp_path / name).write_text("before")
    versions = [web_server.page_version(tmp_path), web_server.page_version(tmp_path)]
    (tmp_path / "art/cat.svg").write_text("after")
    versions.append(web_server.page_version(tmp_path))
    (tmp_path / "art/cat.svg").rename(tmp_path / "art/dog.svg")
    versions.append(web_server.page_version(tmp_path))
    assert versions[0] == versions[1] and len(set(versions)) == 3


@run_async
async def test_a_page_that_nobody_uses_starts_afresh_at_night(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url, hurry=300) as tab:
        await tab.until("document.querySelector('.tile')")
        await tab.eval("window.old = true, window.hour = 12, Date.prototype.getHours = () => hour, performance.now = () => 1e8")
        await asyncio.sleep(0.6)  # three minutes
        assert await tab.eval("window.old")
        await tab.tap(".tile[data-mode=rainbow]")
        await tab.eval("window.hour = 5")
        await asyncio.sleep(0.6)
        assert await tab.eval("window.old")  # somebody was here a moment ago
        await tab.eval("performance.now = () => 1.01e8")
        await tab.until("!window.old && document.querySelector('.tile.active')")
        await tab.eval("window.old = true, Date.prototype.getHours = () => 5")
        await asyncio.sleep(0.6)
        assert await tab.eval("window.old")  # it has just started


@run_async
async def test_nothing_leads_out_of_the_page(tmp_path, chromium):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelector('.tile')")
        assert await tab.eval("document.querySelectorAll('a[href], input[type=text], textarea, iframe').length") == 0
        assert await tab.eval("document.querySelector('.tile').dispatchEvent("
                              "new MouseEvent('contextmenu', {cancelable: true, bubbles: true}))") is False
        assert await tab.eval("document.querySelector('.tile img').dispatchEvent("
                              "new DragEvent('dragstart', {cancelable: true, bubbles: true}))") is False
        assert await tab.eval("getComputedStyle(document.querySelector('.tile .title')).userSelect") == "none"
        assert await tab.eval("typeof window.APP") == "undefined"  # the kiosk looks for this name


@pytest.mark.parametrize("lamps", [0, 1, 10, 20])
@run_async
async def test_everything_fits(tmp_path, chromium, lamps):
    async with fake_home(lamps) as fake, running_panel(fake, tmp_path) as home:
        async with chromium.tab(home.url) as tab:
            await tab.eval("document.fonts.ready")
            await tab.tap("[data-mode=citizens]")
            await tab.until(ACTIVE + " == 'citizens'")
            await asyncio.sleep(0.3)
            assert await tab.eval(MISFITS) == []
            if lamps:
                fake.set_update(fake.lamps[0].ieee, 40)  # the longest note
                await tab.until("document.querySelector('#note').checkVisibility()")
                assert await tab.eval(MISFITS) == []


@pytest.mark.parametrize("width, height, left, top, wide", [(1600, 960, 0, 0, 1600), (1000, 480, 100, 0, 800),
                                                            (400, 480, 0, 120, 400)])
@run_async
async def test_other_screen_sizes(tmp_path, chromium, width, height, left, top, wide):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home:
        async with chromium.tab(home.url, width, height) as tab:
            await tab.until("document.querySelector('.tile')")
            box = await tab.eval("(r => [r.left, r.top, r.width])(document.querySelector('#stage').getBoundingClientRect())")
            assert box == [left, top, wide]
            await tab.tap("[data-mode=off]")
            await tab.until(ACTIVE + " == 'off'")


@run_async
async def test_the_style_guide_fonts_are_used(tmp_path, chromium):
    async with fake_home(1) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelector('.tile')")
        await tab.eval("document.fonts.ready")
        loaded = await tab.eval("[...document.fonts].filter(f => f.status == 'loaded').map(f => f.family)")
        assert {name.strip('"') for name in loaded} >= {"Jersey 10", "Hack"}


@run_async
async def test_a_tap_counts_while_another_finger_rests(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home, chromium.tab(home.url) as tab:
        await tab.until("document.querySelectorAll('.tile').length == 8")
        await tab.rest(300, 45)  # on the title
        await tab.tap("[data-mode=solid]")
        await soon(lambda: home.panel.state()["mode"] == "solid")


@asynccontextmanager
async def home_assistants_website(panel):
    """Shows the panel in a frame and passes everything on, like the real one does for its sidebar."""
    prefix = "/api/hassio_ingress/some-token/"

    async def outer(request):
        frame = f'<link rel="icon" href="data:,"><iframe src="{prefix}" style="width: 800px; height: 480px"></iframe>'
        return web.Response(text=frame, content_type="text/html")

    async def pass_on(request):
        target = f"{inside}/{request.match_info['rest']}"
        if request.headers.get("Upgrade", "").lower() == "websocket":
            browser = web.WebSocketResponse()
            await browser.prepare(request)
            async with http.ws_connect(target, headers={"Origin": request.headers["Origin"]}) as app:
                async def copy(source, to):
                    async for frame in source:
                        await to.send_str(frame.data)
                await asyncio.wait([asyncio.create_task(copy(browser, app)), asyncio.create_task(copy(app, browser))],
                                   return_when=asyncio.FIRST_COMPLETED)
            return browser
        async with http.get(target) as answer:
            headers = {k: v for k, v in answer.headers.items() if k not in ("Content-Length", "Transfer-Encoding")}
            return web.Response(body=await answer.read(), status=answer.status, headers=headers)

    site = web.Application()
    site.add_routes([web.get("/", outer), web.get(prefix + "{rest:.*}", pass_on)])
    async with aiohttp.ClientSession() as http, AsyncExitStack() as stack:
        addresses = []
        for app in (make_app(panel, kiosk=False), site):
            runner = web.AppRunner(app, shutdown_timeout=0.1)
            await runner.setup()
            stack.push_async_callback(runner.cleanup)
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            addresses.append(f"http://127.0.0.1:{runner.addresses[0][1]}")
        inside, outside = addresses
        yield outside


@run_async
async def test_it_works_inside_home_assistant(tmp_path, chromium):
    async with fake_home(3) as fake, running_panel(fake, tmp_path) as home:
        async with home_assistants_website(home.panel) as url, chromium.tab(url) as tab:
            inner = "document.querySelector('iframe').contentDocument"
            await tab.until(f"{inner}?.querySelectorAll('.tile').length == 8")
            await tab.eval(f"{inner}.querySelector('[data-mode=solid]').click()")
            await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
            await tab.until(f"[...{inner}.images].every(image => image.complete && image.naturalWidth)")
