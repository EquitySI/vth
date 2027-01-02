"""The live session runner (Spec 33 section 14.8): ``live start``, ``live status``, ``live stop``.

A :class:`World` is one home with a demo account, a followed dataset, an alpha and its paper
evidence, in front of a mock venue. The orders that reach the venue are counted at the transport,
below the demo guard, so "nothing was sent" is a fact about the wire. No test opens a socket.

The property tests read their number of cases from ``LOGIC_CASES`` and name the rule they check.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import functools
import json
import multiprocessing
import os
import pickle
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from tests.python import venue_double
from tests.python.test_caller_file_reads import CHILD, TERMINAL, VTH, _env, _local
from vector_trading import _core
from vector_trading.cli.main import app as cli_app
from vector_trading.connectors import demo_guard, registry
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment, OrderRequest, OrderType, Side
from vector_trading.connectors.service import ConnectorService, _busy
from vector_trading.errors import ConfigError
from vector_trading.services import (
    alpha_sources,
    follows,
    live,
    live_process,
    live_profile,
    live_session,
    live_session_base,
    live_wait,
    paper,
)
from vector_trading.services import data as data_service
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.profiles import store
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_want import Want
from vector_trading.services.profiles import get_profile
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies import evidence

CASES = int(os.environ.get("LOGIC_CASES", "10"))
rule = settings(
    max_examples=CASES,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)

#: How often a session may ask for a stop before the time of :meth:`World.play` moves.
SPINS = 20_000
VENUES = venue_double.CLASSES
KEY = "binance-demo:main"
HOUR = timedelta(hours=1)
MINUTE = timedelta(minutes=1)
T0 = datetime(2026, 1, 1, tzinfo=UTC)
#: The values of ``VT_DEMO_ONLY`` that a person could hope turn the runner's check off.
MODES = (None, "", "0", "1", "false", "no", "off")
ALPHA = '''"""A constant weight."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="steady", description="A constant weight", lookback=1)
def steady(df: DataFrame, weight: float = 0.1) -> Series:
    return (df["close"] > 0) * weight
'''


class Died(BaseException):
    """The process is gone at this point: nothing after it runs."""


class World:
    """One home, one demo account and the venue behind it."""

    def __init__(self, root: Path) -> None:
        if not root.exists() or not any(root.iterdir()):
            shutil.copytree(template(), root, dirs_exist_ok=True)
        self.home = root
        self.settings = load_settings({"VT_HOME": str(root)})
        self.store = FileStore(root / "connectors", env={})
        self.mock = venue_double.Exchange(self.clock)
        self.key = KEY
        self.ahead = timedelta(0)
        #: What the runner slept without real time passing, in seconds.
        self.slept = 0.0
        self.changes: list[live_session.Change] = []
        #: What happens when, while :meth:`play` runs the session: nothing sleeps for real then.
        self.story: dict[datetime, Callable[[], None]] | None = None
        self.feeding = True
        self.bars: list[datetime] = [T0 - HOUR * n for n in range(3, 0, -1)]
        self.now = T0 - timedelta(minutes=30)
        #: Called with each request before the venue answers it.
        self.on_request: Callable[[httpx.Request], None] = lambda request: None
        self.reached: list[str] = []
        self.cancel = _core.CancelToken()
        self.gone = False
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.thread: threading.Thread | None = None
        self.outcome: Any = None
        self._asked = (self.ahead, 0)  # how often the session of ``play`` asked at that time
        self.spins = False

    def left(self) -> bool:
        """Whether the caller is gone. In :meth:`play` time moves by a sleep only, so a session that
        goes round without one would never end: it is stopped here, and :meth:`play` fails."""
        if self.story is not None:
            at, count = self._asked
            self._asked = (self.ahead, count + 1 if at == self.ahead else 1)
            self.spins = self.spins or self._asked[1] >= SPINS
        return self.gone or self.spins

    def clock(self) -> datetime:
        return self.now + self.ahead

    def monotonic(self) -> float:
        return time.monotonic() + self.slept

    def sleep(self, seconds: float) -> None:
        """A poll of a test is slept; a pause of a session only moves the two clocks."""
        if self.story is not None:
            return self._pass(max(seconds, 20.0))  # a busy PC sleeps longer
        self.ahead += timedelta(seconds=seconds)
        if seconds > 0.05:
            self.slept += seconds
            seconds = 0.0005
        time.sleep(seconds)

    # -- the venue --

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.reached.append(f"{request.method} {request.url.path}")
        self.on_request(request)
        return self.mock.handler(request)

    def service(self, abandoned: Callable[[], bool], **kwargs: Any) -> ConnectorService:
        return ConnectorService(
            self.home,
            store=self.store,
            clock=self.clock,
            abandoned=abandoned,
            actor="live",
            demo_only=True,
            demo_transport=live_session.SendGate(abandoned, httpx.MockTransport(self.handler)),
            **kwargs,
        )

    def sends(self) -> list[str]:
        """The client order id of every order that reached the venue, in order."""
        return [
            item.body["client_order_id"]
            for item in self.mock.requests
            if (item.method, item.path) == ("POST", "/order")
        ]

    def epochs(self) -> list[int]:
        """The bar of every order that reached the venue: each must be in the send journal."""
        kept = self.service(lambda: True).send_journal(self.key).read()
        names = {VENUES["binance-demo"].sent_as(name): name for name in kept}
        sent = [names[order] for order in self.sends()] if self.key == KEY else list(kept)
        prefix = self.key.replace(":", "-") + "-"
        return [int(name.removeprefix(prefix).split("-")[0]) for name in sent]

    # -- the data --

    def _write_bars(self) -> None:
        rows = [(bar, "BTCUSDT", 6e4, 6e4, 6e4, 6e4, 10.0) for bar in self.bars]
        names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        frame = pl.DataFrame(rows, schema=names, orient="row")
        frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
        data_service.write_parquet_atomic(frame, self.settings.data_dir / "feed.parquet")

    def bar(self, count: int = 1) -> datetime:
        """``count`` more bars close; the clock is two minutes after the last one."""
        self.bars += [self.bars[-1] + HOUR * (n + 1) for n in range(count)]
        self.now = self.bars[-1] + timedelta(minutes=2)
        self._write_bars()
        return self.bars[-1]

    def paper(self, bars: int, **row: Any) -> None:
        """The paper state holds one session of ``bars`` decided bars."""
        values = {
            "id": "p_00000001",
            "started_at": "2025-12-01T00:00:00Z",
            "alpha": "steady",
            "params": '{"weight": 0.2}',
            "profile": "binance_spot",
            "feed": "dataset:feed:follow",
            "risk": "{}",
            **row,
        }
        with closing(sqlite3.connect(paper.default_db(self.settings))) as conn, conn:
            conn.execute("DELETE FROM sessions")
            conn.execute("DELETE FROM equity")
            conn.execute(
                f"INSERT INTO sessions ({', '.join(values)}) "  # noqa: S608 - fixed names
                f"VALUES ({', '.join('?' * len(values))})",
                tuple(values.values()),
            )
            conn.executemany(
                "INSERT INTO equity (datetime, decided) VALUES (?, 1)",
                [(f"bar {n:04}",) for n in range(bars)],
            )

    # -- the session --

    def options(self, **changes: Any) -> live_session.Options:
        base = live_session.Options(
            target=self.key,
            max_order_value=1_000_000.0,
            alpha="steady",
            dataset="feed",
            poll=0.01,
        )
        return replace(base, **changes)

    def run(self, comeback: bool = False, **changes: Any) -> dict[str, Any]:
        """``live start`` in this thread, or the return of its session."""
        return live_session.start(
            self.settings,
            self.options(**changes),
            self.service,
            cancel=self.cancel,
            emit=lambda name, payload: self.events.append((name, payload)),
            gone=self.left,
            clock=self.clock,
            monotonic=self.monotonic,
            sleep=self.sleep,
            comeback=comeback,
            on_change=self.changes.append,
        )

    def start(self, **changes: Any) -> None:
        """``live start`` in another thread; returns once it is waiting for a bar."""

        def work() -> None:
            try:
                self.outcome = self.run(**changes)
            except BaseException as exc:
                self.outcome = exc

        seen = len(self.events)
        self.outcome = None
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        self.until(lambda: len(self.events) > seen or self.outcome is not None)

    def until(self, ready: Callable[[], bool], seconds: float = 30.0) -> None:
        end = time.monotonic() + seconds
        while not ready():
            assert time.monotonic() < end, f"nothing came: {self.events[-3:]} {self.outcome!r}"
            time.sleep(0.002)

    def looked(self) -> None:
        """Wait until the runner has dealt with every bar that is there now: a bar is taken when
        two reads agree, and the fourth read comes after it."""
        before = CountingFeed.reads
        self.until(lambda: CountingFeed.reads >= before + 5 or self.outcome is not None)

    def settle(self, bar: datetime) -> None:
        """Wait until ``bar`` is decided or left, or the session is over."""
        name = bar.strftime("%Y-%m-%dT%H:%M:%SZ")

        def ready() -> bool:
            last = self.events[-1][1]["bar"] if self.events else None
            done = last is not None and last["at"] == name and last["state"] != "deciding"
            return done or self.outcome is not None

        self.until(ready)

    def end(self) -> dict[str, Any]:
        """Wait for the session to be over and return its status."""
        assert self.thread is not None
        self.thread.join(30)
        assert not self.thread.is_alive()
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return dict(self.outcome)

    def status(self) -> dict[str, Any]:
        return live_session.status(self.settings, self.key, clock=self.clock)

    def stop(self) -> dict[str, Any]:
        return live_session.stop(self.settings, self.key, clock=self.clock)

    def _pass(self, seconds: float) -> None:
        """Time passes: each hour brings its bar two minutes later, and the story goes on."""
        until = self.clock() + timedelta(seconds=seconds)
        while self.story:
            bar = self.bars[-1] + HOUR
            due = min([*self.story, *([bar + timedelta(minutes=2)] if self.feeding else [])])
            if due > until:
                break
            self._to(max(due, self.clock()))
            if due in self.story:
                self.story.pop(due)()
            else:
                self.bars.append(bar)
                self._write_bars()
        self._to(until)

    def _to(self, moment: datetime) -> None:
        self.slept += (moment - self.clock()).total_seconds()
        self.ahead += moment - self.clock()

    def play(self, end: str, story: Any = (), **changes: Any) -> dict[str, Any]:
        """Run a session in this thread until ``end``, a time ``HH:MM`` of the first day, with a new
        bar each hour. ``story`` holds pairs of a time and what happens then."""
        self.cancel = _core.CancelToken()
        self.story = {at(moment): act for moment, act in story}
        self.story[at(end)] = self.cancel.cancel
        try:
            ended = self.run(**{"poll": 60.0, **changes})
        finally:
            self.story = None
        assert not self.spins, "the session goes round and no time passes"
        return ended

    def told(self) -> list[tuple[str, str | None]]:
        """The kinds and reasons (or codes) of the changes that the session told."""
        return [(change.kind, change.reason or change.code) for change in self.changes]

    def hours(self) -> list[int]:
        """The hour of the bar of every order that reached the venue."""
        return [(epoch - int(T0.timestamp())) // 3600 for epoch in self.epochs()]

    def document(self) -> AccountDocument:
        connector, _, account = self.key.partition(":")
        found = self.store.load(connector, account)
        assert found is not None
        return found

    @property
    def files(self) -> live_session_base.Files:
        return live_session_base.Files(self.home, live_session.AccountRef.parse(self.key))


class Minutes(World):
    """The world with bars of one minute, on a clock that moves second by second in :meth:`play`."""

    #: How long after its close a bar is in the dataset.
    late = timedelta(seconds=4)

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.now = T0 - timedelta(seconds=55)
        self.bars = [T0 - MINUTE * n for n in range(4, 0, -1)]
        #: The market is closed after it: no bar closes any more.
        self.closes = T0 + timedelta(days=1)
        self._write_bars()

    def write(self, moment: datetime) -> None:
        """Every bar that closed by then comes into the dataset."""
        known = len(self.bars)
        while (bar := self.bars[-1] + MINUTE) <= min(moment, self.closes):
            self.bars.append(bar)
        if len(self.bars) > known:
            self._write_bars()

    def second(self) -> None:
        """What happens in each second besides the story."""
        self.write(self.clock() - self.late)

    def monotonic(self) -> float:
        return self.slept

    def sleep(self, seconds: float) -> None:
        self._pass(max(seconds, 1.0))

    def _pass(self, seconds: float) -> None:
        for _ in range(round(seconds)):
            self._to(self.clock() + timedelta(seconds=1))
            self.second()
            for due in [due for due in self.story or () if due <= self.clock()]:
                self.story.pop(due)()  # type: ignore[union-attr]

    def minutes(self) -> list[int]:
        """The minute of the bar of every order that reached the venue."""
        return [(epoch - int(T0.timestamp())) // 60 for epoch in self.epochs()]


def at(text: str) -> datetime:
    """``HH:MM`` of the first day; ``-HH:MM`` of the day before."""
    hours, _, minutes = text.lstrip("-").partition(":")
    day = T0 - timedelta(days=1) if text.startswith("-") else T0
    return day + timedelta(hours=int(hours), minutes=int(minutes))


@functools.lru_cache
def template() -> Path:
    """A home that is made once: the alpha, the signed-in account, three bars, paper bars."""
    root = Path(tempfile.mkdtemp())
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    (root / "alphas").mkdir()
    (root / "alphas" / "steady.py").write_text(ALPHA)
    load_settings({"VT_HOME": str(root)}).ensure()
    world = World(root)
    world._write_bars()

    async def account() -> None:
        async with world.service(lambda: False) as service:
            service.add_account(
                KEY,
                fields=venue_double.CREDENTIALS,
                max_order_value="1000000",
                caps_currency="USDT",
            )
            await service.auth(KEY)

    asyncio.run(account())
    with paper.connect(paper.default_db(world.settings)):
        pass
    world.paper(100)
    return root


@contextmanager
def a_world() -> Iterator[World]:
    """A world of one drawn case, gone at its end, with every patch undone."""
    root = Path(tempfile.mkdtemp())
    world = World(root)
    try:
        yield world
    finally:
        world.gone = True
        if world.thread is not None:
            world.thread.join(30)
        shutil.rmtree(root, ignore_errors=True)


class CountingFeed(paper.DatasetFeed):
    """The runner's own feed; it counts how often the dataset was read."""

    reads = 0

    def _batches(self) -> list[paper.Batch]:
        CountingFeed.reads += 1
        return super()._batches()


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    venue_double.serve(monkeypatch, *VENUES.values())
    monkeypatch.setattr(live_session, "DatasetFeed", CountingFeed)
    for name in list(os.environ):
        if name.startswith(("VT_CONNECTORS", "VT_DEMO")) or name in ("VT_CANCEL_FILE", "VT_HOME"):
            monkeypatch.delenv(name)
    # No test cuts the power, and a busy disk makes every state write slow.
    monkeypatch.setattr(os, "fsync", lambda descriptor: None)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    made = World(tmp_path / "home")
    yield made
    made.gone = True
    if made.thread is not None:
        made.thread.join(30)


# -- a session -------------------------------------------------------------------------------------


def test_a_session_replays_bars_sends_once_for_each_and_stops(world: World) -> None:
    world.start()
    for count in range(1, 4):
        world.settle(world.bar())
        assert len(world.sends()) == count
    shown = world.status()
    assert (shown["state"], shown["needs_restart"]) == ("running", False)
    done = world.stop()
    assert (done["state"], done["stop"]["code"]) == ("stopped", "LIVE_SESSION_STOPPED")
    assert world.end() == {**done, "at": world.outcome["at"]}
    assert done["counts"] == {"decided": 3, "skipped": 0, "failed": 0, "orders": 3, "errors": 0}
    assert done["bar"] == {"at": "2026-01-01T02:00:00Z", "state": "done", "reason": None}
    assert world.epochs() == [int(bar.timestamp()) for bar in world.bars[-3:]]
    assert set(world.mock.hosts) == {"demo-api.binance.com"}


def test_the_session_uses_the_settings_of_its_paper_session(world: World) -> None:
    """The paper session ran ``weight = 0.2``; the alpha's own default is 0.1."""
    world.start()
    world.settle(world.bar())
    world.stop()
    (order,) = [item for item in world.mock.requests if item.method == "POST"]
    quantity = Decimal(order.body["qty"])
    assert Decimal("0.32") < quantity * 60000 / 100000 / Decimal("0.6") < Decimal("0.34")


def test_every_order_is_audited_with_the_live_actor(world: World) -> None:
    world.start()
    world.settle(world.bar())
    world.stop()
    rows = world.service(lambda: True).audit(KEY).read()
    assert [(row["action"], row["actor"], row["sent"]) for row in rows] == [
        ("submit", "live", True)
    ]


def test_bars_that_exist_at_the_start_are_never_decided(world: World) -> None:
    world.bar()
    world.start()
    world.looked()
    world.stop()
    assert world.sends() == [] and world.end()["bar"] is None


def test_only_the_newest_of_many_late_bars_is_decided(world: World) -> None:
    """The PC slept: five bars came at once, and four of them are the past."""
    world.start()
    world.settle(world.bar(5))
    world.stop()
    assert world.epochs() == [int(world.bars[-1].timestamp())]
    assert world.end()["counts"]["skipped"] == 4


def test_a_bar_older_than_two_intervals_is_left(world: World) -> None:
    world.start()
    world.ahead = HOUR * 3
    world.settle(world.bar())
    world.stop()
    assert world.reached == [] and world.end()["counts"]["skipped"] == 1


def test_a_bar_that_live_run_already_sent_is_left(world: World) -> None:
    async def by_hand() -> None:
        async with world.service(lambda: False) as service:
            await orders_of(service, KEY, world.bars[-1] + HOUR, 1)

    asyncio.run(by_hand())
    world.start()
    world.settle(world.bar())
    world.stop()
    assert len(world.sends()) == 1
    assert world.end()["bar"]["reason"] == "an order of it was already sent"


# -- LIV-R1: one bar at most once ------------------------------------------------------------------

STEPS = st.lists(
    st.sampled_from(("bar", "late bars", "restart", "die before", "die after", "die in the claim")),
    min_size=1,
    max_size=5,
)


@rule
@given(steps=STEPS)
def test_liv_r1_one_bar_is_decided_and_sent_at_most_once(steps: list[str]) -> None:
    """LIV-R1 over any order of bars, restarts and deaths of the process.

    ``die before`` ends the process at the first request of a bar, ``die after`` while the venue
    holds the order and its answer is lost, ``die in the claim`` between the claim and the
    decision. A death leaves the state file as it was; the next session starts from it.
    """
    with a_world() as world, pytest.MonkeyPatch.context() as patch:
        decided: Counter[datetime] = Counter()
        real_run, real_finish = live.run_live, live_session._Runner._finish
        dying = {"at": ""}

        async def spy(*args: Any, **kwargs: Any) -> dict[str, Any]:
            decided[kwargs["bar"]] += 1
            if dying["at"] == "die in the claim":
                raise Died
            return await real_run(*args, **kwargs)

        def finish(self: Any, ended: Any) -> None:
            if not dying["at"]:  # a dead process writes nothing more
                real_finish(self, ended)

        def raised(self: Any, bar: datetime, exc: BaseException) -> None:
            raise exc

        def failed_read(self: Any, errors: Any, *rest: Any) -> None:
            raise next(iter(errors))

        def on_request(request: httpx.Request) -> None:
            if dying["at"] == "die before":
                raise Died
            if dying["at"] == "die after" and request.method == "POST":
                world.mock.handler(request)
                raise Died

        patch.setattr(live, "run_live", spy)
        patch.setattr(live_session._Runner, "_finish", finish)
        patch.setattr(live_session._Runner, "_raised", raised)
        patch.setattr(live_session._Runner, "_failed_read", failed_read)
        world.on_request = on_request
        world.start()
        for step in steps:
            if step.startswith("die"):
                dying["at"] = step
                world.bar()
                world.until(lambda: world.outcome is not None)
                assert isinstance(world.outcome, Died)
                assert world.status()["needs_restart"] is True
                dying["at"] = ""
                world.start()
                world.looked()
            elif step == "restart":
                world.stop()
                world.end()
                world.start()
                world.looked()
            else:
                world.settle(world.bar(3 if step == "late bars" else 1))
        world.stop()
        world.end()
        assert all(count == 1 for count in decided.values()), decided
        assert all(count == 1 for count in Counter(world.sends()).values()), world.sends()
        assert all(count == 1 for count in Counter(world.epochs()).values())


# -- LIV-R2: nothing after a stop ------------------------------------------------------------------


@rule
@given(
    at=st.integers(min_value=1, max_value=14),
    how=st.sampled_from(("stop", "cancel", "gone", "halt")),
)
def test_liv_r2_nothing_is_sent_after_a_stop(at: int, how: str) -> None:
    """LIV-R2: the stop comes at any request of the bars; no later request is an order."""
    with a_world() as world:
        seen = {"requests": 0, "stopped at": 0}

        def on_request(request: httpx.Request) -> None:
            seen["requests"] += 1
            if seen["requests"] == at:
                seen["stopped at"] = len(world.reached)
                if how == "stop":
                    world.files.stop.write_bytes(b"stop\n")
                elif how == "cancel":
                    world.cancel.cancel()
                elif how == "gone":
                    world.gone = True
                else:
                    world.service(lambda: True).halt(KEY, "stop now")

        world.on_request = on_request
        world.start()
        for _ in range(3):
            if world.outcome is None:
                world.settle(world.bar())
        world.until(lambda: world.outcome is not None)
        ended = world.end()
        after = world.reached[seen["stopped at"] :]
        assert seen["stopped at"] and "POST /order" not in after, after
        assert ended["state"] == "stopped" and (ended["bar"] or {}).get("state") != "deciding"
        code = "LIVE_SESSION_HALTED" if how == "halt" else "LIVE_SESSION_STOPPED"
        assert ended["stop"]["code"] == code


def test_a_stop_during_a_send_keeps_the_answer_of_that_order(world: World) -> None:
    world.on_request = lambda request: (
        world.files.stop.write_bytes(b"stop\n") if request.method == "POST" else None
    )
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert (ended["bar"]["state"], ended["counts"]["orders"]) == ("done", 1)
    (row,) = world.service(lambda: True).audit(KEY).read()
    assert row["result"]["status"] == "FILLED"
    world.bar()
    time.sleep(0.1)
    assert len(world.sends()) == 1


# -- LIV-R3: nothing when the demo check refuses ---------------------------------------------------


def a_live_account(world: World, patch: pytest.MonkeyPatch) -> None:
    world.store.save(replace(world.document(), environment=Environment.LIVE, live_enabled=True))


def an_unknown_connector(world: World, patch: pytest.MonkeyPatch) -> None:
    def nobody(connector: str, environment: Any, available: Any = None) -> Any:
        raise ConnectorConfigError(f"connector '{connector}' is not registered.", field="connector")

    patch.setattr(registry, "resolve_account", nobody)


def a_changed_endpoint(world: World, patch: pytest.MonkeyPatch) -> None:
    urls = {Environment.SANDBOX: "https://api.binance.com"}
    patch.setattr(VENUES["binance-demo"], "base_urls", urls)


def a_connector_that_resolves_elsewhere(world: World, patch: pytest.MonkeyPatch) -> None:
    """The class still names the demo host; the open connector would use another one."""
    patch.setattr(
        VENUES["binance-demo"],
        "resolve_base_url",
        lambda self, environment: "https://api.binance.com",
    )


def an_unreadable_account(world: World, patch: pytest.MonkeyPatch) -> None:
    connector, _, account = world.key.partition(":")
    world.store.path(connector, account).write_bytes(b"not a document")


def a_removed_account(world: World, patch: pytest.MonkeyPatch) -> None:
    world.store.delete(*world.key.split(":"))


CHANGES = (
    a_live_account,
    an_unknown_connector,
    a_changed_endpoint,
    an_unreadable_account,
    a_removed_account,
)
REFUSED = ("LIVE_SESSION_DEMO_ONLY", "LIVE_SESSION_STATE")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("change", CHANGES, ids=lambda f: f.__name__)
def test_a_start_is_refused_and_reaches_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch, change: Any, mode: str | None
) -> None:
    if mode is not None:
        monkeypatch.setenv("VT_DEMO_ONLY", mode)
    change(world, monkeypatch)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code in REFUSED
    if change in (a_live_account, an_unknown_connector, a_changed_endpoint):
        assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"
        assert caught.value.details["reason"] == "demo_only"
    assert world.reached == [] and not world.files.state.exists() and not world.files.lock.exists()


@rule
@given(
    at=st.integers(min_value=1, max_value=8),
    change=st.sampled_from((*CHANGES, a_connector_that_resolves_elsewhere)),
    mode=st.sampled_from(MODES),
)
def test_liv_r3_nothing_is_sent_once_the_demo_check_refuses(
    at: int, change: Any, mode: str | None
) -> None:
    """LIV-R3: the account stops being a demo account at any request of the first two bars."""
    with a_world() as world, pytest.MonkeyPatch.context() as patch:
        if mode is not None:
            patch.setenv("VT_DEMO_ONLY", mode)
        seen = {"requests": 0, "changed at": 0}

        def on_request(request: httpx.Request) -> None:
            seen["requests"] += 1
            if seen["requests"] == at:
                seen["changed at"] = len(world.reached)
                change(world, patch)

        world.on_request = on_request
        world.start()
        for _ in range(4):
            if world.outcome is None:
                world.settle(world.bar())
        world.until(lambda: world.outcome is not None)
        after = world.reached[seen["changed at"] :]
        assert seen["changed at"] and "POST /order" not in after, after
        assert world.end()["stop"]["code"] in REFUSED
        assert set(world.mock.hosts) == {"demo-api.binance.com"}


@pytest.mark.parametrize("change", CHANGES, ids=lambda f: f.__name__)
def test_an_account_that_changes_between_two_bars_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, change: Any
) -> None:
    world.start()
    world.settle(world.bar())
    change(world, monkeypatch)
    world.until(lambda: world.outcome is not None)
    world.bar()
    assert world.end()["stop"]["code"] in REFUSED and len(world.sends()) == 1


@pytest.mark.parametrize("connector", ["fake", "binance-sandbox", "dnse-sandbox", "okx-sandbox"])
def test_the_demo_check_allows_the_listed_demo_connectors_only(
    connector: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = AccountDocument(
        connector=connector,
        account="main",
        environment=Environment.SANDBOX,
        created_at=T0,
        updated_at=T0,
    )
    if connector in demo_guard.DEMO_ENDPOINTS:
        live_session.require_demo_account(document)
        document = replace(document, environment=Environment.LIVE)
    with pytest.raises(live_session.SessionRefused) as caught:
        live_session.require_demo_account(document)
    assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"


def test_the_demo_check_refuses_no_account_and_a_foreign_class(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    with pytest.raises(live_session.SessionRefused):
        live_session.require_demo_account(None)

    class Mine(FakeConnector):
        id = "binance-demo"

    monkeypatch.setattr(registry, "resolve_account", lambda *a, **k: Mine)
    with pytest.raises(live_session.SessionRefused):
        live_session.require_demo_account(world.document())


def test_a_service_that_is_not_in_demo_only_mode_is_refused(world: World) -> None:
    def plain(abandoned: Callable[[], bool]) -> ConnectorService:
        return ConnectorService(world.home, store=world.store, clock=world.clock)

    with pytest.raises(live_session.SessionRefused) as caught:
        live_session.start(world.settings, world.options(), plain, cancel=world.cancel)
    assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"


# -- LIV-R4: one runner for an account -------------------------------------------------------------


def _child(home: str, ready: Any, answers: Any) -> None:
    """One process of the race: start a session and tell how it went."""
    venue_double.serve_all()
    world = World(Path(home))
    ready.wait(60)
    world.start()
    if isinstance(world.outcome, live_session.SessionRefused):
        answers.put(world.outcome.code)
        return
    answers.put("running")
    world.until(lambda: world.outcome is not None, seconds=60)


def test_two_processes_cannot_both_run_a_session(world: World) -> None:
    context = multiprocessing.get_context("spawn")
    ready, answers = context.Event(), context.Queue()
    children = [
        context.Process(target=_child, args=(str(world.home), ready, answers)) for _ in range(3)
    ]
    for child in children:
        child.start()
    try:
        ready.set()
        found = sorted(answers.get(timeout=90) for _ in children)
        assert found == ["LIVE_SESSION_RUNNING", "LIVE_SESSION_RUNNING", "running"]
        assert world.status()["state"] == "running"
        with pytest.raises(live_session.SessionRefused) as caught:
            world.run()
        assert caught.value.code == "LIVE_SESSION_RUNNING"
        assert world.stop()["state"] == "stopped"
    finally:
        for child in children:
            child.join(30)
            if child.is_alive():
                child.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_a_killed_process_leaves_a_session_that_needs_a_restart(world: World) -> None:
    """vth or the PC restarted: the status says stopped, and nothing starts by itself."""
    context = multiprocessing.get_context("spawn")
    ready, answers = context.Event(), context.Queue()
    child = context.Process(target=_child, args=(str(world.home), ready, answers))
    child.start()
    ready.set()
    assert answers.get(timeout=90) == "running"
    os.kill(child.pid or 0, signal.SIGKILL)
    child.join(30)
    shown = world.status()
    assert (shown["state"], shown["needs_restart"]) == ("stopped", True)
    assert shown["stop"]["code"] == "LIVE_SESSION_INTERRUPTED"
    assert world.stop() == shown
    world.start()
    assert (world.status()["state"], world.status()["needs_restart"]) == ("running", False)


def test_a_death_in_the_middle_of_a_bar_names_the_bar(world: World) -> None:
    state = {
        **live_session_base.EMPTY,
        "v": 1,
        "state": "running",
        "session": "l_00000001",
        "bar": {"at": "2026-01-01T00:00:00Z", "state": "deciding", "reason": None},
    }
    world.files.write(state)
    shown = world.status()
    assert shown["needs_restart"] and "2026-01-01T00:00:00Z" in shown["stop"]["message"]
    # The bar shows up again in the dataset after the restart: it stays undecided.
    world.start()
    world.bar()
    world.looked()
    world.stop()
    assert world.sends() == []


# -- LIV-R5: stop on what cannot be classified -----------------------------------------------------


def _answer(status: int, body: Any) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, content=body)


UNKNOWN: dict[str, Callable[[httpx.Request], httpx.Response]] = {
    "an empty answer": _answer(200, b""),
    "not JSON": _answer(200, b"<html>"),
    "a list": _answer(200, b"[]"),
    "a server error": _answer(500, b"{}"),
    "a gateway error": _answer(503, b""),
    "an odd status": _answer(302, b""),
}


ODD: dict[str, Callable[[], BaseException]] = {
    "a bug": lambda: RuntimeError("x"),
    "no key": lambda: KeyError("x"),
    "a code nobody knows": lambda: live_session.SessionRefused("SOMETHING_NEW", "x"),
    "a wrong field": lambda: ConnectorConfigError("x", field="qty"),
    "a duplicate": lambda: live_session.SessionRefused("ORDER_DUPLICATE", "x"),
}


@rule
@given(
    name=st.sampled_from(sorted(ODD)),
    bars=st.integers(min_value=0, max_value=2),
    sent=st.booleans(),
    told=st.booleans(),
)
def test_liv_r5_an_error_nobody_knows_ends_the_session(
    name: str, bars: int, sent: bool, told: bool
) -> None:
    """LIV-R5: an error outside the table of LIV-R8, before or after an order reached the venue,
    raised by the decision or told by its report. The session is over and sends nothing more."""
    with a_world() as world, pytest.MonkeyPatch.context() as patch:
        world.start()
        for _ in range(bars):
            world.settle(world.bar())
        real, error = live.run_live, ODD[name]()

        async def broken(*args: Any, **kwargs: Any) -> Any:
            report = await real(*args, **kwargs) if sent else {"bar": live._iso(kwargs["bar"]),
                "account": KEY, "dry_run": False, "orders": [], "errors": []}  # fmt: skip
            if not told or not isinstance(error, ConnectorError):
                raise error
            return {**report, "errors": [{**error.to_dict(), "client_order_id": "x"}]}

        patch.setattr(live, "run_live", broken)
        world.bar()
        world.until(lambda: world.outcome is not None)
        ended = world.end()
        world.bar()
        assert len(world.sends()) == bars + sent
        assert ended["state"] == "stopped" and ended["stop"]["code"] == "LIVE_SESSION_ERROR"


@pytest.mark.parametrize("body", [b'{"id": "1"}', b'{"id": "1", "status": "WAT"}'], ids=str)
def test_an_order_at_the_venue_in_a_state_nobody_knows_ends_the_session(
    world: World, body: bytes
) -> None:
    """The venue has the order, so there is nothing to settle; what it does there is not known."""
    real = world.handler

    def handler(request: httpx.Request) -> httpx.Response:
        answer = real(request)
        return httpx.Response(200, content=body) if request.method == "POST" else answer

    world.handler = handler  # type: ignore[method-assign]
    ended = world.play("02:30")
    assert (ended["stop"]["code"], ended["stop"]["cause"]) == ("LIVE_SESSION_ERROR", "REPORT")
    assert ended["bar"]["state"] == "unsettled" and len(world.sends()) == 1


@rule
@given(
    name=st.sampled_from(sorted(UNKNOWN)),
    bars=st.integers(min_value=0, max_value=1),
)
def test_an_answer_nobody_can_read_is_settled_and_never_sent_again(name: str, bars: int) -> None:
    """The venue answers an order with neither a success nor a known error: it is asked what became
    of the order, the rest of the bar is dropped, and the next bar goes on with a new order."""
    with a_world() as world:
        odd, answered = bars + 1, []
        real = world.handler

        def handler(request: httpx.Request) -> httpx.Response:
            answer = real(request)
            if request.method == "POST" and len(world.sends()) == odd:
                answered.append(world.clock())
                return UNKNOWN[name](request)
            if answered and request.url.path == "/order" and request.method == "GET":
                answered.append(world.clock())
            return answer

        world.handler = handler  # type: ignore[method-assign]
        ended = world.play(f"0{bars + 1}:30")
        assert world.hours() == list(range(bars + 2)) and len(set(world.sends())) == bars + 2
        assert answered[1] - answered[0] >= timedelta(seconds=90)
        assert (ended["counts"]["failed"], ended["counts"]["decided"]) == (1, bars + 1)
        assert ("waiting", "SETTLING") in world.told() and ("back", "SETTLING") in world.told()


@pytest.mark.parametrize(
    "error", [RuntimeError("secret-word"), KeyError("x"), OSError(5, "io"), Died("x")]
)
def test_an_unexpected_exception_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(live, "run_live", broken)
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert (ended["stop"]["code"], ended["stop"]["cause"]) == (
        "LIVE_SESSION_ERROR",
        type(error).__name__,
    )
    assert "secret-word" not in json.dumps(ended) and world.sends() == []


@pytest.mark.parametrize(
    "report",
    [None, {}, [], {"orders": [], "errors": []}, {"orders": 1, "errors": 2}, "ok"],
    ids=str,
)
def test_a_report_that_cannot_be_read_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, report: Any
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        return report

    monkeypatch.setattr(live, "run_live", broken)
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["cause"] == "REPORT"


@pytest.mark.parametrize("blocks", [False, True], ids=["waits", "blocks its thread"])
def test_a_call_that_hangs_is_left_and_sends_nothing_later(world: World, blocks: bool) -> None:
    """The venue hangs before the order; when it answers at last, the order is not sent."""
    free = threading.Event()

    def on_request(request: httpx.Request) -> None:
        if "/quote/" in request.url.path:
            free.wait(20)

    if not blocks:
        real = world.handler

        async def slow(request: httpx.Request) -> httpx.Response:
            if "/quote/" in request.url.path:
                await asyncio.sleep(20)
            return real(request)

        world.handler = slow  # type: ignore[method-assign, assignment]
    else:
        world.on_request = on_request
    world.start(bar_timeout=0.5)
    world.settle(world.bar())
    bar = world.status()["bar"]
    assert (bar["state"], bar["reason"]) == ("failed", "LIVE_SESSION_TIMEOUT")
    free.set()
    time.sleep(0.5)
    assert world.sends() == [] and world.stop()["counts"]["failed"] == 1


def down(world: World, path: str = "/") -> Callable[[httpx.Request], None]:
    """The venue answers nothing to a request whose path ends so."""

    def on_request(request: httpx.Request) -> None:
        if request.url.path.endswith(path) or path == "/":
            raise httpx.ConnectError("no way", request=request)

    return on_request


def test_a_read_that_fails_in_a_decision_fails_the_bar_and_does_not_end_the_session(
    world: World,
) -> None:
    """The account can be read and the price cannot: each bar is over and none is decided again, and
    more than three of them do not end the session."""
    world.on_request = down(world, "/quote/BTCUSDT")
    ended = world.play("05:30", [("05:01", lambda: setattr(world, "on_request", lambda _: None))])
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert (ended["counts"]["failed"], ended["counts"]["decided"]) == (5, 1)
    assert world.hours() == [5] and ("waiting", "VENUE") in world.told()


@pytest.mark.parametrize("failed", ["rejected", "over its time"])
def test_three_bars_in_a_row_with_a_refused_order_or_no_end_end_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, failed: str
) -> None:
    async def hangs(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(20)

    limit = {}
    if failed == "rejected":
        world.on_request = lambda request: (
            world.mock.inject("rejected") if request.method == "POST" else None
        )
    else:
        monkeypatch.setattr(live, "run_live", hangs)
        limit = {"bar_timeout": 0.2}  # real time: a busy PC needs longer for a real decision
    ended = world.play("08:00", **limit)
    code = "ORDER_REJECTED" if failed == "rejected" else "LIVE_SESSION_TIMEOUT"
    assert (ended["stop"]["code"], ended["stop"]["cause"]) == ("LIVE_SESSION_FAILING", code)
    assert ended["counts"]["failed"] == 3 and len(world.sends()) == (3 if len(world.sends()) else 0)
    assert bool(world.sends()) is (failed == "rejected")
    assert world.told() == [("stopped", "LIVE_SESSION_FAILING")] or failed != "rejected"


def test_bars_whose_order_is_above_the_cap_of_the_session_do_not_end_it(world: World) -> None:
    """The close is 60000 and the venue asks 61000. One step is worth 0.60 at the close and 0.61 at the
    ask, so with a cap of 0.6 nothing can be sent, bar after bar. None of them is a failed one."""
    world.mock.price = Decimal(61_000)
    ended = world.play("05:30", max_order_value=0.6)
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert (ended["counts"]["failed"], ended["counts"]["decided"]) == (0, 6)
    assert (ended["counts"]["errors"], world.sends()) == (0, [])
    audit = world.service(lambda: True).audit(world.key).read()
    refused = [row for row in audit if row["action"] == "submit"]
    assert len(refused) == 6 and not any(row["sent"] for row in refused)


def test_a_session_cuts_an_order_above_its_cap(world: World) -> None:
    """0.00166 is worth 99.60 at the close and 101.26 at the ask: 0.00163, worth 99.43, goes out."""
    world.mock.price = Decimal(61_000)
    ended = world.play("02:30", max_order_value=100.0)
    assert (ended["counts"]["failed"], ended["counts"]["orders"]) == (0, len(world.sends()))
    sent = [row for row in world.service(lambda: True).audit(world.key).read() if row.get("sent")]
    assert len(sent) == len(world.sends()) >= 3
    assert {row["request"]["qty"] for row in sent} == {"0.00163"}
    assert {Decimal(row["risk"]["order_value"]) for row in sent} == {Decimal("99.43")}


def test_a_rejected_order_is_not_sent_again_and_the_next_bar_goes_on(world: World) -> None:
    world.start()
    world.mock.inject("rejected")
    world.settle(world.bar())
    assert world.status()["bar"]["reason"] == "ORDER_REJECTED" and len(world.sends()) == 1
    world.settle(world.bar())
    assert len(world.sends()) == 2
    assert world.stop()["counts"]["decided"] == 1


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ConnectorConfigError("?"), "LIVE_SESSION_ERROR"),
        (live_session.SessionRefused("LIVE_SESSION_CLOCK", "?"), "LIVE_SESSION_CLOCK"),
        (ConfigError("the bar is not there"), "LIVE_SESSION_ERROR"),
    ],
    ids=lambda item: type(item).__name__ if isinstance(item, Exception) else item,
)
def test_an_error_after_an_order_of_the_bar_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, error: Exception, code: str
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        ref = live_session.AccountRef.parse(KEY)
        world.service(lambda: False).send_journal(KEY).reserve(
            live.client_order_id(ref, kwargs["bar"], "BTCUSDT", 1),
            world.clock(),
            Decimal("1"),
            OrderRequest("x", "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("1")).to_dict(),
        )
        raise error

    monkeypatch.setattr(live, "run_live", broken)
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert (ended["stop"]["code"], ended["bar"]["state"]) == (code, "unsettled")


# -- the reason a session gives --------------------------------------------------------------------

SPOKEN = ("an order ended", "connectors orders", "after an order")


def the_end(world: World) -> dict[str, Any]:
    """One bar comes and ends the session; what its ``stop`` says."""
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    return dict(world.end()["stop"])


@pytest.mark.parametrize(
    ("error", "said", "kept"),
    [
        (
            ConnectorConfigError(f"account '{KEY}' has no list of these.", field="instruments"),
            "The account has no list of these.",
            True,
        ),
        # Without a field the text is the venue's answer, and it may name an account there.
        (ConnectorConfigError("the venue says: account 0001 is closed"), "account 0001", False),
        (ConfigError("the bar is not there"), "the bar is not there", True),
        (RuntimeError("account 0001"), "account 0001", False),
    ],
    ids=["a check of vth", "a text of the venue", "a config error", "a bug"],
)
def test_a_bar_that_fails_before_an_order_says_so_and_why(
    world: World, monkeypatch: pytest.MonkeyPatch, error: Exception, said: str, kept: bool
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(live, "run_live", broken)
    stop = the_end(world)
    assert stop["code"] == "LIVE_SESSION_ERROR" and world.sends() == []
    assert stop["message"].startswith("no order was sent: the bar failed with ")
    assert getattr(error, "code", type(error).__name__) in stop["message"]
    assert (said in stop["message"]) is kept and KEY not in stop["message"]
    assert not [words for words in SPOKEN if words in stop["message"]]


def test_a_refusal_before_the_send_is_not_an_order_that_ended(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report of the bar holds the error of a check: no order reached the venue."""

    def check(self: Any, ref: Any, *args: Any, **kwargs: Any) -> None:
        raise ConnectorConfigError(f"account '{ref.key}' has no price.", field="valuation")

    monkeypatch.setattr(ConnectorService, "_check_caps", check)
    stop = the_end(world)
    assert world.sends() == [] and stop["cause"] == "CONNECTOR_CONFIG"
    assert stop["message"] == (
        "no order was sent: the bar failed with CONNECTOR_CONFIG. The account has no price."
    )


def test_a_bar_that_fails_after_an_order_speaks_of_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = live.run_live

    async def broken(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise ConnectorConfigError("account 0001")

    monkeypatch.setattr(live, "run_live", broken)
    stop = the_end(world)
    assert len(world.sends()) == 1 and stop["cause"] == "CONNECTOR_CONFIG"
    assert stop["message"].startswith("an order ended with CONNECTOR_CONFIG")
    assert f"'vth connectors orders {KEY}'" in stop["message"]
    assert "no order was sent" not in stop["message"] and "0001" not in stop["message"]


def test_a_journal_that_cannot_be_read_leaves_it_open_whether_an_order_was_sent(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        journal = world.service(lambda: True).send_journal(KEY).path
        journal.write_bytes(b"not a line\n")
        return None  # a report that cannot be read either

    monkeypatch.setattr(live, "run_live", broken)
    said = the_end(world)["message"]
    assert "It is not known whether an order was sent." in said and "no order was" not in said


@pytest.mark.parametrize("sent", [False, True])
def test_a_stop_of_a_bar_that_hangs_speaks_of_an_order_only_after_one(
    world: World, sent: bool
) -> None:
    free = threading.Event()

    def on_request(request: httpx.Request) -> None:
        if request.method == "POST" if sent else "/quote/" in request.url.path:
            world.cancel.cancel()
            free.wait(20)

    world.on_request = on_request
    world.start(stop_grace=0.2)
    world.bar()
    world.until(lambda: world.outcome is not None)
    free.set()
    ended = world.end()
    stop = ended["stop"]
    assert (stop["code"], ended["bar"]["state"]) == ("LIVE_SESSION_STOPPED", "unsettled")
    assert ("No order of it was sent." in stop["message"]) is not sent
    assert ("connectors orders" in stop["message"]) is sent


CLOCK_WORDS = (
    "Binance's clock could not be measured: none of three time requests came back within 1500 ms"
)


def test_a_wait_for_a_clock_that_could_not_be_measured_says_so(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A connector that cannot measure the clock of its venue signs nothing: the account cannot be
    read then, and the bar is not claimed."""

    async def account(self: Any) -> Any:
        raise VenueUnavailable(f"{CLOCK_WORDS}, so no request can be signed. Check the network.")

    monkeypatch.setattr(VENUES["binance-demo"], "account", account, raising=False)
    shown: list[dict[str, Any]] = []
    ended = world.play("00:30", [("00:20", lambda: shown.append(world.status()))])
    assert (shown[0]["state"], shown[0]["wait"]["reason"]) == ("waiting", "VENUE")
    assert CLOCK_WORDS in shown[0]["wait"]["message"] and shown[0]["wait"]["next_try"]
    assert ended["bar"] is None and world.sends() == [] and ended["wait"] is None


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (VenueUnavailable("could not reach Binance (ConnectError). Check the network and retry."),
         "could not reach Binance (ConnectError)"),
        (VenueUnavailable("Binance is unavailable (HTTP 500 (-1001)). Retry later."),
         "Binance is unavailable (HTTP 500 (-1001))"),
        (VenueUnavailable("DNSE timed out for account 'dnse-sandbox:main'; the outcome is unknown."),
         "DNSE timed out"),
        (VenueUnavailable("DNSE is unavailable for account 'dnse-sandbox:main' (HTTP 500, A0001)."),
         "DNSE is unavailable"),
        (RateLimited("DNSE rate limit reached for account 'dnse-sandbox:main' (HTTP 429). Wait 1 s."),
         "DNSE rate limit reached"),
        (OrderRejected("DNSE rejected the order for account 'dnse-sandbox:main' (A0001). Check it.", details={"venue_message": "account 0001"}),
         "DNSE rejected the order"),
        (VenueUnavailable("the venue call failed (KeyError). Retry later."),
         "the venue call failed (KeyError)"),
        (_busy("call", "binance-demo:main"), "another call is sending or cancelling"),
        (_busy("process", "binance-demo:main"), "another process is sending or cancelling"),
        (VenueUnavailable("DNSE's holdings of account 'x' cannot be read: '0001' is no number."),
         None),
        (VenueUnavailable("the venue says: account 0001 is closed"), None),
        (OrderRejected("Binance rejected the order (-2010). See details.venue_code; fix the order.", details={"venue_message": "account 0001"}),
         "Binance rejected the order (-2010)"),
        (ConstraintViolation("order binance-demo-main-1 is worth 9, above the cap",
                             problems=[{"field": "max_order_value", "message": "account 0001"},
                                       {"field": "account 0001", "message": "x"}]),
         "the order does not pass: max_order_value"),
        (ConstraintViolation("account 0001"), None),
    ],
    ids=lambda value: None if value is None or isinstance(value, str) else type(value).__name__,
)  # fmt: skip
def test_a_failed_bar_says_why_in_words_of_vth_only(
    world: World, monkeypatch: pytest.MonkeyPatch, error: ConnectorError, said: str | None
) -> None:
    """In a report, as the service gives it. A text that vth does not know as its own is left out."""

    async def report(*args: Any, bar: datetime, **kwargs: Any) -> Any:
        first = {**error.to_dict(), "client_order_id": "none"}
        return {"bar": live_session._iso(bar), "account": KEY, "dry_run": False, "orders": [],
                "errors": [first]}  # fmt: skip

    monkeypatch.setattr(live, "run_live", report)
    world.start()
    world.settle(world.bar())
    bar = world.stop()["bar"]
    assert (bar["state"], bar["reason"], bar.get("message")) == ("failed", error.code, said)
    assert "0001" not in str(bar) and "main" not in str(bar)


# -- the clock -------------------------------------------------------------------------------------


def test_a_clock_that_goes_back_ends_the_session(world: World) -> None:
    world.start()
    world.settle(world.bar())
    world.ahead = -HOUR
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_CLOCK" and len(world.sends()) == 1


def test_a_bar_later_than_the_clock_ends_the_session(world: World) -> None:
    world.start()
    world.bars.append(world.bars[-1] + HOUR * 9)
    world._write_bars()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_CLOCK" and world.sends() == []


def test_a_clock_that_jumps_ahead_in_a_bar_sends_nothing(world: World) -> None:
    """The PC slept in the middle of a decision: the bar is too old at the send."""

    def on_request(request: httpx.Request) -> None:
        if "/quote/" in request.url.path:
            world.ahead = HOUR * 5

    world.on_request = on_request
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] in ("LIVE_SESSION_CLOCK", "LIVE_SESSION_ERROR")
    assert world.sends() == []


# -- a sign-in that ends ---------------------------------------------------------------------------


@pytest.fixture
def dnse(world: World) -> tuple[World, venue_double.Exchange]:
    """The same world on ``dnse-sandbox``: signed in with a code, for eight hours."""
    mock = venue_double.Exchange(world.clock, coded=True)
    world.key = "dnse-sandbox:main"

    def handler(request: httpx.Request) -> httpx.Response:
        world.reached.append(f"{request.method} {request.url.path}")
        world.on_request(request)
        return mock.handler(request)

    world.handler = handler  # type: ignore[method-assign]
    service = world.service(lambda: False)
    service.add_account(
        world.key,
        fields=venue_double.CREDENTIALS,
        max_order_value="200000000000",
        caps_currency="VND",
    )

    async def sign_in() -> None:
        async with service:
            await service.auth(world.key)
            await service.auth(world.key, venue_double.ANSWER)

    asyncio.run(sign_in())
    world.reached.clear()
    return world, mock


def orders_of(service: Any, target: str, bar: datetime, count: int) -> Any:
    """What a decision of ``count`` orders does with them, as ``run_live`` does it."""

    async def send() -> dict[str, Any]:
        orders, errors = [], []
        for number in range(1, count + 1):
            order_id = live.client_order_id(
                live_session.AccountRef.parse(target), bar, "HPG", number
            )
            order = {"client_order_id": order_id, "symbol": "HPG", "side": "BUY", "type": "LIMIT",
                     "qty": "100", "limit_price": "25000", "tif": "DAY"}  # fmt: skip
            if target == KEY:
                order = {"client_order_id": order_id, "symbol": "BTCUSDT", "side": "BUY",
                         "type": "MARKET", "qty": "0.01"}  # fmt: skip
            try:
                price = Decimal(60000 if target == KEY else 25000)
                done = await service.submit(target, order, dry_run=False, reference_price=price)
            except ConnectorError as error:
                errors.append({**error.to_dict(), "client_order_id": order_id})
                break
            orders.append({**order, "status": done["ack"]["status"]})
        return {"bar": live._iso(bar), "account": target, "dry_run": False, "orders": orders,
                "errors": errors}  # fmt: skip

    return send()


def test_the_sign_in_of_dnse_ends_and_returns_and_no_order_goes_out_between(
    dnse: tuple[World, venue_double.Exchange], monkeypatch: pytest.MonkeyPatch
) -> None:
    world, mock = dnse
    expires = world.document().session_expires_at()
    assert expires is not None and at("07:00") < expires < at("08:00")
    posts: list[datetime] = []
    asked: list[datetime] = []

    def on_request(request: httpx.Request) -> None:
        asked.append(world.clock())
        if request.method == "POST" and "order" in request.url.path:
            posts.append(world.clock())

    async def one(settings: Any, *, service: Any, target: str, bar: datetime, **rest: Any) -> Any:
        return await orders_of(service, target, bar, 1)

    async def sign_in() -> None:
        async with world.service(lambda: False) as service:
            await service.auth(world.key)
            await service.auth(world.key, venue_double.ANSWER)

    def again() -> None:
        before = len(asked)
        # Another process signs in: the session shares nothing with it but the account file.
        thread = threading.Thread(target=lambda: asyncio.run(sign_in()))
        thread.start()
        thread.join()
        del asked[before:]

    shown: list[dict[str, Any]] = []
    monkeypatch.setattr(live, "run_live", one)
    world.on_request = on_request
    story = [("07:50", lambda: shown.append(world.status())), ("08:40", again)]
    ended = world.play("09:30", story)
    assert shown, ended["stop"]
    assert (shown[0]["state"], shown[0]["wait"]["reason"]) == ("waiting", "SIGN_IN")
    assert f"vth connectors auth {world.key}" in shown[0]["wait"]["message"]
    assert world.told()[:2] == [("waiting", "SIGN_IN"), ("back", "SIGN_IN")]
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    # The bar 08:00 closed without a sign-in and is left out.
    assert world.hours() == [0, 1, 2, 3, 4, 5, 6, 7, 9] and len(mock.writes) >= 9
    assert not [moment for moment in asked if expires <= moment < at("08:40")]
    assert ended["counts"]["skipped"] == 1 and len(posts) == 9


def test_a_start_without_a_sign_in_is_refused(dnse: tuple[World, venue_double.Exchange]) -> None:
    world, _ = dnse
    expires = world.document().session_expires_at()
    assert expires is not None
    world.now = expires
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_SIGN_IN" and world.reached == []


def test_a_sign_in_that_ends_in_the_middle_of_a_bar_sends_nothing(
    dnse: tuple[World, venue_double.Exchange], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real service gets a DNSE order; the token ends at the last read before the send."""
    world, mock = dnse
    expires = world.document().session_expires_at()
    assert expires is not None
    order = {
        "client_order_id": "x-1",
        "symbol": "HPG",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "100",
        "limit_price": "25000",
        "tif": "DAY",
    }
    ends = {"now": False}

    async def one_order(settings: Any, *, service: Any, target: str, bar: Any, **rest: Any) -> Any:
        # The time runs out after every check of the service and before the runner's last look.
        real = service._recheck_at_send

        def recheck(*args: Any) -> None:
            real(*args)
            if ends["now"]:
                world.ahead = expires - world.now

        monkeypatch.setattr(service, "_recheck_at_send", recheck)
        await service.submit(target, order, dry_run=False)
        raise AssertionError("the order was sent")

    monkeypatch.setattr(live, "run_live", one_order)
    ends["now"] = True
    world.start()
    world.settle(world.bar())
    assert mock.writes == []
    world.until(lambda: world.status()["state"] == "waiting")
    shown = world.status()
    assert (shown["wait"]["reason"], shown["bar"]["state"]) == ("SIGN_IN", "failed")
    assert shown["bar"]["reason"] in ("LIVE_SESSION_SIGN_IN", "CONNECTOR_AUTH_REQUIRED")


# -- a venue without MARKET orders, a list and market data (LIV-R21, LIV-R22) ----------------------

STEPS = '''"""A fifth of the account above 25,000 and nothing below it."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="steps")
def steps(df: DataFrame) -> Series:
    return (df["close"] > 25000) * 0.2
'''
LOTS = """market_id: lots
extends: binance_spot
currency: VND
lot_size: 100
tick_size: 10
min_notional: 0
"""


@pytest.fixture
def desk(
    dnse: tuple[World, venue_double.Exchange], monkeypatch: pytest.MonkeyPatch
) -> tuple[World, venue_double.Exchange]:
    """The same world on a venue that answers like the sandbox. The bars of HPG close at ``closes``, from
    the first one after the start on, and the last of them goes on."""
    world, mock = dnse
    cls = venue_double.venue_class("dnse-sandbox", bare=True, checks=True)
    others = [kind for name, kind in VENUES.items() if name != "dnse-sandbox"]
    venue_double.serve(monkeypatch, cls, *others)
    mock.bare = mock.settles = True
    mock.cash, mock.price = Decimal(100_000_000), Decimal(25_040)
    mock.listed = [{**venue_double.share("HPG"), "tick": "100"}]
    world.closes = [25_040.0]  # type: ignore[attr-defined]
    (world.home / "alphas" / "steps.py").write_text(STEPS)
    (world.home / "profiles").mkdir(exist_ok=True)
    (world.home / "profiles" / "lots.yaml").write_text(LOTS)
    world.paper(100, alpha="steps", params="{}", profile="lots")

    def bars() -> None:
        closes = world.closes  # type: ignore[attr-defined]
        rows = []
        for n, bar in enumerate(world.bars):
            close = 24_960.0 if n < 3 else closes[min(n - 3, len(closes) - 1)]
            rows.append((bar, "HPG", close, close, close, close, 10_000.0))
        names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        frame = pl.DataFrame(rows, schema=names, orient="row")
        frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
        data_service.write_parquet_atomic(frame, world.settings.data_dir / "feed.parquet")

    monkeypatch.setattr(world, "_write_bars", bars)
    bars()
    return world, mock


LIMITS: dict[str, Any] = {"alpha": "steps", "max_order_value": 50_000_000.0}


def wire(mock: venue_double.Exchange) -> list[tuple[str, ...]]:
    """What the session wrote to the venue: each order with its limit, each cancel with its number."""
    return [
        (seen.body["side"], seen.body["type"], seen.body["tif"], str(int(Decimal(seen.body["qty"]))),
         seen.body["limit_price"]) if seen.method == "POST" else ("cancel", seen.path[-4:])
        for seen in mock.writes
    ]  # fmt: skip


def test_three_bars_send_one_limit_order_for_each_change_of_position(
    desk: tuple[World, venue_double.Exchange],
) -> None:
    """LIV-R21 on the DNSE double: the closes 25,040, 24,960, 25,040 and 25,040 give a BUY at 25,100, a
    SELL at 24,900, a BUY and nothing, each LIMIT for the day. The list is never asked for."""
    world, mock = desk
    world.closes = [25_040.0, 24_960.0, 25_040.0, 25_040.0]  # type: ignore[attr-defined]
    story = [(f"0{n}:20", lambda n=n: mock.fill(str(1001 + n))) for n in range(3)]
    ended = world.play("03:30", story, **LIMITS)
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED", ended["stop"]
    assert wire(mock) == [
        ("BUY", "LIMIT", "DAY", "700", "25100"),
        ("SELL", "LIMIT", "DAY", "700", "24900"),
        ("BUY", "LIMIT", "DAY", "700", "25100"),
    ]
    counts = {"decided": 4, "skipped": 0, "failed": 0, "orders": 3, "errors": 0}
    assert ended["counts"] == counts and mock.held["HPG"] == 700
    assert world.hours() == [0, 1, 2]
    assert not [seen for seen in mock.requests if seen.path in ("/instruments", "/quote")]


def test_a_resting_order_is_cancelled_once_and_the_next_bar_starts_from_the_position(
    desk: tuple[World, venue_double.Exchange],
) -> None:
    """LIV-R22: 300 of 700 are filled and the rest stays open. It is cancelled once, the account is read
    with 300, and the bar buys the 400 that miss. No order goes out again."""
    world, mock = desk
    ended = world.play("01:30", [("00:20", lambda: mock.fill("1001", "300"))], **LIMITS)
    assert wire(mock) == [
        ("BUY", "LIMIT", "DAY", "700", "25100"),
        ("cancel", "1001"),
        ("BUY", "LIMIT", "DAY", "400", "25100"),
    ]
    assert (mock.row("1001")["status"], mock.held["HPG"]) == ("CANCELED", 300)
    assert (ended["counts"]["decided"], ended["counts"]["skipped"]) == (2, 0)
    seen = [(item.method, item.path.split("/")[1]) for item in mock.requests]
    cut = seen[seen.index(("DELETE", "order")) :]
    assert (
        cut.index(("GET", "orders")) < cut.index(("GET", "account")) < cut.index(("POST", "order"))
    )


def test_an_order_that_stays_open_skips_the_bars_until_it_is_final(
    desk: tuple[World, venue_double.Exchange],
) -> None:
    """LIV-R22: the cancel is taken and the order stays open: two bars are skipped with one cancel in
    all. Once it is filled the next bar starts from the position."""
    world, mock = desk
    mock.inject(lambda request: httpx.Response(200, json=mock.row("1001")), "DELETE")
    said: list[Any] = []
    story = [
        ("01:30", lambda: said.append(world.status()["bar"])),
        ("02:30", lambda: (said.append(world.status()["bar"]), mock.fill("1001"))),
    ]
    ended = world.play("03:30", story, **LIMITS)
    assert [(bar["state"], bar["reason"]) for bar in said] == [
        ("skipped", "an earlier order is still open")
    ] * 2
    assert wire(mock) == [("BUY", "LIMIT", "DAY", "700", "25100"), ("cancel", "1001")]
    counts = {"decided": 2, "skipped": 2, "failed": 0, "orders": 1, "errors": 0}
    assert ended["counts"] == counts and mock.held["HPG"] == 700


def test_a_cancel_without_a_clear_answer_skips_the_bar_and_is_not_sent_again(
    desk: tuple[World, venue_double.Exchange],
) -> None:
    """LIV-R22: the venue cancels and its answer is lost: the bar is skipped although the order is gone,
    and the next one is decided."""
    world, mock = desk
    mock.inject("lost", "DELETE")
    ended = world.play("02:30", **LIMITS)
    order = ("BUY", "LIMIT", "DAY", "700", "25100")
    assert wire(mock) == [order, ("cancel", "1001"), order]
    assert (world.hours(), ended["counts"]["skipped"]) == ([0, 2], 1)


@pytest.mark.parametrize("whose", ["--max-order-value", "the cap of the account"])
def test_the_value_at_the_limit_is_within_every_cap(
    desk: tuple[World, venue_double.Exchange], whose: str
) -> None:
    """LIV-R21: 100 shares at 25,100 are worth 2,510,000. A cap of that sends them and one of 2,509,999
    does not, although they are worth 2,504,000 at the close."""
    world, mock = desk
    mock.cash = Decimal(12_600_000)
    for cap, sent in ((2_509_999, 0), (2_510_000, 1)):
        limits = dict(LIMITS)
        if whose == "--max-order-value":
            limits["max_order_value"] = float(cap)
        else:
            world.store.save(replace(world.document(), max_order_value=Decimal(cap)))
        hour = world.bars[-1] - T0 + HOUR
        world.play(f"0{hour // HOUR}:30", **limits)
        assert len(wire(mock)) == sent, (whose, cap, wire(mock))
    assert wire(mock) == [("BUY", "LIMIT", "DAY", "100", "25100")]


# -- waiting, settling and coming back (Spec 33 section 14.9) --------------------------------------


def lost(world: World, number: int, arrives: bool) -> None:
    """The answer of order ``number`` never comes; the venue has the order when ``arrives``."""
    real, seen = world.handler, Counter[str]()

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.method] += 1
        if (request.method, seen["POST"]) == ("POST", number):
            if arrives:
                real(request)
            else:  # it left this PC, so it counts as one sent
                world.mock.requests.append(
                    venue_double.Seen(
                        "POST", request.url.host, request.url.path, json.loads(request.content), {}
                    )
                )
            raise httpx.ReadError("gone", request=request)
        return real(request)

    world.handler = handler  # type: ignore[method-assign]


def many(count: int) -> Any:
    """A decision of ``count`` orders in place of ``run_live``."""

    async def run_live(settings: Any, *, service: Any, target: str, bar: Any, **rest: Any) -> Any:
        return await orders_of(service, target, bar, count)

    return run_live


def ids(world: World, bar: datetime, numbers: range) -> list[str]:
    ref = live_session.AccountRef.parse(KEY)
    names = [live.client_order_id(ref, bar, "HPG", number) for number in numbers]
    return [VENUES["binance-demo"].sent_as(name) for name in names]


def test_the_venue_is_away_for_three_bars_and_the_fourth_sends_one_order(world: World) -> None:
    world.on_request = down(world)
    shown: list[dict[str, Any]] = []
    story = [
        ("02:30", lambda: shown.append(world.status())),
        ("03:01", lambda: setattr(world, "on_request", lambda request: None)),
    ]
    ended = world.play("03:30", story)
    assert (shown[0]["state"], shown[0]["wait"]["reason"]) == ("waiting", "VENUE")
    assert shown[0]["wait"]["next_try"] and "could not reach Binance" in shown[0]["wait"]["message"]
    assert world.hours() == [3] and len(world.sends()) == 1
    assert ended["counts"] == {"decided": 1, "skipped": 3, "failed": 0, "orders": 1, "errors": 0}
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert world.told() == [
        ("waiting", "VENUE"),
        ("back", "VENUE"),
        ("stopped", "LIVE_SESSION_STOPPED"),
    ]
    journal = Journal(world.home, live_session.AccountRef.parse(KEY)).read()
    assert [line["event"] for line in journal] == ["started", "waiting", "resumed", "stopped"]


def test_a_venue_that_is_back_in_time_gets_the_bar_once(world: World) -> None:
    world.on_request = down(world)
    back = [("00:25", lambda: setattr(world, "on_request", lambda request: None))]
    ended = world.play("00:55", back)
    assert world.hours() == [0] and ended["counts"]["skipped"] == 0


@pytest.mark.parametrize("arrives", [True, False])
def test_an_order_without_an_answer_is_settled_and_the_rest_of_its_bar_is_dropped(
    world: World, monkeypatch: pytest.MonkeyPatch, arrives: bool
) -> None:
    """Order 3 of 5 gets no answer: orders 4 and 5 are never sent, and the next bar sends five."""
    monkeypatch.setattr(live, "run_live", many(5))
    lost(world, 3, arrives)
    asked: list[str] = []
    world.on_request = lambda request: asked.append(f"{request.method} {request.url.path}")
    ended = world.play("01:30")
    assert Counter(world.sends()) == Counter(
        ids(world, at("00:00"), range(1, 4)) + ids(world, at("01:00"), range(1, 6))
    )
    (settled,) = Journal(world.home, live_session.AccountRef.parse(KEY)).settled().values()
    assert settled["result"] == ("at_venue" if arrives else "not_at_venue")
    assert ended["counts"]["failed"] == 1 and ended["counts"]["decided"] == 1
    assert world.told()[:2] == [("waiting", "SETTLING"), ("back", "SETTLING")]


def test_an_answer_that_is_not_clear_ends_the_session_until_a_person_looked(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ConnectorService.find_order

    async def unclear(self: Any, target: str, order_id: str) -> Any:
        error = UnknownOrderState("two of them", client_order_id=order_id)
        error.details["reason"] = "ambiguous"
        raise error

    monkeypatch.setattr(ConnectorService, "find_order", unclear)
    lost(world, 1, True)
    ended = world.play("02:30")
    assert ended["stop"]["code"] == "LIVE_SESSION_UNSETTLED", ended["stop"]
    assert len(world.sends()) == 1
    assert "--orders-checked" in ended["stop"]["message"]
    assert world.told()[-1] == ("stopped", "LIVE_SESSION_UNSETTLED")
    # A start alone asks again and ends the same way: nothing is decided.
    assert world.play("03:30")["stop"]["code"] == "LIVE_SESSION_UNSETTLED"
    assert len(world.sends()) == 1
    checked = live_wait.orders_checked(world.settings, KEY, world.service, clock=world.clock)
    assert len(checked) == 1
    assert live_wait.orders_checked(world.settings, KEY, world.service, clock=world.clock) == []
    journal = Journal(world.home, live_session.AccountRef.parse(KEY))
    assert journal.settled()[checked[0]]["result"] == "by_person"
    monkeypatch.setattr(ConnectorService, "find_order", real)
    assert world.play("01:30")["counts"]["decided"] == 1 and world.hours() == [0, 1]


def test_a_session_without_a_feed_waits_and_a_quiet_one_with_a_feed_runs(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    states: dict[str, str] = {}
    shown: list[tuple[str, Any]] = []

    def listing(settings: Any) -> dict[str, Any]:
        rows = [{"dataset": name, "state": state} for name, state in states.items()]
        return {"running": True, "items": rows}

    def look() -> None:
        status = world.status()
        shown.append((status["state"], (status["wait"] or {}).get("reason")))

    monkeypatch.setattr(follows, "listing", listing)
    world.feeding = False
    story = [
        ("02:20", look),  # three intervals after the start at 23:30 the day before are not over
        ("02:40", look),
        ("02:50", lambda: states.update(feed="running", other="stopped")),
        ("02:55", look),
        ("06:00", lambda: states.update(feed="stopped", other="running")),
        ("06:05", look),
        ("06:10", lambda: setattr(world, "feeding", True)),
        ("07:30", look),
    ]
    ended = world.play("07:40", story)
    wait, runs = ("waiting", "FEED"), ("running", None)
    assert shown == [runs, wait, runs, wait, runs]
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED" and world.hours() == [6, 7]


def test_a_list_of_feeds_that_cannot_be_read_counts_as_no_feed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(settings: Any) -> Any:
        raise OSError("no list")

    monkeypatch.setattr(follows, "listing", broken)
    world.feeding = False
    assert world.play("04:00")["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert world.told()[0] == ("waiting", "FEED")


def test_a_venue_that_stays_away_for_a_day_ends_the_session(world: World) -> None:
    world.on_request = down(world)
    real = world._pass
    world._pass = lambda seconds: real(max(seconds, 290.0))  # type: ignore[method-assign]
    ended = world.play("47:00")
    assert (ended["stop"]["code"], ended["stop"]["cause"]) == (
        "LIVE_SESSION_FAILING",
        "VENUE_UNAVAILABLE",
    )
    # The first bar comes at 00:02, and the first read of its account fails then.
    assert at("24:02") <= live_session._parse(ended["stopped_at"]) <= at("24:30")
    assert world.sends() == [] and world.told()[-1] == ("stopped", "LIVE_SESSION_FAILING")


def test_a_session_that_goes_round_without_time_fails_by_an_assertion(world: World) -> None:
    """The bound of :meth:`World.play`: here a pause takes no time, so the end never comes."""
    world.on_request = down(world)
    world._pass = lambda seconds: None  # type: ignore[method-assign]
    world.now = at("00:02")
    world.bars.append(at("00:00"))
    with pytest.raises(AssertionError, match="no time passes"):
        world.play("00:55")


@pytest.mark.parametrize(
    "free",
    ["NaN", "Infinity", "one", "9" * 5000 + "x", "\u0661\u0000", None],
    ids=repr,
)
def test_an_amount_that_is_no_number_is_no_good_read(world: World, free: Any) -> None:
    cash, world.mock.cash = world.mock.cash, free
    good = [("01:10", lambda: setattr(world.mock, "cash", cash))]
    ended = world.play("01:30", good)
    assert ("waiting", "VENUE") in world.told() and world.hours() == [1], ended["stop"]
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert "9" * 20 not in str(ended)


def test_an_account_without_cash_has_nothing_to_decide_with(world: World) -> None:
    world.mock.cash = Decimal(0)
    assert world.play("01:30")["stop"]["code"] == "LIVE_SESSION_ERROR" and world.sends() == []


def test_a_read_that_hangs_is_left_and_read_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first read of the account never ends: a stop is still seen, and the next one is good."""
    free, seen = threading.Event(), Counter[str]()
    answered: list[bool] = []

    def on_request(request: httpx.Request) -> None:
        seen[request.url.path] += 1
        if request.url.path == "/account" and seen["/account"] == 1:
            world._to(world.clock() + timedelta(seconds=live_wait.READ_SECONDS + 1))
            answered.append(free.wait(20))

    world.on_request = on_request
    try:
        ended = world.play("01:30")
        assert answered == []  # the session went on while that read still hung
    finally:
        free.set()
    assert world.hours() == [0, 1] and ended["counts"]["decided"] == 2


def test_a_stop_ends_a_session_whose_read_hangs(world: World) -> None:
    """The stop comes while the venue holds the read: the session does not wait for its answer."""
    free = threading.Event()
    answered: list[bool] = []

    def on_request(request: httpx.Request) -> None:
        if request.url.path == "/account":
            world.gone = True
            answered.append(free.wait(20))

    world.on_request = on_request
    try:
        ended = world.play("01:30")
        assert answered == []
    finally:
        free.set()
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED" and world.sends() == []


def test_a_read_that_was_left_writes_nothing_into_the_journal(world: World) -> None:
    """Its answer may still come, when another session of the account runs already."""

    async def work(call: live_wait.Call) -> None:
        return None

    ref = live_session.AccountRef.parse(KEY)
    lock = FileLock(live_session_base.Files(world.home, ref).lock)
    live_wait.take_lock(lock, KEY)
    try:
        journal, call = Journal(world.home, ref, lock), live_wait.Call(work, "a read")
        line = {"at": "2026-01-01T00:00:00Z", "session": "l_00000001", "event": "waiting"}
        live_wait._Lent(journal, call).append(line)
        call.leave()
        with pytest.raises(asyncio.CancelledError):
            live_wait._Lent(journal, call).append(line)
        assert len(journal.read()) == 1
    finally:
        lock.release()


def _dies_at_the_third(home: str) -> None:
    """A session whose process is killed while the venue holds the third order of five."""
    venue_double.serve_all()
    world = World(Path(home))
    live.run_live = many(5)
    real = world.handler

    def handler(request: httpx.Request) -> httpx.Response:
        answer = real(request)
        if len(world.sends()) == 3:
            kept = (world.mock.orders, world.mock.requests, world.bars, world.clock())
            (world.home / "venue").write_bytes(pickle.dumps(kept))
            os.kill(os.getpid(), signal.SIGKILL)
        return answer

    world.handler = handler  # type: ignore[method-assign]
    world.play("02:00")


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_a_session_killed_after_three_of_five_orders_comes_back_and_sends_no_fourth(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    want(world)
    child = multiprocessing.get_context("spawn").Process(
        target=_dies_at_the_third, args=(str(world.home),)
    )
    child.start()
    child.join(60)
    assert child.exitcode == -signal.SIGKILL
    before = world.files.read()
    assert before is not None and before["bar"]["state"] == "deciding"
    kept = pickle.loads((world.home / "venue").read_bytes())  # noqa: S301 - this test wrote it
    world.mock.orders, world.mock.requests, world.bars, world.now = kept
    monkeypatch.setattr(live, "run_live", many(5))
    ended = world.play("01:30", comeback=True)
    first = ids(world, at("00:00"), range(1, 4))
    assert world.sends() == first + ids(world, at("01:00"), range(1, 6))
    assert ended["session"] == before["session"] and ended["back"]["count"] == 1
    assert ended["started_at"] == before["started_at"]
    assert world.told()[:3] == [("back", "RESTART"), ("waiting", "SETTLING"), ("back", "SETTLING")]
    # Again: the same bars, and nothing of them is sent again.
    assert world.play("01:50", comeback=True)["back"]["count"] == 2
    assert len(world.sends()) == 8


def want(world: World, **changes: Any) -> Want:
    """The standing request that ``live start`` writes."""
    made = Want(world.home, live_session.AccountRef.parse(KEY), clock=world.clock)
    options = world.options(poll=60.0, **changes)
    made.ask_running(
        options, live_session.make_plan(world.settings, KEY, options, world.clock()), "bot:father"
    )
    return made


def test_a_comeback_runs_the_stored_plan_and_nothing_of_the_caller(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []
    real = live.run_live

    async def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return await real(*args, **kwargs)

    monkeypatch.setattr(live, "run_live", spy)
    want(world, max_order_value=5000.0, max_orders_per_bar=3)
    world.paper(120, id="p_00000002", params='{"weight": 0.4}')  # a newer paper session
    world.files.stop.write_bytes(b"stop\n")  # of an earlier session
    world.play("00:30", comeback=True, max_order_value=None, alpha="other", poll=1.0)
    assert (world.files.read() or {})["stop"]["code"] == "LIVE_SESSION_STOPPED" and len(seen) == 1
    assert (seen[0]["params"], seen[0]["alpha"]) == ({"weight": 0.2}, "steady")
    assert (seen[0]["max_order_value"], seen[0]["max_orders_per_bar"]) == (5000.0, 3)


def no_file(world: World) -> None:
    Want(world.home, live_session.AccountRef.parse(KEY)).path.unlink()


def a_damaged_file(world: World) -> None:
    Want(world.home, live_session.AccountRef.parse(KEY)).path.write_bytes(b"{")


def a_stop(world: World) -> None:
    Want(world.home, live_session.AccountRef.parse(KEY), clock=world.clock).ask_stopped(1, "user")
    world.files.stop.write_bytes(b"stop\n")


def no_caps(world: World) -> None:
    world.store.save(replace(world.document(), max_order_value=None))


def a_halt(world: World) -> None:
    world.service(lambda: True).halt(KEY, "not now")


def a_live_one(world: World) -> None:
    world.store.save(replace(world.document(), environment=Environment.LIVE, live_enabled=True))


def no_account(world: World) -> None:
    world.store.delete(*KEY.split(":"))


def no_paper(world: World) -> None:
    world.paper(3)


def no_dataset(world: World) -> None:
    (world.settings.data_dir / "feed.parquet").unlink()


def a_damaged_state(world: World) -> None:
    world.files.state.write_bytes(b"[]")


@pytest.mark.parametrize(
    ("change", "code", "told"),
    [
        (no_file, "LIVE_SESSION_STOPPED", False),
        (a_stop, "LIVE_SESSION_STOPPED", False),
        (a_damaged_file, "LIVE_SESSION_STATE", True),
        (no_caps, None, True),
        (a_halt, "LIVE_SESSION_HALTED", True),
        (a_live_one, "LIVE_SESSION_DEMO_ONLY", True),
        (no_account, "LIVE_SESSION_STATE", True),
        (no_paper, "LIVE_SESSION_NO_EVIDENCE", True),
        (no_dataset, None, True),
        (a_damaged_state, "LIVE_SESSION_STATE", True),
    ],
    ids=lambda value: getattr(value, "__name__", ""),
)
def test_a_comeback_is_refused_when_something_changed(
    world: World, change: Any, code: str | None, told: bool
) -> None:
    want(world)
    change(world)
    kept = world.files.state.read_bytes() if world.files.state.exists() else None
    with pytest.raises(Exception) as caught:  # noqa: PT011 - each case names its code
        world.play("02:00", comeback=True)
    assert getattr(caught.value, "code", None) == code or code is None
    assert [change.kind for change in world.changes] == (["stopped"] if told else [])
    assert world.reached == []
    assert (world.files.state.read_bytes() if world.files.state.exists() else None) == kept
    assert FileLock(world.files.lock).try_acquire()


def test_a_comeback_is_refused_when_the_account_runs_something_else(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request holds one version of a strategy; the account was given another one since."""
    want(world)
    other = live_session_base.Plan(dataset="feed", evidence="100 decided bars", strategy="core@2")
    monkeypatch.setattr(live_session, "make_plan", lambda *args: other)
    with pytest.raises(ConfigError, match="does not run what its session was started with"):
        world.play("02:00", comeback=True)
    assert world.reached == [] and [change.kind for change in world.changes] == ["stopped"]


def test_a_comeback_reads_the_request_after_it_took_the_lock_and_removed_the_stop(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop that comes between two of its steps wins, whichever step it is."""
    made = want(world)
    world.files.stop.write_bytes(b"stop\n")
    real = Want.read
    seen: list[tuple[bool, bool]] = []

    def read(self: Want) -> Any:
        seen.append((world.files.locked(), world.files.stop_asked()))
        return real(self)

    monkeypatch.setattr(Want, "read", read)
    world.play("00:30", comeback=True)
    assert seen[0] == (True, False) and len(world.sends()) == 1
    lock = FileLock(world.files.lock)
    assert lock.try_acquire()
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run(comeback=True)
    assert caught.value.code == "LIVE_SESSION_RUNNING"
    lock.release()
    made.ask_stopped(1, "user")
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run(comeback=True)
    assert caught.value.code == "LIVE_SESSION_STOPPED" and len(world.sends()) == 1


@pytest.mark.parametrize("fails", ["raises", "exits", "hangs"])
def test_a_callback_that_fails_never_touches_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    called: list[str] = []
    free = threading.Event()

    def on_change(change: Any) -> None:
        called.append(change.kind)
        if fails == "hangs":
            free.wait(20)
        raise SystemExit if fails == "exits" else RuntimeError("secret-word")

    if fails == "hangs":
        monkeypatch.setattr(live_wait, "_TELL_SECONDS", 0.2)
    monkeypatch.setattr(world, "changes", type("L", (), {"append": staticmethod(on_change)}))
    world.on_request = down(world)
    back = [("00:25", lambda: setattr(world, "on_request", lambda request: None))]
    ended = world.play("01:30", back)
    assert called == (["waiting"] if fails == "hangs" else ["waiting", "back", "stopped"])
    free.set()
    assert ended["counts"]["decided"] == 2 and len(world.sends()) == 2


def test_a_halt_during_a_wait_ends_the_session(world: World) -> None:
    world.on_request = down(world)
    ended = world.play("05:00", [("01:30", lambda: a_halt(world))])
    assert ended["stop"]["code"] == "LIVE_SESSION_HALTED" and world.sends() == []
    assert live_session._parse(ended["stopped_at"]) < at("01:32")


def test_a_refused_sign_in_waits_for_a_newer_one(world: World) -> None:
    """The venue refuses the key: nothing is asked again until the account was signed in anew."""
    real = world.handler
    refusing = {"now": True}

    def handler(request: httpx.Request) -> httpx.Response:
        answer = real(request)
        if refusing["now"] and "/account" in request.url.path:
            return httpx.Response(401, json={"code": -2015, "msg": "Invalid API-key"})
        return answer

    world.handler = handler  # type: ignore[method-assign]
    asked: list[int] = []

    def sign_in() -> None:
        asked.append(len(world.reached))
        refusing["now"] = False
        document = world.document()
        world.store.save(replace(document, authenticated_at=world.clock()))

    story = [("00:20", lambda: asked.append(len(world.reached))), ("03:30", sign_in)]
    ended = world.play("04:30", story)
    assert asked[0] == asked[1] and world.told()[0] == ("waiting", "SIGN_IN")
    assert world.hours() == [4] and ended["counts"]["decided"] == 1


class LateAnswer:
    """The venue holds its first answer at ``path``: the session gives that question up after its
    deadline and pauses. With ``meanwhile`` that happens first, and the session looks once more.
    Then the answer comes, with this ``status``. The venue accepts every later request."""

    def __init__(self, world: World, status: int, *, path: str = "/account",
                 meanwhile: Callable[[], object] | None = None) -> None:  # fmt: skip
        self.world, self.status, self.path, self.meanwhile = world, status, path, meanwhile
        self.real, self.pause = world.handler, world.sleep
        self.gate: tuple[asyncio.AbstractEventLoop, asyncio.Event] | None = None
        #: How many requests had come when the answer came, and whether nobody listened any more.
        self.requests: int | None = None
        self.cut = False
        world.handler, world.sleep = self.handler, self.sleep  # type: ignore[method-assign, assignment]

    async def handler(self, request: httpx.Request) -> httpx.Response:
        answer = self.real(request)
        if self.gate is not None or not request.url.path.startswith(self.path):
            return answer
        gate = asyncio.Event()
        self.gate = asyncio.get_running_loop(), gate
        self.world._to(self.world.clock() + timedelta(seconds=600))  # longer than any deadline here
        try:
            await gate.wait()
        except asyncio.CancelledError:
            self.cut = True
            raise
        body = {"code": -2015, "msg": "Invalid API-key"}
        return answer if self.status == 200 else httpx.Response(self.status, json=body)

    def sleep(self, seconds: float) -> None:
        self.pause(seconds)
        if self.gate is None or self.requests is not None:
            return
        if self.meanwhile is not None:
            self.meanwhile()
            self.meanwhile = None
        else:
            self.requests = len(self.world.reached)
            loop, gate = self.gate
            with contextlib.suppress(RuntimeError):  # the loop is closed: the request was cut off
                loop.call_soon_threadsafe(gate.set)
            self.ended()

    def ended(self) -> None:
        """Wait for the end of the call."""
        for thread in threading.enumerate():
            if thread.name == "live-read":
                thread.join(30)
                assert not thread.is_alive()


def signed_in_anew(world: World) -> None:
    world.store.save(replace(world.document(), authenticated_at=world.clock()))


def test_a_refusal_that_comes_late_waits_for_a_new_sign_in_and_sends_nothing(world: World) -> None:
    """The venue would accept the same sign-in again. The session asks and sends nothing until the
    account was signed in anew."""
    late = LateAnswer(world, 401)
    seen: list[tuple[int, int]] = []

    def sign_in() -> None:
        seen.append((len(world.reached), len(world.sends())))
        signed_in_anew(world)

    ended = world.play("04:30", [("03:30", sign_in)])
    assert seen == [(late.requests, 0)] and not late.cut
    assert world.told() == [
        ("waiting", "VENUE"),
        ("waiting", "SIGN_IN"),
        ("back", "SIGN_IN"),
        ("stopped", "LIVE_SESSION_STOPPED"),
    ]
    assert world.hours() == [4] and ended["counts"]["decided"] == 1


def test_a_new_sign_in_ends_the_request_of_the_one_before(world: World) -> None:
    """The person signed in anew before the refusal came: it would be one of the earlier sign-in, so
    nobody listens to it any more, and the session goes on with the new one."""
    late = LateAnswer(world, 401, meanwhile=lambda: signed_in_anew(world))
    ended = world.play("01:30")
    assert late.cut and ("waiting", "SIGN_IN") not in world.told()
    assert world.document().authenticated_at is not None
    assert world.hours() == [0, 1] and ended["counts"]["decided"] == 2


@pytest.mark.parametrize("status", [200, 503])
def test_every_other_answer_that_comes_late_is_dropped(world: World, status: int) -> None:
    """The venue counts as away, as without an answer: the account is read again, and each bar is
    decided once."""
    late = LateAnswer(world, status)
    ended = world.play("01:30")
    assert late.requests == 1 and world.reached[:2] == ["GET /account"] * 2
    assert world.told() == [
        ("waiting", "VENUE"),
        ("back", "VENUE"),
        ("stopped", "LIVE_SESSION_STOPPED"),
    ]
    assert world.hours() == [0, 1] and ended["counts"]["decided"] == 2


@pytest.mark.parametrize("why", ["stop", "halt", "lock"])
def test_the_request_that_was_given_up_ends_with_its_session(
    world: World, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """A stop, a halt and a lost lock cut it off at once: the session ends without its answer, and
    nothing is sent."""
    locks: list[FileLock] = []
    take = live_wait.take_lock

    def taken(lock: FileLock, key: str) -> None:
        take(lock, key)
        locks.append(lock)

    monkeypatch.setattr(live_session, "take_lock", taken)
    ends: dict[str, Callable[[], object]] = {
        "stop": lambda: setattr(world, "gone", True),
        "halt": lambda: a_halt(world),
        "lock": lambda: locks[0].release(),
    }
    late = LateAnswer(world, 401, meanwhile=ends[why])
    if why == "lock":  # the session sees it when it writes its journal, as before
        with pytest.raises(RuntimeError, match="runner lock"):
            world.play("03:30")
    else:
        code = {"stop": "LIVE_SESSION_STOPPED", "halt": "LIVE_SESSION_HALTED"}[why]
        assert world.play("03:30")["stop"]["code"] == code
        assert late.requests is None and world.reached == ["GET /account"]
    late.ended()
    assert late.cut and world.sends() == [] and ("waiting", "SIGN_IN") not in world.told()


def test_which_late_answers_refuse_the_sign_in() -> None:
    """The errors that wait for a sign-in in the table of LIV-R8, also as the answer of a cancel; an
    answer of any other kind does not."""
    refusals = [AuthRequired(), AuthFailed("refused"), ChallengeExpired("over")]
    others = [VenueUnavailable("away"), OrderRejected("no"), asyncio.CancelledError(), {}, None, []]
    for error in refusals:
        assert live_wait.refuses(error) and live_wait.refuses((error, False))
    for answer in others:
        assert not live_wait.refuses(answer) and not live_wait.refuses((answer, True))


def test_a_late_refusal_is_the_last_answer_of_its_call(world: World) -> None:
    """Two orders have no result. The question about the first one is refused late: the second one is
    not asked for before the account was signed in anew."""
    first = an_open_order(world)
    ref = live_session.AccountRef.parse(KEY)
    second = live.client_order_id(ref, T0, "BTCUSDT", 2)
    line = OrderRequest(second, "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("1"))
    world.service(lambda: False).send_journal(KEY).reserve(
        second, world.clock(), Decimal("1"), line.to_dict()
    )
    late = LateAnswer(world, 401, path="/order")
    seen: list[int] = []

    def sign_in() -> None:
        seen.append(len(world.reached))
        signed_in_anew(world)

    world.play("03:50", [("02:30", sign_in)])
    assert seen == [late.requests] and not late.cut
    settled = Journal(world.home, ref).settled()
    assert set(settled) == {first, second}
    assert {line["result"] for line in settled.values()} == {"not_at_venue"}
    assert world.hours() == [3]


def an_open_order(world: World) -> str:
    """An order of the session that left without an answer, as the files hold it."""
    order_id = live.client_order_id(live_session.AccountRef.parse(KEY), T0, "BTCUSDT", 1)
    order = OrderRequest(order_id, "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("1"))
    world.service(lambda: False).send_journal(KEY).reserve(
        order_id, world.clock(), Decimal("1"), order.to_dict()
    )
    return order_id


STARTED = ("live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value", "1000000",
           "--orders-checked")  # fmt: skip


@pytest.mark.skipif(sys.platform == "win32", reason="a pseudo-terminal")
def test_a_person_at_a_terminal_settles_the_orders_and_nobody_else(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real ``vth`` and a real session process. No bar closes, so no venue is asked."""
    wire = tmp_path / "wire.txt"
    path = venue_double.write_site(tmp_path / "site", tmp_path / "book", wire, "binance-demo")
    monkeypatch.setenv("PYTHONPATH", path)
    order_id = an_open_order(world)
    journal = Journal(world.home, live_session.AccountRef.parse(KEY))
    script = [VTH, *STARTED, "--json"]
    child = [sys.executable, "-c", TERMINAL, sys.executable, "-c", CHILD, VTH, *STARTED, "--json"]
    bot = [sys.executable, "-c", TERMINAL, VTH, *STARTED, "--json"]
    for command, extra in ((script, {}), (child, {}), (bot, {"VT_BOT_ID": "father"})):
        done = subprocess.run(
            command, capture_output=True, text=True, env=_env(world.home, **extra), timeout=60,
            start_new_session=True, stdin=subprocess.DEVNULL,
        )  # fmt: skip
        assert done.returncode == 1, done.stdout + done.stderr
        error = json.loads(done.stdout)["error"]
        assert error["code"] == "BOT_FORBIDDEN", error
        assert journal.read() == [] and not world.files.state.exists()
    done = _local(world.home, *STARTED)
    try:
        assert done.returncode == 0, done.stdout + done.stderr
        said = json.loads(done.stdout)
        assert said["data"]["state"] == "running"
        assert f"settled by your word: {order_id}" in json.dumps(said)
        world.until(lambda: len(journal.read()) >= 2)  # the process writes it once it runs
        assert [(line["event"], line.get("result")) for line in journal.read()][:2] == [
            ("settled", "by_person"),
            ("started", None),
        ]
        # A session that runs is not touched, by a person either.
        again = _local(world.home, *STARTED)
        assert json.loads(again.stdout)["error"]["code"] == "LIVE_SESSION_RUNNING"
    finally:
        stopped = _local(world.home, "live", "stop", KEY)
    assert json.loads(stopped.stdout)["data"]["state"] == "stopped"
    assert not wire.exists()


def test_the_word_of_a_person_counts_for_a_demo_account_only(world: World) -> None:
    a_live_one(world)
    with pytest.raises(live_session.SessionRefused) as caught:
        live_wait.orders_checked(world.settings, KEY, world.service, clock=world.clock)
    assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"
    assert Journal(world.home, live_session.AccountRef.parse(KEY)).read() == []


def test_a_halt_between_the_send_journal_and_the_wire_stops_the_order(world: World) -> None:
    """The service has looked at the halt file and written the id; the last look sees the halt."""
    service = world.service

    def halts(abandoned: Callable[[], bool], **kwargs: Any) -> ConnectorService:
        def look() -> bool:
            desk = service(lambda: True)
            if desk.send_journal(KEY).read() and not desk.halted(KEY):
                a_halt(world)
            return abandoned()

        return service(look, **kwargs)

    world.service = halts  # type: ignore[method-assign]
    ended = world.play("01:30")
    assert ended["stop"]["code"] == "LIVE_SESSION_HALTED" and world.sends() == []
    assert len(service(lambda: True).send_journal(KEY).read()) == 1


def test_orders_checked_needs_the_limits_of_a_start_first(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli.commands import bot_commands

    an_open_order(world)
    vth = the_command_line(world, monkeypatch)
    monkeypatch.setattr(bot_commands, "typed_here", lambda *words: True)
    done = vth("live", "start", KEY, "-a", "steady", "-d", "feed", "--orders-checked", "--json")
    assert done.exit_code == 1 and "--max-order-value" in done.stdout
    assert Journal(world.home, live_session.AccountRef.parse(KEY)).read() == []


# -- the start -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row",
    [
        {"feed": "dataset:feed"},
        {"feed": "dataset:other:follow"},
        {"alpha": "other"},
        {"strategy": "core"},
    ],
    ids=str,
)
def test_paper_evidence_of_something_else_does_not_count(tmp_path: Path, row: Any) -> None:
    world = World(tmp_path / "home")
    world.paper(500, **row)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE" and world.reached == []


@pytest.mark.parametrize("bars", [0, 99])
def test_a_start_needs_a_hundred_decided_paper_bars(tmp_path: Path, bars: int) -> None:
    world = World(tmp_path / "home")
    world.paper(bars)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"
    assert f"{bars} of 100" in str(caught.value) and not world.files.state.exists()


def _paper_problem(world: World, problem: str) -> sqlite3.Connection | None:
    """The paper database cannot be read; the connection that holds it, if one does."""
    path = paper.default_db(world.settings)
    if problem == "damaged":
        path.write_bytes(b"this is no database, and it is longer than the header of one " * 40)
        return None
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    return holder


@pytest.fixture
def short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """A locked database is given up after 50 ms, not after 5 s."""
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0.05}))


@pytest.mark.usefixtures("short_waits")
@pytest.mark.parametrize(
    ("problem", "words"),
    [("locked", "is locked by another program"), ("damaged", "is damaged or unreadable")],
)
def test_a_paper_database_that_cannot_be_read_is_not_zero_bars(
    world: World, problem: str, words: str
) -> None:
    holder = _paper_problem(world, problem)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    if holder is not None:
        holder.close()
    said = str(caught.value)
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"
    assert "could not be read" in said and words in said
    assert "Nothing was started. Try again." in said
    assert "0 of 100" not in said and "decided bars" not in said and str(world.home) not in said
    assert world.reached == [] and not world.files.state.exists()


@pytest.mark.usefixtures("short_waits")
@pytest.mark.parametrize("bars", [100, 99])
def test_a_locked_paper_database_beside_a_good_one(world: World, bars: int) -> None:
    """Enough bars in the other one start the session as before; too few of them do not."""
    path = paper.default_db(world.settings)
    world.paper(bars)
    shutil.copy(path, path.with_name(f"{path.stem}.1.old"))
    holder = _paper_problem(world, "locked")
    assert holder is not None
    with closing(holder):
        if bars == 100:
            world.start()
            assert world.status()["state"] == "running"
            assert "100 decided bars" in world.status()["evidence"]
            return
        with pytest.raises(live_session.SessionRefused, match="could not be read"):
            world.run()


def test_a_paper_database_of_an_older_vth_still_counts_as_no_evidence(world: World) -> None:
    path = paper.default_db(world.settings)
    path.unlink()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE other (x)")
    with pytest.raises(live_session.SessionRefused, match="0 of 100 decided bars"):
        world.run()


@pytest.mark.usefixtures("short_waits")
def test_a_version_whose_paper_database_is_locked_is_not_short_of_bars(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = {"strategy": "core", "version": 1, "effective_from": "2025-01-01T00:00:00Z"}
    monkeypatch.setattr(
        strategy_db, "assigned", lambda conn, key, at: {"active": active, "rows": [active]}
    )
    monkeypatch.setattr(evidence, "paper_stage", lambda *a: (False, "Paper stage: 0 of 100."))
    options = world.options(alpha=None, dataset=None)
    holder = _paper_problem(world, "locked")
    assert holder is not None
    with closing(holder), pytest.raises(live_session.SessionRefused) as caught:
        live_session.make_plan(world.settings, KEY, options, world.clock())
    assert "the paper stage of core@1 could not be read" in str(caught.value)
    assert "0 of 100" not in str(caught.value)


@pytest.mark.parametrize("passed", [True, False])
def test_an_account_with_a_version_uses_the_paper_gate_of_the_assignment(
    world: World, monkeypatch: pytest.MonkeyPatch, passed: bool
) -> None:
    active = {"strategy": "core", "version": 1, "effective_from": "2025-01-01T00:00:00Z"}
    monkeypatch.setattr(
        strategy_db, "assigned", lambda conn, key, at: {"active": active, "rows": [active]}
    )
    monkeypatch.setattr(strategy_db, "version", lambda *a: {"pins": {"data": {"dataset": "feed"}}})
    monkeypatch.setattr(evidence, "paper_stage", lambda *a: (passed, "Paper stage: words."))
    now = world.clock()
    with pytest.raises(ConfigError, match="pins its data"):
        live_session.make_plan(world.settings, KEY, world.options(), now)
    options = world.options(alpha=None, dataset=None)
    if passed:
        plan = live_session.make_plan(world.settings, KEY, options, now)
        assert (plan.strategy, plan.dataset, plan.alpha) == ("core@1", "feed", "")
    else:
        with pytest.raises(live_session.SessionRefused) as caught:
            live_session.make_plan(world.settings, KEY, options, now)
        assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"


@pytest.mark.parametrize(
    "changes",
    [
        {"max_order_value": None},
        {"max_order_value": 0.0},
        {"max_order_value": float("nan")},
        {"max_order_value": float("inf")},
        {"max_orders_per_bar": 0},
        {"poll": 0.0},
        {"poll": float("nan")},
        {"alpha": None, "dataset": None},
        {"dataset": None},
    ],
    ids=str,
)
def test_a_start_with_a_bad_option_is_refused(world: World, changes: Any) -> None:
    with pytest.raises(ConfigError):
        world.run(**changes)
    assert world.reached == [] and not world.files.state.exists()


def test_a_start_on_a_halted_account_is_refused(world: World) -> None:
    world.service(lambda: True).halt(KEY, "not now")
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_HALTED"


@pytest.mark.parametrize(
    "text", [b"", b"{", b"[]", b"null", b'{"v": 1}', b'{"v": 2, "state": "running"}']
)
def test_a_state_that_cannot_be_read_refuses(world: World, text: bytes) -> None:
    world.files.state.write_bytes(text)
    for call in (world.run, world.status):
        with pytest.raises(live_session.SessionRefused) as caught:
            call()
        assert caught.value.code == "LIVE_SESSION_STATE"
    assert world.reached == [] and world.files.state.read_bytes() == text


def test_a_state_that_cannot_be_written_ends_the_session_before_the_bar(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.start()

    def full(path: Path, data: bytes) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(live_session_base, "atomic_write", full)
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.sends() == []
    assert world.status()["needs_restart"] is True


def test_a_stop_request_that_cannot_be_read_counts_as_a_stop(world: World) -> None:
    def denied(path: Any) -> Any:
        raise PermissionError(13, "denied")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "lstat", denied)
        assert world.files.stop_asked() is True
    assert world.files.stop_asked() is False


def test_status_and_stop_without_a_session(world: World) -> None:
    assert world.status()["state"] == "none"
    assert world.stop()["state"] == "none" and not world.files.stop.exists()


def test_a_stop_of_an_earlier_session_does_not_stop_the_next(world: World) -> None:
    world.start()
    world.stop()
    world.end()
    world.start()
    world.settle(world.bar())
    assert len(world.sends()) == 1 and world.status()["state"] == "running"


def test_a_stop_during_the_start_is_kept(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """``live stop`` comes while the start still reads the evidence."""
    real = live_session.make_plan

    def slow(*args: Any) -> Any:
        assert world.status()["state"] == "starting"
        live_session.stop(world.settings, KEY, wait=0, clock=world.clock)
        return real(*args)

    monkeypatch.setattr(live_session, "make_plan", slow)
    world.start()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_STOPPED"


# -- a version on paper or live (section 14.13) ----------------------------------------------------


@pytest.fixture
def versioned(world: World, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """The alpha ``steady`` saved as ``core@1``, with its evidence; the call puts it on the account
    from the bar ``hour`` on. A mode or symbols are stored as ``strategies assign`` stores them."""
    with strategy_db.connect(world.settings) as conn:
        held = alpha_sources.record(conn, ALPHA, "steady", "save", T0)
    member = {"alpha": "steady", "source_hash": held, "params": {"weight": 0.2}, "weight": 1.0,
              "first_saved": strategy_db.stamp(T0)}  # fmt: skip
    pins = {
        "members": [member], "operators": [], "backtest": {}, "risk": {}, "warnings": [],
        "data": {"dataset": "feed", "interval": "60m"},
        "profile": {"id": "binance_spot",
                    "content": get_profile(world.settings, "binance_spot").to_dict()},
        "metrics": {"out_of_sample": {}, "in_sample": {}, "equal_weight": {}},
    }  # fmt: skip
    with strategy_db.connect(world.settings) as conn:
        strategy_db.add_version(conn, "core", "fit1", None, pins, "", "t:t", strategy_db.stamp(T0))
    monkeypatch.setattr(evidence, "reproducible", lambda *args: (True, "reproduced."))
    monkeypatch.setattr(evidence, "paper_stage", lambda *args: (True, "Paper stage: passed."))

    def put(hour: int, mode: str | None = None, symbols: list[str] | None = None) -> None:
        with strategy_db.connect(world.settings) as conn:
            strategy_db.add_assignment(
                conn, KEY, "assign", ("core", 1), strategy_db.stamp(T0 + HOUR * hour), "ap_t", [],
                "t:t", strategy_db.stamp(T0), run_mode=mode, symbols=symbols,
            )  # fmt: skip

    return put


OF_THE_SLOT = {"alpha": None, "dataset": None}


def test_a_session_on_paper_decides_every_bar_and_sends_nothing(
    world: World, versioned: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """It needs no paper stage, and its bars are decisions without an order."""
    monkeypatch.setattr(evidence, "paper_stage", lambda *args: (False, "Paper stage: 0 of 100."))
    versioned(-9, "paper")

    ended = world.play("03:30", **OF_THE_SLOT)

    assert ended["evidence"] == "Paper: no order is sent. reproduced."
    assert ended["counts"] == {"decided": 4, "skipped": 0, "failed": 0, "orders": 0, "errors": 0}
    assert world.sends() == [] and not any(row.startswith("POST") for row in world.reached)
    with strategy_db.connect(world.settings) as conn:
        assert len(strategy_db.decisions_of(conn, KEY, ("core", 1), dry_run=True)) == 4
        assert strategy_db.decisions_of(conn, KEY, ("core", 1), dry_run=False) == []


def test_a_session_on_paper_needs_a_reproduced_version(
    world: World, versioned: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evidence, "reproducible", lambda *args: (False, "never reproduced."))
    versioned(-9, "paper")

    with pytest.raises(ConnectorError, match=r"never reproduced\. Nothing was started\.") as caught:
        world.play("01:30", **OF_THE_SLOT)
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"


@pytest.mark.parametrize(
    ("before", "after"),
    [("paper", ("live",)), ("live", ("paper",)), (None, ("live", ["BTCUSDT"]))],
    ids=["paper to live", "live to paper", "another symbol"],
)
def test_a_change_with_a_session_running_ends_it_at_its_bar(
    world: World, versioned: Callable[..., None], before: str | None, after: tuple[Any, ...]
) -> None:
    versioned(-9, before)

    ended = world.play("04:30", [("01:30", lambda: versioned(2, *after))], **OF_THE_SLOT)

    assert ended["stop"]["code"] == "LIVE_SESSION_ERROR"
    assert ended["stop"]["message"].endswith(
        f"account '{KEY}' does not run what its session was started with any more. Start it again."
    )
    assert world.hours() == ([] if before == "paper" else [0, 1])
    with strategy_db.connect(world.settings) as conn:
        rows = conn.execute("SELECT bar FROM strategy_decisions ORDER BY bar").fetchall()
    assert [row["bar"] for row in rows] == ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"]


def test_a_mode_that_says_the_same_does_not_end_a_session(
    world: World, versioned: Callable[..., None]
) -> None:
    versioned(-9)

    ended = world.play("03:30", [("01:30", lambda: versioned(2, "live"))], **OF_THE_SLOT)

    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED" and world.hours() == [0, 1, 2, 3]


# -- the commands ----------------------------------------------------------------------------------


def the_command_line(world: World, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """``vth`` on the home of ``world``, with nothing injected but the socket and the clock."""
    from vector_trading.connectors import service as service_module

    monkeypatch.setenv("VT_HOME", str(world.home))
    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda *a, **k: httpx.MockTransport(world.handler)
    )
    for name in (service_module, live, live_session, live_session_base):
        monkeypatch.setattr(name, "utc_now", world.clock)
    for module in (live_session, live_process):
        for fn in (module.start, module.stop):
            monkeypatch.setitem(fn.__kwdefaults__, "clock", world.clock)
    for fn in (live_session.status, live_process.foreground):
        monkeypatch.setitem(fn.__kwdefaults__, "clock", world.clock)
    monkeypatch.setitem(ConnectorService.__init__.__kwdefaults__, "clock", world.clock)

    return lambda *args: CliRunner().invoke(cli_app, [*args, "--home", str(world.home)])


def test_live_start_on_dnse_decides_and_sends(
    desk: tuple[World, venue_double.Exchange], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``live start`` and ``live status`` on the sandbox, which has no list of instruments and no market
    data. While an earlier order is open the status says why nothing trades."""
    world, mock = desk
    pbt = the_command_line(world, monkeypatch)
    found: list[Any] = []
    args = ("live", "start", world.key, "-a", "steps", "-d", "feed", "--max-order-value",
            "50000000", "--poll", "0.01", "--foreground", "--json")  # fmt: skip
    runner = threading.Thread(target=lambda: found.append(pbt(*args)), daemon=True)
    runner.start()

    def shown(state: str) -> dict[str, Any]:
        world.until(lambda: bool(found) or (world.status()["bar"] or {}).get("state") == state)
        assert not found, found[0].output
        return dict(json.loads(pbt("live", "status", world.key, "--json").stdout)["data"])

    world.until(lambda: world.files.state.exists() or bool(found))
    world.bar()
    data = shown("done")
    assert (data["state"], data["counts"]["orders"], len(mock.writes)) == ("running", 1, 1)
    mock.inject(lambda request: httpx.Response(200, json=mock.row("1001")), "DELETE")
    world.bar()
    data = shown("skipped")
    assert (data["state"], data["bar"]["reason"]) == ("running", "an earlier order is still open")
    assert "an earlier order is still open" in pbt("live", "status", world.key).stdout
    live_session.stop(world.settings, world.key, clock=world.clock)
    runner.join(30)
    assert found and found[0].exit_code == 0, found
    assert [seen.method for seen in mock.writes] == ["POST", "DELETE"]


def test_live_run_on_the_same_account_sends_no_limit_order(
    desk: tuple[World, venue_double.Exchange], monkeypatch: pytest.MonkeyPatch
) -> None:
    """LIV-R23: ``live run`` answers as before on a venue without MARKET orders: it needs the list."""
    world, mock = desk
    world.bar()
    pbt = the_command_line(world, monkeypatch)
    args = ("live", "run", "--connector", world.key, "-a", "steps", "-d", "feed", "--profile", "lots",
            "--max-order-value", "50000000", "--json")  # fmt: skip
    for how in ((), ("--live",)):
        out = pbt(*args, *how)
        error = json.loads(out.stdout)["error"]
        assert (error["code"], out.exit_code) == ("CONNECTOR_CONFIG", 1), out.stdout
        assert "has no list of instruments" in error["message"], out.stdout
    assert mock.writes == []


def test_the_help_of_live_start_says_which_dataset_is_needed() -> None:
    out = CliRunner().invoke(cli_app, ["live", "start", "--help"], env={"COLUMNS": "200"})
    assert "Needed with --alpha: the dataset its paper session followed." in out.stdout
    assert "own data recipe" not in out.stdout


def test_the_commands_on_a_demo_account(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """``live start --foreground --ndjson``, ``live status`` and the stop of a session."""
    pbt = the_command_line(world, monkeypatch)
    found: list[Any] = []
    args = ("live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value", "1000000",
            "--poll", "0.01", "--foreground", "--ndjson")  # fmt: skip
    runner = threading.Thread(target=lambda: found.append(pbt(*args)), daemon=True)
    runner.start()
    world.until(lambda: world.files.state.exists())
    world.bar()
    world.until(lambda: len(world.sends()) == 1 or bool(found))
    world.until(lambda: world.status()["bar"]["state"] == "done" or bool(found))
    stopped = live_session.stop(world.settings, KEY)
    runner.join(30)
    (out,) = found
    assert out.exit_code == 0, out.output
    lines = [json.loads(line) for line in out.stdout.splitlines()]
    names = [line["event"] for line in lines]
    assert names == ["start", "session", "bar", "bar", "stopped", "result"]
    assert lines[-1]["data"]["stop"] == stopped["stop"]
    shown = pbt("live", "status", KEY, "--json")
    assert json.loads(shown.stdout)["schema"] == "vt.live.session.v1"
    assert json.loads(shown.stdout)["data"]["state"] == "stopped"
    words = pbt("live", "status", KEY)
    assert "stopped" in words.stdout and "LIVE_SESSION_STOPPED" in words.stdout
    kept = out.stdout + words.stdout + world.files.state.read_text()
    for secret in venue_double.CREDENTIALS.values():
        assert secret not in kept


def test_live_status_prints_the_keys_of_a_session_that_runs_around_the_clock(
    pbt: Callable[..., Any], home: Path
) -> None:
    """Without a session, with the state of the release before, and with a wait on disk."""
    empty = {"wanted": False, "wait": None, "back": {"count": 0, "last_at": None}}

    def shown() -> dict[str, Any]:
        out = pbt("live", "status", KEY, "--json")
        assert out.code == 0 and pbt("live", "status", KEY).code == 0
        data = out.json()["data"]
        assert set(data) == {
            *live_session_base.EMPTY, "account", "state", "needs_restart", "wanted", "at"
        }  # fmt: skip
        return dict(data)

    data = shown()
    assert data["state"] == "none" and {key: data[key] for key in empty} == empty
    files = live_session_base.Files(home, live_session.AccountRef.parse(KEY))
    state = {**live_session_base.EMPTY, "v": 1, "state": "stopped", "session": "l_00000001"}
    before = {key: value for key, value in state.items() if key not in empty}
    files.write(before)
    data = shown()
    assert data["state"] == "stopped" and {key: data[key] for key in empty} == empty
    wait = {"reason": "VENUE", "since": "2026-01-01T00:00:00Z", "next_try": None, "message": "m"}
    files.write({**state, "state": "running", "wait": wait, "back": {"count": 2, "last_at": None}})
    lock = FileLock(files.lock)
    assert lock.try_acquire()
    data = shown()
    lock.release()
    assert (data["state"], data["wait"], data["back"]["count"]) == ("waiting", wait, 2)
    data = shown()
    assert (data["state"], data["wait"], data["needs_restart"]) == ("stopped", None, True)


def test_live_status_says_in_plain_text_why_a_session_waits(
    pbt: Callable[..., Any], home: Path
) -> None:
    """The process is gone and no server runs: the line ``reason`` has the words of the wait."""
    want = Want(home, live_session.AccountRef.parse(KEY))
    options = live_session.Options(KEY, 1000.0, alpha="steady", dataset="feed")
    want.ask_running(options, live_session_base.Plan("feed", "100 bars", "steady"), "user")
    data = pbt("live", "status", KEY, "--json").json()["data"]
    words = " ".join(pbt("live", "status", KEY).stdout.split())
    assert "state waiting (needs a restart)" in words
    assert f"reason {data['wait']['message']}" in words and "code" not in words
    assert "or run: vth live start binance-demo:main --alpha steady" in words


def test_the_commands_refuse_an_account_that_is_not_a_demo_one(pbt: Callable[..., Any]) -> None:
    creds = json.dumps({"api_key": "key-0123456789", "api_secret": "placeholder-0123456789"})
    assert (
        pbt("connectors", "add", "fake", "--account", "main", "--env", "sandbox",
            "--fields-file", "-", "--json", input=creds).code
        == 0
    )  # fmt: skip
    out = pbt("live", "start", "fake:main", "--max-order-value", "1", "--json")
    assert out.code == 1 and out.json()["error"]["code"] == "LIVE_SESSION_DEMO_ONLY"


def test_every_bot_may_use_the_three_commands_and_no_phone_may() -> None:
    from vector_trading.services.bots import scopes as bots
    from vector_trading.services.remote import scopes as remote
    from vector_trading.services.remote.errors import CommandForbidden
    from vector_trading.services.remote.scopes_nodes import OPERATOR_COMMANDS

    start = ["live", "start", KEY, "--alpha", "a", "--dataset", "d", "--max-order-value", "10",
             "--max-orders-per-bar", "5", "--poll", "5", "--json"]  # fmt: skip
    bot = {"id": "analyst", "platform_access": "read"}
    for argv in (start, ["live", "status", KEY], ["live", "stop", KEY]):
        path = " ".join(argv[:2])
        for origin in ("local", "schedule"):
            assert bots.check_father(argv, origin) == path
            assert bots.check_bot(argv, bot, origin=origin) == path
        assert bots.check_head(argv, bot, "research", ()) == path
        assert path in remote.REFUSED and path not in OPERATOR_COMMANDS
        with pytest.raises(CommandForbidden):
            remote.parse(argv, remote.MOBILE)
    for check in (bots.check_father, lambda argv: bots.check_bot(argv, bot)):
        with pytest.raises(Exception, match="live run"):
            check(["live", "run", "--connector", KEY, "--live"])


@pytest.mark.parametrize("bot", ["father", "analyst"])
def test_no_bot_may_be_the_session_itself(
    world: World, monkeypatch: pytest.MonkeyPatch, bot: str
) -> None:
    pbt = the_command_line(world, monkeypatch)
    monkeypatch.setenv("VT_BOT_ID", bot)
    done = pbt("live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value", "10",
               "--foreground", "--json")  # fmt: skip
    assert done.exit_code == 1
    error = json.loads(done.output)["error"]
    assert error["code"] == "BOT_FORBIDDEN" and error["details"]["option"] == "--foreground"
    assert not world.files.state.exists() and world.reached == []


def test_a_reader_that_looks_at_the_lock_does_not_refuse_a_start(world: World) -> None:
    lock = FileLock(world.files.lock)
    assert lock.try_acquire()
    threading.Timer(0.3, lock.release).start()
    world.start()
    assert world.status()["state"] == "running"


# -- ``live run`` by an execution profile (Spec 44 section 15) -------------------------------------

#: Two slices that cross, five seconds apart, so a run ends within ten seconds.
SLICED = """\
schema: vt.exec.profile.v1
id: sliced
version: 1.0.0
title: Sliced
summary: Two slices that cross.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 10s
  pace: 5s
  latest_end: {after: 15s, before_close: none}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {first: cross, rest_for: none, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.5, value: none}, volume_share: none}
data: {max_quote_age: 2s}
"""
#: The options of ``live run`` on the world, as the function takes them.
ASKED = {"alpha": "steady", "dataset": "feed", "max_order_value": 1_000_000.0}


class Sliced:
    """``vth live run`` of the world's account, which follows ``local/sliced``, on a new bar. A
    pause of the run only moves the clock; then an order whose limit is reached fills, unless
    ``fills`` is off. What ``meanwhile`` holds runs in the next pause."""

    def __init__(self, world: World, patch: pytest.MonkeyPatch) -> None:
        store.publish(world.settings, store.LOCAL, SLICED.encode(), source={"kind": "file"})
        profile_choice.pick(world.settings, KEY, "local/sliced", world.clock())
        world.mock.settles = True
        world.bar()
        self.world, self.pbt = world, the_command_line(world, patch)
        self.fills = True
        self.meanwhile: Callable[[], None] | None = None
        patch.setitem(live_profile.live_run.__kwdefaults__, "sleep", self.pause)

    async def pause(self, seconds: float) -> None:
        self.world.ahead += timedelta(seconds=seconds)
        if (act := self.meanwhile) is not None:
            self.meanwhile = None
            act()
        for row in list(self.world.mock.orders.values()):
            if self.fills and row["status"] == "NEW" and self.world.mock.reached(row):
                self.world.mock.fill(row["id"])

    def run(self, *extra: str, text: bool = False) -> Any:
        args = ("live", "run", "--connector", KEY, "-a", "steady", "-d", "feed",
                "--max-order-value", "1000000")  # fmt: skip
        return self.pbt(*args, *(() if text else ("--json",)), *extra)

    def call(self) -> dict[str, Any]:
        """The same run without the command line around it."""
        return live_profile.live_run(
            self.world.settings,
            self.world.service,
            _core.CancelToken(),
            target=KEY,
            clock=self.world.clock,
            **ASKED,
        )


@pytest.fixture
def even_steps() -> Iterator[None]:
    """The algorithm of ``local/sliced`` is installed."""
    # Only pytest has this module on its path, not a process that a test starts.
    from exec_algos import EvenSteps, installed

    with installed(EvenSteps()):
        yield


def answer_of(done: Any) -> dict[str, Any]:
    return dict(json.loads(done.stdout))


@pytest.mark.usefixtures("even_steps")
def test_a_live_run_works_its_order_by_the_profile_to_the_end(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = Sliced(world, monkeypatch)

    done = sliced.run("--live")

    assert done.exit_code == 0, done.stdout
    data = answer_of(done)["data"]
    told = data["execution_profile"]
    assert (told["id"], told["version"], told["from"]) == ("local/sliced", "1.0.0", "account")
    bar = int(world.bars[-1].timestamp())
    assert [row["client_order_id"] for row in data["orders"]] == [
        f"binance-demo-main-{bar}-BTCUSDT-1-{n:04d}" for n in (0, 1)
    ]
    assert [(row["side"], row["type"], row["status"]) for row in data["orders"]] == [
        ("BUY", "LIMIT", "FILLED")
    ] * 2
    assert (data["errors"], data["rejected"]) == ([], [])
    (wanted,) = data["accepted"]
    sent = [Decimal(one["qty"]) for one in world.mock.orders.values()]
    assert sum(sent) == Decimal(wanted["qty"]) and max(sent) <= Decimal(wanted["qty"]) / 2
    assert [seen.method for seen in world.mock.writes] == ["POST", "POST"]
    assert world.mock.held == {"BTCUSDT": sum(sent)}


@pytest.mark.usefixtures("even_steps")
def test_live_status_says_what_a_live_run_does_while_it_works(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = Sliced(world, monkeypatch)
    reached, resume = threading.Event(), threading.Event()

    def hold() -> None:
        if len(world.mock.orders) < 2:  # the first slice is not read yet
            sliced.meanwhile = hold
            return
        reached.set()
        assert resume.wait(30)

    sliced.meanwhile = hold
    done: list[dict[str, Any]] = []
    run = threading.Thread(target=lambda: done.append(sliced.call()), daemon=True)
    run.start()
    assert reached.wait(30), done

    shown = answer_of(sliced.pbt("live", "status", KEY, "--json"))["data"]
    words = sliced.pbt("live", "status", KEY).stdout
    resume.set()
    run.join(30)

    first, second = (Decimal(one["qty"]) for one in world.mock.orders.values())
    assert (shown["state"], shown["needs_restart"]) == ("running", False)
    assert shown["execution_profile"]["id"] == "local/sliced"
    (row,) = shown["runs"]
    assert (row["symbol"], row["side"], row["waits"]) == ("BTCUSDT", "BUY", None)
    assert (Decimal(row["qty"]), Decimal(row["filled_qty"])) == (first + second, first)
    assert row["latest_end"] is not None
    for said in ("running", "local/sliced", "Runs", "BTCUSDT"):
        assert said in words, words
    after = live_session_base.status(world.settings, KEY, clock=world.clock)
    assert (after["state"], after["runs"], after["execution_profile"]) == ("none", [], None)


def test_what_a_dead_live_run_left_of_its_runs_is_not_shown(tmp_path: Path) -> None:
    world = World(tmp_path / "home")
    files = world.files
    files.run.parent.mkdir(parents=True, exist_ok=True)
    files.run.write_text('{"execution_profile": {"id": "local/sliced"}, "runs": [{}]}\n')

    lock = FileLock(files.lock)  # whoever has the account now
    assert lock.try_acquire()
    try:
        shown = live_session_base.status(world.settings, KEY, clock=world.clock)
    finally:
        lock.release()

    assert (shown["state"], shown["runs"], shown["execution_profile"]) == ("starting", [], None)


@pytest.mark.usefixtures("even_steps")
def test_a_second_live_run_and_a_session_are_refused_while_a_live_run_works(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = Sliced(world, monkeypatch)
    refused: list[str] = []

    def another(start: Callable[[], Any]) -> None:
        try:
            start()
        except live_session_base.SessionRefused as refusal:
            refused.append(refusal.code)

    def meanwhile() -> None:
        for start in (sliced.call, world.run):  # one lock for an account
            second = threading.Thread(target=another, args=(start,), daemon=True)
            second.start()
            second.join(30)

    sliced.meanwhile = meanwhile

    assert sliced.run("--live").exit_code == 0

    assert refused == [live_session_base.RUNNING] * 2
    assert len(world.sends()) == 2


@pytest.mark.usefixtures("even_steps")
def test_live_stop_ends_a_live_run_that_takes_its_order_back_once_and_sends_nothing_more(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = Sliced(world, monkeypatch)
    sliced.fills = False  # its first order rests
    answered: list[dict[str, Any]] = []
    stopper = threading.Thread(
        target=lambda: answered.append(live_process.stop(world.settings, KEY, clock=world.clock)),
        daemon=True,
    )

    states: list[str] = []

    def meanwhile() -> None:
        stopper.start()
        until = time.monotonic() + 5
        while not world.files.stop_asked() and time.monotonic() < until:
            time.sleep(0.01)
        states.append(live_session_base.status(world.settings, KEY, clock=world.clock)["state"])

    sliced.meanwhile = meanwhile

    done = sliced.run("--live")
    stopper.join(30)

    assert done.exit_code == 4, done.stdout
    assert states == ["stopping"]
    assert [one["code"] for one in answer_of(done)["data"]["errors"]] == ["CANCELLED"]
    assert [seen.method for seen in world.mock.writes] == ["POST", "DELETE"]
    assert len(answered) == 1 and world.mock.held.get("BTCUSDT", 0) == 0


@pytest.mark.usefixtures("even_steps")
def test_a_live_run_waits_for_a_person_while_an_order_of_a_dead_one_rests(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = Sliced(world, monkeypatch)
    sliced.fills = False

    def dies() -> None:
        raise Died

    sliced.meanwhile = dies
    with pytest.raises(Died):
        sliced.call()
    (left,) = [row for row in world.mock.orders.values() if row["status"] == "NEW"]
    world.bar()

    error = answer_of(sliced.run("--live"))["error"]

    assert error["code"] == "LIVE_SESSION_UNSETTLED"
    (order_id,) = error["details"]["orders"]
    assert "vth connectors cancel binance-demo:main --client-order-id ID" in error["message"]
    assert len(world.sends()) == 1 and left["status"] == "NEW"
    cancel = ("connectors", "cancel", KEY, "--client-order-id", order_id, "--json")
    assert sliced.pbt(*cancel).exit_code == 0 and left["status"] == "CANCELED"
    sliced.fills = True
    done = sliced.run("--live")
    assert done.exit_code == 0, done.stdout
    assert [row["status"] for row in answer_of(done)["data"]["orders"]] == ["FILLED"] * 2


@pytest.mark.usefixtures("even_steps")
def test_a_dry_run_by_a_profile_shows_the_schedule_and_sends_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = Sliced(world, monkeypatch)

    done = sliced.run()

    assert done.exit_code == 0, done.stdout
    data = answer_of(done)["data"]
    assert data["dry_run"] is True and data["execution_profile"]["id"] == "local/sliced"
    (row,) = data["orders"]
    assert (row["side"], row["would_submit"]) == ("BUY", True)
    parts = [Decimal(part["qty"]) for part in row["schedule"]]
    assert len(parts) == 2 and sum(parts) == Decimal(row["qty"])
    assert row["schedule"][0]["due_at"] < row["schedule"][1]["due_at"]
    assert world.mock.writes == []
    said = sliced.run(text=True).stdout
    assert "local/sliced@1.0.0 (of the account)" in said and "Schedule" in said


# -- a session by an execution profile, through the command line (Spec 44 section 15) ------------

#: A third of the order in each of three minutes, resting.
THREE = """\
schema: vt.exec.profile.v1
id: three
version: 1.0.0
title: Three slices
summary: A third of the order in each of three minutes, resting.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 3m
  pace: 1m
  latest_end: {after: 5m, before_close: none}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {first: passive, rest_for: 1m, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.34, value: none}, volume_share: none}
data: {max_quote_age: 5s}
"""


class Slices(Minutes):
    """Bars of one minute that are in the dataset a second before their close; the account follows
    ``local/three``, is worth 3,000,000, and so wants 10 BTC. An order fills 5 s after it is sent
    while ``fills``. ``steps`` holds what happens at a second, in the thread of the session."""

    late = timedelta(seconds=-1)

    def __init__(self, root: Path, patch: pytest.MonkeyPatch) -> None:
        super().__init__(root)
        store.publish(self.settings, store.LOCAL, THREE.encode(), source={"kind": "file"})
        profile_choice.pick(self.settings, KEY, "local/three", self.clock())
        self.mock.cash, self.mock.settles = Decimal("3000000"), True
        self.fills = True
        self.steps: dict[datetime, Callable[[], None]] = {}
        self.pbt = the_command_line(self, patch)
        patch.setitem(live_session.start.__kwdefaults__, "sleep", self.sleep)
        patch.setitem(live_session.start.__kwdefaults__, "monotonic", self.monotonic)

    def second(self) -> None:
        super().second()
        now = self.clock()
        for due in sorted(due for due in self.steps if due <= now):
            self.steps.pop(due)()
        for row in list(self.mock.orders.values()) if self.fills else []:
            rested = now - datetime.fromisoformat(row["created"])
            if row["status"] == "NEW" and rested >= timedelta(seconds=5):
                self.mock.fill(row["id"])

    def live(self, end: str) -> Any:
        """``vth live start --foreground`` until ``end``, when a stop is asked for."""
        self.steps[at(end)] = lambda: self.files.stop.write_bytes(b"stop\n")
        return self.pbt("live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value",
                        "1000000", "--poll", "1", "--foreground", "--json")  # fmt: skip

    def sent_at(self) -> list[tuple[int, str, str]]:
        """The minute of the bar, the quantity and the state of every order, in the order sent."""
        rows = self.mock.orders.values()
        return [(m, row["qty"], row["status"]) for m, row in zip(self.minutes(), rows, strict=True)]

    def names(self) -> list[str]:
        """The ids of the orders, as the send journal keeps them."""
        return list(self.service(lambda: True).send_journal(KEY).read())

    def journal_of_runs(self) -> list[dict[str, Any]]:
        return ExecJournal(journal_path(self.home, "binance-demo", "main")).read()


def name_of(minute: int, index: int) -> str:
    """The id of the order ``index`` of a run, sent at the bar of ``minute``."""
    return f"binance-demo-main-{int((T0 + MINUTE * minute).timestamp())}-BTCUSDT-1-{index:04d}"


@pytest.mark.usefixtures("even_steps")
def test_a_session_works_one_run_through_three_bars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)

    done = world.live("00:03")

    assert done.exit_code == 0, done.output
    data = answer_of(done)["data"]
    assert data["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert data["execution_profile"]["id"] == "local/three"
    assert data["counts"] == {"decided": 3, "skipped": 0, "failed": 0, "orders": 3, "errors": 0}
    assert data["runs"] == []
    assert world.sent_at() == [
        (0, "3.33333", "FILLED"), (1, "3.33333", "FILLED"), (2, "3.33334", "FILLED")
    ]  # fmt: skip
    assert world.names() == [name_of(n, n) for n in (0, 1, 2)]
    assert world.mock.held == {"BTCUSDT": 10}
    plans = [row for row in world.journal_of_runs() if row["row"] == "profile_plan"]
    assert [(row["parent_id"], row["by"]) for row in plans] == [(name_of(0, 0)[:-5], "session")]


@pytest.mark.usefixtures("even_steps")
@pytest.mark.parametrize(
    ("second", "sent"),
    [
        (20, [(0, "3.33333"), (1, "3.33333"), (2, "3.33334")]),
        (59, [(0, "3.33333"), (1, "0.06667"), (2, "3.40000"), (3, "3.20000")]),
    ],
    ids=["early in its pace", "late in its pace"],
)
def test_a_step_of_a_run_that_hangs_is_left_and_its_order_is_not_sent_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, second: int, sent: list[tuple[int, str]]
) -> None:
    """Point 11 of the issue: each step of a run has the time of a bar. The venue hangs on the
    first order and gets it at ``second``. The step counts as an error and the order is only read
    from then on. It counts in the run, and in the largest slice of the time it fills (EXP-R5)."""
    world = Slices(tmp_path / "home", monkeypatch)
    free, arrived, hung = threading.Event(), threading.Event(), []
    real = world.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or hung:
            return real(request)
        hung.append(request)
        world.slept += 1.0  # the time of the step runs out on the clock that never goes back
        assert free.wait(20)
        try:
            return real(request)
        finally:
            arrived.set()

    def arrive() -> None:
        free.set()
        assert arrived.wait(20)

    world.handler = handler  # type: ignore[method-assign, assignment]
    world.steps[T0 + timedelta(seconds=second)] = arrive

    ended = world.play("00:05", bar_timeout=0.5, poll=1.0)

    assert (ended["stop"]["code"], ended["counts"]["errors"]) == ("LIVE_SESSION_STOPPED", 1)
    posts = [line for line in world.reached if line.startswith("POST")]
    assert len(posts) == len(world.names()) == len(set(world.names())) == len(world.mock.orders)
    assert [row[:2] for row in world.sent_at()] == sent
    assert world.mock.held == {"BTCUSDT": 10}


@pytest.mark.usefixtures("even_steps")
def test_a_live_run_is_refused_while_a_session_works_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    found: list[Any] = []

    def another() -> None:
        args = ("live", "run", "--connector", KEY, "-a", "steady", "-d", "feed",
                "--max-order-value", "1000000", "--live", "--json")  # fmt: skip
        second = threading.Thread(target=lambda: found.append(world.pbt(*args)), daemon=True)
        second.start()
        second.join(30)

    world.steps[at("00:01") + timedelta(seconds=30)] = another

    assert world.live("00:03").exit_code == 0

    (beside,) = found
    assert answer_of(beside)["error"]["code"] == "LIVE_SESSION_RUNNING"
    assert len(world.sends()) == 3


@pytest.mark.usefixtures("even_steps")
def test_live_status_says_what_a_run_does_while_it_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    reached, resume = threading.Event(), threading.Event()

    def hold() -> None:
        reached.set()
        assert resume.wait(30)

    world.steps[at("00:01") + timedelta(seconds=30)] = hold
    done: list[Any] = []
    session = threading.Thread(target=lambda: done.append(world.live("00:03")), daemon=True)
    session.start()
    assert reached.wait(30), done

    shown = answer_of(world.pbt("live", "status", KEY, "--json"))["data"]
    words = world.pbt("live", "status", KEY).stdout
    resume.set()
    session.join(30)

    assert shown["state"] == "running" and shown["counts"]["orders"] == 2
    assert shown["runs"] == [
        {"symbol": "BTCUSDT", "side": "BUY", "qty": "10", "filled_qty": "6.66666",
         "latest_end": "2026-01-01T00:05:00Z", "waits": None, "waited_seconds": 0}
    ]  # fmt: skip
    for said in ("local/three", "Runs", "BTCUSDT", "6.66666", "2026-01-01T00:05:00Z"):
        assert said in words, words
    assert done[0].exit_code == 0, done[0].output


def die_at(world: Slices, monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    """The process of a session by a profile dies at ``moment``."""
    real_finish = live_session._Runner._finish
    dead: list[bool] = []

    def finish(runner: Any, ended: Any) -> None:
        if not dead:  # a dead process writes nothing more
            real_finish(runner, ended)

    def die() -> None:
        dead.append(True)
        raise Died

    monkeypatch.setattr(live_session._Runner, "_finish", finish)
    world.steps[moment] = die
    with pytest.raises(Died):
        world.live("00:09")
    monkeypatch.setattr(live_session._Runner, "_finish", real_finish)


def die_with_an_open_order(world: Slices, monkeypatch: pytest.MonkeyPatch) -> None:
    """The process dies at 00:01:30, with the first order filled and the second one resting."""
    world.steps[at("00:00") + timedelta(seconds=30)] = lambda: setattr(world, "fills", False)
    die_at(world, monkeypatch, at("00:01") + timedelta(seconds=30))
    assert world.sent_at() == [(0, "3.33333", "FILLED"), (1, "3.33333", "NEW")]


def refused_without_a_profile(world: Slices, order: str) -> None:
    """A session and ``live run`` do not start while ``order`` of a run rests: nothing is sent and
    nothing is cancelled, and the refusal says how a person takes the order back."""
    profile_choice.pick(world.settings, KEY, "none", world.clock())
    before = len(world.mock.writes)
    args = ("live", "run", "--connector", KEY, "-a", "steady", "-d", "feed",
            "--max-order-value", "1000000", "--json")  # fmt: skip

    for done in (world.live("00:09"), world.pbt(*args, "--live")):
        assert done.exit_code != 0, done.output
        error = answer_of(done)["error"]
        assert error["code"] == "LIVE_SESSION_UNSETTLED", done.output
        assert order in error["message"]
        assert f"vth connectors cancel {KEY} --client-order-id" in error["message"]
    assert world.pbt(*args).exit_code == 0  # a dry run sends nothing, so it is not refused
    assert len(world.mock.writes) == before


@pytest.mark.usefixtures("even_steps")
def test_exp_r17_no_run_without_a_profile_starts_beside_an_order_of_a_killed_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    die_with_an_open_order(world, monkeypatch)
    resting = name_of(1, 1)

    refused_without_a_profile(world, resting)

    taken = world.pbt("connectors", "cancel", KEY, "--client-order-id", resting)
    assert taken.exit_code == 0, taken.output
    world.fills = True
    done = world.live("00:05")
    assert done.exit_code == 0, done.output
    # As today: one MARKET order for the difference, and only one.
    assert [seen.body["type"] for seen in world.mock.writes[3:]] == ["MARKET"]
    assert world.mock.held == {"BTCUSDT": 10}


@pytest.mark.usefixtures("even_steps")
def test_exp_r17_no_run_without_a_profile_starts_beside_an_order_that_a_halt_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    world.fills = False
    halt = functools.partial(world.service(lambda: False).halt, KEY)
    world.steps[at("00:00") + timedelta(seconds=30)] = halt
    assert answer_of(world.live("00:05"))["data"]["stop"]["code"] == "LIVE_SESSION_HALTED"
    resumed = world.pbt("connectors", "resume", KEY)
    assert resumed.exit_code == 0, resumed.output

    refused_without_a_profile(world, name_of(0, 0))


@pytest.mark.usefixtures("even_steps")
def test_exp_r17_an_order_without_an_answer_holds_a_start_until_a_person_settles_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second order gets no answer and never reaches the venue, and the process dies before
    it asked. The venue cannot say that the order ended, so only a person's word frees the
    account."""
    world = Slices(tmp_path / "home", monkeypatch)
    lose = functools.partial(world.mock.inject, "timeout", "POST", "/order")
    world.steps[at("00:00") + timedelta(seconds=30)] = lose
    die_at(world, monkeypatch, at("00:01") + timedelta(seconds=30))
    assert len(world.mock.orders) == 1
    unanswered = name_of(1, 1)

    refused_without_a_profile(world, unanswered)

    checked = live_wait.orders_checked(world.settings, KEY, world.service, clock=world.clock)
    assert checked == [unanswered]
    done = world.live("00:05")
    assert done.exit_code == 0, done.output
    assert world.mock.held == {"BTCUSDT": 10}


@pytest.mark.usefixtures("even_steps")
def test_a_damaged_journal_of_runs_by_hand_stops_no_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    profile_choice.pick(world.settings, KEY, "none", world.clock())
    journal = journal_path(world.home, "binance-demo", "main")
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_bytes(b"{half a row")

    done = world.live("00:02")

    assert done.exit_code == 0, done.output
    assert world.mock.held == {"BTCUSDT": 10}


@pytest.mark.usefixtures("even_steps")
def test_exp_r17_an_account_whose_runs_left_nothing_is_asked_nothing_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    assert world.live("00:03").exit_code == 0
    profile_choice.pick(world.settings, KEY, "none", world.clock())
    before = len(world.mock.requests)

    done = world.live("00:05")

    assert done.exit_code == 0, done.output
    asked = {(seen.method, seen.path) for seen in world.mock.requests[before:]}
    assert not asked & {("GET", "/openOrders"), ("GET", "/order")}, asked


@pytest.mark.usefixtures("even_steps")
def test_exp_r5_the_first_bar_after_a_kill_takes_the_open_order_back_and_counts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process dies with the second order open, and 3 of it fill while it is gone. The next
    session takes the rest back with one cancel before it decides, ends the old run, and works what
    is still wanted in a run of its own, which counts what filled in the last minute."""
    world = Slices(tmp_path / "home", monkeypatch)
    die_with_an_open_order(world, monkeypatch)
    world.mock.fill("1002", "3")
    world.fills = True

    done = world.live("00:07")

    assert done.exit_code == 0, done.output
    writes = [(seen.method, seen.body["client_order_id"]) for seen in world.mock.writes]
    assert [method for method, _ in writes] == ["POST", "POST", "DELETE"] + ["POST"] * 3
    assert writes[2][1] == writes[1][1]  # the one cancel is of the order that was open
    # 10 - 6.33333 is wanted at 00:02, in three slices of a new run.
    assert world.sent_at()[1:] == [
        (1, "3.33333", "CANCELED"), (2, "1.22222", "FILLED"), (3, "1.22222", "FILLED"),
        (4, "1.22223", "FILLED")
    ]  # fmt: skip
    # The 3 filled at 00:01:30 use the slice of the minute after it, so the new run waits.
    assert list(world.mock.orders.values())[2]["created"][11:19] > "00:02:30"
    assert world.mock.held == {"BTCUSDT": 10}
    assert len(set(world.names())) == len(world.names()) == 5
    rows = world.journal_of_runs()
    assert [row["parent_id"] for row in rows if row["row"] == "profile_plan"] == [
        name_of(0, 0)[:-5], name_of(2, 0)[:-5]
    ]  # fmt: skip
    ends = {row["parent_id"]: row.get("code") for row in rows if row["row"] == "profile_stopped"}
    assert ends[name_of(0, 0)[:-5]] == "EXEC_SUPERSEDED"


@pytest.mark.usefixtures("even_steps")
def test_exp_r5_a_fill_that_no_list_shows_counts_from_the_read_that_found_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The venue fills the whole second order of a dead process and lists no fill of it. That
    it filled is read when the next session starts, so it counts for one pace from then (Spec 44
    section 13), not from the row that the dead process wrote at 00:01:00."""
    world = Slices(tmp_path / "home", monkeypatch)
    die_with_an_open_order(world, monkeypatch)
    world.mock.fill("1002")
    world.mock.fills.pop()
    world.fills = True

    done = world.live("00:07")

    assert done.exit_code == 0, done.output
    assert list(world.mock.orders.values())[2]["created"][11:19] > "00:02:30"
    assert world.mock.held == {"BTCUSDT": 10}


@pytest.mark.usefixtures("even_steps")
def test_a_halt_in_a_run_ends_the_session_and_writes_nothing_to_the_venue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Slices(tmp_path / "home", monkeypatch)
    world.fills = False
    world.steps[at("00:00") + timedelta(seconds=30)] = lambda: world.service(lambda: False).halt(
        KEY
    )

    done = world.live("00:05")

    assert done.exit_code == 1, done.output
    data = answer_of(done)["data"]
    assert (data["state"], data["stop"]["code"]) == ("stopped", "LIVE_SESSION_HALTED")
    assert [seen.method for seen in world.mock.writes] == ["POST"]  # no cancel after a Halt
    assert world.sent_at() == [(0, "3.33333", "NEW")]
    assert "may still rest at the venue: " + name_of(0, 0) in data["stop"]["message"]
    rows = [row["row"] for row in world.journal_of_runs()]
    assert rows.count("profile_stopped") == 1, rows  # the end of the session ends it once
