"""Starts the panel: `python -m panel`."""

import asyncio
import logging
import signal
from contextlib import suppress
from random import SystemRandom

import aiohttp
from aiohttp import web

from .app import Panel
from .options import Options
from .web import make_app

log = logging.getLogger("panel")

# Home Assistant's sidebar connects from one fixed address to another one.
SIDEBAR_HOST, SIDEBAR_CLIENT = "172.30.32.1", "172.30.32.2"


async def _listen(app: web.Application, host: str, port: int) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    return runner


async def serve(options: Options) -> None:
    # The Supervisor has a socket for every app and will stop answering them over the network some day.
    own_way = aiohttp.UnixConnector(options.supervisor_socket)
    async with aiohttp.ClientSession(connector=own_way) as through_socket, aiohttp.ClientSession() as over_network:
        sessions = [through_socket, over_network] if options.supervisor_socket else [over_network]
        panel = Panel(sessions, options, SystemRandom())
        host = "0.0.0.0" if options.lan_access else "127.0.0.1"
        runners = [await _listen(make_app(panel, kiosk=True), host, options.port)]
        log.info("the panel is on http://%s:%s", host, options.port)
        try:
            sidebar = make_app(panel, kiosk=False, only_from=SIDEBAR_CLIENT)
            runners.append(await _listen(sidebar, SIDEBAR_HOST, options.sidebar_port))
        except OSError as error:
            log.warning("no page in Home Assistant's sidebar: %s", error)
        try:
            await panel.run()
        finally:
            for runner in runners:
                await runner.cleanup()


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    running = asyncio.ensure_future(serve(Options.load()))
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, running.cancel)
    with suppress(asyncio.CancelledError):
        await running


if __name__ == "__main__":
    asyncio.run(main())
