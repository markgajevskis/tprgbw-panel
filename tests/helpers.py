"""Small helpers for tests that run against the pretend Home Assistant."""

import asyncio
import functools
import time
from contextlib import asynccontextmanager
from random import Random

import aiohttp
from aiohttp import web

from dev.fake_cable import FakeCable
from dev.fake_ha import TOKEN, FakeHa
from panel.app import Panel
from panel.ha import HaClient
from panel.options import Options
from panel.web import make_app


# Everything that is cut off, sticks out of the screen or is too small to hit. Rows of a list may be further down.
MISFITS = """[...document.querySelectorAll('#stage *')].filter(e => e.checkVisibility()).flatMap(e => {
  const r = e.getBoundingClientRect(), name = e.tagName + '.' + e.className + ' ' + e.textContent.slice(0, 30);
  return [
    e.scrollWidth > e.clientWidth + 1 && e.clientWidth && !e.closest('svg') && 'too wide: ' + name,
    !e.closest('.list > *, #mode-side > *') && (r.left < 0 || r.top < 0 || r.right > innerWidth + .5 || r.bottom > innerHeight + .5)
      && 'sticks out: ' + name,
    e.tagName === 'BUTTON' && r.height < 64 && 'too low: ' + name,
  ].filter(Boolean);
})"""


# Lines of the MESH tab that run behind a box in the middle although they don't belong to it.
MISLEADING = """['stick', 'cable'].flatMap(kind => {
  const box = document.querySelector(`#mesh .${kind} .dot`)?.getBBox(), id = kind === 'cable' ? kind : '00:12:4b:00:00:00:00:01';
  return box ? [...document.querySelectorAll('#mesh .link')].filter(link => !link.dataset.ends.split(' ').includes(id)
    && Array.from({length: 101}, (_, i) => link.getPointAtLength(i / 100 * link.getTotalLength())).some(({x, y}) =>
      x > box.x - 5 && x < box.x + box.width + 5 && y > box.y - 5 && y < box.y + box.height + 5)).map(link => link.dataset.ends) : [];
})"""


QUARTER = 1_798_000_200  # 23 December 2026, 05:30 in Berlin


def run_async(test):
    """Let pytest run an async test."""
    @functools.wraps(test)
    def wrapper(*args, **kwargs):
        asyncio.run(asyncio.wait_for(test(*args, **kwargs), 60))
    return wrapper


async def soon(condition, seconds=5.0):
    """Wait until the condition holds, and fail if it doesn't in time."""
    for _ in range(round(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("did not happen in time")


@asynccontextmanager
async def fake_home(lamps=10):
    fake = FakeHa(lamps)
    fake.answer_delay, fake.failure_delay = 0.005, 0.2
    await fake.start()
    try:
        yield fake
    finally:
        await fake.stop()


@asynccontextmanager
async def connected(fake):
    async with aiohttp.ClientSession() as session:
        ha = HaClient([session], fake.websocket_url, TOKEN, reconnect=0.1)
        task = asyncio.create_task(ha.run())
        try:
            await soon(lambda: ha.connected)
            yield ha
        finally:
            task.cancel()


class Page:
    """A pretend browser page connected to the panel."""

    def __init__(self, socket):
        self.socket, self.got, self.last = socket, [], {}
        self.session = None

    async def read(self):
        async for frame in self.socket:
            if frame.type is aiohttp.WSMsgType.TEXT:
                message = frame.json()
                self.got.append(message)
                self.last[message["type"]] = message
                if message["type"] == "session":
                    self.session = message["id"]

    async def send(self, type, **fields):
        await self.socket.send_json({"type": type, **fields})

    async def solve(self, home):
        """Solve the captcha like a visitor who knows everything."""
        self.last.pop("captcha", None)
        await self.send("captcha_new")
        await soon(lambda: "captcha" in self.last)
        puzzle = home.panel.sessions.get(self.session).puzzle
        await self.send("captcha_answer", tiles=[i for i, tile in enumerate(puzzle.tiles) if tile.right])
        await soon(lambda: "unlocked" in self.last)

    def forget(self):
        """Look only at what arrives from now on."""
        self.got.clear()
        self.last.clear()

    @property
    def admin(self):
        return self.last.get("admin", {})

    def count(self, type):
        return sum(message["type"] == type for message in self.got)

    @property
    def state(self):
        return self.last.get("state", {})


class Clock:
    """Real time that can be moved forward. On the wall it starts with a full quarter of an hour."""

    ahead = 0.0

    def __init__(self):
        self._started = time.monotonic()

    def __call__(self):
        return time.monotonic() + self.ahead

    def wall(self):
        return QUARTER + self() - self._started


class Home:
    """A running panel, connected to a pretend Home Assistant."""

    def __init__(self, panel, url, http):
        self.panel, self.url, self.http, self.tasks = panel, url, http, []

    async def page(self, session=None, **kwargs):
        page = Page(await self.http.ws_connect(self.url + "/ws", **kwargs))
        self.tasks.append(asyncio.create_task(page.read()))
        await page.send("hello", session=session)
        await soon(lambda: page.state and page.session)
        return page


@asynccontextmanager
async def running_panel(fake, data_dir, ready=True, clock=None, seed=1, port=0, poll=0.2, cable=None, **options):
    # Without a pretend cable there are no serial ports. The ones of this computer must never be opened.
    options = Options(data_dir=data_dir, logs=data_dir, ha_url=fake.websocket_url,
                      supervisor_url=fake.url, token=TOKEN, serial_names=cable.names if cable else data_dir / "no-ports", **options)
    clock = clock or Clock()
    fake.wall = clock.wall
    if cable:
        fake.stick = cable.stick_path
    async with aiohttp.ClientSession() as http:
        panel = Panel([http], options, Random(seed), clock, clock.wall, beat=0.05, poll=poll, reconnect=0.05)
        runner = web.AppRunner(make_app(panel, kiosk=True), shutdown_timeout=0.1)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", port)
        await site.start()
        home = Home(panel, f"http://127.0.0.1:{runner.addresses[0][1]}", http)
        task = asyncio.create_task(panel.run())
        try:
            if ready:
                await soon(lambda: panel.state()["status"] != "starting")
            yield home
        finally:
            for running in (*home.tasks, task):
                running.cancel()
            await asyncio.gather(*home.tasks, task, return_exceptions=True)
            await runner.cleanup()


@asynccontextmanager
async def both_ways(tmp_path, zigbee=3, wired=3, plugged=True, **options):
    """A panel with lamps on Zigbee and lamps on the cable. In reality they are the same ones."""
    cable = FakeCable(tmp_path / "dev", wired)
    if plugged:
        cable.plug_in()
    try:
        async with fake_home(zigbee) as fake, running_panel(fake, tmp_path, cable=cable, **options) as home:
            yield fake, cable, home
        assert not cable.stick_touched
    finally:
        cable.close()


async def open_admin(home, tab, name="status"):
    """Unlock a browser's page without solving the captcha by hand, and open a tab of the admin area."""
    await tab.until("document.querySelector('.tile')")
    page = next(iter(home.panel.pages))
    page._session.unlock(home.panel.now())
    await tab.eval("sessionStorage.screen = 'admin'")
    await tab.reload()
    await tab.until("document.querySelector('#admin').checkVisibility() && document.querySelector('#connected').innerText")
    if name != "status":
        await tab.tap(f"[data-tab={name}]")
        await tab.until(f"document.querySelector('#tab-{name}').checkVisibility()")
