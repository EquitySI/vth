"""The rules of a venue that lacks a time in force, MARKET orders or market data, EXE-R23 to EXE-R26
(Spec 43 section 3), on the real runtime; a failure starts with the rule. What a rule expects is worked
out here from what the venue declares and what it got, never with the code under test.

``Bay`` is the account of EXE-R23 to EXE-R25: the connector service, the market and the clock in memory,
over a venue that fills orders in part. Each of its calls looks up in a plan what goes wrong at it.
EXE-R26 runs on the real ``ConnectorService`` and the real market source."""

from __future__ import annotations

import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import combinations, count
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, NamedTuple
from unittest import mock

import pytest
from exec_algos import SAVED_NAMES, in_core, stand_in

from logic import caps_cases
from logic.every import Drawn, drawn, every
from logic.exec_adapter import SYMBOL, at
from vector_trading.connectors.errors import (
    AccountHalted,
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    Constraints,
    Environment,
    OrderRequest,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.services.execution import runtime
from vector_trading.services.execution.errors import ExecutionError, ExecutionUnfilled
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.models import (
    Child,
    Decision,
    Finish,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    Wait,
    Window,
)
from vector_trading.services.execution.source import CoreSource
from vector_trading.services.settings import load_settings

TARGET, SLICE, PRICE = "bay:main", 300, Decimal(25_000)
LOT, FORTY = Decimal(100), Decimal(40)  # a lot, and a part of it that is filled
RULES = Constraints(SYMBOL, Decimal(10), LOT, LOT, Decimal(1_000_000), Decimal(0))
DAY, GTC, IOC, FOK = (TimeInForce[name] for name in ("DAY", "GTC", "IOC", "FOK"))
TIFS = tuple(TimeInForce)
#: Every set of times in force that a venue can declare.
SETS = tuple(some for size in range(1, len(TIFS) + 1) for some in combinations(TIFS, size))
LIMIT_ONLY, BOTH_TYPES = (OrderType.LIMIT,), tuple(OrderType)


def text(rule: str, case: object, expected: object, got: object) -> str:
    return f"{rule}: {case}, expected {expected}, got {got}"


# ---------------------------------------------------------------------- the account


class Died(BaseException):
    """The process is gone: no handler of the runtime survives it."""


@dataclass
class Order:
    request: OrderRequest
    filled: Decimal = Decimal(0)
    open: bool = True

    def fill(self, qty: Decimal) -> None:
        self.filled = min(self.request.qty, self.filled + qty)
        self.open = self.open and self.filled < self.request.qty


Plan = Mapping[tuple[str, int], str]
DEATHS = ("dies before", "dies after")
WORLD = ("part", "part", "all", "halt", "resume", "late")
#: What can happen at a call, besides that it works. "part" and "all" fill the newest order before the
#: call arrives; "late" lets one slice pass; "lost": the venue does not know the order, yet it rests.
MOMENTS: dict[str, tuple[str, ...]] = {
    "submit": (*DEATHS, *WORLD, "cap", "refused", "no answer"),
    "cancel": (*DEATHS, *WORLD, "refused", "lost"),
    "halted": ("part", "halt", "resume"),
    "open orders": (*DEATHS, *WORLD, "refused"),
    "fills": (*DEATHS, "refused"),
    "snapshot": (*DEATHS, *WORLD, "refused"),
    "sleep": (*DEATHS, *WORLD),
    "row": DEATHS,
}


class Bay:
    """One account at a venue that declares ``types`` and ``tifs``, and what wrong was done to it."""

    def __init__(
        self, types: tuple[OrderType, ...], tifs: tuple[TimeInForce, ...], plan: Plan | None = None
    ) -> None:
        self.types, self.tifs, self.plan = types, tifs, dict(plan or {})
        self.now, self.is_halted, self.dead = 0, False, False
        self.asks_day = False  # the algorithm itself asks for DAY
        self.calls: Counter[str] = Counter()
        self.orders: dict[str, Order] = {}
        self.unsure: set[str] = set()  # sent, and nobody heard an answer
        self.dry: list[OrderRequest] = []
        self.words: list[str] = []
        self.wrong: list[str] = []
        self.path = journal_path(HOME, *TARGET.split(":"))
        self.path.unlink(missing_ok=True)

    @property
    def sent(self) -> list[OrderRequest]:
        return [order.request for order in self.orders.values()]

    @property
    def rows(self) -> list[dict[str, Any]]:
        return ExecJournal(self.path).read("p1")

    def rests(self) -> list[str]:
        return [name for name, order in self.orders.items() if order.open]

    def moment(self, call: str) -> str:
        if self.dead:
            self.wrong.append(f"a dead process called {call}")
            raise Died
        self.calls[call] += 1
        what = self.plan.get((call, self.calls[call]), "")
        if what == "dies before":
            self.die()
        if what in ("part", "all") and self.orders:
            order = list(self.orders.values())[-1]
            if order.open:
                order.fill(FORTY if what == "part" else order.request.qty)
        elif what in ("halt", "resume"):
            self.is_halted = what == "halt"
        elif what == "late":
            self.now += SLICE
        elif what == "refused":
            raise VenueUnavailable("no answer")
        return what

    def die(self) -> None:
        self.dead = True
        raise Died

    def after(self, what: str) -> None:
        if what == "dies after":
            self.die()

    # -- the clock and the market

    def clock(self) -> datetime:
        return at(self.now)

    async def sleep_until(self, until: datetime) -> None:
        what = self.moment("sleep")
        self.now = max(self.now, int((until - at(0)).total_seconds()))
        self.after(what)

    async def constraints(self, target: str, symbol: str) -> Constraints:
        return RULES

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Any, ...]:
        """Four days with the same volume in every slice."""
        return tuple(
            (at(SLICE * slot + 1 - 86_400 * day), PRICE, Decimal(1))
            for day in range(4, 0, -1)
            for slot in range(4)
        )

    async def snapshot(self, target: str, symbol: str, moment: datetime) -> Snapshot:
        self.after(self.moment("snapshot"))
        touch = Quote(symbol, PRICE - 10, PRICE, Decimal(5), Decimal(5), moment)
        return Snapshot(moment, RULES, touch, (), PRICE)

    # -- the connector service

    def order_forms(self, target: str) -> tuple[Any, Any]:
        return self.types, self.tifs

    def supports_quote(self, target: str) -> bool:
        return True

    def halted(self, target: str) -> bool:
        self.moment("halted")
        return self.is_halted

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        what = self.moment("open orders")
        self.after(what)
        return [{"client_order_id": name, "status": "NEW"} for name in self.rests()]

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        self.after(self.moment("fills"))
        rows = [
            {"fill_id": name, "client_order_id": name, "qty": str(order.filled)}
            for name, order in self.orders.items()
            if order.filled
        ]
        return {"fills": rows, "cursor": None}

    async def cancel(self, target: str, client_order_id: str) -> dict[str, Any]:
        what = self.moment("cancel")
        if what == "lost" or client_order_id not in self.rests():
            raise UnknownOrderState("no such order", client_order_id=client_order_id)
        self.orders[client_order_id].open = False
        self.after(what)
        return {"canceled": True}

    async def submit(
        self, target: str, request: OrderRequest, *, dry_run: bool, reference_price: Any = None
    ) -> dict[str, Any]:
        """The halt, the caps, then the send journal, which hands an id to the venue once."""
        if dry_run:
            self.dry.append(request)
            return {"would_submit": True, "risk": {"checks": []}}
        name = request.client_order_id
        what = self.moment("submit")
        if self.is_halted:
            raise AccountHalted("halted")
        if what == "cap":
            raise ConstraintViolation(
                "over the cap", problems=[{"field": "max_order_value", "message": "over"}]
            )
        known = self.orders.get(name)
        if known is not None and known.request.content_key() != request.content_key():
            self.wrong.append(f"another order under the id {name}")
            raise DuplicateOrder("another order", client_order_id=name)
        if known is None:
            self.place(request)
            if what in ("no answer", "dies after"):
                self.unsure.add(name)
        self.after(what)
        if what == "no answer":
            raise UnknownOrderState("nobody knows", client_order_id=name)
        status = "NEW" if self.orders[name].open else "FILLED"
        return {"ack": {"status": status, "duplicate": known is not None}}

    def place(self, request: OrderRequest) -> None:
        """The venue takes the order. An order that comes as DAY and that no algorithm asked for stands
        in for another one: none of them may rest now."""
        if request.type not in self.types or request.tif not in self.tifs:
            self.wrong.append(f"{request.type} {request.tif} at a venue without it")
        for name, order in self.orders.items():
            if order.open and order.request.tif is DAY and not self.asks_day:
                self.wrong.append(
                    f"{request.client_order_id} sent while the day order {name} rests"
                )
        self.orders[request.client_order_id] = Order(request, open=request.tif is not IOC)

    # -- a run

    def run(self, parent: ParentOrder, algo: Any, *, dry_run: bool = False) -> dict[str, Any]:
        """One start of the command: its report, or the error it ends with, or nothing when it dies."""
        engine = runtime.ExecutionRuntime(
            self, self, self.clock, self.sleep_until, HOME, notify=self.words.append
        )
        self.dead, append, bay = False, ExecJournal.append, self

        def row(journal: ExecJournal, values: dict[str, Any]) -> None:
            what = bay.moment("row")
            append(journal, values)
            bay.after(what)

        with in_core(algo):
            ExecJournal.append = row  # type: ignore[method-assign]
            run = engine.run(parent, dry_run=dry_run)
            try:
                run.send(None)  # nothing here waits for real, so one step is the whole run
            except StopIteration as done:
                return dict(done.value)
            except ExecutionUnfilled as error:
                return dict(error.details)
            except (ExecutionError, ConnectorError) as error:
                return {"state": error.code, "details": error.details, "errors": [str(error)]}
            except Died:
                return {"state": "died"}
            finally:
                ExecJournal.append = append  # type: ignore[method-assign]
        raise AssertionError("the run waits")


_KEEP = tempfile.TemporaryDirectory(prefix="vth-exec-venue-", dir=caps_cases.MEMORY)
HOME = Path(_KEEP.name)


class Asks:
    """An algorithm that rests a limit order in each slice, with the time in force it is made with."""

    version, options_schema, plan_with_history = "1", MappingProxyType({}), None

    def __init__(self, tif: TimeInForce, name: str = "asks") -> None:
        self.tif, self.name = tif, name

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        """Refuses nothing."""

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        slices = parent.window.slices
        return tuple(
            Slice(n, at(n * SLICE), parent.qty / slices, PriceRule.LIMIT, parent.limit_price)
            for n in range(slices)
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        slices = self.plan(state.parent, snapshot.constraints)
        if state.next_index >= len(slices):
            return Finish("plan-complete")
        due = slices[state.next_index]
        if snapshot.at < due.due_at:
            return Wait(due.due_at)
        return Send(Child(due.index, due.qty, due.price, OrderType.LIMIT, self.tif))


def order(
    algo: str, slices: int = 2, qty: int = 200, price: Decimal | None = PRICE, side: Side = Side.BUY
) -> ParentOrder:
    window = Window(at(0), at(slices * SLICE), timedelta(seconds=SLICE))
    return ParentOrder("p1", TARGET, SYMBOL, side, Decimal(qty), price, window, algo, {})


# ---------------------------------------------------------------------- EXE-R23


def tif_of(asked: TimeInForce, has: tuple[TimeInForce, ...]) -> TimeInForce | None:
    """The rule, from its text."""
    if asked in has:
        return asked
    return DAY if asked in (GTC, IOC) and DAY in has else None


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry", "live"])
@pytest.mark.parametrize("asked", TIFS)
def test_exe_r23_the_time_in_force(asked: TimeInForce, dry_run: bool) -> None:
    """Every set of times in force that a venue can declare."""
    for has in SETS:
        bay = Bay(BOTH_TYPES, has)
        bay.asks_day = asked is DAY
        report = bay.run(order("asks"), Asks(asked), dry_run=dry_run)
        expected, case = tif_of(asked, has), f"{asked}, venue has {[str(tif) for tif in has]}"
        got = [request.tif for request in (bay.dry if dry_run else bay.sent)]
        wanted = [] if expected is None else [expected] * 2
        assert got == wanted, text("EXE-R23", case, wanted, got)
        assert not (dry_run and bay.sent) and not bay.wrong, text("EXE-R23", case, "", bay.wrong)
        said = sum("day orders are used" in word for word in bay.words)
        assert said == (expected is not asked and expected is DAY), text("EXE-R23", case, "", said)
        if expected is None:
            error = report["errors"][0]
            shown = error["code"], error["details"]["field"], error["details"]["value"]
            assert shown == ("EXEC_PARAM", "tif", asked.value), text("EXE-R23", case, "tif", shown)


# ---------------------------------------------------------------------- EXE-R24


class Story(NamedTuple):
    algo: str
    slices: int
    lots: int
    tifs: tuple[TimeInForce, ...]
    plan: Plan
    starts: int = 1

    def play(self) -> tuple[Bay, list[dict[str, Any]]]:
        """Starts the run ``starts`` times. Then nothing goes wrong any more: somebody lifts the halt and
        starts it once more."""
        bay = Bay(LIMIT_ONLY, self.tifs, self.plan)
        algo = Asks(GTC) if self.algo == "asks" else stand_in(self.algo)
        parent = order(self.algo, self.slices, self.lots * int(LOT))
        ends = [bay.run(parent, algo) for _ in range(self.starts)]
        bay.plan, bay.is_halted = {}, False
        return bay, [*ends, bay.run(parent, algo)]


#: ``Asks`` divides its quantity evenly, so its lots are a multiple of its slices.
SLICED = ("twap", "vwap", "best-bid-ask", "limit", "asks")
CALLS = sorted(MOMENTS)


def story_of(rng: Drawn) -> Story:
    algo, slices = rng.choice(SLICED), rng.choice((1, 2, 2, 4))
    lots = slices * rng.randint(1, 3) + (0 if algo == "asks" else rng.randint(0, slices - 1))
    plan = {}
    for _ in range(rng.randint(0, 5)):
        call = rng.choice(CALLS)
        plan[(call, rng.randint(1, 7))] = rng.choice(MOMENTS[call])
    tifs = rng.choice(((DAY,), (DAY,), (DAY, FOK), (DAY, GTC), (DAY, IOC)))
    return Story(algo, slices, lots, tifs, plan, rng.randint(1, 3))


def broken_story(story: Story) -> str:
    bay, ends = story.play()
    if bay.wrong:
        return f"none of {bay.wrong}"
    parent = order(story.algo, story.slices, story.lots * int(LOT))
    handed = sum((request.qty for request in bay.sent), Decimal(0))
    if handed > parent.qty:
        return f"at most {parent.qty} handed over, got {handed}"
    slices = 1 if story.algo == "limit" else story.slices
    share = story.lots // slices * LOT
    for name, one in bay.orders.items():
        index = int(name.removeprefix("p1-"))
        planned = share if index < slices - 1 else parent.qty - share * (slices - 1)
        if one.request.qty != planned:
            return f"slice {index} of {planned}, got {one.request.qty}"
    if ends[-1]["state"] in ("DONE", "EXPIRED"):
        return f"none open at the end, got {bay.rests()}" if bay.rests() else ""
    # The last start meets no error of its own; only an order without an answer may still stop it.
    return "" if bay.unsure else f"a run to its end, got {ends[-1]}"


@every(
    drawn(story_of, 48),
    Story("twap", 2, 2, (DAY,), {("sleep", 1): "part"}),
    Story("twap", 2, 4, (DAY,), {("sleep", 1): "part"}),
    Story("asks", 2, 4, (DAY,), {("cancel", 1): "part"}),
    Story("asks", 2, 4, (DAY,), {("cancel", 1): "all"}),
    Story("twap", 2, 4, (DAY,), {("cancel", 1): "lost"}),
    Story("twap", 2, 4, (DAY,), {("halted", 1): "halt", ("submit", 2): "resume"}),
    Story("vwap", 4, 8, (DAY,), {("submit", 2): "dies after", ("submit", 4): "cap"}, 2),
    Story("best-bid-ask", 2, 4, (DAY,), {("row", 4): "dies after"}),
    Story("limit", 1, 4, (DAY,), {("submit", 1): "dies after"}),
    # The rerun sends the first slice, which the caps refused before, while the second one rests.
    Story("twap", 2, 4, (DAY,), {("submit", 1): "cap", ("submit", 2): "dies after"}),
)
def test_exe_r24_no_day_order_rests_under_a_new_slice(story: Story) -> None:
    wrong = broken_story(story)
    assert not wrong, f"EXE-R24: {story}, expected {wrong}"


def test_exe_r24_the_second_slice_is_100_after_40_of_the_first() -> None:
    """The example of the rule: 40 of the first 100 are filled, then the cancel, then 100."""
    bay = Bay(LIMIT_ONLY, (DAY,), {("sleep", 1): "part"})
    report = bay.run(order("twap"), stand_in("twap"))
    assert [(one.request.qty, one.filled, one.open) for one in bay.orders.values()] == [
        (100, 40, False),
        (100, 0, False),
    ]
    assert (report["state"], report["filled_qty"], bay.wrong) == ("EXPIRED", "40", [])
    names = [row["row"] for row in bay.rows]
    assert names.index("cancel_sent") < [n for n, row in enumerate(names) if row == "slice_sent"][1]


# ---------------------------------------------------------------------- EXE-R25


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry", "live"])
@pytest.mark.parametrize("side", list(Side))
@pytest.mark.parametrize("price", [PRICE, None], ids=["limit price", "no price"])
@pytest.mark.parametrize("types", [LIMIT_ONLY, BOTH_TYPES], ids=["LIMIT only", "with MARKET"])
@pytest.mark.parametrize("algo", SAVED_NAMES)
def test_exe_r25_no_market_order(
    algo: str, types: tuple[OrderType, ...], price: Decimal | None, side: Side, dry_run: bool
) -> None:
    bay = Bay(types, TIFS)
    report = bay.run(order(algo, price=price, side=side), stand_in(algo), dry_run=dry_run)
    got = bay.dry if dry_run else bay.sent
    case, market = f"{algo} at {price}, {len(types)} order types", OrderType.MARKET in types
    if algo == "limit" and price is None:
        refused = "needs a limit price"
    elif algo == "market" and price is not None and market:
        refused = "does not take --limit-price"  # as on every venue that has MARKET orders
    elif algo in ("market", "twap", "vwap") and price is None and not market:
        refused = "this venue takes LIMIT orders only: give --limit-price"
    else:
        refused = ""
    if refused:
        assert (got, bay.rows) == ([], []), text("EXE-R25", case, "no plan row, no order", got)
        ended = report["state"], report["details"]["field"]
        assert ended == ("EXEC_PARAM", "limit_price"), text("EXE-R25", case, "limit_price", ended)
        assert refused in report["errors"][0], text("EXE-R25", case, refused, report["errors"])
        return
    kinds = {request.type for request in got}
    wanted = OrderType.MARKET if price is None and algo != "best-bid-ask" else OrderType.LIMIT
    assert kinds == {wanted}, text("EXE-R25", case, wanted, kinds)
    assert sum(request.qty for request in got) == 200, text("EXE-R25", case, 200, got)
    renamed = algo == "market" and not market
    runs = report["algo"]
    assert runs == ("limit" if renamed else algo), text(
        "EXE-R25", case, "the name it runs as", runs
    )
    assert any("runs as 'limit'" in word for word in bay.words) == renamed
    if renamed:
        shown = [(request.side, request.qty, request.limit_price) for request in got]
        assert shown == [(side, 200, PRICE)], text("EXE-R25", case, "one LIMIT", shown)


# ---------------------------------------------------------------------- EXE-R26


class Silent(caps_cases.Venue):
    """The fake venue, whose touch or whose word about its gap may be an error."""

    fails: ClassVar[Mapping[str, ConnectorError]] = {}
    reads: ClassVar[Counter[str]] = Counter()

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        type(self).reads["quote"] += 1
        if "quote" in self.fails:
            raise self.fails["quote"]
        touch = await super().quote(symbol, at=at)
        return touch if touch is None or at is None else replace(touch, at=at)

    async def market_gap(self, symbol: str) -> Any:
        if "gap" in self.fails:
            raise self.fails["gap"]
        return await super().market_gap(symbol)


TOUCH = Quote(caps_cases.SYMBOL, PRICE - 10, PRICE, Decimal(5), Decimal(5), caps_cases.DAY)
ERRORS = (None, VenueUnavailable("the venue is away (503)"), RateLimited("too many reads"))
NUMBERS = count(1)


@pytest.fixture(scope="module")
def desk() -> Iterator[caps_cases.Desk]:
    made = caps_cases.Desk(Silent)
    for target in (caps_cases.TARGET, caps_cases.LIVE_TARGET):
        made.caps(target, max_order_value=Decimal(10**9))
    yield made
    made.close()


def run_at(desk: caps_cases.Desk, target: str, algo: str, dry_run: bool) -> tuple[str, int]:
    """How a run of two slices ended, and how many orders it handed over or would hand over."""
    asked: list[bool] = []
    submit = desk.service.submit

    async def sleep_until(until: datetime) -> None:
        desk.now = until

    async def counted(*args: Any, **kwargs: Any) -> Any:
        result = await submit(*args, **kwargs)
        asked.append(True)
        return result

    window = Window(desk.now, desk.now + timedelta(seconds=2 * SLICE), timedelta(seconds=SLICE))
    parent = ParentOrder(
        f"r26-{next(NUMBERS)}",
        target,
        caps_cases.SYMBOL,
        Side.BUY,
        Decimal(2),
        PRICE,
        window,
        algo,
        {},
    )
    settings = load_settings({"VT_HOME": str(desk.home)})
    source = CoreSource(desk.service, settings)
    engine = runtime.ExecutionRuntime(
        desk.service, source, lambda: desk.now, sleep_until, desk.home
    )
    with in_core(stand_in(algo)), mock.patch.object(desk.service, "submit", counted):
        try:
            report = caps_cases.RUN(engine.run(parent, dry_run=dry_run))
        except ExecutionUnfilled as error:
            report = error.details
        except (ExecutionError, ConnectorError) as error:
            return error.code, len(asked)
    end = report["errors"][0]["code"] if report["errors"] else report["state"]
    return end, len(asked)


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry", "live"])
@pytest.mark.parametrize("algo", ["twap", "best-bid-ask"])
@pytest.mark.parametrize("error", ERRORS, ids=lambda error: getattr(error, "code", "no error"))
@pytest.mark.parametrize("fails", ["quote", "gap"])
@pytest.mark.parametrize("touch", [TOUCH, None], ids=["touch", "no touch"])
@pytest.mark.parametrize("gap", [caps_cases.Gap(), None], ids=["gap", "no gap"])
@pytest.mark.parametrize("environment", [Environment.SANDBOX, Environment.LIVE])
def test_exe_r26_a_gap_is_no_touch(
    desk: caps_cases.Desk,
    environment: Environment,
    gap: caps_cases.Gap | None,
    touch: Quote | None,
    fails: str,
    error: ConnectorError | None,
    algo: str,
    dry_run: bool,
) -> None:
    sandbox = environment is Environment.SANDBOX
    target = caps_cases.TARGET if sandbox else caps_cases.LIVE_TARGET
    venue: Any = desk.venue
    venue.gap, venue.touch = gap, touch
    venue.fails, venue.reads = {} if error is None else {fails: error}, Counter()
    reported = sandbox and gap is not None and not (error and fails == "gap")
    failed = error is not None and (sandbox if fails == "gap" else not reported)
    before = desk.writes(target)
    end, sent = run_at(desk, target, algo, dry_run)
    case = f"{environment}, gap {gap}, touch {touch}, {fails} {error}, {algo}"
    if failed:
        assert error is not None
        assert (end, sent) == (error.code, 0), text("EXE-R26", case, error.code, (end, sent))
    elif algo == "best-bid-ask" and (reported or touch is None):
        assert (end, sent) == ("EXEC_NO_QUOTE", 0), text("EXE-R26", case, "no quote", (end, sent))
    else:
        assert sent == 2, text("EXE-R26", case, "two orders", (end, sent))
    # A cancel at the window end is a write, too.
    assert (desk.writes(target) > before) == (sent > 0 and not dry_run)
    if reported:
        assert not venue.reads, text("EXE-R26", case, "no read of the touch", venue.reads)
