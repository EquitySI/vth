"""The UI-session credential of the Plugins page (Spec 41 section 16.3 as changed by CCR-41-11):
the proof that a person at the terminal that runs ``vth serve`` paired this page, which lets the
page change Python packages, market profiles and datasets by click.

Pairing is two calls. ``pair`` shows a one-time code on the **controlling terminal of the server
process** (``/dev/tty``, never stdout, stderr, a log or a file), and only when that process leads
the foreground of its terminal with no bot environment: the same proof as a command typed on a
terminal (``runner._leads_terminal``). ``confirm`` takes the code the person typed into the page,
from the session that asked for it; it then replaces that session id with a new one (the session
cookie rotates, so an id planted or seen before the pairing is worth nothing) and grants the new
one for ``GRANT_SECONDS``.

Everything lives in this process's memory: the codes and the granted sessions are kept as
SHA-256 digests, nothing is written to a file or put in an environment, so a child process gets
none of it and a restart voids every grant. A program on this machine can ask for a code, but the
code goes to the person's terminal, which it cannot read; five wrong codes void a code.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from vector_trading.services.plugin_change_rules import (
    BOT_ENV,
    Refused,
    Window,
    forbid,
    stamp,
)

__all__ = ["CODE_SECONDS", "GRANT_SECONDS", "UiSessions", "can_pair", "tell_terminal"]

CODE_SECONDS = 120.0
GRANT_SECONDS = 900.0
CODE_TRIES = 5
PAIR_LIMIT, PAIR_WINDOW = 3, 60.0
CONFIRM_LIMIT, CONFIRM_WINDOW = 10, 60.0
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
_CODE_LENGTH = 8
_NOT_ORIGIN = re.compile(r"[^A-Za-z0-9.:/\[\]-]")


def can_pair(environ: Mapping[str, str] | None = None) -> bool:
    """True when this server process can show a code to a person: no bot, worker or harness
    environment, and it leads the foreground process group of its controlling terminal."""
    from vector_trading.cli import runner

    env = os.environ if environ is None else environ
    if any(env.get(key, "").strip() for key in BOT_ENV):
        return False
    return runner._leads_terminal()


def tell_terminal(text: str) -> bool:
    """Write ``text`` to the controlling terminal of this process; False when it has none."""
    if os.name != "posix":
        return False
    try:
        tty = os.open("/dev/tty", os.O_WRONLY | os.O_NOCTTY)
    except OSError:
        return False
    try:
        os.write(tty, text.encode("utf-8"))
    except OSError:
        return False
    finally:
        os.close(tty)
    return True


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))


def _typed(text: str) -> str:
    return "".join(text.split()).replace("-", "").upper()[:32]


@dataclass
class _Pending:
    session: str  # digest of the session that asked
    code: str  # digest of the code
    expires: float
    tries: int = 0


class UiSessions:
    """The pairing codes and the granted sessions of one server process."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        present: Callable[[], bool] = can_pair,
        tell: Callable[[str], bool] = tell_terminal,
    ) -> None:
        self._clock, self._wall = clock, wall
        self._present, self._tell = present, tell
        self._lock = threading.Lock()
        self._pending: _Pending | None = None
        self._granted: dict[str, float] = {}
        self.pair_window = Window(PAIR_LIMIT, PAIR_WINDOW, clock)
        self.confirm_window = Window(CONFIRM_LIMIT, CONFIRM_WINDOW, clock)

    def can_pair(self) -> bool:
        return self._present()

    def granted(self, session: str | None) -> float | None:
        """The monotonic expiry of ``session``'s grant, ``None`` when it holds none."""
        if not session:
            return None
        with self._lock:
            key = _digest(session)
            until = self._granted.get(key)
            if until is not None and self._clock() >= until:
                del self._granted[key]
                until = None
            return until

    def state(self, session: str | None) -> dict[str, object]:
        """``ui_session`` of ``vt.plugins.changes.v1``."""
        until = self.granted(session)
        expires = None if until is None else stamp(self._wall() + (until - self._clock()))
        return {"paired": until is not None, "expires_at": expires, "can_pair": self.can_pair()}

    def _take(self, window: Window, step: str) -> None:
        if not window.take():
            raise Refused("RATE_LIMITED", "rate_limited", f"too many {step} calls; wait a minute")

    def pair(self, session: str, page: str) -> dict[str, object]:
        """Show a new code for ``session`` on the server's terminal; ``page`` is the page's own
        origin, named in the message so the person knows where to type it."""
        if not self._present():
            raise Refused(
                "UNAVAILABLE",
                "no_terminal",
                "this server does not run in the foreground of a terminal, so it cannot show a "
                "code: change Python packages, profiles and datasets from your own terminal",
            )
        mine = _digest(session)
        with self._lock:
            self._take(self.pair_window, "pair")
            now = self._clock()
            held = self._pending
            if held is not None and held.expires > now and held.session != mine:
                raise Refused(
                    "BUSY", "pairing_pending", "another pairing is waiting; try again in 2 minutes"
                )
            code = _code()
            self._pending = _Pending(mine, _digest(code), now + CODE_SECONDS)
        shown = f"{code[:4]}-{code[4:]}"
        page = _NOT_ORIGIN.sub("?", page[:80])  # no control character reaches the terminal
        told = self._tell(
            "\nvth: the Plugins page at "
            f"{page} asks to change Python packages, market profiles and datasets.\n"
            f"vth: if you clicked it just now, type this code there: {shown} "
            f"(valid {int(CODE_SECONDS) // 60} minutes).\n"
            "vth: if you did not, type it nowhere.\n"
        )
        if not told:
            with self._lock:
                self._pending = None
            raise Refused("UNAVAILABLE", "no_terminal", "the code could not be shown on a terminal")
        return {"pairing": "terminal", "expires_at": stamp(self._wall() + CODE_SECONDS)}

    def confirm(self, session: str, typed: str, mint: Callable[[], str]) -> tuple[str, float]:
        """Check ``typed`` for ``session``; on success the grant goes to a new session id made by
        ``mint`` (the old one is never granted). Returns ``(new session, seconds granted)``."""
        mine = _digest(session)
        with self._lock:
            self._take(self.confirm_window, "confirm")
            held = self._pending
            if held is None or held.session != mine:
                raise forbid("code_unknown", "this page asked for no code; ask for one first")
            if self._clock() >= held.expires:
                self._pending = None
                raise forbid("code_expired", "the code expired; ask for a new one")
            if not hmac.compare_digest(_digest(_typed(typed)), held.code):
                held.tries += 1
                if held.tries >= CODE_TRIES:
                    self._pending = None
                    raise forbid("code_void", "too many wrong codes; ask for a new one")
                raise forbid("code_wrong", "that is not the code the terminal shows")
            self._pending = None
            self._granted.pop(mine, None)
        fresh = mint()  # outside this lock: it takes the change service's
        with self._lock:
            self._granted[_digest(fresh)] = self._clock() + GRANT_SECONDS
        return fresh, GRANT_SECONDS
