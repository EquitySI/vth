"""The rules of FINAL-64 on the real code (Spec 40 section 10.6, Spec 33 section 14.13), LIV-R25 to
LIV-R31; a failure starts with the rule.

A slot is what an account runs: a version, a mode (``paper`` or ``live``) and, where the version leaves
it open, the chosen symbols. ``Home`` is one demo account of the test connector with two saved versions
and a venue double: an order counts when the venue got it, below every layer of vth. What a rule expects
is worked out here from the rows of the assignments, never from what the code says of itself.
"""

from __future__ import annotations

import asyncio
import atexit
import functools
import hashlib
import itertools
import json
import math
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import httpx
import polars as pl
import pytest
from python import venue_double

from logic.every import AT_ONCE, CASES, Drawn, drawn, every, examples_of
from logic.live_world import HOUR as SECONDS
from logic.live_world import MEMORY, MOMENTS, Slot, Story, World, played
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.errors import ConfigError
from vector_trading.services import alpha_sources, live, strategy_run
from vector_trading.services import data as data_service
from vector_trading.services.profiles import get_profile
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import assign, choice, db, decide, evidence
from vector_trading.services.strategies.errors import StrategyGate, StrategyInvalid

KEY = "binance-demo:main"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
#: The bars of the dataset, in hours from ``T0``.
BARS = range(-3, 9)
PAIR = ("BTCUSDT", "ETHUSDT")
#: The weight of each symbol in the versions 1 and 2 of ``pair``.
WEIGHTS = {1: {"BTCUSDT": 0.6, "ETHUSDT": 0.4}, 2: {"BTCUSDT": 0.2, "ETHUSDT": 0.8}}
ALPHA = '''"""Two constant weights. The volume tells the two symbols apart."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="pair", description="Two constant weights", lookback=1)
def pair(df: DataFrame, first: float = 0.6, second: float = 0.4) -> Series:
    return (df["volume"] == 10.0) * first + (df["volume"] == 20.0) * second
'''


def bar_at(hour: int) -> datetime:
    return T0 + HOUR * hour


class Row(NamedTuple):
    """One assignment: from the bar ``hour`` on. ``version`` 0 takes the version away. A row of before
    this change has neither a mode nor symbols."""

    hour: int
    version: int
    mode: str | None = None
    symbols: tuple[str, ...] | None = None


class Home:
    """One home with the account, the dataset and the versions ``pair@1`` and ``pair@2``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.settings = load_settings({"VT_HOME": str(root)})
        self.venue = venue_double.Exchange(self.clock)
        self.now = T0

    def clock(self) -> datetime:
        return self.now

    def service(self, **kwargs: Any) -> ConnectorService:
        return ConnectorService(
            self.root,
            store=FileStore(self.root / "connectors", env={}),
            clock=self.clock,
            actor="live",
            demo_only=True,
            demo_transport=httpx.MockTransport(self.venue.handler),
            **kwargs,
        )

    def fresh(self) -> Home:
        """The home as it was made: no assignment, no decision, no order anywhere."""
        shutil.rmtree(self.root / "connectors")
        shutil.copytree(self.root / "as_made", self.root / "connectors")
        with db.connect(self.settings) as conn:
            for table in ("account_assignments", "strategy_decisions"):
                conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
        self.venue = venue_double.Exchange(self.clock)
        self.now = T0
        return self

    def assign(self, row: Row) -> None:
        """The row as ``confirm`` stores it."""
        chosen: dict[str, Any] = {}
        if row.mode is not None:
            chosen["run_mode"] = row.mode
        if row.symbols is not None:
            chosen["symbols"] = list(row.symbols)
        action, target = ("assign", ("pair", row.version)) if row.version else ("unassign", None)
        with db.connect(self.settings) as conn:
            db.add_assignment(conn, KEY, action, target, db.stamp(bar_at(row.hour)), "ap_test", [],
                              "terminal:t", db.stamp(T0), **chosen)  # fmt: skip

    async def run(self, hour: int, **options: Any) -> dict[str, Any]:
        """``vth live run`` on the bar ``hour``, two minutes after it closed."""
        self.now = bar_at(hour) + timedelta(minutes=2)
        async with self.service() as service:
            return await live.run_live(
                self.settings,
                service=service,
                target=KEY,
                alpha="",
                dataset=None,
                bar=bar_at(hour),
                max_order_value=1_000_000.0,
                clock=self.clock,
                **options,
            )

    def sends(self) -> list[tuple[int, str, str, str]]:
        """The hour of the bar, the symbol, the side and the quantity of every order the venue got."""
        kept = self.service().send_journal(KEY).read()
        named = {venue_double.CLASSES["binance-demo"].sent_as(name): name for name in kept}
        prefix = KEY.replace(":", "-") + "-"
        found = []
        for seen in self.venue.requests:
            if (seen.method, seen.path) == ("POST", "/order"):
                name = named[seen.body["client_order_id"]]
                epoch = int(name.removeprefix(prefix).split("-")[0])
                hour = (epoch - int(T0.timestamp())) // 3600
                found.append((hour, seen.body["symbol"], seen.body["side"], seen.body["qty"]))
        return found

    def decisions(self) -> list[tuple[int, int, int, dict[str, float]]]:
        """``(hour, dry run, version, targets)`` of every decision that is stored."""
        with db.connect(self.settings) as conn:
            rows = conn.execute("SELECT * FROM strategy_decisions ORDER BY bar, dry_run").fetchall()
        return [
            (
                int((datetime.fromisoformat(row["bar"]) - T0) / HOUR),
                row["dry_run"],
                row["version"],
                json.loads(row["targets_json"]),
            )
            for row in rows
        ]


@functools.cache
def home() -> Home:
    """The one home of this process. ``Home.fresh`` empties it for the next case."""
    root = Path(tempfile.mkdtemp(prefix="vth-slot-", dir=MEMORY))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    made = Home(root)
    made.settings.ensure()
    rows = [
        (bar_at(hour), symbol, 6e4, 6e4, 6e4, 6e4, volume)
        for hour in BARS
        for symbol, volume in zip(PAIR, (10.0, 20.0), strict=True)
    ]
    names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    frame = pl.DataFrame(rows, schema=names, orient="row")
    frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
    data_service.write_parquet_atomic(frame, made.settings.data_dir / "feed.parquet")
    profile = get_profile(made.settings, "binance_spot").to_dict()
    with db.connect(made.settings) as conn:
        held = alpha_sources.record(conn, ALPHA, "pair", "save", T0)
    for number, weights in WEIGHTS.items():
        first, second = (weights[symbol] for symbol in PAIR)
        member = {
            "alpha": "pair",
            "source_hash": held,
            "params": {"first": first, "second": second},
            "weight": 1.0,
            "first_saved": db.stamp(T0),
        }
        pins = {
            "members": [member],
            "operators": [],
            "data": {"dataset": "feed", "interval": "60m"},
            "profile": {"id": "binance_spot", "content": profile},
            "backtest": {},
            "risk": {},
            "metrics": {"out_of_sample": {}, "in_sample": {}, "equal_weight": {}},
            "warnings": [],
        }
        with db.connect(made.settings) as conn:  # each save takes the write lock itself
            db.add_version(conn, "pair", f"fit{number}", None, pins, "", "terminal:t", db.stamp(T0))

    async def account() -> None:
        async with made.service() as service:
            fields = venue_double.CREDENTIALS
            service.add_account(KEY, fields=fields, max_order_value="1000000", caps_currency="USDT")
            await service.auth(KEY)

    asyncio.run(account())
    shutil.copytree(root / "connectors", root / "as_made")
    return made


@pytest.fixture(autouse=True)
def _served(monkeypatch: pytest.MonkeyPatch) -> None:
    venue_double.serve(monkeypatch, *venue_double.CLASSES.values())
    monkeypatch.setattr(os, "fsync", lambda descriptor: None)


def a_tenth(cases: Any, *fixed: Any) -> Callable[[Callable[[Any], None]], Callable[[], None]]:
    """``every`` for a case that runs a whole decision on a real home, which takes 100 times as long as
    a scripted one: a tenth of the cases."""

    def decorate(test: Callable[[Any], None]) -> Callable[[], None]:
        return examples_of(test, cases, fixed, math.ceil(CASES / AT_ONCE / 10))

    return decorate


# -- the rows ----------------------------------------------------------------------------------------

MODES = (None, "live", "paper", "paper")
PICKS = (None, ("BTCUSDT",), ("ETHUSDT",), PAIR)


def in_force(rows: Sequence[Row], hour: int) -> Row | None:
    """The row in force at the bar ``hour``: the newest one from it or before; ``None`` too when it
    takes the version away."""
    found = [row for row in rows if row.hour <= hour]
    return found[-1] if found and found[-1].version else None


def rows_of(draw: Drawn, first: int, last: int) -> tuple[Row, ...]:
    """One to three rows, the first one from the bar ``first`` on."""
    hours = [first, *sorted({draw.randint(first + 1, last) for _ in range(draw.randint(0, 2))})]
    return tuple(
        Row(hour, draw.choice((1, 1, 1, 2, 2, 0)), draw.choice(MODES), draw.choice(PICKS))
        for hour in hours
    )


# -- LIV-R25: a paper slot sends no order ------------------------------------------------------------

#: The ways to ask for a run: ``live run --live``, the same with the version named, and a dry run.
ROUTES = ("live", "live named", "dry")
#: Where the process may die within a run, and at which call of it.
STEPS = tuple(
    (port, number, when)
    for port, count in (("account_snapshot", 1), ("submit", 2), ("add_decision", 1))
    for number in range(1, count + 1)
    for when in ("before", "after")
)


class Died(BaseException):
    """Not an ``Exception``: nothing of a dead process runs on."""


class Runs(NamedTuple):
    rows: tuple[Row, ...]
    #: The bars that are run, each with its route and the step at which the process dies.
    runs: tuple[tuple[int, str, tuple[str, int, str] | None], ...]
    resting: bool = False  # an order of another program is open at the venue


@contextmanager
def death_at(step: tuple[str, int, str] | None) -> Iterator[None]:
    """The process dies before or after one call of a port of ``run_live``."""
    if step is None:
        yield
        return
    port, last, when = step
    owner: Any = db if port == "add_decision" else ConnectorService
    real, calls = getattr(owner, port), itertools.count(1)

    async def call(*args: Any, **kwargs: Any) -> Any:
        dies = next(calls) == last
        if dies and when == "before":
            raise Died
        found = await real(*args, **kwargs)
        if dies:
            raise Died
        return found

    def store(*args: Any, **kwargs: Any) -> None:
        if when == "after":
            real(*args, **kwargs)
        raise Died

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(owner, port, store if port == "add_decision" else call)
        yield


def runs_of(draw: Drawn) -> Runs:
    rows = rows_of(draw, draw.randint(-1, 1), 4)
    runs = []
    for hour in (1, 2, 3):
        dies = draw.choice(STEPS) if draw.randint(0, 2) == 0 else None
        runs.append((hour, draw.choice(ROUTES), dies))
        if dies is not None or draw.randint(0, 3) == 0:  # the person runs the same bar again
            runs.append((hour, draw.choice(ROUTES), None))
    return Runs(rows, tuple(runs), draw.randint(0, 3) == 0)


@a_tenth(
    drawn(runs_of),
    Runs((Row(0, 1, "paper"),), tuple((hour, "live", None) for hour in (1, 2, 3))),
    Runs((Row(0, 1, "live"), Row(2, 1, "paper"), Row(3, 1, "live")),
         tuple((hour, "live", None) for hour in (1, 2, 3))),
    Runs((Row(0, 1, "paper"), Row(2, 2, "live")), ((1, "live", None), (2, "live", None)), True),
)  # fmt: skip
def test_liv_r25_a_paper_slot_sends_no_order(case: Runs) -> None:
    """The venue gets no order of a bar whose row is on paper: by any route, after a death at any step
    of the run before, and while an order rests. Such a run decides, and says and stores that it is
    dry. A row on paper never sends for the row after it either, while that one waits."""
    slot = home().fresh()
    for row in case.rows:
        slot.assign(row)
    if case.resting:
        slot.venue.add_order("other")
    for hour, route, dies in case.runs:
        row = in_force(case.rows, hour)
        named = f"pair@{row.version}" if row is not None and "named" in route else None
        before, report, refused = len(slot.sends()), None, None
        try:
            with death_at(dies):
                report = asyncio.run(slot.run(hour, dry_run=route == "dry", strategy=named))
        except Died:
            pass
        except ConfigError as error:
            refused = error
        assert refused is None or row is None, f"LIV-R25: bar {hour} by {route}: {refused}\n{case}"
        new = slot.sends()[before:]
        paper = row is not None and row.mode == "paper"
        if route == "dry" or row is None or paper:
            assert new == [], f"LIV-R25: bar {hour} by {route} sent {new}\n{case}"
        if report is None or row is None:
            continue
        assert report["dry_run"] is (paper or route == "dry"), f"LIV-R25: {report}\n{case}"
        if paper:
            wanted = set(row.symbols or PAIR)
            assert report["run_mode"] == "paper", f"LIV-R25: {report}\n{case}"
            assert {order["symbol"] for order in report["orders"]} == wanted, f"LIV-R25: {case}"
            stored = [d for d in slot.decisions() if d[:2] == (hour, 1)]
            assert [d[2] for d in stored] == [row.version], f"LIV-R25: stored {stored}\n{case}"
            assert not [d for d in slot.decisions() if d[:2] == (hour, 0)], f"LIV-R25: {case}"
        elif route != "dry" and not case.resting and before == 0:
            assert new, f"LIV-R25: a live row sent nothing at bar {hour}\n{case}"
        waits = case.resting and route == "live" and report["switch_deferred"]
        older = in_force(case.rows, row.hour - 1)
        if waits and (older is None or older.mode == "paper"):
            assert new == [], f"LIV-R25: {older} sent {new} while {row} waited\n{case}"


@pytest.mark.parametrize("before", ["a version", "an alpha"])
@pytest.mark.parametrize("mode", ["paper", "live"])
def test_a_newer_bar_that_lands_in_a_run_goes_by_its_own_row(before: str, mode: str) -> None:
    """LIV-R25: ``live run --live`` without ``--bar`` looks who decides, then the feed writes a newer
    bar, and that one is decided. Its row is on paper, so no order of it is sent."""
    slot, last = home().fresh(), max(BARS)
    slot.assign(Row(last - 3, 1 if before == "a version" else 0))
    slot.assign(Row(last, 1, mode))
    slot.now = bar_at(last) + timedelta(minutes=2)
    named = (
        {"alpha": "pair", "dataset": "feed"}
        if before == "an alpha"
        else {"alpha": "", "dataset": None}
    )
    source = slot.settings.alphas_dir / "pair.py"

    async def work() -> dict[str, Any]:
        async with slot.service() as service:
            return await live.run_live(slot.settings, service=service, target=KEY, dry_run=False,
                                       max_order_value=1_000_000.0, clock=slot.clock, **named)  # fmt: skip

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(live, "_reference_bar", lambda *args: bar_at(last - 1))
        source.parent.mkdir(exist_ok=True)
        source.write_text(ALPHA)
        try:
            report = asyncio.run(work())
        finally:
            source.unlink()
    assert report["bar"] == db.stamp(bar_at(last)) and report["orders"], report
    sent = [order[0] for order in slot.sends()]
    assert sent == ([] if mode == "paper" else [last, last]), f"LIV-R25: sent {slot.sends()}"
    assert report["dry_run"] is (mode == "paper"), f"LIV-R25: {report}"


#: What a session may be started on and changed to.
SLOTS = (
    ("core@1", None, None),
    ("core@1", "live", None),
    ("core@1", "paper", None),
    ("core@1", "paper", None),
    ("core@1", "live", ("BTCUSDT",)),
    ("core@1", "paper", ("BTCUSDT",)),
    ("core@1", "live", ("ETHUSDT",)),
    ("core@2", "live", None),
    ("core@2", "paper", None),
)
#: How often a session of these stories calls each port.
CALLS = {"state": 14, "line": 6, "reserve": 4, "audit": 4, "account": 5, "find": 2, "submit": 4,
         "sleep": 8}  # fmt: skip


def slots_of(draw: Drawn) -> Story:
    bars = draw.choice((2, 2, 3))
    slots = [Slot(0, *draw.choice(SLOTS))]
    slots += [Slot(bar, *draw.choice(SLOTS)) for bar in range(1, bars + 1) if draw.randint(0, 1)]
    plan = {}
    for _ in range(draw.randint(0, 2)):
        port = draw.choice(sorted(CALLS))
        what = draw.choice([what for what in MOMENTS[port] if "hang" not in what])
        plan[(port, draw.randint(1, CALLS[port]))] = what
    away = ((SECONDS, SECONDS + 1500),) if draw.randint(0, 5) == 0 else ()
    return Story(plan, draw.randint(1, 2), bars, away, step=draw.choice((900, 1500)),
                 down=draw.choice((5, 200, 2000, 8000)), slots=tuple(slots))  # fmt: skip


def told(world: World) -> str:
    rows = "\n".join(str(tuple(event)) for event in world.book.events)
    return f"{world.story}\nended with {world.stop} {world.refused}\n{rows}"


def runs_as(slot: Slot | None) -> tuple[Any, ...] | None:
    """What a row runs: the version, the mode (live without one) and the symbols."""
    return slot and (slot.ref, slot.mode or "live", slot.symbols)


def r25(world: World) -> None:
    """No order of a bar whose row is on paper, and none at all of a session started on paper."""
    started = world.slot(1800)
    assert started is not None
    for event in world.book.events:
        if event.what in ("submit", "reserve"):
            row = world.slot(event.bar * SECONDS)
            assert row is not None and row.mode != "paper" and started.mode != "paper", (
                f"LIV-R25: {event} while {row} is in force, started on {started}\n{told(world)}"
            )
        elif event.what == "decide":
            assert event.said is (started.mode == "paper"), f"LIV-R25: {event}\n{told(world)}"


def r30(world: World) -> None:
    """The first bar whose row differs from the one of the start is the end: it is not decided, no
    order of it is sent, and nothing comes after it."""
    started = runs_as(world.slot(1800))
    bars = range(1, world.story.bars + 1)
    other = [bar for bar in bars if runs_as(world.slot(bar * SECONDS)) != started]
    for event in world.book.events:
        if event.what in ("decide", "submit", "reserve"):
            assert event.bar not in other, f"LIV-R30: {event}, started on {started}\n{told(world)}"
    said = f"{(world.stop or {}).get('message')} {world.refused}"
    ended = "does not run what its session was started with" in said
    assert not ended or other, f"LIV-R30: nothing changed\n{told(world)}"
    calm = not world.story.plan and not world.story.away
    if not calm:
        return
    last = min(other, default=world.story.bars + 1)
    decided = [event.bar for event in world.book.events if event.what == "decide"]
    assert decided == list(range(1, last)), f"LIV-R30: decided {decided}\n{told(world)}"
    assert ended is bool(other), f"LIV-R30: it did not end at the bar {last}\n{told(world)}"


PAPER, LIVE = Slot(0, "core@1", "paper"), Slot(0, "core@1", "live")


@every(
    drawn(slots_of),
    Story(slots=(PAPER,), bars=3),
    Story(slots=(PAPER, LIVE._replace(since=2)), bars=3),
    Story(slots=(LIVE, PAPER._replace(since=2)), bars=3),
)
def test_liv_r25_a_paper_session_sends_no_order(story: Story) -> None:
    """The session keeps its orders back by itself: the decision below it sends whatever it is not
    told to keep, on paper too."""
    with played(story) as world:
        r25(world)


@every(
    drawn(slots_of),
    Story(slots=(PAPER, LIVE._replace(since=2)), bars=3),
    Story(slots=(LIVE, Slot(2, "core@1", "live", ("BTCUSDT",))), bars=3),
    Story(slots=(LIVE, Slot(2, "core@2", "live")), bars=3),
    Story(slots=(Slot(0), LIVE._replace(since=2)), bars=3),
)
def test_liv_r30_a_change_ends_the_session(story: Story) -> None:
    with played(story) as world:
        r30(world)


BASES = {
    "on paper": Story(slots=(PAPER,), bars=2),
    "paper to live": Story(slots=(PAPER, LIVE._replace(since=2)), bars=3),
    "live to paper": Story(slots=(LIVE, PAPER._replace(since=2)), bars=3),
    "another symbol": Story(
        slots=(Slot(0, "core@1", "live", ("BTCUSDT",)), Slot(2, "core@1", "live", ("ETHUSDT",))),
        bars=3,
    ),
}


@pytest.mark.parametrize("base", sorted(BASES))
def test_a_slot_that_dies_at_any_step_keeps_both_rules(base: str) -> None:
    """LIV-R25 and LIV-R30 with a death before and after every file write and every request, and in
    the middle of a journal line; then once more where the comeback is."""
    story = BASES[base]
    with played(story) as world:
        calls = dict(world.book.calls)
    steps = [
        (port, number, what)
        for port, count in calls.items()
        for number in range(1, count + 1)
        for what in MOMENTS[port]
        if what in ("dies before", "dies after", "torn")
    ]
    assert len(steps) > 20
    for port, number, what in steps:
        for again in ({}, {(port, number + 1): what}):
            with played(story._replace(plan={(port, number): what, **again})) as world:
                r25(world)
                r30(world)
                assert "crash" in {event.what for event in world.book.events}, told(world)


OTHERS = {
    "to paper": Slot(1, "core@1", "paper"),
    "other symbols": Slot(1, "core@1", "live", ("BTCUSDT",)),
    "another version": Slot(1, "core@2", "live"),
}


@pytest.mark.parametrize("other", sorted(OTHERS))
def test_a_change_stored_during_a_bar_keeps_back_the_orders_that_are_left(other: str) -> None:
    """LIV-R25 and LIV-R30 at the last look before an order leaves: the bar was looked at, then the
    row lands, before the first order or between the two."""
    before = Story(orders=2, bars=1, slots=(LIVE,))
    with played(before) as world:
        assert len(world.book.venue) == 2, told(world)
        reads = [event.said for event in world.book.events if event.what == "read"]
    for stored, sent in ((("account", reads.index("decision") + 1), 0), (("submit", 1), 1)):
        row = OTHERS[other]._replace(stored=stored)
        with played(before._replace(slots=(LIVE, row))) as world:
            left = [(event.bar, event.number) for event in world.book.events
                    if event.what == "submit"]  # fmt: skip
            assert left == [(1, 1)][:sent], f"LIV-R30: sent {left}\n{told(world)}"
            assert len(world.book.venue) == sent, f"LIV-R25, LIV-R30\n{told(world)}"
            decided = [event.bar for event in world.book.events if event.what == "decide"]
            assert decided == [1], f"LIV-R30: decided {decided}\n{told(world)}"


@pytest.mark.parametrize("other", sorted(OTHERS))
def test_a_session_does_not_come_back_to_another_slot(other: str) -> None:
    """LIV-R30 at the comeback: the process dies on the bar 1 and is back when the account runs
    something else. It does not even start, so it reads no account and waits for no bar."""
    row = OTHERS[other]._replace(since=2)
    story = Story({("submit", 1): "dies after"}, bars=3, slots=(LIVE, row), down=SECONDS)
    with played(story) as world:
        r25(world)
        r30(world)
        assert "Nothing was started." in (world.refused or ""), f"LIV-R30\n{told(world)}"


# -- LIV-R26: a change to live needs every gate ------------------------------------------------------

GATES = ("reproducible", "paper_stage", "sandbox_stage", "shadow_stage", "holdout_looked_at")


class Desk:
    """The service of the home, for one account of any kind, with what the gates read of it."""

    def __init__(self, slot: Home, service: ConnectorService, **view: Any) -> None:
        self._service, self._view = service, view
        self.opened: list[dict[str, Any]] = []
        self.kept: AccountDocument | None = service.store.load(*KEY.split(":"))  # type: ignore[misc]
        self.store = SimpleNamespace(load=lambda connector, account: self.kept)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._service, name)

    def get_account(self, target: str) -> dict[str, Any]:
        return {**self._service.get_account(target), **self._view}

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        return self.opened


class Change(NamedTuple):
    mode: str | None
    before: tuple[Row, ...] = ()
    version: int = 1
    refit: bool = False
    environment: str = "SANDBOX"
    closed: frozenset[str] = frozenset()  # the gates that do not pass
    rollback: bool = False


def change_of(draw: Drawn) -> Change:
    names = (*GATES, "limits", "no_open_orders")
    closed = frozenset(name for name in names if draw.randint(0, 4) == 0)
    before = rows_of(draw, -3, -1) if draw.randint(0, 1) else ()
    return Change(draw.choice(("live", "live", "paper", None)), before, draw.choice((1, 2)),
                  bool(draw.randint(0, 1)), draw.choice(("SANDBOX", "LIVE")), closed,
                  bool(before) and draw.randint(0, 2) == 0)  # fmt: skip


def needs(case: Change, mode: str | None) -> set[str]:
    """The gates of Spec 40 sections 10.3 and 10.5."""
    if case.rollback:
        return {"reproducible", "limits", "no_open_orders"}
    if mode == "paper":
        return {"reproducible"}
    found = {"reproducible", "paper_stage", "limits", "no_open_orders"}
    if case.environment == "LIVE":
        found |= {"sandbox_stage", "holdout_looked_at"}
    return found | ({"shadow_stage"} if case.refit else set())


async def change(slot: Home, desk: Desk, target: assign.Target) -> dict[str, Any] | None:
    """The preview and its confirm; ``None`` when either refuses the change."""
    try:
        found = await assign.preview(slot.settings, desk, KEY, target, clock=slot.clock)
        return await assign.confirm(slot.settings, desk, KEY, target, found["preview_id"], "t:t",
                                    clock=slot.clock)  # fmt: skip
    except (StrategyGate, StrategyInvalid, ConnectorError):
        return None


@a_tenth(
    drawn(change_of),
    Change("live"),
    *(Change("live", (Row(-3, 1, "paper"),), 1, True, "LIVE", frozenset({name})) for name in GATES),
    Change(None, (Row(-3, 1, "paper"), Row(-2, 1, "live")), rollback=True),
)
def test_liv_r26_live_needs_every_gate(case: Change) -> None:
    """A change is stored when each gate that its mode asks for passes, and only then; a roll back
    stores the mode and the symbols of the row before, so none makes a paper row live."""
    slot = home().fresh()
    for row in case.before:
        slot.assign(row)
    rows = [row for row in case.before]
    if case.rollback:
        target = assign.Target(assign.ROLLBACK)
        wanted = rows[-2] if len(rows) > 1 and rows[-2].version else None
    else:
        target = assign.Target(assign.ASSIGN, f"pair@{case.version}", case.mode)
        wanted = Row(1, case.version, case.mode)
    now = rows[-1] if rows and rows[-1].version else None
    alike = wanted is not None and now is not None and (
        (now.version, now.mode or "live", now.symbols)
        == (wanted.version, wanted.mode or "live", wanted.symbols)
    )  # fmt: skip
    passes = wanted is not None and not alike and not (needs(case, wanted.mode) & case.closed)

    async def work() -> dict[str, Any] | None:
        async with slot.service() as service:
            low = {"max_order_value": "1"} if "limits" in case.closed else {}
            desk = Desk(slot, service, environment=case.environment, **low)
            desk.opened = [{"id": 1}] if "no_open_orders" in case.closed else []
            return await change(slot, desk, target)

    real = db.version
    with pytest.MonkeyPatch.context() as patch:
        for name in GATES:
            answer = (name not in case.closed, f"{name}.")
            patch.setattr(evidence, name, lambda *args, answer=answer: answer)
        refit = 1 if case.refit else None
        patch.setattr(db, "version", lambda *args: {**real(*args), "refit_of": refit})
        asyncio.run(work())
    with db.connect(slot.settings) as conn:
        stored = db.assignments(conn, KEY, 10)
    assert (len(stored) == len(rows) + 1) is passes, f"LIV-R26: {len(stored)} rows\n{case}"
    if passes and wanted is not None:
        kept = Row(1, stored[0]["version"], stored[0]["run_mode"],
                   stored[0]["symbols"] and tuple(stored[0]["symbols"]))  # fmt: skip
        assert kept == wanted._replace(hour=1), f"LIV-R26: stored {kept}\n{case}"


# -- LIV-R27: live is for demo accounts --------------------------------------------------------------


class Account(NamedTuple):
    connector: str
    environment: str = "SANDBOX"
    host: str | None = None  # the class of the connector sends there; None: to its own demo host
    there: bool = True  # whether the account is stored


def account_of(draw: Drawn) -> Account:
    connectors = (*DEMO_ENDPOINTS, "okx-sandbox", "bybit-sandbox", "fake", "binance", "nobody")
    hosts = (None, None, "api.binance.com", "demo-api.binance.com.evil.example")
    return Account(draw.choice(connectors), draw.choice(("SANDBOX", "SANDBOX", "LIVE")),
                   draw.choice(hosts), draw.randint(0, 9) > 0)  # fmt: skip


@a_tenth(
    drawn(account_of),
    Account("binance-demo"),
    Account("binance-demo", host="api.binance.com"),
    Account("okx-sandbox"),
    Account("binance", "LIVE"),
)
def test_liv_r27_live_is_for_demo_accounts(case: Account) -> None:
    """With every gate passed, ``--mode live`` is stored for a stored account of a connector of the
    list of demo endpoints whose class sends to its host there, and for no other one."""
    slot, served = home().fresh(), venue_double.CLASSES
    proved = (
        case.there
        and case.environment == "SANDBOX"
        and case.connector in served
        and case.connector in DEMO_ENDPOINTS
        and case.host is None
    )

    async def work() -> tuple[str | None, int]:
        async with slot.service() as service:
            desk = Desk(slot, service)
            desk.kept = None if not case.there else AccountDocument(
                connector=case.connector, account="main", created_at=T0, updated_at=T0,
                environment=Environment(case.environment))  # fmt: skip
            target = assign.Target(assign.ASSIGN, "pair@1", "live")
            code = None
            try:
                found = await assign.preview(slot.settings, desk, KEY, target, clock=slot.clock)
                await assign.confirm(slot.settings, desk, KEY, target, found["preview_id"], "t:t",
                                     clock=slot.clock)  # fmt: skip
            except ConnectorError as error:
                code = error.code
            with db.connect(slot.settings) as conn:
                return code, len(db.assignments(conn, KEY, 10))

    with pytest.MonkeyPatch.context() as patch:
        for name in GATES:
            patch.setattr(evidence, name, lambda *args: (True, "passed."))
        if case.host is not None and case.connector in served:
            other = venue_double.venue_class(
                case.connector, base_urls={Environment.SANDBOX: f"https://{case.host}"}
            )
            # The account of the gates keeps its own class; only the proof looks at this one.
            real = choice.require_demo

            def elsewhere(*args: Any) -> None:
                with pytest.MonkeyPatch.context() as inner:
                    venue_double.serve(inner, other)
                    real(*args)

            patch.setattr(choice, "require_demo", elsewhere)
        code, stored = asyncio.run(work())
    wanted = (None, 1) if proved else ("LIVE_SESSION_DEMO_ONLY", 0)
    assert (code, stored) == wanted, f"LIV-R27: {code}, {stored} rows\n{case}"


# -- LIV-R28: an assignment from before runs as before -----------------------------------------------

#: The assignments that a home of before this change can hold.
HISTORIES = {
    "one": (Row(0, 1),),
    "switch": (Row(0, 1), Row(3, 2)),
    "first": (Row(3, 2),),
    "taken away": (Row(0, 1), Row(3, 0)),
    "back": (Row(0, 1), Row(3, 2), Row(4, 1)),
}
HELD: tuple[dict[str, str], ...] = ({}, {"BTCUSDT": "1", "ETHUSDT": "0.25"})
#: What the code of before the change answered (commit e045e882): the first 8 hex of the SHA-256 of
#: each answer, in the order of the cases below. A change here is a change of the orders, of a gate or
#: of a ``preview_id`` that a person holds.
OLD_PREVIEWS = {
    "one": ("a789a9bf 412b9069 62924c60 e97bad8f 895e3e47 dbecef71 cd256ed4 5da5799e"),
    "switch": ("c1d27490 4d917a73 13f0e92d 9d469d5b c9d50634 37e0698d b5c4a9fc 5acf93cb"),
    "first": ("867c9b93 b1bf024e dd3f57d7 d3173d1d f1f33c53 cf5c5f61 4474c090 a4c988db"),
    "taken away": ("b96a06b1 7ca88b27 4a507d67 d87ce5a6 44cdd64b fb608dca 97cd7d1c 29bfcc6d"),
    "back": ("7c20b70b f08622e9 09371780 5bb78068 93fb9556 e349e970 fee554ae 68d66ba5"),
}
OLD_RUNS = {
    "one": (
        "3d197798 41a5e9a9 3d197798 41a5e9a9 74cafdee e32b7fcf 74cafdee e32b7fcf "
        "e7b245ea 0f357030 925d59c5 41a5e9a9 e303d980 d68b5557 2c3118ea e32b7fcf "
        "f49067d7 2023837a f49067d7 2023837a 6a3031dd 17b3766d 6a3031dd 17b3766d "
        "e7b245ea 0f357030 91d30ed9 2023837a e303d980 d68b5557 f515c82c 17b3766d"
    ),
    "switch": (
        "c606a211 d8a7b349 310ce95a 41a5e9a9 e928930d 4dcff350 310ce95a e32b7fcf "
        "215c7ca2 d324370a 310ce95a 41a5e9a9 d8b2e1be bbee1353 310ce95a e32b7fcf "
        "3291d9ab cc6f7909 310ce95a 2023837a 4627f4d6 379243fc 310ce95a 17b3766d "
        "f8d7614a 2e500e8a 310ce95a 2023837a f34d1267 41395567 310ce95a 17b3766d"
    ),
    "first": (
        "c606a211 d8a7b349 310ce95a 41a5e9a9 e928930d 4dcff350 310ce95a e32b7fcf "
        "adee1121 63780394 310ce95a 41a5e9a9 c690d7bb f9d940ba 310ce95a e32b7fcf "
        "3291d9ab cc6f7909 310ce95a 2023837a 4627f4d6 379243fc 310ce95a 17b3766d "
        "adee1121 63780394 310ce95a 2023837a c690d7bb f9d940ba 310ce95a 17b3766d"
    ),
    "taken away": (
        "90261974 90261974 52d2077c 41a5e9a9 90261974 90261974 52d2077c e32b7fcf "
        "90261974 90261974 52d2077c 41a5e9a9 90261974 90261974 52d2077c e32b7fcf "
        "90261974 90261974 52d2077c 2023837a 90261974 90261974 52d2077c 17b3766d "
        "90261974 90261974 52d2077c 2023837a 90261974 90261974 52d2077c 17b3766d"
    ),
    "back": (
        "c606a211 d8a7b349 310ce95a 41a5e9a9 74cafdee e32b7fcf 74cafdee e32b7fcf "
        "215c7ca2 d324370a 310ce95a 41a5e9a9 2d11f4c0 6123728b 2c3118ea e32b7fcf "
        "3291d9ab cc6f7909 310ce95a 2023837a 6a3031dd 17b3766d 6a3031dd 17b3766d "
        "f8d7614a 2e500e8a 310ce95a 2023837a 8309284f ebc96b5e f515c82c 17b3766d"
    ),
}


def digest(answer: Any) -> str:
    return hashlib.sha256(json.dumps(answer, sort_keys=True).encode()).hexdigest()[:8]


def old_home(history: str, held: int, resting: bool, hour: int) -> Home:
    slot = home().fresh()
    slot.venue.held = {symbol: Decimal(qty) for symbol, qty in HELD[held].items()}
    for row in HISTORIES[history]:
        slot.assign(row)
    slot.now = bar_at(hour) + timedelta(minutes=1)
    if resting:
        slot.venue.add_order("other")
    return slot


def old_previews(slot: Home) -> list[Any]:
    """The ``preview_id``, the gates and the orders of each change, or its refusal."""
    targets = (assign.Target(assign.ASSIGN, "pair@1"), assign.Target(assign.ASSIGN, "pair@2"),
               assign.Target(assign.ROLLBACK), assign.Target(assign.UNASSIGN))  # fmt: skip

    async def work() -> list[Any]:
        said: list[Any] = []
        async with slot.service() as service:
            for target in targets:
                try:
                    found = await assign.preview(
                        slot.settings, service, KEY, target, clock=slot.clock
                    )
                except Exception as error:
                    said.append([type(error).__name__, str(error)])
                    continue
                gates = [[gate["gate"], gate["ok"]] for gate in found["gates"]]
                said.append([found["preview_id"], gates, found["trades"]])
        return said

    return asyncio.run(work())


def old_run(slot: Home, hour: int, named: str | None, dry: bool) -> dict[str, Any]:
    """The report without the field ``run_mode``, what the venue got and what is stored."""
    report: Any
    try:
        report = asyncio.run(slot.run(hour, dry_run=dry, strategy=named))
        report.pop("run_mode")  # new, and beside what a run of before said
        for row in report["orders"]:  # new too (CAP-R6): the price of the check, and no cut here
            assert Decimal(row.pop("trusted_price")) > 0
            assert row.pop("reduced") is None
    except ConfigError as error:
        report = [type(error).__name__, str(error)]
    return {"report": report, "sends": slot.sends(), "decisions": slot.decisions()}


@pytest.mark.parametrize("history", HISTORIES)
def test_liv_r28_an_old_assignment_runs_as_before(history: str) -> None:
    """Every case of the grid: what is held, an order that rests, the bar, the route and the mode."""
    homes = list(itertools.product((0, 1), (False, True), (3, 4)))
    for case, wanted in zip(homes, OLD_PREVIEWS[history].split(), strict=True):
        found = old_previews(old_home(history, *case))
        assert digest(found) == wanted, f"LIV-R28: {history} {case} previews {found}"
    runs = list(itertools.product(homes, (None, "pair@1"), (False, True)))
    for (case, named, dry), wanted in zip(runs, OLD_RUNS[history].split(), strict=True):
        answer = old_run(old_home(history, *case), case[-1], named, dry)
        assert digest(answer) == wanted, f"LIV-R28: {history} {case} {named} {dry}: {answer}"


# -- LIV-R29: only the chosen symbols trade ----------------------------------------------------------


class Pick(NamedTuple):
    version: int
    symbols: tuple[str, ...] | None
    held: tuple[tuple[str, str], ...] = ()
    paper: bool = False


def pick_of(draw: Drawn) -> Pick:
    held = tuple(
        (symbol, draw.choice(("0.1", "0.5", "1.5"))) for symbol in PAIR if draw.randint(0, 1)
    )
    return Pick(draw.choice((1, 2)), draw.choice(PICKS), held, bool(draw.randint(0, 1)))


@a_tenth(
    drawn(pick_of),
    Pick(1, ("BTCUSDT",)),
    Pick(1, ("BTCUSDT",), (("ETHUSDT", "0.5"),)),
    Pick(2, None),
)
def test_liv_r29_only_the_chosen_symbols_trade(case: Pick) -> None:
    """The target of a chosen symbol is the one of the version, of every other symbol 0; the orders
    follow: another symbol is only sold, down to nothing, and a chosen one is bought no larger."""
    slot, held = home().fresh(), {symbol: Decimal(qty) for symbol, qty in case.held}
    slot.venue.held = dict(held)
    slot.assign(Row(0, case.version, "paper" if case.paper else "live", case.symbols))
    report = asyncio.run(slot.run(1, dry_run=False))
    chosen, weights = set(case.symbols or PAIR), WEIGHTS[case.version]
    wanted = {symbol: weight if symbol in chosen else 0.0 for symbol, weight in weights.items()}
    ((_, dry, _, net),) = slot.decisions()
    assert (net, dry) == (wanted, int(case.paper)), f"LIV-R29: stored {net}\n{case}"
    # The account is worth 100000 and what it holds, all at 60000.
    worth = Decimal(100000) + sum(held.values()) * 60000
    moved = {o["symbol"]: Decimal(o["qty"]) * (1 if o["side"] == "BUY" else -1)
             for o in report["orders"]}  # fmt: skip
    for symbol, weight in wanted.items():
        after = held.get(symbol, Decimal(0)) + moved.get(symbol, Decimal(0))
        target = worth * Decimal(str(weight)) / 60000
        assert abs(after - target) * 60000 <= worth / 100, (
            f"LIV-R29: {symbol} goes to {after}, not to {target}\n{case}\n{moved}"
        )
    run = strategy_run.load(slot.settings, f"pair@{case.version}")
    holdings = {symbol: (float(qty), 60000.0) for symbol, qty in held.items()}
    whole = decide.signal_version(slot.settings, run, cash=100000.0, holdings=holdings,
                                  bar=bar_at(1))  # fmt: skip
    same = decide.signal_version(slot.settings, run, cash=100000.0, holdings=holdings,
                                 bar=bar_at(1), symbols=case.symbols)  # fmt: skip
    assert same.members == whole.members, f"LIV-R29: the version decided on other data\n{case}"


# -- LIV-R31: paper time is no sandbox time ----------------------------------------------------------


class Time(NamedTuple):
    #: ``(day, row)``: what the account runs from that day on, up to the day 20.
    rows: tuple[Row, ...]
    symbols: tuple[str, ...] | None = None  # those of the change that asks


def time_of(draw: Drawn) -> Time:
    return Time(rows_of(draw, draw.randint(0, 8), 19), draw.choice(PICKS))


@a_tenth(
    drawn(time_of),
    Time((Row(13, 1, "live"),)),
    Time((Row(13, 1, "paper"),)),
    Time((Row(0, 1, "live", ("BTCUSDT",)), Row(7, 1)), ("ETHUSDT",)),
)
def test_liv_r31_paper_time_is_no_sandbox_time(case: Time) -> None:
    """The sandbox stage counts the days whose row had the version, sent its orders and ran all of the
    symbols that the change asks for: all of the version's when it names none."""
    slot = home().fresh()
    for row in case.rows:
        slot.assign(row._replace(hour=row.hour * 24))
    wanted = set(case.symbols) if case.symbols is not None else None
    days = 0
    for day in range(20):  # each day alone: the row in force at its start
        row = in_force(case.rows, day)
        if row is None or row.version != 1 or row.mode == "paper":
            continue
        days += row.symbols is None or (wanted is not None and wanted <= set(row.symbols))
    view = {"key": KEY, "connector": "binance-demo", "environment": "SANDBOX"}
    ctx = evidence.Context(slot.settings, bar_at(20 * 24), [view], lambda key: [])
    with db.connect(slot.settings) as conn:
        found = evidence.sandbox_progress(ctx, conn, "pair", 1, "binance", case.symbols)
    assert found["days"] == days, f"LIV-R31: {found['days']} days, not {days}\n{case}"
