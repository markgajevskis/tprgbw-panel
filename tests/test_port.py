"""The serial port to the cable, played by a pseudo-terminal."""

import asyncio
import os
import tty

import pytest

from panel.modbus import Request
from panel.port import Answer, Port, find_adapter
from tests.helpers import run_async

QUESTION = Request.read(1, 0x0100, 7)
ANSWER = bytes.fromhex("01030e54500100000012345678000100c08fa8")


class Line:
    """The far end of the cable. `answers` are what comes back after each message."""

    def __init__(self, *answers):
        self.master, self._slave = os.openpty()
        tty.setraw(self._slave)
        self.path = os.ttyname(self._slave)
        self.got, self._answers = [], list(answers)
        asyncio.get_running_loop().add_reader(self.master, self._read)

    def _read(self):
        try:
            self.got.append(os.read(self.master, 4096))
        except OSError:
            return self.cut()
        if self._answers:
            os.write(self.master, self._answers.pop(0))

    def cut(self):
        if self.master is not None:
            asyncio.get_running_loop().remove_reader(self.master)
            os.close(self.master)
            os.close(self._slave)
            self.master = None


@run_async
async def test_a_question_and_its_answer():
    line = Line(ANSWER)
    port = await Port.open(line.path)
    answer = await port.ask(QUESTION)
    assert answer.values[0] == 0x5450 and not answer.garbled
    assert line.got == [QUESTION.frame]
    await port.close()
    line.cut()


@run_async
async def test_silence_and_noise_are_told_apart():
    line = Line(b"", b"\x55\xaa" * 4, QUESTION.frame, b"\0", QUESTION.frame + b"\0")
    port = await Port.open(line.path)
    silence, noise, echo, stray, both = [await port.ask(QUESTION) for _ in range(5)]
    assert (silence.values, silence.garbled) == (None, False)
    assert (noise.values, noise.garbled) == (None, True)
    assert (echo.values, echo.garbled) == (None, False)  # our own words, some adapters hear them
    assert stray == both == Answer(None, garbled=False)  # others hear a byte when they stop sending
    await port.close()
    line.cut()


@run_async
async def test_a_late_answer_doesnt_disturb_the_next_question():
    line = Line()
    port = await Port.open(line.path)
    assert (await port.ask(QUESTION)).values is None
    os.write(line.master, ANSWER)  # too late
    await asyncio.sleep(0.02)
    assert (await port.ask(Request.read(2, 0x0100, 7))) == Answer(None, garbled=False)
    await port.close()
    line.cut()


@run_async
async def test_a_message_to_everyone_takes_the_time_the_cable_needs():
    line = Line()
    port = await Port.open(line.path)
    began = asyncio.get_running_loop().time()
    await port.tell(Request.colours([(0, 0, 0, 0)] * 10))
    assert asyncio.get_running_loop().time() - began >= 49 * 10 / 19200
    await asyncio.sleep(0.01)
    assert len(line.got[0]) == 49
    await port.close()
    line.cut()


@run_async
async def test_a_pulled_adapter_is_an_error():
    line = Line()
    port = await Port.open(line.path)
    line.cut()
    with pytest.raises(OSError):
        for _ in range(3):
            await port.ask(QUESTION)
    await port.close()


@run_async
async def test_only_one_program_gets_the_port():
    line = Line()
    port = await Port.open(line.path)
    with pytest.raises(OSError):
        await Port.open(line.path)
    await port.close()
    again = await Port.open(line.path)
    await again.close()
    line.cut()


# --- which one it is

STICK = "usb-ITead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_0123-if00-port0"
ADAPTER = "usb-1a86_USB_Serial-if00-port0"


@pytest.fixture
def plugged(tmp_path):
    """Plug devices into a pretend /dev, and return the folder with their names."""
    names = tmp_path / "by-id"
    names.mkdir()

    def plug(*devices):
        for number, name in enumerate(devices):
            (tmp_path / f"ttyUSB{number}").touch()
            (names / name).symlink_to(f"../ttyUSB{number}")
        return names
    return plug


def test_the_adapter_is_found_beside_the_stick(plugged):
    names = plugged(STICK, ADAPTER)
    assert find_adapter(names, stick=str(names / STICK)) == names / ADAPTER


def test_the_stick_is_never_taken_whatever_its_name(plugged, tmp_path):
    names = plugged("usb-1a86_USB_Serial_A-if00-port0", "usb-1a86_USB_Serial_B-if00-port0")
    assert find_adapter(names, stick=str(tmp_path / "ttyUSB0")).name.startswith("usb-1a86_USB_Serial_B")
    names = plugged()
    assert find_adapter(names, stick=str(tmp_path / "ttyUSB1")).name.startswith("usb-1a86_USB_Serial_A")


def test_nothing_is_opened_until_the_stick_is_known(plugged):
    assert find_adapter(plugged(STICK, ADAPTER), stick=None) is None


@pytest.mark.parametrize("name", [
    STICK, "usb-Espressif_USB_JTAG_serial_debug_unit_54:32:04-if00", "usb-dresden_elektronik_ConBee_II-if00",
    "usb-Nabu_Casa_SkyConnect_v1.0-if00-port0", "usb-Nabu_Casa_Home_Assistant_Connect_ZBT-1-if00-port0",
    "usb-SMLIGHT_SLZB-07-if00-port0", "usb-Zooz_800_Z-Wave_Stick-if00-port0",
])
def test_radio_sticks_and_lamps_are_no_adapters(plugged, name):
    assert find_adapter(plugged(name), stick="socket://192.0.2.9:6638") is None


def test_an_adapter_that_says_rs485_comes_first(plugged):
    names = plugged(ADAPTER, "usb-FTDI_USB-RS485_Cable_FT4X-if00-port0")
    assert "RS485" in find_adapter(names, stick="socket://192.0.2.9:6638").name


def test_the_owner_can_pick_one(plugged, tmp_path):
    names = plugged(ADAPTER, "usb-FTDI_FT232R_USB_UART_A5-if00-port0")
    assert "FT232R" in find_adapter(names, stick=None, chosen="usb-FTDI_FT232R_USB_UART_A5-if00-port0").name
    assert find_adapter(names, stick="socket://192.0.2.9:6638", chosen=str(tmp_path / "ttyUSB0")) == tmp_path / "ttyUSB0"
    assert find_adapter(names, stick=None, chosen="/dev/not-there") is None


def test_a_number_says_nothing_until_the_stick_is_known(plugged, tmp_path):
    """After a restart of the Pi, ttyUSB0 may be the stick and ttyUSB1 the adapter."""
    names, chosen = plugged("usb-1a86_USB_Serial_A-if00-port0", "usb-1a86_USB_Serial_B-if00-port0"), tmp_path / "ttyUSB0"
    assert find_adapter(names, stick=None, chosen=str(chosen)) is None
    assert find_adapter(names, stick=str(chosen), chosen=str(chosen)) is None
    assert find_adapter(names, stick=str(tmp_path / "ttyUSB1"), chosen=str(chosen)) == chosen


def test_even_the_owner_cant_pick_the_stick(plugged):
    names = plugged(STICK, ADAPTER)
    assert find_adapter(names, stick=str(names / STICK), chosen=STICK) is None


def test_no_serial_device_at_all(tmp_path):
    assert find_adapter(tmp_path / "missing", stick="/dev/ttyUSB0") is None
