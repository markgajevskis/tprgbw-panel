"""One open page: what it may ask for, and what it gets to see."""

import json
from collections.abc import Callable
from typing import TYPE_CHECKING

from . import captcha
from .calm import Taps
from .diary import SPANS
from .modes import BY_ID, is_mode
from .sessions import Session
from .way import WAYS

if TYPE_CHECKING:
    from .app import Panel

ADMIN_EVERY = 2.0  # seconds between two updates of the admin area
HINT_AFTER = 2     # misses


class Page:
    def __init__(self, panel: "Panel", send: Callable[[dict], None], address: str | None, version: str):
        self.send = send
        self._address, self._version = address, version
        self._panel = panel
        self._session: Session | None = None
        self._taps = Taps()
        self._showed_admin: float | None = None  # when, or None while locked

    def receive(self, text: str) -> None:
        """Handle a message from the page. Anything unexpected is ignored."""
        self._panel.page_seen(self._address)
        try:
            message = json.loads(text)
        except ValueError:
            return
        kind = message.get("type") if isinstance(message, dict) else None
        if kind == "hello":
            self._hello(message.get("session"))
        elif self._session:
            self._handle(kind, message, self._session)

    def refresh(self, news: bool = False) -> None:
        """Called regularly: keeps the admin area up to date, and closes it when nobody is there. `news` can't wait."""
        now = self._panel.now()
        if self._session and self._session.unlocked(now):
            if news or self._showed_admin is None or now - self._showed_admin >= ADMIN_EVERY:
                self._show_admin()
        elif self._showed_admin is not None:
            self._showed_admin = None
            self.send({"type": "locked"})

    def _hello(self, id: object) -> None:
        now = self._panel.now()
        self._session = self._panel.sessions.get(id)
        self.send({"type": "session", "id": self._session.id, "unlocked": self._session.unlocked(now),
                   "modes": self._panel.modes(), "version": self._version})
        self.send(self._panel.state())
        self.send(self._panel.colours())
        self._panel.pages.add(self)
        self.refresh()

    def _handle(self, kind: object, message: dict, session: Session) -> None:
        panel, now = self._panel, self._panel.now()
        unlocked = session.unlocked(now)
        if kind != "ping":
            panel.page_touched()
        match kind:
            case "mode" if is_mode(message.get("id")):
                popup = panel.visitor_selects_mode(message["id"])
                if self._taps.hectic(now) and panel.calming:
                    self.send({"type": "relax"})
                elif popup:
                    self.send(popup)
            case "touch":
                session.touch(now)
            case "captcha_new":
                self._new_puzzle(session)
            case "captcha_again":
                if session.puzzle:
                    self._show_puzzle(session, again=True)
                else:
                    self._new_puzzle(session)
            case "captcha_answer" if session.puzzle:
                self._answer(session, message.get("tiles"))
            case "settings" | "settings_reset" if is_mode(message.get("mode")) and (unlocked or panel.holding):
                panel.change_settings(message["mode"], message if kind == "settings" else None)
                if unlocked:
                    self._show_admin()
            case _ if not unlocked:
                return  # everything below belongs to the admin area
            case "lock":
                session.lock()
                self.refresh()
            case "holding" if isinstance(message.get("on"), bool):
                panel.allow_holding(message["on"])
                self._show_admin()
            case "calming" if isinstance(message.get("on"), bool):
                panel.allow_calming(message["on"])
                self._show_admin()
            case "manual":
                panel.control_manually(message)
                self._show_admin()
            case "mesh_open":
                panel.scan_mesh(only_if_old=True)
            case "scan":
                panel.scan_mesh()
                self._show_admin()
            case "noise":
                panel.scan_noise()
                self._show_admin()
            case "noise_log" if type(message.get("days")) is int and message["days"] in (1, 7):
                self.send(panel.noise_over_time(message["days"]))
            case "lamp" if isinstance(message.get("id"), str) and type(message.get("hours")) is int and message["hours"] in SPANS:
                panel.show_lamp(message["id"], message["hours"], self.send)
            case "way" if message.get("way") in WAYS:
                panel.choose_way(message["way"])
                self._show_admin()

    # --- captcha

    def _new_puzzle(self, session: Session, wrong: str | None = None) -> None:
        session.puzzle = captcha.new_puzzle(self._panel.rng, session.puzzle.type if session.puzzle else None)
        self._show_puzzle(session, wrong)

    def _show_puzzle(self, session: Session, wrong: str | None = None, again: bool = False) -> None:
        """`wrong` is what the last answer got wrong. `again` means that the page has shown this puzzle before."""
        self.send({"type": "captcha", "puzzle": captcha.public(session.puzzle), "wrong": wrong, "again": again,
                   "hint": session.puzzle.hint if session.misses >= HINT_AFTER else None})

    def _answer(self, session: Session, tiles: object) -> None:
        if not isinstance(tiles, list) or not all(type(tile) is int for tile in tiles):
            return
        solved, objection = captcha.check(session.puzzle, set(tiles))
        if solved:
            session.unlock(self._panel.now())
            self.send({"type": "unlocked", "objection": objection})
            self._show_admin()
        else:
            session.misses += 1
            self._new_puzzle(session, wrong=session.puzzle.topic)

    # --- admin area

    def _show_admin(self) -> None:
        self._showed_admin = self._panel.now()
        self.send(self._panel.admin())
