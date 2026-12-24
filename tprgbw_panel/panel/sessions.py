"""Remembers which page has solved the captcha, also over a reload of the page."""

import secrets

from .captcha import Puzzle

KEEP = 1000  # sessions; the oldest ones are forgotten first


class Session:
    def __init__(self, idle: float):
        self.id = secrets.token_urlsafe(16)
        self.puzzle: Puzzle | None = None
        self.misses = 0
        self._idle = idle
        self._touched: float | None = None  # last touch while unlocked, None = locked

    def unlocked(self, now: float) -> bool:
        if self._touched is not None and now - self._touched > self._idle:
            self._touched = None
        return self._touched is not None

    def unlock(self, now: float) -> None:
        self._touched, self.misses, self.puzzle = now, 0, None

    def touch(self, now: float) -> None:
        if self.unlocked(now):
            self._touched = now

    def lock(self) -> None:
        self._touched = None


class Sessions:
    def __init__(self, idle: float = 120.0):
        self._idle = idle
        self._sessions: dict[str, Session] = {}

    def __len__(self) -> int:
        return len(self._sessions)

    def get(self, id: object) -> Session:
        """The session with this id, or a new one with an id of its own."""
        session = self._sessions.pop(id, None) if isinstance(id, str) else None
        session = session or Session(self._idle)
        self._sessions[session.id] = session  # moves it to the end
        while len(self._sessions) > KEEP:
            del self._sessions[next(iter(self._sessions))]
        return session
