"""Runs the planner in real time and sends what it decides."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from statistics import fmean

from .ha import HaError
from .planner import TICK, Command, Planner

log = logging.getLogger(__name__)


class Engine:
    def __init__(self, planner: Planner, send: Callable[[Command], Awaitable[None]], clock: Callable[[], float]):
        self._planner, self._send, self._clock = planner, send, clock
        self._answered: list[float] = []  # seconds each command took
        self._failed = 0

    async def run(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            while True:
                for command in self._planner.tick(self._clock()):
                    tasks.create_task(self._deliver(command))
                await asyncio.sleep(TICK)

    async def _deliver(self, command: Command) -> None:
        ok, start = True, self._clock()
        try:
            await self._send(command)
            self._answered.append(self._clock() - start)
        except HaError as error:
            if error.code == "disconnected":
                return  # says nothing about the lamp, and the planner starts over after reconnecting
            log.info("%s for %s failed: %s", command.channel, command.ieee or "the group", error)
            ok = False
            self._failed += 1
        self._planner.result(command, ok, self._clock())

    def summary(self) -> str | None:
        """What was sent since the last summary, for the log."""
        answered, failed, self._answered, self._failed = self._answered, self._failed, [], 0
        if not answered and not failed:
            return None
        text = f"{len(answered) + failed} commands, {failed} failed"
        if answered:
            text += f", answered in {fmean(answered):.2f} s on average, {max(answered):.2f} s at most"
        return text
