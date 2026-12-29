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
from python.venue_double import CLASSES, serve

from logic import comeback_world, live_world
from logic.comeback_world import Comeback, Home, Line, Tale, a_home, told_tale
from logic.every import Drawn, drawn, every
from logic.live_world import DEATHS, KEY, PLAN, REF, Story, moment
from logic.saved import ADVICE
from vector_trading.connectors import account_files
from vector_trading.services import data_cache, live_want
from vector_trading.services.bots._lock import FileLock, is_locked
from vector_trading.services.live_session_base import EMPTY
from vector_trading.services.live_supervisor import LiveSupervisor

Step = tuple[Any, ...]
MINUTES = 60.0
#: The numbers of Spec 33 section 14.9, in seconds. They are written here and not read from the code.
TICK, PAUSES, CRASHES, COME_UP = 5.0, (15.0, 30.0, 60.0, 120.0), 5, 60.0


@pytest.fixture(autouse=True)
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The connectors of the demo hosts, as their installed packages."""
    serve(monkeypatch, *CLASSES.values())
    live_world.resolved.cache_clear()  # another file on this worker serves classes of its own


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
        #: Those that their own runner ended for good.
        self.final: set[int] = set()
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
        self.final.add(one.rev)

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
            rev = one.request["rev"]
            assert rev not in self.final, "LIV-R17: a session came back after its final end"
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
        for rev, code in (words.split() for words in home.told):
            # A stop after the end keeps the end and raises the number of the request.
            dead = home.deaths.get(int(rev), [])
            if code == "LIVE_SESSION_CRASHING" and int(rev) not in home.unsure:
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
    # and a stop after that end changes nothing of it
    (("server",), ("start", (2.0, None)), ("dies", (2.0, None)), ("wait", 40.0),
     *[("dies", (None, 1.0))] * 4, ("wait", 3700.0), ("stop",)),
    # a server that is killed at each write counts each death once
    *(
        (("server",), ("start", (2.0, None)), ("dies", (2.0, None)), ("wait", 40.0),
         ("dies", (2.0, None)), ("wait", 5.0), ("wait", 40.0), ("server dies in", n), ("server",),
         *[("dies", (2.0, None)), ("wait", 130.0)] * 3)
        for n in range(1, 10)
    ),
    # another server goes on in the middle of the pause of 30 s, and waits only for what is left
    *(
        (("server",), ("start", (2.0, None)), ("dies", (2.0, None)), ("wait", 40.0),
         ("dies", (2.0, None)), ("wait", gone), ("server dies",), ("server",), ("wait", 40.0))
        for gone in (12.0, 20.0)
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


STOPS = ("stop seen", "stop", "stop begins")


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
    cut = rng.choice(("", "", "", "stop", "stop seen", "stop begins", "before", "after"))
    return Tale(story, call=rng.randint(1, CALLS), server_dies=dies, cut=cut)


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
    # the server has read the request, starts the process, or that one is about to take the lock
    *(Tale(Story({("submit", 1): "dies after"}, bars=2), cut=cut) for cut in STOPS),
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
            try:
                home.tick()
            except Exception as exc:
                raise AssertionError(f"one session holds up the others: {exc}") from exc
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


def test_the_four_pauses_and_the_fifth_crash() -> None:
    """15, 30, 60 and 120 s after a crash the session is started, to the second; then never."""
    with a_home() as home:
        home.server = home.serve()
        History(home).start()
        waited = []
        for _ in range(CRASHES):
            runner = home.runner()
            assert runner is not None
            home.gone(runner, died=True)
            died, before = home.now, len(home.spawned)
            for _ in range(130):
                home.tick()
                if len(home.spawned) > before:
                    waited.append(home.now - died)
                    break
                home.passes(1.0)
            home.passes(3.0)
        assert waited == [15.0, 30.0, 60.0, 120.0]
        for _ in range(80):
            home.passes(60.0)
            home.tick()
        assert len(home.spawned) == 4 and home.told == ["1 LIVE_SESSION_CRASHING"]


def test_a_process_that_hangs_as_it_starts_is_ended_after_a_minute() -> None:
    with a_home() as home:
        home.server = home.serve()
        history = History(home)
        history.start()
        history.dies((None, None))
        for _ in range(16):
            home.tick()
            home.passes(1.0)
        (hangs,) = home.alive()
        while not hangs.over and home.now - hangs.began < 200:
            home.tick()
            home.passes(1.0)
        assert COME_UP <= home.now - hangs.began <= COME_UP + TICK


# -- each guard of the supervisor, one exact story each --------------------------------------------


def scene(home: Home, *lives: Any) -> History:
    """A server, and a session whose runner is dead. The processes that follow live ``lives``."""
    home.server = home.serve()
    history = History(home)
    history.start()
    history.dies(lives[0] if lives else (2.0, None))
    home.script.extend(lives[1:])
    return history


def ticks(home: Home, seconds: int) -> None:
    for _ in range(seconds):
        home.passes(1.0)
        home.tick()


def crashes(home: Home) -> int:
    request = home.request()
    assert request is not None
    return len(request["crashes"])


def test_only_the_server_that_holds_the_home_acts() -> None:
    with a_home() as home:
        first = home.serve()
        first.tick()
        scene(home)  # its server is the second one
        ticks(home, 40)
        assert (crashes(home), home.spawned) == (0, [])
        first.stop()
        ticks(home, 20)
        assert (crashes(home), len(home.spawned)) == (1, 1)


def test_nothing_is_counted_or_started_while_somebody_starts_the_session() -> None:
    with a_home() as home:
        history = scene(home)
        assert history.holder.try_acquire()
        ticks(home, 40)
        assert (crashes(home), home.spawned) == (0, [])
        history.holder.release()
        ticks(home, 20)
        assert (crashes(home), len(home.spawned)) == (1, 1)


def test_nobody_else_starts_the_session_while_its_process_comes_up() -> None:
    with a_home() as home:
        scene(home, (20.0, None))
        ticks(home, 25)
        assert len(home.spawned) == 1 and home.runner() is None
        assert is_locked(home.start_lock)
        ticks(home, 20)
        assert home.runner() is not None and not is_locked(home.start_lock)


@pytest.mark.parametrize("new_server", [False, True])
def test_a_slow_process_is_no_crash_and_is_started_once(new_server: bool) -> None:
    with a_home() as home:
        scene(home, (50.0, None))
        ticks(home, 20)
        if new_server:
            comeback_world.killed(home.server)
            home.server = home.serve()
        ticks(home, 60)
        assert (crashes(home), len(home.spawned)) == (1, 1) and home.runner() is not None


def test_a_process_with_the_number_of_a_dead_one_is_not_waited_for() -> None:
    """The system gives the number of a dead process to another one: that is not the session."""
    with a_home() as home:
        scene(home, (None, 1.0))
        ticks(home, 16)
        assert len(home.spawned) == 1
        data_cache.process_start = lambda pid: "began later"  # type: ignore[assignment]
        ticks(home, 40)
        assert (crashes(home), len(home.spawned)) == (2, 2) and len(home.alive()) == 1


def test_a_process_whose_start_the_system_does_not_tell_is_never_killed() -> None:
    with a_home() as home:
        data_cache.process_start = lambda pid: ""  # type: ignore[assignment]
        scene(home, (None, None), (None, None))
        ticks(home, 80)
        assert not home.processes[1].over and crashes(home) == 2


@pytest.mark.parametrize("lives", [(None, 0.0), (20.0, 40.0)])
def test_a_start_that_no_file_names_still_counts(lives: Any) -> None:
    """A server is killed right after it started a process, before it noted the number. That one
    dies at once; or it runs later, when the next server took it for dead, and dies then."""
    with a_home() as home:
        scene(home, lives)
        ticks(home, 14)
        assert crashes(home) == 1 and not home.spawned
        while not home.spawned:  # the third step of a start: note, note, process, here
            home.dies_in = 4
            home.passes(1.0)
            home.tick()
        assert home.server is None
        home.server = home.serve()
        ticks(home, 5)
        assert crashes(home) == 2
        if lives[1]:
            ticks(home, 20)
            assert home.runner() is home.processes[1] and crashes(home) == 2
            ticks(home, 20)
            assert crashes(home) == 3


def test_a_note_that_cannot_be_read_counts_as_a_start_once() -> None:
    with a_home() as home:
        history = scene(home)
        ticks(home, 20)
        assert home.runner() is not None
        history.path("note").write_bytes(b"{")
        history.dies((2.0, None))
        ticks(home, 20)
        assert (crashes(home), len(home.spawned)) == (2, 1)
        ticks(home, 20)
        assert (crashes(home), len(home.spawned)) == (2, 2)


def test_a_server_killed_after_the_alert_does_not_tell_the_end_again() -> None:
    with a_home() as home:
        home.server = home.serve()
        history = History(home)
        history.start(foreground=True)
        history.dies((2.0, None))
        home.dies_in = 2  # the alert is written, the request does not say so yet
        home.tick()
        request = home.request()
        assert home.server is None and request is not None and request["wanted"] == "running"
        home.server = home.serve()
        ticks(home, 10)
        request = home.request()
        assert request is not None and request["wanted"] == "stopped"
        assert home.told == ["1 LIVE_SESSION_INTERRUPTED"] and home.spawned == []


@pytest.mark.parametrize("earlier", [0, 1, 4])
@pytest.mark.parametrize("before", [True, False])
def test_a_stop_as_the_crash_is_counted_starts_nothing(before: bool, earlier: int) -> None:
    """Also at the fifth crash: who stopped the session is not told that it crashed too often."""
    with a_home() as home:
        history = scene(home)
        for pause in PAUSES[:earlier]:
            ticks(home, int(pause) + 5)
            history.dies((2.0, None))
        assert len(home.spawned) == earlier
        crashed = live_want.Want.crashed

        def stopped_too(self: live_want.Want, rev: int, now: Any) -> bool:
            if before:
                history.stop()
            counted = crashed(self, rev, now)
            if not before:
                history.stop()
            return counted

        with comeback_world.patched((live_want.Want, "crashed", stopped_too)):
            ticks(home, 130)
        assert len(home.spawned) == earlier and home.told == []


def test_only_a_counted_crash_forgets_the_start_before_it() -> None:
    """A stop came while the crash was counted: nothing was counted, so no file changes."""
    with a_home() as home:
        history = scene(home)
        ticks(home, 20)
        history.dies((2.0, None))
        note, crashed = history.path("note"), live_want.Want.crashed
        held, seen = note.read_bytes(), []

        def stopped_first(self: live_want.Want, rev: int, now: Any) -> bool:
            history.stop()
            seen.append(crashed(self, rev, now))
            return seen[-1]

        with comeback_world.patched((live_want.Want, "crashed", stopped_first)):
            ticks(home, 130)
        assert (seen, len(home.spawned), crashes(home)) == ([False], 1, 1)
        assert note.exists() and note.read_bytes() == held


def test_a_stop_that_could_not_write_the_request_holds() -> None:
    """``live stop`` leaves its stop file. A process that comes up would remove it as an old one."""
    with a_home() as home:
        history = scene(home)
        history.take(("stop file",))
        ticks(home, 40)
        request = home.request()
        assert request is not None and home.spawned == [] and home.told == []
        assert (request["wanted"], request["ended"]["code"]) == ("stopped", "LIVE_SESSION_STOPPED")


@pytest.mark.parametrize(
    ("code", "age", "back"),
    [
        ("LIVE_SESSION_HALTED", 0, False),  # it ended for good, only its state says so
        ("LIVE_SESSION_STOPPED", 0, True),  # a signal ended its process, and nobody asked for that
        ("LIVE_SESSION_HALTED", 60, True),  # the end of the session before this one
    ],
)
def test_the_end_in_the_state_counts_when_it_is_the_end_of_this_session(
    code: str, age: float, back: bool
) -> None:
    with a_home() as home:
        history = scene(home)
        at = moment(home.now - age).strftime("%Y-%m-%dT%H:%M:%SZ")
        state = {**EMPTY, "v": 1, "session": "l_1", "state": "stopped", "started_at": at}
        home.files.write({**state, "stop": {"code": code, "message": "over", "cause": None}})
        ticks(home, 20)
        request = home.request()
        assert request is not None and len(home.spawned) == back
        assert (request["ended"] or {}).get("code") == (None if back else code)
        assert home.told == [] and history.rev() == 1  # its own runner told the person


@pytest.mark.parametrize("new_server", [False, True])
@pytest.mark.parametrize("jump", [-7200.0, 7200.0])
def test_a_clock_that_was_set_back_or_ahead_makes_no_pause_longer(
    jump: float, new_server: bool
) -> None:
    """The clock moves right after the crash was counted. A server that goes on waits its pause; a
    new one knows only the time of the crash, and waits no longer than the pause."""
    with a_home() as home:
        ahead = 0.0

        def serve() -> LiveSupervisor:
            return LiveSupervisor(
                home.settings,
                clock=lambda: moment(home.now + ahead),
                monotonic=lambda: home.now,
            )

        server = serve()
        History(home).start()
        home.gone(home.alive()[0], died=True)
        server.tick()
        assert not home.spawned
        ahead = jump
        if new_server:
            server.stop()
            server = serve()
            server.tick()
        for _ in range(4):
            home.now += TICK
            server.tick()
        server.stop()
        assert len(home.spawned) == 1, f"the clock moved by {jump:g} s"
        waited = home.spawned[0].at - home.deaths[1][0]
        assert waited <= PAUSES[0]
        assert new_server or waited == PAUSES[0]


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
