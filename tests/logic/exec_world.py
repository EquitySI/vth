"""Runs the real execution runtime (Spec 35) in a world where any step can go wrong, for the rules
EXE-R1, EXE-R2 and EXE-R9 to EXE-R11. The tests and the recorder share it.

The runtime talks to the connector service, the market source, the algorithm, the clock's sleeper and
the journal's file through ports. Each port call looks up its number in a plan, such as
``{("submit", 2): "dies after"}``: the second submit goes through and the process dies before it hears
the answer. Without an entry the call just works. The product code is not changed for this.

A process dies in two ways. ``World`` raises ``Died`` out of the port, and no port does anything for a
dead process: fast enough for 100,000 stories. ``World(killed=True)`` runs every attempt in its own
process, which kills itself with SIGKILL at that moment: the recorded runs are made like this. The
journal is a real file in both.

Every effect is written down when it happens, as one event of ``proofs/tla/ExecRun.tla``.
"""

from __future__ import annotations

import errno
import json
import os
import pickle
import re
import signal
import tempfile
import traceback
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NoReturn

from exec_algos import stand_in

from logic.exec_adapter import EXTERNAL, SYMBOL
from logic.exec_adapter import at as moment_at
from vector_trading.connectors.errors import (
    AccountHalted,
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    Constraints,
    OrderRequest,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.services.execution import journal, plugins, runtime
from vector_trading.services.execution.algos import (
    HistoryPlanner,
    history_planner,
)
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParentConflict,
    ExecutionUnfilled,
)
from vector_trading.services.execution.models import (
    Child,
    Decision,
    Finish,
    History,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
    Window,
)

PARENT = "p1"
TARGET = "scripted:main"
SLICE = 300  # seconds between two slices
UNIT = Decimal(1)  # the parent's quantity per slice
PRICE = Decimal(100)
CONSTRAINTS = Constraints(
    symbol=SYMBOL,
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.1"),
    min_qty=Decimal("0.1"),
    max_qty=Decimal(1000),
    min_notional=Decimal(1),
)

BY_PLAN = ("market", "limit", "twap", "vwap")  # the built-in algorithms whose price the plan fixes
ALGOS = (*BY_PLAN, EXTERNAL, "best-bid-ask")
ONE_SLICE = ("market", "limit")

# What can happen at a call of each port, besides that it works. "slow" passes the window's end by ten
# minutes; the other times are what the clock says when the call goes on.
DEATHS = ("dies before", "dies after")
TIMES = {"a second before the end": -1, "at the end": 0, "slow": 600}
WORLD = ("fills", "halt", "resume", "slow")
MOMENTS: dict[str, tuple[str, ...]] = {
    "submit": (*DEATHS, *WORLD, "cap", "refused", "no answer", "lost", "interrupted"),
    "cancel": (*DEATHS, *WORLD, "refused", "halted", "unknown", "interrupted"),
    "halted": (*DEATHS, *WORLD),
    "open_orders": (*DEATHS, *WORLD, "refused", "halted", "interrupted"),
    "fills": (*DEATHS, "refused", "halted", "interrupted"),
    "snapshot": (*DEATHS, *WORLD, "refused", "halted", "interrupted"),
    "decide": ("slow", "wait", "finish", "refuse", "raise", "wrong child", "no decision"),
    "sleep": (*DEATHS, *WORLD, "interrupted"),
    "row": (*DEATHS, "torn", "short", "disk full", "slow"),
    "start": ("other content", "halt", "resume", "slow"),
}
Plan = Mapping[tuple[str, int], str]


class Died(BaseException):
    """Not an ``Exception``, so no handler of the runtime survives it: a dead process runs nothing."""


class Interrupted(BaseException):
    """The call hung and was cancelled from outside, as a Ctrl-C cancels it. The process lives on, but
    the run gets no answer."""


@dataclass
class Ask:
    """One submit as the service saw it."""

    attempt: int
    client_order_id: str
    request: OrderRequest
    answer: str
    row_on_disk: str  # the content of the plan row that is synced at this moment, "none" or "torn"
    at: int  # when it was handed over, in seconds since the window's start


@dataclass
class Attempt:
    """One start of the runtime and how it ended."""

    content: str
    at: int
    end: str = "died"  # the report's state, or the code of the error, or "died"
    report: dict[str, Any] = field(default_factory=dict)


@dataclass
class Book:
    """Everything outside the process and the record of it. It outlives a killed process as a file."""

    now: int = 0
    halted: bool = False
    calls: Counter[str] = field(default_factory=Counter)
    events: list[dict[str, Any]] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    reserved: dict[str, tuple[OrderRequest, bool]] = field(default_factory=dict)  # order, was acked
    orders: list[OrderRequest] = field(default_factory=list)  # what reached the venue, in order
    filled: set[str] = field(default_factory=set)
    gone: set[str] = field(default_factory=set)  # cancelled at the venue
    synced: int = 0  # bytes of the journal that are on disk for sure
    quotes: int = 0  # the touch moves with every snapshot
    after_death: list[str] = field(default_factory=list)


def told(report: Mapping[str, Any]) -> float:
    """How many children a report calls filled, or -1 when it says that the fills were not read."""
    if any(error["details"].get("field") == "filled_qty" for error in report["errors"]):
        return -1
    count = Decimal(report["filled_qty"]) * len(report["slices"]) / Decimal(report["qty"])
    return int(count) if count == int(count) else float(count)


def index_of(client_order_id: str) -> int:
    """The child of an id ``<parent>-<index>``, or -1 for an id that is not made like that."""
    found = re.fullmatch(rf"{PARENT}-(\d{{4}})", client_order_id)
    return int(found[1]) if found else -1


class World:
    """One account and one parent, whose run is started again and again."""

    def __init__(
        self,
        algo: str,
        slices: int,
        plan: Plan | None = None,
        *,
        limit: bool = False,
        killed: bool = False,
    ) -> None:
        self.algo, self.killed = algo, killed
        self.slices = 1 if algo in ONE_SLICE else slices
        self.limit = PRICE if limit or algo in ("limit", EXTERNAL) else None
        if algo == "market":
            self.limit = None
        self.plan = dict(plan or {})
        self.book = Book()
        self.dead = False
        self.path = journal.journal_path(HOME, *TARGET.split(":"))
        self.path.unlink(missing_ok=True)
        self.log("parent", slices=self.slices, by_plan=self.by_plan)

    @property
    def by_plan(self) -> bool:
        return self.algo != "best-bid-ask"

    @property
    def end(self) -> int:
        """The window's end, in seconds since its start."""
        return self.slices * SLICE

    # ------------------------------------------------------------------ what the tests read

    @property
    def events(self) -> list[dict[str, Any]]:
        return self.book.events

    def orders_of(self, index: int) -> list[OrderRequest]:
        """The orders of one child that reached the venue."""
        return [order for order in self.book.orders if index_of(order.client_order_id) == index]

    def resting(self) -> list[str]:
        """The ids of the orders that are open at the venue, the oldest first."""
        over = self.book.filled | self.book.gone
        ids = (order.client_order_id for order in self.book.orders)
        return [order_id for order_id in ids if order_id not in over]

    # ------------------------------------------------------------------ what happens in the world

    def log(self, event: str, **values: Any) -> None:
        self.book.events.append({"event": event, **values})

    def pass_time(self, to: int) -> None:
        if self.book.now < self.end <= to:
            self.log("window")
        self.book.now = max(self.book.now, to)

    def fill(self) -> None:
        """The oldest order that rests is filled."""
        for client_order_id in self.resting()[:1]:
            self.fill_one(client_order_id)

    def fill_one(self, client_order_id: str) -> None:
        self.book.filled.add(client_order_id)
        self.log("fill", child=index_of(client_order_id))

    def set_halt(self, halted: bool) -> None:
        if self.book.halted != halted:
            self.book.halted = halted
            self.log("halt" if halted else "resume")

    def happens(self, moment: str) -> None:
        if moment == "fills":
            self.fill()
        elif moment in ("halt", "resume"):
            self.set_halt(moment == "halt")
        elif moment in TIMES:
            self.pass_time(self.end + TIMES[moment])

    # ------------------------------------------------------------------ the process

    def moment(self, port: str, event: str = "", **values: Any) -> str:
        """What the plan says about this call, which is ``event`` itself when it is made. A dead
        process calls nothing."""
        if self.dead:
            self.book.after_death.append(port)
            raise Died
        if event:
            self.log(event, **values)
        self.book.calls[port] += 1
        moment = self.plan.get((port, self.book.calls[port]), "")
        if moment == "dies before":
            self.die()
        self.happens(moment)
        return moment

    def die(self, torn: bool = False) -> NoReturn:
        self.log("crash", torn=torn)
        if self.killed:
            self.leave()
            os.kill(os.getpid(), signal.SIGKILL)
        self.dead = True
        raise Died

    def leave(self) -> None:
        """Writes the world down for the process that goes on."""
        BOOK.write_bytes(pickle.dumps(self.book))

    def parent(self, content: str) -> ParentOrder:
        """The parent "a", or another order "b" under the same id."""
        qty = UNIT * self.slices * (1 if content == "a" else 2)
        window = Window(moment_at(0), moment_at(self.end), timedelta(seconds=SLICE))
        return ParentOrder(PARENT, TARGET, SYMBOL, Side.BUY, qty, self.limit, window, self.algo, {})

    def start(self, content: str = "a") -> Attempt:
        """The command is given once; returns when the run has ended, one way or the other."""
        moment = self.moment("start")
        content = "b" if moment == "other content" else content
        self.log("start", content=content)
        self.book.attempts.append(Attempt(content, self.book.now))
        if not self.killed:
            self.attempt(content)
            self.dead = False
            return self.book.attempts[-1]
        child = os.fork()
        if not child:
            try:
                self.attempt(content)
                self.leave()
            except BaseException:
                traceback.print_exc()
            finally:
                os._exit(0)
        os.waitpid(child, 0)
        self.book = pickle.loads(BOOK.read_bytes())  # noqa: S301 - written by the process above
        BOOK.unlink()
        return self.book.attempts[-1]

    def attempt(self, content: str) -> None:
        """One whole life of the process: ``ExecutionRuntime.run`` with every port in our hands."""
        ports = Ports(self, content)
        engine = runtime.ExecutionRuntime(ports, ports, ports.clock, ports.sleep_until, HOME)
        this = self.book.attempts[-1]
        with ports.installed():
            run = engine.run(self.parent(content), dry_run=False)
            try:
                run.send(None)  # no port waits for real, so one step is the whole run
            except StopIteration as done:
                this.report = done.value
            except ExecutionUnfilled as error:
                this.report = error.details
            except ExecutionParentConflict as error:
                this.end = error.code
                self.log("refused")
            except Died:
                return
            except (ExecutionError, ConnectorError, OSError, RuntimeError, Interrupted) as error:
                this.end = getattr(error, "code", type(error).__name__)
                self.log("raised")
        if this.report:
            this.end = this.report["state"]
            self.log("report", state=this.end, filled=told(this.report))

    def play(self, starts: int) -> World:
        """``starts`` starts under the plan. Then nothing goes wrong any more: somebody lifts the halt
        and starts the run once more."""
        for _ in range(starts):
            self.start()
        self.plan = {}
        self.set_halt(False)
        self.start()
        return self


class Ports:
    """The service, the market, the algorithm, the clock and the journal's file as one process sees
    them."""

    def __init__(self, world: World, content: str) -> None:
        self.world, self.book, self.content = world, world.book, content
        self.algo: Any = Outside() if world.algo == EXTERNAL else stand_in(world.algo)
        self.name = world.algo
        self.slices: tuple[Slice, ...] = ()

    @contextmanager
    def installed(self) -> Iterator[None]:
        """These ports in place of the installed algorithms and of the ``os`` of the journal. Plain
        assignments: ``mock.patch`` takes a fifth of the time of a story."""
        real = runtime.get_algo, journal.os
        package = "community" if self.name == EXTERNAL else plugins.BUILTIN_PACKAGE
        plugins._packages[self.name] = package
        runtime.get_algo, journal.os = (lambda name: self), Disk(self)  # type: ignore[assignment]
        try:
            yield
        finally:
            runtime.get_algo, journal.os = real  # type: ignore[assignment]
            del plugins._packages[self.name]

    def after(self, moment: str) -> None:
        if moment == "dies after":
            self.world.die()
        if moment == "interrupted":
            raise Interrupted

    # ------------------------------------------------------------------ the clock

    def clock(self) -> datetime:
        return moment_at(self.book.now)

    async def sleep_until(self, until: datetime) -> None:
        moment = self.world.moment("sleep")
        self.world.pass_time(int((until - moment_at(0)).total_seconds()))
        self.after(moment)

    # ------------------------------------------------------------------ the market

    async def constraints(self, target: str, symbol: str) -> Constraints:
        return CONSTRAINTS

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Any, ...]:
        """Four days with the same volume in every slice, so ``vwap`` plans equal slices."""
        return tuple(
            (moment_at(SLICE * slot + 1 - 86_400 * day), PRICE, Decimal(1))
            for day in range(4, 0, -1)
            for slot in range(self.world.slices)
        )

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        moment = self.world.moment("snapshot", "snapshot")
        self.fails(moment)
        self.after(moment)
        self.book.quotes += 1
        bid = PRICE + Decimal(self.book.quotes) / 100
        touch = Quote(symbol, bid, bid + 1, Decimal(5), Decimal(5), at)
        return Snapshot(at, CONSTRAINTS, touch, (), PRICE)

    def fails(self, moment: str) -> None:
        """A read that ends in an error of the service."""
        if moment in ("refused", "halted"):
            halted = moment == "halted"
            self.world.log("read", answer="halted" if halted else "error")
            raise AccountHalted("halted") if halted else VenueUnavailable("no answer")

    # ------------------------------------------------------------------ the algorithm

    def __getattr__(self, name: str) -> Any:
        """What is not written here is the algorithm's own."""
        return getattr(self.algo, name)

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        self.slices = self.algo.plan(parent, constraints)
        return self.slices

    @property
    def plan_with_history(self) -> HistoryPlanner | None:
        planner = history_planner(self.algo)
        if planner is None:
            return None

        def plan(parent: ParentOrder, constraints: Constraints, bars: History) -> tuple[Slice, ...]:
            self.slices = planner(parent, constraints, bars)
            return self.slices

        return plan

    def units_of(self, request: OrderRequest) -> float:
        """The size of an order in planned quantities of its child: 1 when it is right."""
        index = index_of(request.client_order_id)
        right = 0 <= index < len(self.slices)
        units = float(request.qty / self.slices[index].qty) if right else -1.0
        return int(units) if units.is_integer() else units

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        moment = self.world.moment("decide")
        decided: Any = self.algo.decide(snapshot, state)
        if moment == "wait":
            decided = Wait(snapshot.at + timedelta(seconds=60))
        elif moment == "finish":
            decided = Finish("early")
        elif moment == "refuse":
            decided = Refuse("EXEC_NO_QUOTE", "no quote")
        elif moment == "no decision":
            decided = None
        elif moment == "wrong child" and isinstance(decided, Send):
            decided = Send(replace(decided.child, qty=decided.child.qty + UNIT))
        elif moment == "raise":
            self.world.log("decide", answer="wrong")
            raise RuntimeError("the algorithm failed")
        right = moment not in ("no decision", "wrong child") or isinstance(decided, (Wait, Finish))
        self.world.log("decide", answer=type(decided).__name__.lower() if right else "wrong")
        return decided

    # ------------------------------------------------------------------ the connector service

    def supports_quote(self, target: str) -> bool:
        return True

    def order_forms(self, target: str) -> tuple[Any, Any]:
        return tuple(OrderType), tuple(TimeInForce)

    def halted(self, target: str) -> bool:
        moment = self.world.moment("halted")
        self.world.log("look", halted=self.book.halted)
        halted = self.book.halted
        self.after(moment)
        return halted

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        moment = self.world.moment("open_orders")
        self.fails(moment)
        self.after(moment)
        return [{"client_order_id": i, "status": "NEW"} for i in self.world.resting()]

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        moment = self.world.moment("fills")
        self.fails(moment)
        self.after(moment)
        rows = [
            {"fill_id": f"f{n}", "client_order_id": o.client_order_id, "qty": str(o.qty)}
            for n, o in enumerate(self.book.orders)
            if o.client_order_id in self.book.filled
        ]
        return {"fills": rows, "cursor": None}

    async def cancel(self, target: str, client_order_id: str) -> dict[str, Any]:
        """``ORDER_UNKNOWN`` when no such order rests. A halted account may cancel (Spec 33)."""
        moment = self.world.moment("cancel")
        answers = {"refused": "error", "interrupted": "error", "halted": "halted"}
        answer = answers.get(moment, "cancelled")
        if answer == "cancelled" and (
            moment == "unknown" or client_order_id not in self.world.resting()
        ):
            answer = "not open"
        if answer == "cancelled":
            self.book.gone.add(client_order_id)
        self.world.log("cancel", child=index_of(client_order_id), answer=answer)
        self.after(moment)
        if answer == "halted":
            raise AccountHalted("halted")
        if answer == "error":
            raise VenueUnavailable("no answer")
        if answer == "not open":
            raise UnknownOrderState("no such order", client_order_id=client_order_id)
        return {"canceled": True}

    async def submit(
        self,
        target: str,
        request: OrderRequest,
        *,
        dry_run: bool,
        reference_price: Decimal | None = None,
    ) -> dict[str, Any]:
        """``ConnectorService.submit`` in short: the halt, the caps, then the send journal, which hands
        an id to the venue once (``test_the_scripted_service_answers_like_the_real_one``)."""
        assert not dry_run
        order_id, before = request.client_order_id, len(self.book.orders)
        handed_at = self.book.now
        moment = self.world.moment("submit", "handed", child=index_of(order_id))
        known = self.book.reserved.get(order_id)
        if self.book.halted:
            answer = "halted"
        elif moment == "cap":
            answer = "cap"
        elif moment == "refused":
            answer = "error"
        elif known:
            same = known[0].content_key() == request.content_key()
            answer = "other" if not same else "duplicate" if known[1] else "error"
        else:
            lost = moment in ("lost", "no answer", "interrupted")
            answer = "error" if lost else "sent"
            self.book.reserved[order_id] = (request, not lost)
            if moment != "lost":
                self.book.orders.append(request)
        placed = len(self.book.orders) > before
        self.book.asks.append(
            Ask(
                len(self.book.attempts),
                order_id,
                request,
                answer,
                self.row_on_disk(),
                handed_at,
            )
        )
        self.world.log(
            "submit",
            child=index_of(order_id),
            answer=answer,
            placed=placed,
            units=self.units_of(request) if placed else 0,
            journaled=order_id in self.book.reserved,
        )
        if placed and request.type is OrderType.MARKET:
            self.world.fill_one(order_id)
        self.after(moment)
        return self.answered(answer, request)

    def answered(self, answer: str, request: OrderRequest) -> dict[str, Any]:
        order_id = request.client_order_id
        if answer == "halted":
            raise AccountHalted("halted")
        if answer == "cap":
            problem = {"field": "max_order_value", "message": "over the cap"}
            raise ConstraintViolation("over the cap", problems=[problem])
        if answer == "other":
            raise DuplicateOrder("another order", client_order_id=order_id)
        if answer == "error" and order_id in self.book.reserved:
            raise UnknownOrderState("nobody knows", client_order_id=order_id)
        if answer == "error":
            raise VenueUnavailable("no answer")
        status = "NEW" if order_id in self.world.resting() else "FILLED"
        return {"ack": {"status": status, "duplicate": answer == "duplicate"}}

    # ------------------------------------------------------------------ the journal

    def row_on_disk(self) -> str:
        """Which plan the synced part of the journal holds: "a", "b", "none", or "torn"."""
        path = self.world.path
        data = path.read_bytes()[: self.book.synced] if path.exists() else b""
        if data and not data.endswith(b"\n"):
            return "torn"
        rows = [self.content_of(line) for line in data.splitlines() if b'"row":"plan"' in line]
        return rows[0] if rows else "none"

    def content_of(self, row: bytes) -> str:
        """The parent of a plan row: "b" is an order of twice the size."""
        qty = Decimal(json.loads(row)["qty"])
        return next(content for content in "ab" if self.world.parent(content).qty == qty)


class Disk:
    """The ``os`` of ``journal.py``: the real one, but a write can be cut and a disk can be full."""

    def __init__(self, ports: Ports) -> None:
        self.ports, self.world = ports, ports.world
        self.row, self.moment = b"", ""
        self.left = b""  # what a short write did not take: the next write goes on with it

    def __getattr__(self, name: str) -> Any:
        return getattr(os, name)

    def write(self, descriptor: int, data: bytes) -> int:
        data = bytes(data)
        if self.left and data == self.left:
            self.left = b""
            return os.write(descriptor, data)
        self.row, self.moment, self.left = data, self.world.moment("row"), b""
        if self.moment == "disk full":
            raise OSError(errno.ENOSPC, "no space left")
        if self.moment in ("torn", "short"):
            written = os.write(descriptor, data[: len(data) // 2])
            if self.moment == "torn":
                self.world.die(torn=True)
            self.left = data[written:]
            return written
        return os.write(descriptor, data)

    def fsync(self, descriptor: int) -> None:
        if self.world.killed:
            os.fsync(descriptor)
        book = self.world.book
        book.synced = os.fstat(descriptor).st_size
        kind = re.search(rb'"row":"(\w+)"', self.row)
        child = re.search(rb'"client_order_id":"([^"]+)"', self.row)
        values: dict[str, Any] = {"row": kind[1].decode() if kind else ""}
        if values["row"] == "plan":
            values["content"] = self.ports.content_of(self.row)
        elif child:
            values["child"] = index_of(child[1].decode())
        self.world.log("row", **values)
        self.ports.after(self.moment)


class Outside:
    """An installed algorithm that rests a limit order per slice until the next one is due: the only
    kind whose orders are cancelled before a slice although the plan fixes their price."""

    name = EXTERNAL
    version = "1"

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        """Refuses nothing."""

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        count = int((parent.window.end - parent.window.start).total_seconds()) // SLICE
        return tuple(
            Slice(n, moment_at(n * SLICE), parent.qty / count, PriceRule.LIMIT, parent.limit_price)
            for n in range(count)
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        slices = self.plan(state.parent, snapshot.constraints)
        if state.next_index >= len(slices):
            return Finish("plan-complete")
        due = slices[state.next_index]
        if snapshot.at < due.due_at:
            return Wait(due.due_at)
        return Send(Child(due.index, due.qty, due.price, OrderType.LIMIT, TimeInForce.GTC))


def moments(plan: Plan) -> Sequence[str]:
    """A plan in words, for the message of a failure."""
    return [f"{port} {number} {moment}" for (port, number), moment in sorted(plan.items())]


# One folder per process of the test run: a world begins by removing the journal of the last one. In
# memory where the system has a folder for that, so that a busy disk does not hold up 100,000 stories.
# What a crash keeps is up to ``Book.synced``, not to the file system.
_MEMORY = Path("/dev/shm")  # noqa: S108 - TemporaryDirectory makes a private folder in it
_KEEP = tempfile.TemporaryDirectory(
    prefix="vth-exec-world-",
    dir=_MEMORY if os.access(_MEMORY, os.W_OK) else None,
    ignore_cleanup_errors=True,
)
HOME = Path(_KEEP.name)
BOOK = HOME / "book.pickle"
