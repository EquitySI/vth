"""The rules of a live session on a venue without MARKET orders (Spec 33 sections 10.1 and 14.9), one
test per rule; a failure starts with the rule.

``LIV-R21``: the price of a LIMIT order at the close, and its value within every cap. What the rule
expects is worked out here in whole numbers, never with the code under test. ``LIV-R22``: no bar is
decided while an order of the runner rests, and one is cancelled once. It is judged by what the venue
holds, never by what the session says of itself. ``LIV-R23``: who may use this price.
"""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
from collections import Counter
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest
from python import venue_double

from logic import limit_cases, resting_world, saved
from logic.every import Drawn, drawn, every
from logic.live_world import HOUR, Story, named
from logic.resting_world import MOMENTS, Rest, RestingWorld, played
from logic.test_live_session_rules import difference, r10, r14, r15, r19, story_of
from vector_trading.connectors import registry
from vector_trading.connectors.models import OrderRequest, OrderType, Side, TimeInForce
from vector_trading.errors import ConfigError
from vector_trading.services import live, live_orders
from vector_trading.services.live_session_base import Files, Options
from vector_trading.services.paper import SignalBar

KEY = "dnse-sandbox:main"
BAR = datetime(2026, 1, 5, 9, tzinfo=UTC)
PERCENT = Decimal("0.01")
#: How many cases of each kind a test ran: the log of the gate shows it for each test and part.
DRAWN: Counter[str] = Counter()


@pytest.fixture(autouse=True)
def counted() -> Iterator[None]:
    DRAWN.clear()
    yield
    if DRAWN:
        sys.stdout.write(f"DRAWN {json.dumps(DRAWN)}\n")


def said(rule: str, case: object, expected: object, got: object) -> str:
    return f"{rule}: {case}, expected {expected}, got {got}"


def done(work: Coroutine[Any, Any, Any]) -> Any:
    """The answer of a coroutine that waits for nothing."""
    try:
        work.send(None)
    except StopIteration as end:
        return end.value
    raise AssertionError("it waited")


# -- LIV-R21: the price and the cap ------------------------------------------------------------------


class Priced(NamedTuple):
    """One intent of a bar. The amounts of money are whole hundredths."""

    side: str
    close: int
    tick: int
    lot: int
    qty: int
    cap: int


def limit_of(case: Priced) -> int:
    """The nearest whole tick at or above the close for a BUY, at or below it for a SELL."""
    ticks, rest = divmod(case.close, case.tick)
    return (ticks + (case.side == "BUY" and rest > 0)) * case.tick


def priced(rng: Drawn) -> Priced:
    """Most closes lie on a tick or one hundredth beside it, and most caps at the value or beside it."""
    tick, lot = rng.choice((1, 5, 100, 1000, 5000, 10000)), rng.choice((1, 10, 100))
    ticks = rng.randint(0, rng.choice((1000, 1000, 1000, 1)))  # some closes lie below one tick
    close = ticks * tick + rng.choice((0, 0, 1, -1, rng.randint(0, tick)))
    qty = rng.randint(1, 50) * lot + rng.choice((0, 0, 0, 0, 0, 1))
    case = Priced(rng.choice(("BUY", "SELL")), max(1, close), tick, lot, qty, 1)
    near = qty * rng.choice((limit_of(case), limit_of(case), case.close))
    return case._replace(cap=max(1, near + rng.choice((0, 0, 1, -1, tick, -tick, 10**9))))


def class_of(case: Priced) -> str:
    """The side, where the close lies, the cap against the value at the limit, and the lot."""
    limit = limit_of(case)
    over = case.cap - case.qty * limit
    place = "on a tick" if case.close % case.tick == 0 else "between ticks"
    cap = {0: "at the value", -1: "1 below"}.get(over, "above" if over > 0 else "below")
    lot = "whole lots" if case.qty % case.lot == 0 else "odd lot"
    return ", ".join((case.side, place, f"cap {cap}" if limit else "no price", lot))


class Desk:
    """The connector service as one decision sees it: it keeps what it was asked and given."""

    demo_only = True

    def __init__(self, case: Priced) -> None:
        self.case = case
        self.asked: list[str] = []
        self.sent: list[OrderRequest] = []

    def get_account(self, key: str) -> dict[str, Any]:
        return {"environment": "SANDBOX"}

    async def account_snapshot(self, key: str) -> dict[str, Any]:
        return {"cash": "1000000000", "positions": []}

    async def instruments(self, key: str) -> list[dict[str, Any]]:
        raise AssertionError("LIV-R21: the whole list of instruments was asked for")

    async def instrument(self, key: str, symbol: str) -> dict[str, Any]:
        self.asked.append(symbol)
        lot = str(self.case.lot)
        return {"symbol": symbol, "tick_size": str(self.case.tick * PERCENT), "step_size": lot,
                "min_qty": lot, "max_qty": "0", "min_notional": "0"}  # fmt: skip

    async def submit(self, key: str, order: OrderRequest, **rest: Any) -> dict[str, Any]:
        self.sent.append(order)
        ack = {"status": "NEW", "venue_order_id": "1001", "warnings": [], "duplicate": False}
        return {"risk": {"checks": []}, "ack": ack}


#: The settings of a home without a store: nobody picked an execution profile for an account.
NO_STORE = SimpleNamespace(db_path=Path(__file__).with_name("no-store.db"))


def decide(
    patch: pytest.MonkeyPatch, case: Priced, desk: Desk | None = None, **style: Any
) -> tuple[Desk, dict[str, Any]]:
    """The real ``run_live`` on one bar with one intent."""
    delta = float(case.qty if case.side == "BUY" else -case.qty)
    intent = {"symbol": "HPG", "delta_qty": delta, "reason": "REBALANCE"}
    closes = {"HPG": case.close / 100, "FPT": 99.0}
    signal = SignalBar(BAR, "steady", "vn", [], [intent], [], closes, "60m", BAR)
    desk = desk or Desk(case)
    patch.setattr(live, "signal_bar", lambda *args, **kwargs: signal)
    report = done(
        live.run_live(
            NO_STORE,  # type: ignore[arg-type]
            service=desk,  # type: ignore[arg-type]
            target=KEY,
            alpha="steady",
            dataset="feed",
            max_order_value=case.cap / 100,
            dry_run=False,
            clock=lambda: BAR + timedelta(minutes=2),
            **style,
        )
    )
    return desk, report


@pytest.fixture(scope="module", autouse=True)
def no_version() -> Iterator[None]:
    """The account runs an alpha: no strategy database is opened."""

    async def plan(*args: Any, **kwargs: Any) -> Any:
        return live._Plan()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(live, "_plan", plan)
        yield


AT_THE_CAP = Priced("BUY", 25_040_00, 100_00, 100, 100, 2_510_000_00)


@every(
    drawn(priced, size=24),
    AT_THE_CAP,
    AT_THE_CAP._replace(cap=2_509_999_00),
    AT_THE_CAP._replace(side="SELL"),
    AT_THE_CAP._replace(qty=101),
    AT_THE_CAP._replace(side="SELL", close=99_00),
)
def test_liv_r21_the_price_and_the_cap(case: Priced) -> None:
    """LIV-R21: LIMIT at the close of the bar, a BUY rounded up to the tick and a SELL down, and only
    when its value at that price is within the cap. Close 25,040, tick 100, 100 shares: BUY at 25,100
    with the cap 2,510,000, and nothing with 2,509,999."""
    DRAWN.update(["LIV-R21", class_of(case)])
    limit = limit_of(case)
    goes = limit > 0 and case.qty % case.lot == 0 and case.qty * limit <= case.cap
    with pytest.MonkeyPatch.context() as patch:
        desk, report = decide(patch, case, order_style="limit_at_close")
    sent = [(order.side, order.type, order.tif, order.qty, order.limit_price)
            for order in desk.sent]  # fmt: skip
    wanted = (Side(case.side), OrderType.LIMIT, TimeInForce.DAY, Decimal(case.qty), limit * PERCENT)
    assert sent == [wanted] * goes, said("LIV-R21", case, [wanted] * goes, sent)
    counts = (len(report["orders"]), len(report["rejected"]), report["errors"], desk.asked)
    expected = (int(goes), int(not goes), [], ["HPG"])
    assert counts == expected, said("LIV-R21", case, expected, counts)


def test_a_scaled_close_is_the_price_it_stands_for() -> None:
    """LIV-R21: a close of 32.2 thousand is 32,200 on its tick, also when its float is a hair above or
    below, so no order is a tick away from it."""
    for close in (32.2 * 1000, 32.3 * 1000, 16.1 * 1000, 25_040.0, 0.07):
        clean = live_orders.close_price(close)
        assert clean == Decimal(repr(round(close, 6))), f"LIV-R21: {close!r}, got {clean}"
        for side in Side:
            assert live_orders.limit_price(side, clean, Decimal("0.01")) == clean


def test_saved_limit_answers() -> None:
    """The real code answers as the proved model of ``proofs/lean/Limit`` did."""
    for case, expected in saved.answers("limit"):
        got = limit_cases.answer(case)
        assert got == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


# -- LIV-R22: no order rests under a new decision ----------------------------------------------------

#: How often a session calls each new port within a story, about.
CALLS = {"open": 6, "cancel": 3}


def rest_of(rng: Drawn) -> Rest:
    """A story of the session, more trouble with the list and the cancel, and when orders are filled."""
    story = story_of(rng)
    plan = dict(story.plan) if rng.randint(0, 1) else {}
    for _ in range(rng.randint(0, 3)):
        port = rng.choice(sorted(CALLS))
        what = rng.choice(MOMENTS[port])
        if "hangs" in what and rng.randint(0, 9):  # each costs 50 ms of real time
            what = "no answer"
        plan[(port, rng.randint(1, CALLS[port]))] = what
    if not rng.randint(0, 3):  # one story in four is in doubt
        plan.update({("submit", n): "extra" for n in range(1, rng.choice((1, 3)) + 1)})
        plan[("open", rng.choice((1, 1, 2)))] = "in doubt"
    if rng.randint(0, 2):
        story = story._replace(away=(), out=())
    fills = tuple(rng.choice((-1, -1, 0, 1200, HOUR - 30, HOUR, HOUR + 1500))
                  for _ in range(rng.randint(1, 3)))  # fmt: skip
    return Rest(story._replace(plan=plan, bars=rng.choice((2, 3, 3))), fills)


def told(world: RestingWorld) -> str:
    rows = "\n".join(str(tuple(event)) for event in world.book.events)
    return f"{world.case}\nended with {world.stop}\n{rows}"


def r22(world: RestingWorld) -> None:
    """At each claim and each decision every order of an earlier bar is final at the venue. At most one
    cancel of an order leaves, and none after a list in doubt."""
    book, claimed, doubt = world.book, -1, False
    since: dict[Any, float] = {named(order_id): at for order_id, at in book.since.items()}
    until: dict[Any, float] = {named(order_id): at for order_id, at in book.until.items()}
    cancels: Counter[Any] = Counter()
    for event in book.events:
        order = (event.bar, event.number)
        new = event.what == "decide"
        if event.what == "state" and event.said[1] == "deciding" and event.bar != claimed:
            new, claimed = True, event.bar  # a later start shows the same bar again
        if new:
            rests = [one for one, at in since.items() if one[0] < event.bar and at <= event.at
                     and event.at < until.get(one, event.at + 1)]  # fmt: skip
            assert not rests, f"LIV-R22: {event} while {rests} is open\n{told(world)}"
        elif event.what == "open":
            doubt = event.said[0]
        elif event.what == "cancel":
            cancels[order] += 1
            assert cancels[order] == 1, f"LIV-R22: {order} is cancelled twice\n{told(world)}"
            assert not doubt, f"LIV-R22: {event} in doubt\n{told(world)}"
        if event.what in ("open", "cancel"):
            assert world.signed_in(event.at), f"LIV-R19: {event}\n{told(world)}"


def kinds_of(world: RestingWorld) -> list[str]:
    """What this story had, for the count of the drawn cases."""
    events, book = world.book.events, world.book
    looks = [event for event in events if event.what == "open"]
    rows = {(e.bar, e.number): e.said for e in events if e.what == "cancel_row"}
    left = [(e.bar, e.number) for e in events if e.what == "cancel"]
    bars = [e.bar if e.bar > 0 and e.what in ("decide", "state") else 0 for e in events]
    again = [i for i, event in enumerate(events) if event.what == "start" and event.start > 0]
    known = {(e.bar, e.number) for e in events if e.what == "settled" and e.said == "at_venue"}
    known |= {named(row["client_order_id"]) for row in book.audit
              if (row.get("result") or {}).get("venue_order_id")}  # fmt: skip
    found = {
        "an open order": any(look.said[1] for look in looks),
        "a cancel without a clear answer": any(
            rows.get(order) not in ("done", "ORDER_REJECTED") for order in left
        ),
        "a restart between two bars": any(
            0 < max(bars[:i], default=0) < max(bars[i:]) for i in again
        ),
        "in doubt": any(look.said[0] for look in looks),
        "in doubt, the earlier fault": any(
            look.said[0] and known.isdisjoint(look.said[1]) for look in looks
        ),
    }
    return [kind for kind, there in found.items() if there]


def goes_on(world: RestingWorld) -> None:
    """Once nothing goes wrong any more, each later bar is decided unless an order that had its one
    cancel still rests: a session that decides nothing would keep the rule above."""
    assert world.stop is not None
    story, book = world.story, world.book
    if world.stop["code"] == "LIVE_SESSION_FAILING":  # three refused bars, or slow ones, in a row
        assert sum("submit" in str(e.said) or "hangs" in str(e.said)
                   for e in book.events if e.what == "trouble") >= 3  # fmt: skip
        return
    assert world.stop["code"] == "LIVE_SESSION_STOPPED", told(world)
    refused = [event.at for event in book.events if event.what == "refused"]
    if refused and not any(until > refused[-1] for _, until in story.out):
        return  # nobody signed in again
    trouble = [event.at for event in book.events if event.what in ("trouble", "start")]
    quiet = max([*trouble, *(until for _, until in (*story.away, *story.out))])
    decided = [event.bar for event in book.events if event.what == "decide"]
    #: An order whose cancel left, or that may have had one: the mark was on disk when it died.
    spent = {(e.bar, e.number) for e in book.events if e.what in ("cancel", "mark")}
    for bar in range(1, story.bars + 1):
        if bar * HOUR <= quiet + HOUR:
            continue
        stuck = [i for i in book.since if named(i) in spent and named(i)[0] < bar
                 and book.until.get(i, world.end) >= bar * HOUR]  # fmt: skip
        assert stuck or bar in decided, f"LIV-R22: {bar} is left out\n{told(world)}"


@pytest.fixture(autouse=True)
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    venue_double.serve(monkeypatch, *venue_double.CLASSES.values())


ONE = Story(orders=1, bars=3)
DOUBT = ONE._replace(plan={("submit", 1): "extra", ("open", 1): "in doubt"})


@every(
    drawn(rest_of, size=64),
    Rest(ONE),
    Rest(ONE._replace(plan={("cancel", 1): "stays"})),
    Rest(ONE._replace(plan={("cancel", 1): "lost"})),
    Rest(ONE._replace(plan={("cancel", 1): "not sent"})),
    Rest(ONE._replace(plan={("cancel", 1): "dies after"})),
    Rest(ONE._replace(plan={("open", 1): "in doubt"})),
    Rest(DOUBT),
    Rest(
        Story(
            {("audit", 1): "dies after", ("submit", 4): "dies before", ("open", 1): "in doubt"},
            orders=2,
            bars=3,
            step=900,
            down=200,
        ),
        (-1, 5100),
    ),
    parts=4,
)
def test_liv_r22_no_order_rests_under_a_new_decision(case: Rest) -> None:
    with played(case) as world:
        DRAWN.update(["LIV-R22", *kinds_of(world)])
        for check in (r22, goes_on, r10, r14, r15, r19):
            check(world)


def seen(world: RestingWorld, what: str) -> list[tuple[int, int]]:
    return [(event.bar, event.number) for event in world.book.events if event.what == what]


def test_an_open_order_is_cancelled_and_the_bar_is_decided() -> None:
    """LIV-R22: BUY open, cancel, ``CANCELED``: the bar is decided, and the account is read after it."""
    with played(Rest(ONE)) as world:
        assert seen(world, "submit") == [(1, 1), (2, 1), (3, 1)]
        assert seen(world, "cancel") == [(1, 1), (2, 1)]
        kinds = [
            e.what for e in world.book.events if e.what in ("cancel", "open", "shown", "decide")
        ]
        after = kinds[kinds.index("cancel") :]
        assert after[:5] == ["cancel", "open", "shown", "decide", "shown"], told(world)


@pytest.mark.parametrize("what", ["stays", "lost", "dies after"])
def test_an_order_that_stays_open_skips_each_bar_and_gets_one_cancel(what: str) -> None:
    """LIV-R22: the cancel is sent and the order is still open: the bar is skipped with its reason, and
    so is each later one. No second cancel leaves, also after a crash."""
    if what == "dies after":
        case = Rest(
            ONE._replace(plan={("cancel", 1): "stays", ("audit", 2): "dies before"}, bars=4)
        )
    else:
        case = Rest(ONE._replace(plan={("cancel", 1): what}, bars=4))
    with played(case) as world:
        r22(world)
        assert (seen(world, "submit"), seen(world, "cancel")) == ([(1, 1)], [(1, 1)])
        bar = (Files(world.home, live.AccountRef.parse(KEY)).read() or {})["bar"]
        assert (bar["state"], bar["reason"]) == ("skipped", "an earlier order is still open")


def test_in_doubt_no_cancel_is_sent_and_the_bar_is_skipped() -> None:
    plan = {("open", n): "in doubt" for n in range(1, 9)}
    with played(Rest(ONE._replace(plan=plan))) as world:
        assert (seen(world, "submit"), seen(world, "cancel")) == ([(1, 1)], [])
        bar = (Files(world.home, live.AccountRef.parse(KEY)).read() or {})["bar"]
        assert (bar["state"], bar["reason"]) == ("skipped", "an earlier order is still open")


def test_in_doubt_no_cancel_is_sent_and_no_bar_is_decided() -> None:
    """LIV-R22: in doubt no cancel is sent and the bar is skipped."""
    with played(Rest(DOUBT)) as world:
        assert (seen(world, "submit"), seen(world, "cancel")) == ([(1, 1), (3, 1)], [(1, 1)])
        assert seen(world, "decide") == [(1, -1), (3, -1)], told(world)


def test_what_is_a_doubt() -> None:
    now, day = BAR + timedelta(hours=30), timedelta(hours=24)
    old, new = now - day - timedelta(seconds=1), now - day

    def doubt(number: str | None, at: datetime, numbers: dict[str, list[str]], *extra: str) -> bool:
        listed = [{"client_order_id": "other", "venue_order_id": number, "status": "NEW"}]
        return live_orders.resting(listed, {"ours": at}, numbers, extra, now).doubt

    assert doubt("7", new, {"7": ["ours"]})
    assert not doubt("7", new, {"8": ["ours"]})
    assert doubt("7", new, {}, "ours")
    assert doubt(None, new, {"8": ["ours"]})
    for number, numbers, extra in (
        ("7", {"7": ["ours"]}, ()),
        ("7", {}, ("ours",)),
        (None, {}, ()),
    ):
        assert not doubt(number, old, numbers, *extra)


def test_a_process_that_dies_at_any_step_leaves_no_order_under_a_new_bar() -> None:
    """Before and after every file write and every request; then once more where the comeback is."""
    for base in (Rest(ONE), Rest(ONE._replace(plan={("cancel", 1): "stays"}), (2 * HOUR + 60, -1))):
        with played(base) as world:
            calls = dict(world.book.calls)
        steps = [(port, number, what) for port, count in calls.items()
                 for number in range(1, count + 1) for what in ("dies before", "dies after")]  # fmt: skip
        assert len(steps) > 60
        for port, number, what in steps:
            for again in ({}, {(port, number + 1): what}):
                plan = {**base.story.plan, (port, number): what, **again}
                with played(base._replace(story=base.story._replace(plan=plan))) as world:
                    for check in (r22, goes_on, r10, r14):
                        check(world)


# -- the recorded runs of LIV-R22 --------------------------------------------------------------------

TESTS = Path(__file__).resolve().parents[1]
SAVED = Path(__file__).parent / "saved" / "live_limit"


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[dict[str, Any]]]:
    """What the recorder writes for the gate. It runs on its own, because it forks."""
    folder = tmp_path_factory.mktemp("runs")
    path = os.pathsep.join([str(TESTS), str(TESTS.parent)])
    command = [sys.executable, "-m", "logic.resting_world", str(folder)]
    subprocess.run(
        command, cwd=TESTS.parent, env={**os.environ, "PYTHONPATH": path}, check=True, timeout=100
    )
    return {
        file.stem: [json.loads(line) for line in file.read_text("utf-8").splitlines()]
        for file in folder.glob("*.ndjson")
    }


def test_saved_live_limit_runs(recorded: dict[str, list[dict[str, Any]]]) -> None:
    """The runs that ``proofs/tla/LiveLimit.tla`` accepted are still what the session does, and a death
    that the tests above raise tells the same story as a killed process."""
    kept = {file.stem: json.loads(file.read_text("utf-8")) for file in SAVED.glob("*.json")}
    assert sorted(kept) == sorted(recorded) == sorted(resting_world.RUNS), saved.ADVICE
    for name, lines in recorded.items():
        wrong = difference(kept[name], lines)
        assert not wrong, f"the run {name}, {wrong}. {saved.ADVICE}"
        wrong = difference(lines, resting_world.record(name, killed=False))
        assert not wrong, f"the run {name}, {wrong}"


# -- LIV-R23: who uses this price --------------------------------------------------------------------


class Listing(Desk):
    """The desk of a venue with a list of its instruments, as ``live run`` needs it."""

    def __init__(self, case: Priced, demo_only: bool) -> None:
        super().__init__(case)
        self.demo_only = demo_only  # type: ignore[misc]
        self.lists = 0

    async def instruments(self, key: str) -> list[dict[str, Any]]:
        self.lists += 1
        found = [await self.instrument(key, "HPG")]
        self.asked.clear()
        return found


SOURCE = Path(live.__file__).resolve().parents[1]
#: The one file that passes the price style, the one that knows it and the one that takes it.
KNOWS = {"live_session.py", "live_orders.py", "live.py"}

WHO: dict[str, tuple[bool, dict[str, Any], str]] = {
    # who asks: (a service in demo-only mode, what it passes, the orders that leave)
    "live run on a demo account": (True, {}, "MARKET"),
    "live run on a live account": (False, {}, "MARKET"),
    "a session on a venue with MARKET orders": (True, {"order_style": "market"}, "MARKET"),
    "a session on a venue without them": (True, {"order_style": "limit_at_close"}, "LIMIT"),
    "a live account": (False, {"order_style": "limit_at_close"}, "refused"),
}


@pytest.mark.parametrize("who", sorted(WHO))
def test_liv_r23_live_run_is_unchanged(who: str) -> None:
    """LIV-R23: only a live session on a proved demo account uses this price. ``live run`` keeps its
    orders, its list of instruments and its reference price."""
    demo_only, style, wanted = WHO[who]
    desk = Listing(AT_THE_CAP, demo_only)
    with pytest.MonkeyPatch.context() as patch:
        if wanted == "refused":
            with pytest.raises(ConfigError, match="on a demo account"):
                decide(patch, AT_THE_CAP, desk, **style)
            assert (desk.sent, desk.asked, desk.lists) == ([], [], 0), f"LIV-R23: {who}"
            return
        _, report = decide(patch, AT_THE_CAP, desk, **style)
    ((order,), (row,)) = desk.sent, report["orders"]
    price = Decimal(25_100) if wanted == "LIMIT" else None
    assert (order.type.value, order.limit_price) == (wanted, price), f"LIV-R23: {who}, got {order}"
    assert (desk.lists, desk.asked) == ((0, ["HPG"]) if price else (1, [])), f"LIV-R23: {who}"
    assert row["reference_price"] == ("25040" if price else "25040.0"), f"LIV-R23: {who}"


def test_liv_r23_the_connector_decides_and_no_option_does() -> None:
    """LIV-R23: what the connector declares turns the price on, whatever it is called; no option,
    setting or field does."""
    names = [name for name in venue_double.CLASSES if name != "dnse-sandbox"]
    for name in ("dnse-sandbox", *names):
        cls = registry.discover()[next(key for key in registry.discover() if key[0] == name)]
        document = SimpleNamespace(connector=name, environment=cls.capabilities.environments[0])
        limits_only = OrderType.MARKET not in cls.capabilities.order_types
        style = live_orders.style_of(document)  # type: ignore[arg-type]
        assert limits_only == (name == "dnse-sandbox"), name
        assert style == ("limit_at_close" if limits_only else "market"), f"LIV-R23: {name}"
    assert inspect.signature(live.run_live).parameters["order_style"].default == "market"
    assert "order_style" not in Options.__dataclass_fields__
    for path in SOURCE.rglob("*.py"):
        text = path.read_text("utf-8")
        assert path.name in KNOWS or not ("order_style" in text or "limit_at_close" in text), (
            f"LIV-R23: {path.name} knows the price of a session"
        )
