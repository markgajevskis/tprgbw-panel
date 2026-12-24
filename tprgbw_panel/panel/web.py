"""Serves the page and talks to it over a WebSocket."""

import asyncio
import hashlib
from contextlib import suppress
from pathlib import Path

from aiohttp import WSMsgType, web
from yarl import URL

from .app import Panel
from .page import Page

WWW = Path(__file__).parent.parent / "www"
MAX_MESSAGE = 4096
HEADERS = {
    "Cache-Control": "no-cache",  # or a reload would show the old page after an update
    "Content-Security-Policy": "default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data:; "
                               "style-src 'self' 'unsafe-inline'; frame-ancestors 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def page_version(folder: Path = WWW) -> str:
    """Something else whenever a file of the page has changed. Open pages reload themselves then."""
    digest = hashlib.sha256()
    for path in sorted(path for path in folder.rglob("*") if path.is_file()):
        content = path.read_bytes()
        digest.update(f"{path.relative_to(folder)} {len(content)} ".encode() + content)
    return digest.hexdigest()[:16]


class Outbox:
    """Messages waiting to be written to one page."""

    def __init__(self, socket: web.WebSocketResponse):
        self._socket = socket
        self._messages: asyncio.Queue[dict] = asyncio.Queue(200)
        self._closing: asyncio.Task | None = None

    def put(self, message: dict) -> None:
        try:
            self._messages.put_nowait(message)
        except asyncio.QueueFull:  # the page stopped reading, let it start over
            self._closing = self._closing or asyncio.ensure_future(self._socket.close())

    async def write(self) -> None:
        with suppress(ConnectionError):  # the page is gone, the reader notices too
            while True:
                await self._socket.send_json(await self._messages.get())


def make_app(panel: Panel, kiosk: bool, only_from: str | None = None) -> web.Application:
    """The web server. `kiosk` is the one for the touchscreen, the other one is for Home
    Assistant's sidebar and answers only `only_from`, Home Assistant's own address."""
    version = page_version()

    @web.middleware
    async def guard(request: web.Request, handler) -> web.StreamResponse:
        if only_from and request.remote != only_from:
            raise web.HTTPForbidden()
        response = await handler(request)
        if not response.prepared:
            response.headers.update(HEADERS)
        return response

    async def index(request: web.Request) -> web.StreamResponse:
        return web.FileResponse(WWW / "index.html")

    async def websocket(request: web.Request) -> web.StreamResponse:
        origin = request.headers.get("Origin")
        if kiosk and origin and URL(origin).authority != request.host:
            raise web.HTTPForbidden()
        socket = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_MESSAGE)
        await socket.prepare(request)
        outbox = Outbox(socket)
        page = Page(panel, outbox.put, request.remote, version)
        writer = asyncio.create_task(outbox.write())
        try:
            async for frame in socket:
                if frame.type is WSMsgType.TEXT:
                    page.receive(frame.data)
        finally:
            panel.pages.discard(page)
            writer.cancel()
        return socket

    app = web.Application(middlewares=[guard])
    app.add_routes([web.get("/", index), web.get("/ws", websocket), web.static("/", WWW)])
    return app
