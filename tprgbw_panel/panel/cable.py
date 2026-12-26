"""The lamps on the RS485 cable: finds them, keeps an eye on them, and shows on them what the panel decides.

Only one side can talk at a time, so everything goes through `_step`, which sends the most useful message.
"""

import asyncio
import logging
import re
from collections import Counter, deque
from collections.abc import Callable
from contextlib import suppress
from math import inf
from pathlib import Path

from .lamps import Lamp
from .light import Light
from .modbus import Request
from .planner import Command
from .port import Answer, Port

log = logging.getLogger(__name__)

ADDRESSES = range(1, 62)  # one message has room for the colours of 61 lamps
# Registers of a lamp: the first one, and how many.
WHO, TIME, COLOUR, HEALTH = (0x0100, 6), (0x0103, 2), (0x0110, 4), (0x0120, 7)
A_LAMP = 0x5450           # what the first register says
CLOCK = 2 ** 32 / 1000    # seconds until a lamp's own clock starts again from 0

STEP = 1 / 15             # seconds between two steps of a fade
CHECK_EVERY = 2.0         # seconds between two messages to a lamp that stands still
MEASURE_EVERY = 10.0      # seconds between two readings of its temperature and voltage
TIME_EVERY = 60.0         # seconds between two questions how long it has been running
RETRY_AFTER = 1.0         # seconds after a message without an answer
LOST_AFTER = 3            # messages without an answer in a row
FORGET_AFTER = 600.0      # seconds until a lost lamp no longer counts at all
SEARCH_EVERY = 0.5        # seconds between two questions to addresses where no lamp is known
UNCLEAR_AFTER = 3         # unreadable answers in a row to the same question: a loose plug, or two lamps with this address
NOISY_FROM = 4            # so many addresses like that: it's noise, not lamps
RECENT = 60               # messages to a lamp, about two minutes: how many of them get lost
LOOK_EVERY = 2.0          # seconds between two looks for an adapter
IDLE = 0.05               # seconds to rest when there is nothing to say
SINGLE = 40               # a message to one lamp takes as long as so many bytes, with its answer and the pauses


class _WiredLamp:
    def __init__(self, address: int, now: float):
        self.address, self.id = address, f"cable-{address}"
        self.light = Light()
        self.ours = False          # the panel decides what it shows
        self.hold = True           # and keeps doing that. False = only until the lamp shows it
        self.confirmed: tuple[int, ...] | None = None  # the colour it has now, if that is certain
        self.missed = LOST_AFTER   # messages without an answer in a row
        self.recent: deque[bool] = deque(maxlen=RECENT)  # whether they got lost
        self.heard = now
        self.due = now             # when to talk to it again
        self.rest_until = -inf     # after a message without an answer
        self.measured = self.timed = -inf
        self.begin: float | None = None   # when it was switched on, on our clock
        self.temperature: float | None = None
        self.volts: float | None = None
        self.lowest: float | None = None  # volts, since it was found
        self.firmware: int | None = None

    @property
    def online(self) -> bool:
        return self.missed < LOST_AFTER

    @property
    def lost(self) -> int:
        """Percent of the last messages that got no answer. Only a lamp that was just found has fewer of them."""
        return round(100 * sum(self.recent) / RECENT)

    def settled(self, now: float) -> bool:
        return self.confirmed == self.light.registers(now)

    def take_time(self, high: int, low: int, now: float) -> None:
        """Take in the lamp's own clock, the milliseconds since it was switched on."""
        begin = now - ((high << 16) + low) / 1000
        if self.begin is not None:
            again = round((begin - self.begin) / CLOCK) * CLOCK
            if abs(begin - again - self.begin) < 60:  # only the clock has started again, not the lamp
                begin -= again
        self.begin, self.timed = begin, now


class Cable:
    def __init__(self, find: Callable[[], Path | None], clock: Callable[[], float]):
        """`find` returns the adapter's port, or None if there is none."""
        self._find, self._clock = find, clock
        self.searched = False  # every address has been asked since the adapter was found
        self._adapter: str | None = None
        self._doubtful = False  # the open port may be the wrong one
        self._refused = ""     # the last adapter that couldn't be opened, for the log
        self._lamps: dict[int, _WiredLamp] = {}
        self._unreadable: dict[bytes, int] = {}  # question: unreadable answers in a row
        self._round: list[int] = []            # addresses that are still to be asked in this round
        self._next_search = self._next_step = -inf
        self._news = asyncio.Event()
        self._asked = 0
        self._losses: Counter[tuple[str, int]] = Counter()  # messages without an answer: how, and at which lamp

    async def run(self) -> None:
        """Look for the adapter and use it, forever."""
        while True:
            port = None
            with suppress(FileNotFoundError):  # unplugged while we were looking
                port = self._find()
            if port:
                await self._use(port)
            await asyncio.sleep(LOOK_EVERY)

    # --- what the rest of the panel can do

    def check_port(self) -> None:
        """ZHA has named the port of its stick. If that is the open one, it has to be closed."""
        self._doubtful = True

    def lamps(self, now: float) -> dict[int, Lamp]:
        """All lamps by their addresses, in that order."""
        return {lamp.address: Lamp(
            lamp.id, f"Lamp {lamp.address}", lamp.online, now - lamp.heard, None, None, lamp.temperature, lamp.firmware,
            address=lamp.address, volts=lamp.volts, lowest=lamp.lowest, running=now - lamp.begin) for lamp in self._sorted()}

    def about(self) -> dict:
        """What the admin area shows."""
        unclear = sorted(self._unclear())
        return {"adapter": self._adapter, "searched": self.searched,
                "unclear": unclear, "noisy": len(unclear) >= NOISY_FROM,
                "lamps": [{"address": lamp.address, "online": lamp.online, "temperature": lamp.temperature, "volts": lamp.volts,
                           "lowest": lamp.lowest, "lost": lamp.lost, "firmware": lamp.firmware} for lamp in self._sorted()]}

    def show(self, command: Command, now: float) -> None:
        """Carry out a command of the planner."""
        for lamp in self._lamps.values():
            if command.ieee in (None, lamp.id):
                if not lamp.ours:  # others may have changed it since
                    lamp.confirmed = None
                lamp.light.turn(command.channel, command.value, command.fade, now)
                lamp.ours, lamp.hold = True, not command.final
        self._news.set()

    def let_go(self) -> None:
        """From now on, only ask the lamps how they are."""
        for lamp in self._lamps.values():
            lamp.ours = False

    def holds_lamps(self) -> bool:
        """Whether lamps are still on their way to what they should show, or have to keep it."""
        return any(lamp.ours and lamp.online for lamp in self._lamps.values())

    def summary(self) -> str | None:
        """How the cable did since the last summary, for the log."""
        asked, losses, self._asked, self._losses = self._asked, self._losses, 0, Counter()
        if not asked:
            return None
        where = ", ".join(f"{times}x {how} at lamp {address}" for (how, address), times in losses.most_common())
        return f"{asked} messages on the cable, {losses.total()} without an answer" + (f": {where}" if where else "")

    # --- the adapter

    async def _use(self, path: Path) -> None:
        name = re.sub(r"^usb-|-if\d+(-port\d+)?$", "", path.name).replace("_", " ")
        try:
            port = await Port.open(path)
        except OSError as error:
            if self._refused != name:  # it is tried again and again
                log.warning("can't open the RS485 adapter %s: %s", name, error)
            self._refused = name
            return
        log.info("found the RS485 adapter %s", name)
        self._refused, self._adapter = "", name
        self.searched, self._round = False, [a for a in ADDRESSES if a not in self._lamps]
        try:
            while not self._doubtful or self._find() == path:
                self._doubtful = False
                await self._step(port)
            log.warning("%s isn't the RS485 adapter any more", name)
        except OSError as error:
            log.warning("lost the RS485 adapter: %s", error)
        finally:
            self._adapter, self._unreadable = None, {}
            for lamp in self._lamps.values():
                lamp.missed, lamp.confirmed = LOST_AFTER, None
            await port.close()

    # --- one message after the other

    def _sorted(self) -> list[_WiredLamp]:
        return [self._lamps[address] for address in sorted(self._lamps)]

    async def _step(self, port: Port) -> None:
        """Send the next step of the fades if it is time, and one other message that is due."""
        now = self._clock()
        online = [lamp for lamp in self._sorted() if lamp.online]
        moving = [lamp for lamp in online if lamp.ours and lamp.light.moving(now)]
        stepped = bool(moving) and now >= self._next_step
        if stepped:
            self._next_step = now + STEP
            await self._move(port, online, moving)
        if not await self._look_after(port, online, still=not moving) and not stepped:
            self._news.clear()
            with suppress(TimeoutError):
                async with asyncio.timeout(min(IDLE, max(0, self._next_step - now)) if moving else IDLE):
                    await self._news.wait()

    async def _move(self, port: Port, online: list[_WiredLamp], moving: list[_WiredLamp]) -> None:
        """One step for all lamps that are fading."""
        ours = [lamp for lamp in self._sorted() if lamp.ours]
        everyone = 9 + 4 * ours[-1].address  # bytes of one message for all of them
        # That message also sets the lamps that stand still or that nobody has found yet.
        if self.searched and all(lamp.ours for lamp in online) and everyone <= SINGLE * len(moving):
            now, colours = self._clock(), {}
            for lamp in ours:
                colours[lamp.address] = tuple(round(part / 257) for part in lamp.light.registers(now))
                lamp.confirmed = None  # these are only 8 bits
            for address in range(ours[-1].address - 1, 0, -1):  # maybe a lamp hears us there, but its answers get lost
                colours.setdefault(address, colours[address + 1])
            await port.tell(Request.colours([colours[address] for address in sorted(colours)]))
        else:
            for lamp in moving:
                await self._set(port, lamp)

    async def _look_after(self, port: Port, online: list[_WiredLamp], still: bool) -> bool:
        """Talk to the lamp that needs it most, or look for lamps. False if there is nothing to do."""
        now = self._clock()
        ready = (lamp for lamp in online if now >= lamp.rest_until)
        lamp = next((lamp for lamp in ready if still and lamp.ours and not lamp.settled(now)), None)
        address = lamp.address if lamp else self._next_address(now)
        if address is None:
            return False
        lamp = self._lamps.get(address)
        if lamp and lamp.online:
            await self._talk(port, lamp, still)
            if not lamp.missed:
                lamp.due = self._clock() + CHECK_EVERY
        else:
            await self._search(port, address)
        return True

    async def _talk(self, port: Port, lamp: _WiredLamp, still: bool) -> None:
        now = self._clock()
        measure, ask_time = now - lamp.measured >= MEASURE_EVERY, now - lamp.timed >= TIME_EVERY
        if lamp.ours and still and lamp.settled(now) and not lamp.hold:
            lamp.ours = False
        if lamp.ours and still and not ((measure or ask_time) and lamp.settled(now)):
            await self._set(port, lamp)
        elif ask_time and not measure:
            await self._read_time(port, lamp)
        elif lamp.ours or measure:
            await self._measure(port, lamp)
        else:
            await self._read_colour(port, lamp)

    async def _set(self, port: Port, lamp: _WiredLamp) -> None:
        """Give a lamp its exact colour, and let it confirm that."""
        registers = lamp.light.registers(self._clock())
        answer = await self._ask(port, lamp, Request.write(lamp.address, COLOUR[0], registers))
        lamp.confirmed = None if answer.values is None else registers

    async def _measure(self, port: Port, lamp: _WiredLamp) -> None:
        answer = await self._ask(port, lamp, Request.read(lamp.address, *HEALTH))
        if answer.values is None:  # try again next time
            return
        lamp.measured = self._clock()
        if answer.values:  # an older board knows none of this
            _, _, _, millivolts, temperature, high, low = answer.values
            temperature -= (temperature > 0x7FFF) << 16
            lamp.volts = round(millivolts / 1000, 1) or None
            lamp.temperature = None if temperature == -32768 else round(temperature / 100, 1)
            lamp.firmware = (high << 16) + low
            if lamp.volts and lamp.volts < (lamp.lowest or inf):
                if lamp.lowest:
                    log.info("lamp %d on the cable is down to %.1f V", lamp.address, lamp.volts)
                lamp.lowest = lamp.volts

    async def _read_time(self, port: Port, lamp: _WiredLamp) -> None:
        answer = await self._ask(port, lamp, Request.read(lamp.address, *TIME))
        if answer.values:
            lamp.take_time(*answer.values, self._clock())

    async def _read_colour(self, port: Port, lamp: _WiredLamp) -> None:
        """Keep up with what others do with the lamp, so that a fade starts from there."""
        answer = await self._ask(port, lamp, Request.read(lamp.address, *COLOUR))
        if answer.values and not lamp.ours:
            lamp.light.take_over(answer.values)

    async def _ask(self, port: Port, lamp: _WiredLamp, request: Request) -> Answer:
        """An answer that nobody can read is no answer: a lamp behind noise isn't reached."""
        answer = await port.ask(request)
        now = self._clock()
        self._asked += 1
        self._note(request, answer)
        lamp.recent.append(answer.values is None)
        if answer.values is None:
            self._losses["unreadable" if answer.garbled else "silent", lamp.address] += 1
            lamp.missed += 1
            lamp.due = lamp.rest_until = now + RETRY_AFTER
            lamp.timed = -inf  # maybe it is restarting
            if lamp.missed == LOST_AFTER:
                log.info("lamp %d on the cable doesn't answer any more", lamp.address)
                lamp.confirmed = lamp.volts = lamp.lowest = None
                lamp.measured = -inf
        else:
            lamp.missed, lamp.heard = 0, now
        return answer

    def _unclear(self) -> set[int]:
        """Addresses where somebody answers, but nobody can read it."""
        return {question[0] for question, times in self._unreadable.items() if times >= UNCLEAR_AFTER}

    def _note(self, request: Request, answer: Answer) -> None:
        """Two lamps with one address answer at the same time. That stays readable where both say the same, so an
        answer to one question says nothing about the others. Silence in between speaks for one lamp with a loose plug."""
        if not answer.garbled:
            self._unreadable.pop(request.question, None)
            return
        address, known = request.frame[0], self._unclear()
        self._unreadable[request.question] = self._unreadable.get(request.question, 0) + 1
        if address in known or address not in self._unclear():
            return
        if len(known) + 1 < NOISY_FROM:
            log.warning("answers from address %d on the cable are unreadable: a loose plug, or two lamps with this address",
                        address)
        elif len(known) + 1 == NOISY_FROM:
            log.warning("there is noise on the cable, %d addresses give unreadable answers", NOISY_FROM)

    # --- whose turn it is, and finding lamps

    def _next_address(self, now: float) -> int | None:
        """The address that has waited longest, so that nobody is forgotten on a busy cable. None = all can wait."""
        for lamp in list(self._lamps.values()):
            if not lamp.online and now - lamp.heard > FORGET_AFTER:
                del self._lamps[lamp.address]
        if not self._round:
            self.searched, self._round = True, [a for a in ADDRESSES if a not in self._lamps]
        lamp = min(self._lamps.values(), key=lambda lamp: lamp.due, default=None)
        search = self._next_search if self.searched else now  # the first round only takes the time that is left
        if self._round and search <= now and (lamp is None or search < lamp.due):
            self._next_search = now + SEARCH_EVERY
            return self._round.pop(0)
        return lamp.address if lamp and lamp.due <= now else None

    async def _search(self, port: Port, address: int) -> None:
        """Find out whether there is a lamp at an address."""
        if lamp := self._lamps.get(address):
            lamp.due = self._clock() + CHECK_EVERY
        request = Request.read(address, *WHO)
        answer = await port.ask(request)
        self._note(request, answer)
        if answer.garbled and address not in self._lamps and address not in self._unclear():
            self._round.insert(0, address)  # look closer
        if answer.values is None and not answer.garbled:  # nobody is there
            self._unreadable = {q: times for q, times in self._unreadable.items() if q[0] != address}
        if not answer.values or answer.values[0] != A_LAMP:
            return
        lamp = self._lamps.get(address) or _WiredLamp(address, self._clock())
        lamp.take_time(*answer.values[3:5], self._clock())
        lamp.recent.clear()
        await self._read_colour(port, lamp)
        if lamp.missed:  # it was the last answer for now
            if address not in self._lamps:
                self._round.insert(4, address)  # soon again, but others have their turn before
            return
        self._lamps[address] = lamp
        log.info("lamp %d on the cable answers", address)
