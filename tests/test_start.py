"""Starting and stopping the real program."""

import asyncio
import os
import signal
import sys
import time
from pathlib import Path

import aiohttp
import pytest

from dev.fake_ha import TOKEN
from panel.web import make_app

from .helpers import fake_home, run_async, running_panel, soon

APP = Path(__file__).parent.parent / "tprgbw_panel"


async def reachable(url):
    async with aiohttp.ClientSession() as http:
        try:
            async with http.get(url) as response:
                return response.status
        except aiohttp.ClientError:
            return None


@run_async
async def test_the_program_starts_serves_and_stops_on_request(tmp_path, unused_port):
    async with fake_home() as fake:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "panel", cwd=APP, stderr=asyncio.subprocess.PIPE, env=os.environ | {
                "PANEL_DATA": str(tmp_path), "PANEL_PORT": str(unused_port), "PANEL_HA_URL": fake.websocket_url,
                "PANEL_SUPERVISOR_URL": fake.url, "PANEL_SERIAL_NAMES": str(tmp_path / "no-ports"),
                "PANEL_LOGS": str(tmp_path),
                "SUPERVISOR_TOKEN": TOKEN})
        for _ in range(100):
            if await reachable(f"http://127.0.0.1:{unused_port}/"):
                break
            await asyncio.sleep(0.1)
        async with aiohttp.ClientSession() as http, http.ws_connect(f"http://127.0.0.1:{unused_port}/ws") as socket:
            await socket.send_json({"type": "hello"})
            await socket.send_json({"type": "mode", "id": "solid"})
            await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
            before = time.monotonic()
            process.send_signal(signal.SIGTERM)
            log = (await process.communicate())[1].decode()
        assert process.returncode == 0 and time.monotonic() - before < 3
        # This computer has no Home Assistant network, so only the page for the touchscreen can work.
        assert "sidebar" in log and "Traceback" not in log
        assert '"solid"' in (tmp_path / "state.json").read_text()


@run_async
async def test_the_program_gets_along_without_token_and_network(tmp_path, unused_port, own_socket):
    # That is how a coming version of the Supervisor starts it.
    async with fake_home(2) as fake:
        await fake.listen_at(own_socket)
        environment = {name: value for name, value in os.environ.items() if name != "SUPERVISOR_TOKEN"}
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "panel", cwd=APP, stderr=asyncio.subprocess.PIPE, env=environment | {
                "PANEL_DATA": str(tmp_path), "PANEL_PORT": str(unused_port), "PANEL_SERIAL_NAMES": str(tmp_path / "no-ports"),
                "PANEL_LOGS": str(tmp_path), "SUPERVISOR_SOCKET": own_socket})
        try:
            await soon(lambda: len(fake.groups) == 2, 10)
        finally:
            process.send_signal(signal.SIGTERM)
            log = (await process.communicate())[1].decode()
        assert process.returncode == 0 and "connected to Home Assistant" in log and "Traceback" not in log


@run_async
async def test_the_sidebar_answers_only_home_assistant(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        for allowed, status in (("172.30.32.2", 403), ("127.0.0.1", 200)):
            runner = aiohttp.web.AppRunner(make_app(home.panel, kiosk=False, only_from=allowed))
            await runner.setup()
            await aiohttp.web.TCPSite(runner, "127.0.0.1", 0).start()
            port = runner.addresses[0][1]
            assert await reachable(f"http://127.0.0.1:{port}/") == status
            assert await reachable(f"http://127.0.0.1:{port}/app.js") == status
            await runner.cleanup()


@pytest.fixture
def unused_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@run_async
async def test_a_crashed_panel_starts_again_and_still_stops_on_request(tmp_path, unused_port):
    url = f"http://127.0.0.1:{unused_port}/"
    environment = os.environ | {
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}", "PANEL_DATA": str(tmp_path),
        "PANEL_PORT": str(unused_port), "PANEL_HA_URL": "ws://127.0.0.1:9/", "PANEL_SUPERVISOR_URL": "http://127.0.0.1:9",
        "PANEL_SERIAL_NAMES": str(tmp_path / "no-ports"), "PANEL_LOGS": str(tmp_path)}
    process = await asyncio.create_subprocess_exec("sh", APP / "run.sh", stderr=asyncio.subprocess.PIPE, env=environment)

    async def answers(wanted, seconds):
        for _ in range(seconds * 10):
            if (await reachable(url) == 200) == wanted:
                return
            await asyncio.sleep(0.1)
        raise AssertionError(f"reachable is not {wanted}")

    await answers(True, 10)
    children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
    os.kill(int(children[0]), signal.SIGKILL)
    await answers(False, 2)
    await answers(True, 6)
    before = time.monotonic()
    process.terminate()
    await process.communicate()
    assert time.monotonic() - before < 3
    await answers(False, 1)
