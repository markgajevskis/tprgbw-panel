"""The serial port to the lamps' RS485 cable, and which of the Pi's ports that is."""

import asyncio
import fcntl
import os
import re
import termios
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from .modbus import Request

PER_BYTE = 10 / 19200  # seconds. Every lamp starts with this speed, a byte is 10 bits on the cable
PAUSE = 0.004          # silence between two messages; the lamps need half of that
PATIENCE = 0.04        # seconds that a lamp, the adapter and a busy Pi may take on top
SHORTEST = 5           # bytes of the shortest answer. Some adapters hear a stray byte when they stop sending

# Other things with a serial port. Opening one of them could restart a lamp or take the Zigbee stick from ZHA.
NO_ADAPTER = re.compile(r"zigbee|z.?wave|thread|sonoff|itead|conbee|raspbee|dresden|skyconnect|zbt|nabu|slzb|smlight"
                        r"|cc2\d|efr32|espressif|jtag|bluetooth|gps|modem", re.IGNORECASE)


@dataclass(frozen=True)
class Answer:
    values: tuple[int, ...] | None  # None = no answer
    garbled: bool = False           # something like an answer came back, but nobody can read it


class Port:
    """Sends one message at a time and waits for the answer. Raises OSError once the adapter is gone."""

    def __init__(self, descriptor: int):
        self._descriptor = descriptor
        self._received = bytearray()
        self._news = asyncio.Event()
        self._broken: OSError | None = None
        self._loop = asyncio.get_running_loop()
        self._loop.add_reader(descriptor, self._read)

    @classmethod
    async def open(cls, path: str | Path) -> "Port":
        return cls(await asyncio.to_thread(_open, path))  # a broken adapter can take seconds

    async def close(self) -> None:
        self._loop.remove_reader(self._descriptor)
        await asyncio.to_thread(_close, self._descriptor)

    async def ask(self, request: Request) -> Answer:
        """Send a message to one lamp and return what it says."""
        self._send(request)
        silent_until = self._loop.time() + len(request.frame) * PER_BYTE + PATIENCE
        while (values := request.values(self._received)) is None:
            heard = len(self._received.replace(request.frame, b"", 1))  # some adapters also hear what they send
            if not await self._more(silent_until + (heard > 0) * request.answer_length * PER_BYTE):
                return Answer(None, garbled=heard >= SHORTEST)
        await asyncio.sleep(PAUSE)
        return Answer(values)

    async def tell(self, request: Request) -> None:
        """Send a message to all lamps. Nobody answers."""
        self._send(request)
        await asyncio.sleep(len(request.frame) * PER_BYTE + PAUSE)

    def _send(self, request: Request) -> None:
        if self._broken:
            raise self._broken
        try:
            termios.tcflush(self._descriptor, termios.TCIFLUSH)
        except termios.error as error:
            raise OSError(*error.args) from None
        self._received.clear()
        self._news.clear()
        if os.write(self._descriptor, request.frame) != len(request.frame):
            raise OSError("the adapter doesn't take a whole message")

    async def _more(self, until: float) -> bool:
        """Wait for more bytes, but not longer than until this moment."""
        try:
            async with asyncio.timeout_at(until):
                await self._news.wait()
        except TimeoutError:
            return False
        self._news.clear()
        if self._broken:
            raise self._broken
        return True

    def _read(self) -> None:
        try:
            received = os.read(self._descriptor, 4096)
            if not received:
                raise OSError("the adapter hung up")
        except BlockingIOError:
            return
        except OSError as error:
            self._loop.remove_reader(self._descriptor)
            self._broken = error
        else:
            self._received += received
        self._news.set()


def _open(path: str | Path) -> int:
    descriptor = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)  # fails if Home Assistant uses this port
        settings = termios.tcgetattr(descriptor)
        settings[:4] = 0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0  # plain bytes, 8N1
        settings[4:6] = termios.B19200, termios.B19200
        settings[6][termios.VMIN], settings[6][termios.VTIME] = 1, 0
        termios.tcsetattr(descriptor, termios.TCSANOW, settings)
        termios.tcflush(descriptor, termios.TCIOFLUSH)
    except (OSError, termios.error) as error:
        os.close(descriptor)
        raise OSError(*error.args) from None
    return descriptor


def _close(descriptor: int) -> None:
    with suppress(termios.error):
        termios.tcflush(descriptor, termios.TCIOFLUSH)  # else closing waits until everything is sent
    os.close(descriptor)


def is_only_a_number(port: str) -> bool:
    """Whether a path like /dev/ttyUSB0 can mean another device after the next start."""
    return re.search(r"/tty(USB|ACM)\d+$", port) is not None


def find_adapter(names: Path, stick: str | None, chosen: str = "") -> Path | None:
    """The RS485 adapter, or None if there is none or it isn't clear which one it is.

    `names` is the folder with a link for every USB serial device, `stick` the port that ZHA uses for Zigbee, and
    `chosen` a name or a path from the app's options.
    """
    links = sorted(names.iterdir()) if names.is_dir() else []

    def allowed(port: Path) -> bool:
        same = [link.name for link in links if os.path.samefile(link, port)]
        return not (stick and os.path.exists(stick) and os.path.samefile(stick, port)
                    or any(NO_ADAPTER.search(name) for name in same))

    links = [link for link in links if link.exists()]
    if stick is None and (not chosen or is_only_a_number(chosen)):
        return None
    if chosen:
        port = names / chosen  # a path stays as it is
        return port if port.exists() and allowed(port) else None
    return min(filter(allowed, links), key=lambda link: "485" not in link.name, default=None)
