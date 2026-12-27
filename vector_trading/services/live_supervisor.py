"""The supervisor of the live sessions: a session comes back by itself (Spec 33 section 14.9).

:class:`LiveSupervisor` runs inside ``vth serve``. Every :data:`TICK` seconds it reads the standing
requests of the home (``live_want``). For one that says ``running`` while nobody holds the runner
lock it starts the process of the session again (``live_process.come_back``). One server at a time
supervises a home: it holds ``live-supervisor.lock``. Stopping the server leaves the runners alone.

- LIV-R17: a session comes back only while its request says ``running`` and it crashed fewer than
  :data:`CRASHES` times in 60 minutes.
- LIV-R18: a stop wins over a comeback. The process that is started looks at the request again
  after it took the runner lock, before every bar and before every send.

Nothing here decides a bar, asks a venue or sends an order. The supervisor starts nothing for a
session that a person, a halt or a final end stopped, for one that ran in front, or while it cannot
read a file that says what may run; it then says why.

What it knows of a session is on disk, so another server goes on where this one was killed: the
crashes are in the request, and ``<stem>.live.comeback.json`` holds the last start that it made and
the crash which that start followed. A session that is gone after that start crashed once more.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import unquote

from vector_trading.connectors import account_files
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import AccountRef, utc_now
from vector_trading.errors import ConfigError, VectorTradingError
from vector_trading.services import data_cache, live_process
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_alerts import LiveAlerts
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import (
    CRASHING,
    INTERRUPTED,
    STATE,
    STOPPED,
    SUPERVISOR_LOCK,
    Change,
    Files,
    write_synced,
)
from vector_trading.services.live_want import Want
from vector_trading.services.paper import _parse
from vector_trading.services.settings import Settings

__all__ = ["COME_UP", "CRASHES", "PAUSES", "TICK", "LiveSupervisor"]

log = logging.getLogger(__name__)

#: How often the standing requests are read, in seconds.
TICK: Final = 5.0
#: The pause after the first, second, third and fourth crash of the last 60 minutes, in seconds.
PAUSES: Final = (15.0, 30.0, 60.0, 120.0)
#: The crash that ends the session for good.
CRASHES: Final = len(PAUSES) + 1
#: A process that does not hold the runner lock after this many seconds hangs, and is ended.
COME_UP: Final = 60.0
_REQUEST: Final = ".live.want.json"
#: How long one session may hold up the others while its request is being changed.
_LOCK_WAIT: Final = 1.0


@dataclass(frozen=True)
class _End:
    """Why a session does not come back. ``told``: the person knows it already."""

    code: str
    message: str
    told: bool = False


@dataclass(frozen=True)
class _Started:
    """The process of the last start, as far as it is known, and when the system began it."""

    pid: int | None
    began: str | None


@dataclass
class _Entry:
    """What this server remembers of one session. It is lost without harm: see the module."""

    #: ``live start`` holds it too, so nobody starts the session while its process comes up.
    start: FileLock
    #: The crash whose pause runs, and when it is over on the monotonic clock.
    crash: tuple[int, str] | None = None
    due: float = 0.0
    #: The process that comes up, and since when.
    child: _Started | None = None
    since: float = 0.0


class LiveSupervisor:
    """Starts every session again whose process is gone and whose request says ``running``.

    ``clock`` stamps the crashes and ``monotonic`` counts the pauses, so a test drives both and
    calls :meth:`tick`; :meth:`start` ticks in a thread.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        clock: Callable[[], datetime] = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings, self._clock, self._monotonic = settings, clock, monotonic
        self._root = Path(settings.home) / "connectors"
        self._lock = FileLock(self._root / SUPERVISOR_LOCK)
        self._entries: dict[str, _Entry] = {}
        #: The last thing said of each request, so that a trouble is one line and not one a tick.
        self._said: dict[str, str] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- the loop --

    def tick(self) -> None:
        """One look at every standing request. What is wrong with one never holds up another."""
        if not self._lock.try_acquire():
            return
        for path in sorted(self._root.glob(f"*{_REQUEST}")):
            if self._stop.is_set():
                return
            try:
                self._look(_account(path.name))
            except Exception as exc:
                self._say(path.name, f"nothing is started for {path.name}: {_words(exc)}")
            else:
                self._said.pop(path.name, None)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="vt-live-supervisor", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # a full disk must not end the supervisor
                self._say("", f"no live session is started again: {_words(exc)}")
            else:
                self._said.pop("", None)
            self._stop.wait(self._next_look())

    def _next_look(self) -> float:
        """Seconds to the next look: a pause that ends before the next tick is not made longer."""
        now = self._monotonic()
        dues = (entry.due - now for entry in self._entries.values())
        return min([TICK, *(due for due in dues if due > 0)])

    def stop(self) -> None:
        """Let another server take the home. The runners go on, and one that comes up does too."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
            if self._thread.is_alive():  # it keeps its locks: nobody else acts beside it
                return
        for entry in self._entries.values():
            entry.start.release()
        self._entries.clear()
        self._lock.release()

    def _say(self, about: str, text: str) -> None:
        if self._said.get(about) != text:
            self._said[about] = text
            log.warning("%s", text)

    # -- one session --

    def _look(self, ref: AccountRef) -> None:
        entry = self._entries.get(ref.key)
        if entry is None:
            path = account_files.lock_file(
                self._root, ref.connector, ref.account, ".live.start.lock"
            )
            entry = self._entries[ref.key] = _Entry(FileLock(path))
        if not entry.start.try_acquire():
            return  # somebody starts the session right now
        coming_up = False
        try:
            coming_up = self._bring_back(ref, entry)
        finally:
            if not coming_up:
                entry.child = None
                entry.start.release()

    def _bring_back(self, ref: AccountRef, entry: _Entry) -> bool:
        """Start the process when it is time; whether one is coming up."""
        lives = Files(self._settings.home, ref).locked()
        want = Want(self._settings.home, ref, clock=self._clock, lock_wait=_LOCK_WAIT)
        request = want.read()
        if request is None or request["wanted"] != "running":
            return False
        if lives:  # the session has its runner
            if request["crashes"] and self._last_start(ref, request) is None:
                # A server that was killed as it started this one: its death must count too.
                self._write_note(ref, _note_of(request))
            return False
        if (end := self._over(ref, request)) is not None:
            return self._end(ref, want, request["rev"], end)
        started = self._last_start(ref, request)
        if started is not None and self._comes_up(ref, entry, started):
            return True
        if started is not None or not request["crashes"]:
            # A process ran since the last crash that was counted, and it is gone.
            rev = request["rev"]
            if not want.crashed(rev, self._clock()):
                return False  # it was stopped meanwhile
            self._note(ref).unlink(missing_ok=True)  # that start is counted
            request = want.read()
            if request is None or (request["wanted"], request["rev"]) != ("running", rev):
                return False
            log.warning("%s: its process is gone, crash %d", ref.key, len(request["crashes"]))
        if len(request["crashes"]) >= CRASHES:
            said = (
                f"the process of the session ended {len(request['crashes'])} times within 60 "
                "minutes, so it does not come back by itself. Nothing is sent. Check "
                f"'vth connectors orders {ref.key}'."
            )
            return self._end(ref, want, request["rev"], _End(CRASHING, said))
        if self._monotonic() < self._due(entry, request):
            return False
        self._start(ref, request)
        return True

    def _over(self, ref: AccountRef, request: Mapping[str, Any]) -> _End | None:
        """Why this request ends here although it says ``running``; ``None`` when it goes on."""
        home, files = self._settings.home, Files(self._settings.home, ref)
        if files.stop_asked():  # by a ``live stop`` that could not write the request
            return _End(STOPPED, "a stop was asked for. Nothing more is sent.", told=True)
        try:
            state = files.read()
            Journal(home, ref).read()
            SendJournal(
                account_files.account_file(self._root, ref.connector, ref.account, ".sends.jsonl")
            ).read()
        except ConnectorError as exc:
            return _End(STATE, str(exc))
        stop = None if state is None else state["stop"]
        if (
            state is not None
            and stop is not None
            and stop["code"] != STOPPED  # a signal: only the process ended
            and _parse(state["started_at"]) >= _parse(request["at"])
        ):  # it ended for good, and its runner could not write that into the request
            return _End(stop["code"], stop["message"], told=True)
        if request.get("foreground"):
            said = "the session ran with --foreground and its process is gone. Nothing is sent."
            return _End(INTERRUPTED, said)
        return None

    def _end(self, ref: AccountRef, want: Want, rev: int, end: _End) -> bool:
        """End the session for good. The person is told first: a server that dies in between tells
        nobody twice, for the store knows the request."""
        if not end.told:
            alerts = _Once(self._settings, self._clock, f"{ref.key} {rev} {end.code}")
            home = self._settings.home
            tell = LiveAlerts(
                alerts, home, ref, self._clock, asked=lambda: False, document=lambda: None
            )
            tell(Change("stopped", ref.key, self._clock(), end.message, end.code))
        if want.end(rev, {"code": end.code, "message": end.message}):
            log.warning("%s does not come back: %s", ref.key, end.code)
        return False

    # -- the start --

    def _due(self, entry: _Entry, request: Mapping[str, Any]) -> float:
        """When the pause after the last crash is over. A clock that was set back or ahead makes
        it no longer than the pause itself."""
        crash = (request["rev"], request["crashes"][-1])
        if entry.crash != crash:
            pause = PAUSES[len(request["crashes"]) - 1]
            gone = (self._clock() - _parse(crash[1])).total_seconds()
            entry.crash = crash
            entry.due = self._monotonic() + min(pause, max(0.0, pause - gone))
        return entry.due

    def _start(self, ref: AccountRef, request: Mapping[str, Any]) -> None:
        """Note the start on disk, then make it: a start that nobody noted would never count."""
        note = _note_of(request)
        self._write_note(ref, note)
        pid = live_process.come_back(self._settings, ref.key)
        self._write_note(ref, {**note, "process": [pid, data_cache.process_start(pid)]})
        log.warning("%s: its process is started again", ref.key)

    def _comes_up(self, ref: AccountRef, entry: _Entry, started: _Started) -> bool:
        """Whether the process of the last start lives and may still take the runner lock."""
        pid, began = started.pid, started.began
        if pid is None or began is None or data_cache.process_start(pid) != began:
            return False
        if entry.child != started:
            entry.child, entry.since = started, self._monotonic()
        if self._monotonic() - entry.since < COME_UP:
            return True
        log.warning("%s: its process does not run the session after %g s", ref.key, COME_UP)
        if not began:
            return False  # the system does not say whose process it is: it is left alone
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        return True

    # -- the last start, on disk --

    def _note(self, ref: AccountRef) -> Path:
        return account_files.account_file(
            self._root, ref.connector, ref.account, ".live.comeback.json"
        )

    def _write_note(self, ref: AccountRef, note: Mapping[str, Any]) -> None:
        write_synced(self._note(ref), (json.dumps(note, sort_keys=True) + "\n").encode())

    def _last_start(self, ref: AccountRef, request: Mapping[str, Any]) -> _Started | None:
        """The start that followed the last crash of the request; ``None`` when none was made.

        One that cannot be understood was made: a crash too many is the careful side."""
        try:
            note = json.loads(self._note(ref).read_bytes())
            rev, crash = note["rev"], note["crash"]
            pid, began = note["process"] or (None, None)
            if not (pid is None or type(pid) is int) or not (began is None or type(began) is str):
                raise ValueError("no process")
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError, RecursionError):
            return _Started(None, None)
        if rev != request["rev"] or crash not in request["crashes"][-1:]:
            return None
        return _Started(pid, began)


class _Once(AlertStore):
    """The store, for the one alert of a final end: also a second server tells it only once."""

    def __init__(self, settings: Settings, clock: Callable[[], datetime], run: str) -> None:
        super().__init__(settings.db_path, clock)
        self._run = run

    def record(self, *args: Any, **kwargs: Any) -> str | None:
        return super().record(*args, **{**kwargs, "run": self._run})


def _note_of(request: Mapping[str, Any]) -> dict[str, Any]:
    """What is on disk of a start: the crash it followed, and its process once that is known."""
    return {"rev": request["rev"], "crash": request["crashes"][-1], "process": None}


def _account(name: str) -> AccountRef:
    """The account of a request file, from its name; the reverse of ``account_stem``."""
    stem = name.removesuffix(_REQUEST)
    connector, _, account = stem.partition("-")
    ref = AccountRef.parse(f"{unquote(connector)}:{unquote(account)}")
    if account_files.account_stem(ref.connector, ref.account) != stem:
        raise ConfigError("its name is not that of an account.")
    return ref


def _words(exc: Exception) -> str:
    """What went wrong. Only vth's own errors speak: another text may hold a path or a value."""
    return str(exc) if isinstance(exc, VectorTradingError) else type(exc).__name__
