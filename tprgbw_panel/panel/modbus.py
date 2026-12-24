"""Modbus RTU, as far as the lamps speak it on their RS485 cable. Only the messages, no port."""

import struct
from collections.abc import Sequence
from dataclasses import dataclass

READ, WRITE = 3, 16  # Modbus function numbers
EVERYONE = 0         # all lamps listen to this address, and none of them answers
COLOURS = 0x0200     # register for one message with the colours of all lamps


def _checksum(message: bytes) -> bytes:
    crc = 0xFFFF
    for byte in message:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ 0xA001 if crc & 1 else crc >> 1
    return crc.to_bytes(2, "little")


@dataclass(frozen=True)
class Request:
    """A message to one lamp or to all of them, and how to recognise the answer."""
    frame: bytes
    answer_length: int = 0  # bytes, 0 = nobody answers

    @classmethod
    def read(cls, address: int, register: int, count: int) -> "Request":
        """Ask a lamp for some registers in a row."""
        return cls(_sealed(struct.pack(">BBHH", address, READ, register, count)), 5 + 2 * count)

    @classmethod
    def write(cls, address: int, register: int, values: Sequence[int]) -> "Request":
        """Set some registers of a lamp in a row, 16 bits each."""
        return cls(_write(address, register, struct.pack(f">{len(values)}H", *values)), 8)

    @classmethod
    def colours(cls, lamps: Sequence[tuple[int, int, int, int]]) -> "Request":
        """Red, green, blue and white from 0 to 255 for the lamps with the addresses 1, 2, 3 and so on."""
        return cls(_write(EVERYONE, COLOURS, bytes(part for lamp in lamps for part in lamp)))

    @property
    def question(self) -> bytes:
        """Address, function and register: what this message is about, without any values."""
        return self.frame[:4]

    def values(self, received: bytes) -> tuple[int, ...] | None:
        """The registers in a complete answer, or None if there is none yet.

        Adapters can add an echo or noise, so the answer may start anywhere. The confirmation of a write has no
        values, and neither has a refusal, but both show that the lamp is there.
        """
        address, function = self.frame[:2]
        if function == READ:
            start = bytes((address, READ, self.answer_length - 5))
        else:
            start = self.frame[:6]
        for begin in range(len(received) - 4):
            answer = received[begin:begin + self.answer_length]
            if len(answer) == self.answer_length and answer.startswith(start) and _is_sealed(answer):
                return struct.unpack(f">{(len(answer) - 5) // 2}H", answer[3:-2]) if function == READ else ()
            refusal = received[begin:begin + 5]
            if refusal[:2] == bytes((address, function | 0x80)) and _is_sealed(refusal):
                return ()
        return None


def _write(address: int, register: int, data: bytes) -> bytes:
    return _sealed(struct.pack(">BBHHB", address, WRITE, register, len(data) // 2, len(data)) + data)


def _sealed(message: bytes) -> bytes:
    return message + _checksum(message)


def _is_sealed(message: bytes) -> bool:
    return _checksum(message[:-2]) == message[-2:]
