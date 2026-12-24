"""Drives a headless Chromium for the page tests, through its DevTools connection."""

import asyncio
import base64
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp


class Chromium:
    """One browser process, shared by many tests."""

    def __init__(self):
        self._folder = Path(tempfile.mkdtemp(prefix="tprgbw-browser-"))
        self._process = subprocess.Popen(
            [os.environ.get("CHROMIUM", "chromium"), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self._folder}",
             "--no-first-run", "--hide-scrollbars", "--disable-gpu", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file, deadline = self._folder / "DevToolsActivePort", time.monotonic() + 30
        while not (port_file.exists() and port_file.read_text().count("\n")):
            if time.monotonic() > deadline or self._process.poll() is not None:
                self.close()
                raise RuntimeError("Chromium did not start")
            time.sleep(0.05)
        self.port = int(port_file.read_text().split()[0])

    def close(self) -> None:
        self._process.terminate()
        self._process.wait(10)
        shutil.rmtree(self._folder, ignore_errors=True)

    @asynccontextmanager
    async def tab(self, url: str, width: int = 800, height: int = 480, hurry: int = 1):
        """Open a page at the size of the touchscreen. Fails afterwards if the page had errors.

        Fingers create no pointer events here, because in the kiosk's browser (WebKitGTK 2.48) buttons don't get any.
        `hurry` makes everything the page does after ten seconds or more happen that many times sooner.
        """
        async with aiohttp.ClientSession(f"http://127.0.0.1:{self.port}") as http:
            async with http.put("/json/new?about:blank") as response:
                target = await response.json(content_type=None)
            async with http.ws_connect(target["webSocketDebuggerUrl"], max_msg_size=0) as socket:
                tab = Tab(socket)
                reader = asyncio.create_task(tab.read())
                try:
                    for domain in ("Page", "Runtime", "Log"):
                        await tab.call(f"{domain}.enable")
                    await tab.call("Emulation.setDeviceMetricsOverride", width=width, height=height,
                                   deviceScaleFactor=1, mobile=False)
                    await tab.call("Emulation.setTouchEmulationEnabled", enabled=True)
                    await tab.call("Page.addScriptToEvaluateOnNewDocument", source="""
                        for (const type of ["pointerdown", "pointermove", "pointerup", "pointercancel"]) addEventListener(type,
                            event => { if (event.pointerType === "touch") event.stopImmediatePropagation(); }, true);""")
                    if hurry > 1:
                        await tab.call("Page.addScriptToEvaluateOnNewDocument", source=f"""{{ const real = setTimeout;
                            window.setTimeout = (f, ms, ...more) => real(f, ms >= 10000 ? ms / {hurry} : ms, ...more); }}""")
                    await tab.open(url)
                    yield tab
                finally:
                    reader.cancel()
            async with http.get(f"/json/close/{target['id']}"):
                pass
        assert not tab.errors, tab.errors


class Tab:
    def __init__(self, socket: aiohttp.ClientWebSocketResponse):
        self._socket, self._ids = socket, itertools.count(1)
        self._waiting: dict[int, asyncio.Future] = {}
        self._loaded = asyncio.Event()
        self._resting: list[dict] = []  # fingers that stay on the screen
        self.errors: list[str] = []

    async def read(self) -> None:
        async for frame in self._socket:
            message = json.loads(frame.data)
            method, params = message.get("method"), message.get("params", {})
            if "id" in message:
                self._waiting.pop(message["id"]).set_result(message)
            elif method == "Page.loadEventFired":
                self._loaded.set()
            elif method == "Runtime.exceptionThrown":
                self.errors.append(params["exceptionDetails"].get("exception", {}).get("description", str(params)))
            elif method == "Log.entryAdded" and params["entry"]["level"] == "error":
                self.errors.append(f"{params['entry']['text']} {params['entry'].get('url', '')}")

    async def call(self, method: str, **params) -> dict:
        number = next(self._ids)
        answer = self._waiting[number] = asyncio.get_running_loop().create_future()
        await self._socket.send_json({"id": number, "method": method, "params": params})
        message = await answer
        if "error" in message:
            raise RuntimeError(f"{method}: {message['error']}")
        return message["result"]

    async def open(self, url: str) -> None:
        self._loaded.clear()
        await self.call("Page.navigate", url=url)
        await self._loaded.wait()

    async def reload(self) -> None:
        self._loaded.clear()
        await self.call("Page.reload")
        await self._loaded.wait()

    async def eval(self, script: str):
        """The value of a JavaScript expression."""
        result = await self.call("Runtime.evaluate", expression=script, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in result:
            raise AssertionError(result["exceptionDetails"]["exception"].get("description", script))
        return result["result"].get("value")

    async def until(self, script: str, seconds: float = 5.0) -> None:
        """Wait until the expression becomes true."""
        for _ in range(round(seconds / 0.03)):
            if await self.eval(f"Boolean({script})"):  # an element itself would arrive here as an empty dict
                return
            await asyncio.sleep(0.03)
        raise AssertionError(f"never became true: {script}")

    async def text(self, selector: str) -> str:
        """The text of an element as people see it, on one line."""
        return " ".join((await self.eval(f"document.querySelector({json.dumps(selector)}).innerText")).split())

    async def tap(self, selector: str) -> None:
        """Touch the middle of an element. Fails if it is hidden or something covers it."""
        await self._touch([await self._middle(selector)])

    async def hold(self, selector: str, seconds: float) -> None:
        """Leave a finger on the middle of an element for a while."""
        x, y = await self._middle(selector)
        await self._touch([(x, y)], seconds)

    async def press(self, selector: str, seconds: float = 0, button: str = "left") -> None:
        """Click with a mouse, and keep the button down for a while."""
        x, y = await self._middle(selector)
        for type in ("mousePressed", "mouseReleased"):
            await self.call("Input.dispatchMouseEvent", type=type, x=x, y=y, button=button, clickCount=1)
            await asyncio.sleep(seconds)

    async def _middle(self, selector: str) -> tuple[float, float]:
        await self.until(f"document.querySelector({json.dumps(selector)})")
        x, y, hit = await self.eval(f"""(() => {{
            const e = document.querySelector({json.dumps(selector)}), r = e.getBoundingClientRect();
            const x = r.x + r.width / 2, y = r.y + r.height / 2, top = document.elementFromPoint(x, y);
            return [x, y, r.width > 0 && e.contains(top)];
        }})()""")
        assert hit, f"{selector} can't be touched"
        return x, y

    async def drag(self, selector: str, share: float) -> None:
        """Put a finger on the middle of a slider and move it to this share of its width."""
        x, y, width, height = await self.eval(
            f"(r => [r.x, r.y, r.width, r.height])(document.querySelector({json.dumps(selector)}).getBoundingClientRect())")
        await self._touch([(x + width * (0.5 + (share - 0.5) * step / 4), y + height / 2) for step in range(5)])

    async def swipe(self, selector: str, down: float) -> None:
        """Put a finger on the middle of an element and move it down, or up if `down` is negative."""
        x, y = await self.eval(f"(r => [r.x + r.width / 2, r.y + r.height / 2])"
                               f"(document.querySelector({json.dumps(selector)}).getBoundingClientRect())")
        await self._touch([(x, y + down * step / 10) for step in range(11)])

    async def rest(self, x: float, y: float) -> None:
        """Leave a finger on the screen while others tap and drag."""
        self._resting.append({"x": x, "y": y, "id": 1})
        await self.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=self._resting)

    async def _touch(self, path: list[tuple[float, float]], seconds: float = 0) -> None:
        """One finger lands on the first point, moves along the others, waits and lets go."""
        fingers = [{"x": x, "y": y, "id": 2} for x, y in path]
        for i, finger in enumerate(fingers):
            await self.call("Input.dispatchTouchEvent", type="touchMove" if i else "touchStart",
                            touchPoints=[*self._resting, finger])
        await asyncio.sleep(seconds)
        await self.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[fingers[-1]])

    async def shot(self, path: str | Path) -> None:
        picture = await self.call("Page.captureScreenshot", format="png")
        Path(path).write_bytes(base64.b64decode(picture["data"]))
