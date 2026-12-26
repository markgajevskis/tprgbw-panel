"""Pretend lamps on an RS485 cable behind a pretend USB adapter, for tests and for trying the panel out.

They answer like lamp firmware 0.1.0 (its modbus.c). The adapter is a pseudo-terminal, so the panel talks
to it like to a real serial port.
"""

import asyncio
import os
import struct
import termios
import time
import tty
from pathlib import Path

from panel.modbus import _is_sealed, _sealed

ADAPTER = "usb-1a86_USB_Serial-if00-port0"
STICK = "usb-ITead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_0123-if00-port0"


class WiredLamp:
    def __init__(self, address: int):
        self.address = address
        self.powered = True
        self.rgbw = [0, 0, 0, 0]  # 0-65535, what the registers hold
        self.temperature, self.volts, self.firmware = 31.5, 11.87, 11
        self.identity = 0x5450
        self.measures = True      # older boards don't know these registers
        self.unreadable = False   # its answers arrive broken
        self.fault = lambda frame: ""  # what happens to the answer to a message: "broken", "silent" or nothing
        self.started = time.monotonic()
        self.singles = 0          # colours it got in a message of its own

    def restart(self) -> None:
        """A lamp that loses power comes back switched off."""
        self.powered, self.rgbw, self.started = True, [0, 0, 0, 0], time.monotonic()


def respond(lamp: WiredLamp, frame: bytes) -> bytes:
    """What a lamp does with a message, and what it answers."""
    address, function, register, count = struct.unpack(">BBHH", frame[:6])
    if address not in (0, lamp.address) or not _is_sealed(frame):
        return b""
    if function == 16 and register == 0x0200:
        if lamp.address <= count // 2:
            begin = 7 + (lamp.address - 1) * 4
            lamp.rgbw = [part * 257 for part in frame[begin:begin + 4]]
    elif function == 16 and register == 0x0110 and count == 4:
        lamp.rgbw = list(struct.unpack(">4H", frame[7:15]))
        lamp.singles += 1
    elif function == 3 and address:
        uptime = int((time.monotonic() - lamp.started) * 1000) & 0xFFFFFFFF
        registers = dict(enumerate((lamp.identity, 0x0100, 0, uptime >> 16, uptime & 0xFFFF, lamp.address, 192), 0x0100))
        registers |= dict(enumerate(lamp.rgbw, 0x0110))
        if lamp.measures:
            temperature = round(lamp.temperature * 100) & 0xFFFF
            registers |= dict(enumerate((2000, 1500, 0, round(lamp.volts * 1000), temperature, 0, lamp.firmware), 0x0120))
        wanted = [registers.get(register + i) for i in range(count)]
        if None in wanted:
            return _sealed(bytes((address, 0x83, 2)))
        return _sealed(struct.pack(f">BBB{count}H", address, 3, 2 * count, *wanted))
    else:
        return _sealed(bytes((address, function | 0x80, 2))) if address else b""
    return _sealed(frame[:6]) if address else b""


def _arriving(lamp: WiredLamp, frame: bytes) -> bytes:
    """What is left of a lamp's answer at the other end of the cable."""
    if not (answer := respond(lamp, frame)):
        return b""
    fault = "broken" if lamp.unreadable else lamp.fault(frame)
    return {"broken": answer[:-1] + bytes((answer[-1] ^ 1,)), "silent": b""}.get(fault, answer)


class FakeCable:
    """Lamps with the addresses 1, 2, 3 and so on. The Zigbee stick is plugged in as well, but nobody may touch it."""

    def __init__(self, folder: Path, lamps: int = 0):
        self.names = folder / "by-id"  # stands in for /dev/serial/by-id
        self.names.mkdir(parents=True, exist_ok=True)
        self.lamps = [WiredLamp(n + 1) for n in range(lamps)]
        self.frames: list[bytes] = []  # everything the panel has sent
        self.echo = False
        self.stray = b""  # what the adapter hears by itself after each message
        self._master = self._slave = None
        self._rest = b""
        self._stick = os.openpty()
        self._before = termios.tcgetattr(self._stick[1])
        self.stick_path = str(self.names / STICK)
        (self.names / STICK).symlink_to(os.ttyname(self._stick[1]))

    def lamp(self, address: int) -> WiredLamp:
        return next(lamp for lamp in self.lamps if lamp.address == address)

    @property
    def stick_touched(self) -> bool:
        return termios.tcgetattr(self._stick[1]) != self._before

    def plug_in(self) -> None:
        self._master, self._slave = os.openpty()
        tty.setraw(self._slave)
        (self.names / ADAPTER).symlink_to(os.ttyname(self._slave))
        asyncio.get_running_loop().add_reader(self._master, self._read)

    def pull_out(self) -> None:
        if self._master is not None:
            asyncio.get_running_loop().remove_reader(self._master)
            (self.names / ADAPTER).unlink()
            os.close(self._master)
            os.close(self._slave)
            self._master = None

    def close(self) -> None:
        self.pull_out()
        (self.names / STICK).unlink()
        for end in self._stick:
            os.close(end)

    def _read(self) -> None:
        received = self._rest + os.read(self._master, 4096)
        if self.echo:
            os.write(self._master, received[len(self._rest):])
        while len(received) >= 8 and len(received) >= (length := 9 + received[6] if received[1] == 16 else 8):
            frame, received = received[:length], received[length:]
            self.frames.append(frame)
            answers = [answer for lamp in self.lamps if lamp.powered and (answer := _arriving(lamp, frame))]
            if len(answers) > 1:  # they talk at the same time
                answers = [bytes(a & b for a, b in zip(*answers[:2]))]
            for answer in (self.stray, *answers):
                os.write(self._master, answer)
        self._rest = received
