"""Runs the real supervisor of the live sessions (Spec 33 section 14.9) for LIV-R17 and LIV-R18. The
tests and the recorder share it. The supervisor, the standing request, the note of the last start,
the locks and the alert store are the real ones, on real files. Time is a number.

``Home`` scripts the processes: how long one takes until it holds the runner lock, whether it hangs,
and when it dies. So a case is a long history of deaths, servers, stops and starts.

``Comeback`` runs the real process of a session (``live_process.run``) on the world of
``live_world``, each time the supervisor starts one, with a server that looks on meanwhile. A person
asks for a stop at a chosen call of a port, or at a chosen line of the code.
``python3 -m logic.comeback_world <dir>`` records such runs, one event of
``proofs/tla/LiveComebackRun.tla`` per line.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import FrameType, SimpleNamespace
from typing import Any, NamedTuple

from python.venue_double import serve_all

from logic import live_world
from logic.live_world import KEY, MEMORY, PLAN, REF, START, Died, Story, moment
from vector_trading.connectors import account_files
from vector_trading.connectors.service import AccountRef
from vector_trading.services import (
    data_cache,
    live_process,
    live_session,
    live_session_base,
    live_supervisor,
    live_want,
)
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots._lock import FileLock, is_locked
from vector_trading.services.live_session_base import Files, Options
from vector_trading.services.live_supervisor import LiveSupervisor
from vector_trading.services.live_want import Want

OPTIONS = Options(KEY, 1000.0, "steady", "feed")


@contextmanager
def patched(*patches: tuple[Any, str, Any]) -> Iterator[None]:
    before = [getattr(owner, name) for owner, name, _ in patches]
    for owner, name, value in patches:
        setattr(owner, name, value)
    try:
        yield
    finally:
        for (owner, name, _), value in zip(patches, before, strict=True):
            setattr(owner, name, value)


@contextmanager
def a_folder(prefix: str) -> Iterator[Path]:
    home = Path(tempfile.mkdtemp(prefix=prefix, dir=MEMORY))
    try:
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


def settings_of(home: Path) -> Any:
    return SimpleNamespace(home=home, db_path=home / "vt.db")


#: The real monotonic clock, and a sleep that takes no time: a second look at a lock is still made.
HASTE = SimpleNamespace(monotonic=time.monotonic, sleep=lambda seconds: None)


def killed(server: LiveSupervisor) -> None:
    """What the system does for a server that is gone: its locks are free, and it says nothing."""
    for entry in server._entries.values():
        entry.start.release()
    server._lock.release()


# -- scripted processes ----------------------------------------------------------------------------


@dataclass
class Process:
    """``comes``: seconds until it takes the runner lock, ``None``: never. ``lives``: seconds until
    it dies, ``None``: until somebody ends it."""

    pid: int
    rev: int
    began: float
    comes: float | None
    lives: float | None
    lock: FileLock
    over: bool = False
    runs: bool = False


class Spawned(NamedTuple):
    at: float
    request: dict[str, Any] | None
    held: bool  # whether somebody held the runner lock
    crashes: tuple[float, ...]  # when each process of the request had died


@dataclass
class Home:
    """One account, its processes and its servers."""

    home: Path
    now: float = START
    processes: list[Process] = field(default_factory=list)
    #: request -> when each of its processes died without having ended.
    deaths: dict[int, list[float]] = field(default_factory=dict)
    spawned: list[Spawned] = field(default_factory=list)
    #: request -> the code of the alert that was written for its end.
    told: list[str] = field(default_factory=list)
    #: The requests with a start whose process no file names: one death may be counted for it.
    unsure: set[int] = field(default_factory=set)
    server: LiveSupervisor | None = None
    others: list[LiveSupervisor] = field(default_factory=list)
    #: How the next processes behave: ``(comes, lives)``.
    script: list[tuple[float | None, float | None]] = field(default_factory=list)
    #: The step of a server at which it is killed, counted down; 0: never.
    dies_in: int = 0

    def __post_init__(self) -> None:
        self.settings = settings_of(self.home)
        self.want = Want(self.home, REF, clock=self.clock)
        self.files = Files(self.home, REF)
        self.start_lock = account_files.lock_file(
            self.home / "connectors", REF.connector, REF.account, ".live.start.lock"
        )

    def clock(self) -> datetime:
        return moment(self.now)

    def request(self) -> dict[str, Any] | None:
        """What the file says, without the code under test."""
        try:
            found = dict(json.loads(self.want.path.read_bytes()))
        except FileNotFoundError:
            return None
        return found if "rev" in found else None  # damaged

    # -- the processes --

    def process(self, rev: int) -> Process:
        comes, lives = self.script.pop(0) if self.script else (2.0, None)
        lock = FileLock(self.files.lock)
        one = Process(1000 + len(self.processes), rev, self.now, comes, lives, lock)
        self.processes.append(one)
        return one

    def come_back(self, settings: Any, key: str) -> int:
        """What the supervisor calls to start a process."""
        self.step()
        request = self.request()
        rev = 0 if request is None else request["rev"]
        dead = tuple(self.deaths.get(rev, ()))
        self.spawned.append(Spawned(self.now, request, is_locked(self.files.lock), dead))
        pid = self.process(rev).pid
        self.unsure.add(rev)
        self.step()  # the server may die here, and then no file names the process
        return pid

    def began(self, pid: int) -> str | None:
        one = next((one for one in self.processes if one.pid == pid), None)
        return None if one is None or one.over else f"began {one.began}"

    def kill(self, pid: int, number: int) -> None:
        self.gone(next(one for one in self.processes if one.pid == pid), died=True)

    def gone(self, one: Process, *, died: bool) -> None:
        if not one.over:
            one.over, one.runs = True, False
            one.lock.release()
            if died:
                self.deaths.setdefault(one.rev, []).append(self.now)

    def alive(self) -> list[Process]:
        return [one for one in self.processes if not one.over]

    def runner(self) -> Process | None:
        return next((one for one in self.alive() if one.runs), None)

    def passes(self, seconds: float) -> None:
        """Time passes for the processes, in the order of what happens to them."""
        until = self.now + seconds
        while True:
            due: list[tuple[float, int, str]] = []
            for one in self.alive():
                if one.comes is not None and not one.runs:
                    due.append((one.began + one.comes, one.pid, "comes"))
                if one.lives is not None:
                    due.append((one.began + one.lives, one.pid, "dies"))
            at, pid, what = min(due, default=(until + 1, 0, ""))
            if at > until:
                break
            self.now = max(self.now, at)
            one = next(one for one in self.processes if one.pid == pid)
            if what == "dies":
                self.gone(one, died=True)
            else:
                self.comes(one)
        self.now = until
        for one in self.alive():
            if one.runs and not self.runs_on(one):
                # One that cannot read its request leaves too, and nobody asked for that.
                self.gone(one, died=self.request() is None)

    def comes(self, one: Process) -> None:
        """It takes the lock, removes an old stop file and reads the request, as the real one does."""
        if not one.lock.try_acquire():
            return self.gone(one, died=False)
        self.files.stop.unlink(missing_ok=True)
        if self.runs_on(one):
            one.runs = True
        else:
            self.gone(one, died=False)

    def runs_on(self, one: Process) -> bool:
        request = self.request()
        wanted = request is not None and (request["wanted"], request["rev"]) == ("running", one.rev)
        return wanted and not self.files.stop.exists()

    # -- the servers --

    def step(self) -> None:
        """One write or one start of the server that ticks now: it may be killed at each."""
        self.dies_in -= 1
        if self.dies_in == 0:
            raise Died

    def serve(self) -> LiveSupervisor:
        return LiveSupervisor(self.settings, clock=self.clock, monotonic=lambda: self.now)

    def tick(self) -> None:
        if self.server is not None:
            try:
                self.server.tick()
            except Died:
                killed(self.server)
                self.server = None
        self.dies_in = 0
        for other in self.others:
            other.tick()

    def end(self) -> None:
        for server in [*self.others, *([self.server] if self.server else [])]:
            server.stop()
        for one in self.alive():
            self.gone(one, died=False)


@contextmanager
def a_home() -> Iterator[Home]:
    with a_folder("vth-comeback-") as folder:
        home = Home(folder)
        write, note = live_session_base.write_synced, LiveSupervisor._write_note
        record = AlertStore.record

        def write_synced(path: Path, data: bytes) -> None:
            home.step()
            write(path, data)
            home.step()

        def write_note(self: LiveSupervisor, ref: AccountRef, value: Any) -> None:
            note(self, ref, value)
            if value["process"] is not None:  # the start has a name: it counts exactly
                home.unsure.discard(value["rev"])

        def told(self: AlertStore, kind: str, *rest: Any, **more: Any) -> str | None:
            home.step()
            found = record(self, kind, *rest, **more)
            if found is not None:
                home.told.append(f"{(home.request() or {}).get('rev')} {rest[-1]['code']}")
            home.step()
            return found

        with patched(
            (live_process, "come_back", home.come_back),
            (data_cache, "process_start", home.began),
            (live_supervisor, "os", SimpleNamespace(kill=home.kill)),
            (live_supervisor, "write_synced", write_synced),
            (live_want, "write_synced", write_synced),
            (LiveSupervisor, "_write_note", write_note),
            (AlertStore, "record", told),
            (live_session_base, "time", HASTE),
            (os, "fsync", lambda number: None),
        ):
            try:
                yield home
            finally:
                home.end()


# -- real sessions ---------------------------------------------------------------------------------

#: The files whose lines are the steps of a comeback.
CODE: dict[str, str] = {
    str(module.__file__): name
    for name, module in {
        "supervisor": live_supervisor,
        "process": live_process,
        "session": live_session,
        "base": live_session_base,
        "want": live_want,
    }.items()
}
Line = tuple[str, int]


class Tale(NamedTuple):
    """A story of the session, and when somebody asks for a stop: at the call number ``call`` of
    any port, or when the line ``line`` of the code runs for the ``times``-th time since the first
    comeback. ``server_dies``: the ticks at which the server is killed; the next one is there
    at the tick after it. ``cut``: once it is killed right ``before`` or ``after`` it starts a
    process, so that the note on disk names none.
    ``stop``: somebody asks for a stop at that moment; ``stop seen``: when the server has just read
    the request; ``stop begins``: when the process has read the request and is about to take the
    runner lock."""

    story: Story
    call: int = 0
    line: Line | None = None
    times: int = 1
    server_dies: tuple[int, ...] = ()
    cut: str = ""


class Comeback(live_world.World):
    """One account whose session is started again by a real supervisor."""

    def __init__(self, tale: Tale, home: Path) -> None:
        super().__init__(tale.story, home)
        self.tale = tale
        self.settings = settings_of(home)
        self.want = Want(home, REF, clock=self.clock)
        self.runner_lock = Files(home, REF).lock
        self.server: LiveSupervisor | None = None
        self.pending = self.living = False
        self.calls = self.pids = self.ticks = 0
        self.stopped, self.cut = False, tale.cut
        #: Each line that ran since the first comeback, and how often; only for a run that asks.
        self.lines: dict[Line, int] | None = None
        self.codes: list[int | BaseException] = []

    # -- the stop --

    def ask_stop(self) -> None:
        self.stopped = True
        self.note("stop")
        live_process.stop(self.settings, KEY, wait=0.0, clock=self.clock)
        self.note("answered")

    @contextmanager
    def port(self, name: str) -> Iterator[str]:
        if not self.dead:
            self.calls += 1
            if self.calls == self.tale.call and not self.stopped:
                self.ask_stop()
            if name == "sleep":
                self.tick()
        with super().port(name) as what:
            yield what

    def trace(self, frame: FrameType, event: str, value: Any) -> Any:
        """Every line of the code of a comeback; the stop comes right before one of them."""
        name = CODE.get(frame.f_code.co_filename)
        if name is None:
            return None
        if event == "line" and self.lines is not None:
            line = (name, frame.f_lineno)
            self.lines[line] = self.lines.get(line, 0) + 1
            due = self.lines.get(self.tale.line or line, 0) >= self.tale.times
            # Nobody else can change the request while its lock is held: the stop waits so long.
            if self.tale.line and due and not self.stopped and not is_locked(self.want.lock):
                self.ask_stop()
        return self.trace

    # -- the server and the processes --

    def tick(self) -> None:
        self.ticks += 1
        if self.ticks in self.tale.server_dies:
            return self.server_gone()
        if self.server is None:
            self.server = LiveSupervisor(self.settings, clock=self.clock, monotonic=self.monotonic)
            self.note("server up")
        try:
            self.server.tick()
        except Died:
            self.server_gone()

    def server_gone(self) -> None:
        if self.server is not None:
            killed(self.server)
            self.server = None
            self.note("server down")

    def come_back(self, settings: Any, key: str) -> int:
        cut = self.cut
        if cut in ("before", "after", "stop"):
            self.cut = ""
        if cut == "before":
            raise Died
        if cut == "stop":
            self.ask_stop()
        self.pids += 1
        self.pending = True
        self.note("spawn")
        if cut == "after":
            raise Died
        return self.pids

    def run(self, comeback: bool) -> None:
        """The process: the real code, until it ends or dies."""
        self.pending, self.living = False, True
        self.note("start", said=comeback)
        try:
            self.codes.append(
                live_process.run(
                    self.settings,
                    KEY,
                    self.service,  # type: ignore[arg-type]
                    cancel=self,
                    clock=self.clock,
                    comeback=comeback,
                )
            )
            self.note("left")
        except Died:
            self.dead = False
        except BaseException as exc:
            self.codes.append(exc)
            self.note("left")
        self.living = False

    def play(self, starts: int = 12) -> Comeback:
        """Until the bars are over, or somebody stopped it and nothing came for a while."""
        with live_world.ports_of(self), self._ports():
            self.want.ask_running(OPTIONS, PLAN, "user")
            self.run(False)
            if self.tale.line is not None or self.lines is not None:
                self.lines = {}
            calm = 0
            while calm < 40 and self.book.now < self.end:
                self.book.now += live_supervisor.TICK
                with self._traced():
                    self.tick()
                    if self.pending:
                        self.book.start += 1
                        assert self.book.start < starts, "it comes back again and again"
                        self.run(True)
                request = self.want.read()
                calm = calm + 1 if request is None or request["wanted"] != "running" else 0
            if self.server is not None:
                self.server.stop()
        assert not self.spins, f"the session goes round, no time passes: {self.tale}"
        return self

    @contextmanager
    def _traced(self) -> Iterator[None]:
        if self.lines is None:
            yield
            return
        threading.settrace(self.trace)
        sys.settrace(self.trace)
        try:
            yield
        finally:
            sys.settrace(None)
            threading.settrace(None)  # type: ignore[arg-type]

    @contextmanager
    def _ports(self) -> Iterator[None]:
        """What the runs of ``live_world`` do not have: a supervisor, and a stop beside them."""
        start, take, looks = live_session.start, live_session.take_lock, self._looks()
        crashed, asked = Want.crashed, live_session._Runner._asked
        end, note, over = Want.end, LiveSupervisor._write_note, LiveSupervisor._over

        def sees(server: LiveSupervisor, ref: AccountRef, request: Any) -> Any:
            self.note("sees")
            if self.cut == "stop seen":
                self.cut = ""
                self.ask_stop()
            return over(server, ref, request)

        def begin(*args: Any, **kwargs: Any) -> Any:
            if self.cut == "stop begins" and kwargs["comeback"]:
                self.cut = ""
                self.ask_stop()
            return start(*args, **kwargs, monotonic=self.monotonic, sleep=self.sleep)

        def take_lock(lock: FileLock, key: str) -> None:
            take(lock, key)
            self.note("lock")

        def ask(runner: Any) -> Any:
            at = len(self.book.events)
            try:
                found = asked(runner)
            except Exception:
                self.book.events.insert(at, self._event("ask", False))
                raise
            self.book.events.insert(at, self._event("ask", True))
            return found

        def count(want: Want, rev: int, now: datetime) -> bool:
            if not (counted := crashed(want, rev, now)):
                return counted
            self.note("count")
            return counted

        def ended(want: Want, rev: int, stop: Any) -> bool:
            done = end(want, rev, stop)
            if done:
                self.note("end", said=stop["code"])
            return done

        def write_note(server: LiveSupervisor, ref: AccountRef, value: Any) -> None:
            note(server, ref, value)
            self.note(
                "named" if value["process"] else "noted" if is_locked(self.runner_lock) else "try"
            )

        def alerts(*args: Any) -> Callable[[Any], None]:
            return lambda change: self.note("change", said=(change.kind, change.code))

        with patched(
            (live_process, "come_back", self.come_back),
            (live_process, "_alerts", alerts),
            (live_session, "start", begin),
            (live_session, "take_lock", take_lock),
            (live_session._Runner, "_asked", ask),
            (live_session._Runner, "_stop_asked", looks),
            (data_cache, "process_start", lambda pid: "began" if self._lives(pid) else None),
            (live_session_base, "time", HASTE),
            (Want, "crashed", count),
            (Want, "end", ended),
            (LiveSupervisor, "_write_note", write_note),
            (LiveSupervisor, "_over", sees),
        ):
            yield

    def _lives(self, pid: int) -> bool:
        return pid == self.pids and (self.pending or self.living)

    def _event(self, what: str, said: Any = None) -> live_world.Event:
        return live_world.Event(what, self.book.now, start=self.book.start, said=said)

    def _looks(self) -> Callable[[Any], bool]:
        """The look for a stop before a send. It is noted where it began: a stop that comes while
        the answer is on its way was asked for after the look."""
        look = live_session._Runner._stop_asked

        def looks(runner: Any) -> bool:
            at = len(self.book.events)
            refused = look(runner)
            if threading.current_thread().name == "live-bar":
                self.book.events.insert(at, self._event("look", not refused))
            return refused

        return looks


@contextmanager
def told_tale(tale: Tale, *, lines: bool = False) -> Iterator[Comeback]:
    with a_folder("vth-live-comeback-") as home:
        world = Comeback(tale, home)
        if lines:
            world.lines = {}
        yield world.play()


# -- the recorded runs -----------------------------------------------------------------------------

BARS_2, BARS_3 = Story(bars=2), Story(bars=3)
DIES = Story({("submit", 1): "dies after"}, bars=2)
DIES_TWICE = Story({("submit", 1): "dies after", ("submit", 2): "dies after"}, bars=3)
#: The process dies in each of its first starts, and never comes far enough to decide a bar.
DIES_AT_ONCE = Story({("state", n): "dies after" for n in range(1, 12)}, bars=3)
TALES: dict[str, Tale] = {
    "calm": Tale(BARS_2),
    "calm_and_stopped": Tale(BARS_2, call=20),
    "dies_and_comes_back": Tale(DIES),
    "dies_twice": Tale(DIES_TWICE),
    "dies_before_it_sends": Tale(Story({("reserve", 1): "dies before"}, bars=2)),
    "crashes_too_often": Tale(DIES_AT_ONCE),
    "server_dies_in_the_pause": Tale(DIES, server_dies=(3, 5)),
    "server_dies_before_the_start": Tale(DIES, cut="before"),
    "server_dies_after_the_start": Tale(DIES, cut="after"),
    "server_dies_while_it_runs": Tale(DIES_TWICE, server_dies=(1, 9, 20)),
    **{f"stopped_at_call_{call}": Tale(DIES, call=call) for call in range(6, 75, 4)},
    "stopped_as_it_starts": Tale(DIES, cut="stop"),
    "stopped_as_it_looks": Tale(DIES, cut="stop seen"),
    "stopped_as_it_begins": Tale(DIES, cut="stop begins"),
}


def told(world: Comeback) -> list[dict[str, Any]]:
    """The events of a world in the words of ``proofs/tla/LiveComebackRun.tla``."""
    names = {"stop": "stop", "server up": "server_up", "server down": "server_down",
             "sees": "sees", "count": "count", "try": "try", "noted": "noted", "spawn": "spawn", "named": "named",
             "end": "end"}  # fmt: skip
    by_process = {"lock", "ask", "look", "submit", "crash", "left"}
    lines: list[dict[str, Any]] = [{"event": "world"}]
    for event in world.book.events:
        one = event.start + 1
        if event.what in by_process:
            if event.what in ("ask", "look"):
                lines.append({"event": event.what, "process": one, "good": event.said})
            else:
                lines.append({"event": event.what, "process": one})
        elif event.what in names:
            if event.what == "end" and event.said != "LIVE_SESSION_CRASHING":
                continue  # a runner that ends a request that was stopped changes nothing
            if lines[-1]["event"] == event.what == "sees":
                continue  # a look that led to nothing
            lines.append({"event": names[event.what]})
    return lines


def main(folder: Path) -> None:
    for name, tale in TALES.items():
        with told_tale(tale) as world:
            text = "".join(json.dumps(line) + "\n" for line in told(world))
        (folder / f"{name}.ndjson").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    serve_all()
    main(Path(sys.argv[1]))
