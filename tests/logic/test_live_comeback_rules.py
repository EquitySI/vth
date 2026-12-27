"""The rules of FINAL-5706 on the real supervisor (Spec 33 section 14.9), one test per rule; a failure
starts with the rule. What a rule expects is worked out here from the processes that really died and
from the request on disk, never from what the supervisor says of itself.

``LIV-R17``: when a session comes back. A case is a history of one account: processes that die, hang
or never come up, servers that are killed at any of their writes, a second server, stops, starts and
damaged files. ``LIV-R18``: a stop wins over a comeback. A case is a session that dies and comes back
while somebody asks for a stop at any call; below, the stop also comes at every line of the code.
"""

from __future__ import annotations

import functools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from logic import comeback_world, live_world
from logic.comeback_world import Comeback, Home, Line, Tale, a_home, told_tale
from logic.every import Drawn, drawn, every
from logic.live_world import DEATHS, KEY, PLAN, REF, Story, moment
from logic.saved import ADVICE
from vector_trading.connectors import account_files
from vector_trading.services.bots._lock import FileLock, is_locked
from vector_trading.services.live_session_base import EMPTY
from vector_trading.services.live_supervisor import COME_UP, CRASHES, PAUSES, TICK, LiveSupervisor

Step = tuple[Any, ...]
MINUTES = 60.0

# -- LIV-R17: when a session comes back ------------------------------------------------------------

#: What happens in a history, each as often as it stands here.
STEPS = (
    *["wait"] * 5, *["dies"] * 5, "server dies", "server dies in", "server dies in", "server",
    "second server", "stop", "stop file", "start", "in front", "ended", "damage", "mend", "held",
)  # fmt: skip
#: The files of an account that say what may run, and the note of the last start.
FILES = {
    "request": ".live.want.json",
    "state": ".live.json",
    "session journal": ".live.jsonl",
    "send journal": ".sends.jsonl",
    "note": ".live.comeback.json",
}
#: How a process behaves: ``(seconds until it holds the lock, seconds until it dies)``.
LIVES = ((2.0, None), (2.0, None), (2.0, 40.0), (2.0, 3.0), (None, 0.0), (None, 1.0),
         (None, None), (50.0, None), (2.0, 900.0))  # fmt: skip


def history_of(rng: Drawn) -> tuple[Step, ...]:
    steps: list[Step] = []
    for _ in range(rng.randint(3, 22)):
        what = rng.choice(STEPS)
        if what == "wait":
            steps.append((what, rng.choice((1.0, 5.0, 12.0, 40.0, 130.0, 130.0, 1500.0, 3700.0))))
        elif what == "server dies in":
            steps.append((what, rng.randint(1, 9)))
        elif what == "damage":
            steps.append((what, rng.choice(sorted(FILES))))
        elif what in ("dies", "start", "in front"):
            steps.append((what, rng.choice(LIVES)))
        else:
            steps.append((what,))
    return tuple(steps)


class History:
    """One account over the steps of a history. The rule is looked at after each."""

    def __init__(self, home: Home) -> None:
        self.home = home
        self.damaged: dict[str, bytes | None] = {}
        #: The requests that a process or this test ended, and those with a damaged count.
        self.closed: set[int] = set()
        self.seen = 0
        self.holder = FileLock(home.start_lock)

    def path(self, name: str) -> Path:
        root = self.home.home / "connectors"
        return account_files.account_file(root, REF.connector, REF.account, FILES[name])

    def rev(self) -> int:
        request = self.home.request()
        return 0 if request is None else int(request["rev"])

    def readable(self) -> bool:
        return "request" not in self.damaged

    # -- the steps --

    def wait(self, seconds: float) -> None:
        """A server looks every few seconds; a busy PC or a long calm lets it look less often."""
        home, until = self.home, self.home.now + seconds
        while home.now < until:
            home.passes(min(TICK if seconds < 200 else seconds / 8, until - home.now))
            home.tick()
            self.judge()

    def dies(self, then: Any) -> None:
        for one in [one for one in self.home.alive() if one.runs]:
            self.home.gone(one, died=True)
        self.home.script.append(then)

    def start(self, how: Any = (2.0, None), *, foreground: bool = False) -> None:
        """``live start`` of a person: refused while a session runs or comes up."""
        home = self.home
        if self.holder.held or not self.holder.try_acquire():
            return
        try:
            if not is_locked(home.files.lock) and self.readable():
                made = home.want.ask_running(
                    comeback_world.OPTIONS, PLAN, "user", foreground=foreground
                )
                home.script[:] = [how]
                one = home.process(made["rev"])
                home.passes(5.0)
                if not one.runs:  # the start failed, and the person was told so
                    home.want.end(made["rev"], {"code": "LIVE_SESSION_TIMEOUT", "message": "late"})
                    home.gone(one, died=False)
                    self.closed.add(made["rev"])
        finally:
            self.holder.release()

    def stop(self) -> None:
        if self.readable():
            rev = self.rev()
            self.home.want.ask_stopped(rev, "user")
            self.home.passes(0.0)

    def ended(self) -> None:
        """The runner ends for good, and the request cannot be written: only the state says so."""
        one = self.home.runner()
        if one is None or "state" in self.damaged:
            return
        stop = {"code": "LIVE_SESSION_HALTED", "message": "halted", "cause": None}
        at = self.home.clock().strftime("%Y-%m-%dT%H:%M:%SZ")
        state = {**EMPTY, "v": 1, "session": "l_1", "state": "stopped", "started_at": at}
        self.home.files.write({**state, "stop": stop})
        self.home.gone(one, died=False)
        self.closed.add(one.rev)

    def damage(self, name: str) -> None:
        path = self.path(name)
        if name not in self.damaged and (name != "request" or path.exists()):
            self.damaged[name] = path.read_bytes() if path.exists() else None
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'{"half": 1}\n')
            if name == "note":
                self.home.unsure.add(self.rev())
            elif name != "request":
                self.closed.add(self.rev())  # it may be ended for this file

    def mend(self) -> None:
        for name, data in self.damaged.items():
            path = self.path(name)
            if name == "note" and (not path.exists() or path.read_bytes()[:3] != b'{"h'):
                continue  # a later start is noted there
            path.unlink(missing_ok=True) if data is None else path.write_bytes(data)
        self.damaged.clear()

    def take(self, step: Step) -> None:
        home, (what, *more) = self.home, step
        if what == "wait":
            self.wait(*more)
        elif what == "dies":
            self.dies(*more)
        elif what == "start":
            self.start(*more)
        elif what == "in front":
            self.start(*more, foreground=True)
        elif what == "server dies" and home.server is not None:
            comeback_world.killed(home.server)
            home.server = None
        elif what == "server dies in":
            home.dies_in = more[0]
            home.tick()
        elif what == "server" and home.server is None:
            home.server = home.serve()
        elif what == "second server" and not home.others:
            home.others.append(home.serve())
        elif what == "stop":
            self.stop()
        elif what == "stop file" and self.rev():
            home.files.stop.parent.mkdir(exist_ok=True)
            home.files.stop.write_bytes(b"stop\n")
            home.passes(0.0)
        elif what == "ended":
            self.ended()
        elif what == "damage":
            self.damage(*more)
        elif what == "mend":
            self.mend()
        elif what == "held":  # somebody else holds the start lock for a while
            self.holder.release() if self.holder.held else self.holder.try_acquire()
        self.judge()

    # -- the rule --

    def judge(self) -> None:
        for one in self.home.spawned[self.seen :]:
            says = (one.request or {}).get("wanted")
            assert says == "running", f"LIV-R17: expected a request `running`, got {says}"
            assert one.request is not None
            assert "foreground" not in one.request, "LIV-R17: a session in front came back"
            assert not one.held, "LIV-R17: a session came back beside its runner"
            recent = [at for at in one.crashes if one.at - at <= 60 * MINUTES]
            assert len(recent) < CRASHES, (
                f"LIV-R17: expected fewer than {CRASHES} crashes in 60 min, got {len(recent)}: "
                f"{recent} before {one.at}"
            )
            pause = PAUSES[len(recent) - 1] if recent else 0.0
            assert one.at - max(recent, default=0.0) >= pause, (
                f"LIV-R17: expected a pause of {pause:g} s after crash {len(recent)}, got "
                f"{one.at - max(recent):g} s"
            )
        self.seen = len(self.home.spawned)
        assert len([one for one in self.home.processes if one.runs]) <= 1

    def calm(self) -> None:
        """Nothing is wrong any more and a server runs: the session is there, or it is over."""
        home = self.home
        self.mend()
        self.holder.release()
        home.script.clear()
        home.dies_in = 0
        if home.server is None:
            home.server = home.serve()
        for one in home.alive():  # one that hangs would be ended after its minute
            if not one.runs and one.comes is None:
                home.gone(one, died=True)
            one.lives = None
        self.wait(COME_UP + max(PAUSES) + 6 * TICK)
        request = home.request()
        if request is not None and request["wanted"] == "running":
            assert home.runner() is not None, "LIV-R17: expected the session back, got nothing"
        else:
            assert not home.alive(), "LIV-R17: expected no process of a request that is over"
        for item in (request,):
            if item is None or item["ended"] is None:
                continue
            code, dead = item["ended"]["code"], home.deaths.get(item["rev"], [])
            if code == "LIVE_SESSION_CRASHING" and item["rev"] not in home.unsure:
                assert len(dead) >= CRASHES, (
                    f"LIV-R17: expected {CRASHES} crashes before the end, got {len(dead)}: {dead}"
                )
        assert len(home.told) == len(set(home.told)), f"LIV-R17: told twice: {home.told}"
        if request is not None and request["ended"] is not None:
            code = request["ended"]["code"]
            told = code in {words.split()[1] for words in home.told}  # a later stop keeps the end
            silent = ("LIVE_SESSION_HALTED", "LIVE_SESSION_STOPPED", "LIVE_SESSION_TIMEOUT")
            assert told == (code not in silent), f"LIV-R17: the end {code} was told {home.told}"


@every(
    drawn(history_of, 96),
    # 4 deaths in an hour: it comes back; the fifth ends it, with one alert.
    (("server",), ("start", (2.0, 40.0)), *[("dies", (2.0, 40.0)), ("wait", 130.0)] * 6),
    # a server that is killed at each write counts each death once
    *(
        (("server",), ("start", (2.0, None)), ("dies", (2.0, None)), ("wait", 40.0),
         ("dies", (2.0, None)), ("wait", 5.0), ("wait", 40.0), ("server dies in", n), ("server",),
         *[("dies", (2.0, None)), ("wait", 130.0)] * 3)
        for n in range(1, 10)
    ),
    (("server",), ("start", (2.0, None)), ("dies", (None, None)), ("wait", 130.0)),
    (("server",), ("start", (2.0, None)), ("stop",), ("wait", 130.0)),
    (("server",), ("in front", (2.0, None)), ("dies", (2.0, None)), ("wait", 40.0)),
    (("server",), ("start", (2.0, None)), ("ended",), ("wait", 40.0)),
    (("server",), ("start", (2.0, None)), ("damage", "state"), ("dies", (2.0, None)), ("wait", 40.0)),
    parts=4,
)  # fmt: skip
def test_liv_r17_when_a_session_comes_back(steps: tuple[Step, ...]) -> None:
    """LIV-R17: only while its request says ``running`` and it crashed fewer than 5 times in 60
    minutes; and then it does come back, after its pause."""
    with a_home() as home:
        history = History(home)
        for step in steps:
            history.take(step)
        history.calm()


# -- LIV-R18: a stop wins over a comeback ----------------------------------------------------------

#: How often a story of one or two deaths calls a port, about.
CALLS = 90


def tale_of(rng: Drawn) -> Tale:
    ports = {"state": 12, "line": 5, "reserve": 4, "audit": 4, "account": 5, "find": 2, "submit": 4}
    plan = {}
    for _ in range(rng.randint(1, 3)):
        port = rng.choice(sorted(ports))
        plan[(port, rng.randint(1, ports[port]))] = rng.choice(DEATHS)
    if not rng.randint(0, 3):
        plan[("submit", rng.randint(1, 4))] = "no answer"
    story = Story(plan, orders=rng.randint(1, 3), bars=2, step=rng.choice((900, 1500)))
    dies = tuple(rng.randint(1, 40) for _ in range(rng.randint(0, 2)))
    return Tale(story, call=rng.randint(1, CALLS), server_dies=dies)


def stop_wins(world: Comeback) -> None:
    """After the answer of ``live stop`` nothing leaves, but for one order whose last look came
    before the stop: that one is on its way."""
    events = world.book.events
    asked = next((n for n, event in enumerate(events) if event.what == "answered"), None)
    if asked is None:
        return
    before, after = events[:asked], events[asked + 1 :]
    rows = "\n".join(str(tuple(event)) for event in events)
    late = [event for event in after if event.what == "submit"]
    good = [event for event in before if event.what in ("reserve", "look", "submit")]
    on_its_way = [event.what for event in good[-2:]] == ["reserve", "look"] and good[-1].said
    assert len(late) <= bool(on_its_way), f"LIV-R18: expected 0 orders, got {len(late)}\n{rows}"
    # A start that was under way is still made; that process finds the stop and leaves.
    assert not [e for e in after if e.what == "spawn" and e.at > events[asked].at], (
        f"LIV-R18: expected no comeback after a stop\n{rows}"
    )
    new = {event.start for event in after if event.what == "lock"}
    for event in after:
        works = event.what in ("read", "decide", "reserve") or event.said == ("back", None)
        assert event.start not in new or not works, (
            f"LIV-R18: a comeback took the lock after the stop and went on\n{rows}"
        )
    request = world.want.read()
    assert request is not None and request["wanted"] == "stopped", f"LIV-R18: {request}\n{rows}"
    assert not is_locked(world.runner_lock), f"LIV-R18: a runner is left\n{rows}"


@every(
    drawn(tale_of),
    *(Tale(Story({("submit", 1): "dies after"}, bars=2), call=n) for n in range(1, CALLS, 6)),
    parts=4,
)
def test_liv_r18_stop_wins_over_a_comeback(tale: Tale) -> None:
    """LIV-R18: after ``live stop`` has answered no runner of the request sends anything, also when a
    comeback was under way."""
    with told_tale(tale) as world:
        stop_wins(world)


#: A process dies with an order on its way, comes back, settles it and decides the next bar.
ONE_DEATH = Story({("submit", 1): "dies after"}, orders=2, bars=2)
PARTS = 8


@functools.cache
def lines_of_a_comeback() -> dict[Line, int]:
    with told_tale(Tale(ONE_DEATH), lines=True) as world:
        assert world.lines is not None and len(world.book.venue) == 3
        return dict(world.lines)


@pytest.mark.parametrize("part", range(PARTS))
def test_a_stop_at_every_line_of_a_comeback_wins(part: int) -> None:
    """Each line that the supervisor and the process run from the death until the next bar is
    decided, the first and the last time it runs: the stop comes right before it."""
    lines = lines_of_a_comeback()
    assert {name for name, _ in lines} == {"supervisor", "process", "session", "base", "want"}
    assert len(lines) > 300
    cases = sorted({(line, times) for line, count in lines.items() for times in {1, count}})
    orders = set()
    for line, times in cases[part::PARTS]:
        with told_tale(Tale(ONE_DEATH, line=line, times=times)) as world:
            stop_wins(world)
            orders.add(len(world.book.venue))
    assert 1 in orders, "no stop came before the order of the next bar"


# -- one session that is broken does not hold up another -------------------------------------------

OTHER = "binance-demo:second"


@pytest.mark.parametrize("name", [*sorted(FILES), "start lock", "request lock", "runner lock"])
def test_a_broken_session_is_left_and_the_others_come_back(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing is started for the one that cannot be read, the log or the alert says why, and the
    other account of the home comes back all the same."""
    with a_home() as home:
        history = History(home)
        home.server = home.serve()
        history.start()
        other = comeback_world.Want(
            home.home, comeback_world.AccountRef.parse(OTHER), clock=home.clock
        )
        other.ask_running(comeback_world.OPTIONS, PLAN, "user")
        started: list[str] = []
        comeback_world.live_process.come_back = lambda settings, key: started.append(key) or 0
        for one in home.alive():
            home.gone(one, died=True)
        if name in FILES:
            history.path(name).write_bytes(b'{"half": 1}\n')
        else:
            suffix = {"start lock": ".live.start.lock", "request lock": ".live.want.lock",
                      "runner lock": ".live.lock"}[name]  # fmt: skip
            path = account_files.lock_file(
                home.home / "connectors", REF.connector, REF.account, suffix
            )
            path.unlink(missing_ok=True)
            path.mkdir()  # a lock that nobody can take
        for _ in range(8):
            home.now += TICK
            home.tick()
    assert OTHER in started
    if name == "note":  # nobody knows whether a start was made: it counts as one, once
        assert KEY in started
        return
    assert KEY not in started
    if name in ("state", "session journal", "send journal"):
        assert home.told == ["1 LIVE_SESSION_STATE"]
        assert f"{KEY} does not come back: LIVE_SESSION_STATE" in caplog.text
        return
    said = [record.message for record in caplog.records if "nothing is started" in record.message]
    assert len(said) == 1 and "dnse%2Dsandbox-main.live.want.json" in said[0]
    assert str(home.home) not in caplog.text
    assert ("LIVE_SESSION_STATE" in said[0] or "cannot be read" in said[0]) or name != "request"


def test_a_request_of_no_account_is_left_alone(caplog: pytest.LogCaptureFixture) -> None:
    with a_home() as home:
        server = home.serve()
        root = home.home / "connectors"
        root.mkdir()
        for name in ("nothing", "a-b-c", "-", "Fake-main", "fake-%2E%2E%2Fetc"):
            (root / f"{name}.live.want.json").write_text("{}")
        server.tick()
        server.tick()
        server.stop()
        assert home.spawned == [] and len(caplog.records) == 5


def test_a_clock_that_was_set_back_or_ahead_makes_no_pause_longer() -> None:
    for jump in (-7200.0, 7200.0):
        with a_home() as home:
            history = History(home)
            ahead = 0.0
            server = LiveSupervisor(
                home.settings,
                clock=lambda now=home: moment(now.now + ahead),  # noqa: B023 - it is meant to move
                monotonic=lambda now=home: now.now,
            )
            history.start()
            home.gone(home.alive()[0], died=True)
            server.tick()
            ahead = jump
            for _ in range(4):
                home.now += TICK
                server.tick()
            server.stop()
            assert len(home.spawned) == 1, f"the clock moved by {jump:g} s"
            assert home.spawned[0].at - home.deaths[1][0] >= PAUSES[0]


def test_the_supervisor_looks_again_when_a_pause_is_over() -> None:
    """Every 5 s, and once more in between when a pause ends there."""
    with a_home() as home:
        history = History(home)
        server = home.serve()
        history.start()
        home.gone(home.alive()[0], died=True)
        assert server._next_look() == TICK
        server.tick()
        home.now += 12.0
        assert server._next_look() == pytest.approx(3.0)
        home.now += 3.0
        server.tick()
        assert len(home.spawned) == 1 and server._next_look() == TICK
        server.stop()


# -- the recorded runs -----------------------------------------------------------------------------

TESTS = Path(__file__).resolve().parents[1]
SAVED = Path(__file__).parent / "saved" / "live_comeback"


def test_saved_live_comeback_runs(tmp_path: Path) -> None:
    """The runs that the TLA+ model accepted are still what the supervisor and the process do."""
    command = [sys.executable, "-m", "logic.comeback_world", str(tmp_path)]
    env = {**live_world.os.environ, "PYTHONPATH": f"{TESTS}{live_world.os.pathsep}{TESTS.parent}"}
    subprocess.run(command, cwd=TESTS.parent, env=env, check=True, timeout=100)
    saved = {file.stem: json.loads(file.read_text("utf-8")) for file in SAVED.glob("*.json")}
    now = {
        file.stem: [json.loads(line) for line in file.read_text("utf-8").splitlines()]
        for file in tmp_path.glob("*.ndjson")
    }
    assert sorted(saved) == sorted(now) == sorted(comeback_world.TALES), ADVICE
    for name, lines in now.items():
        assert lines == saved[name], f"the run {name}. {ADVICE}"
