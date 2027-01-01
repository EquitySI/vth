"""Runs the real run by an execution profile (Spec 44 section 13) in a world where any step can go
wrong, for ``EXP-R4`` to ``EXP-R10``, ``EXP-R15`` and ``EXP-R16``. The tests and the recorder share it.

The run talks to the connector service, the market source, the clock and the journal's file through
ports. Each port call looks up its number in a plan, such as ``{("submit", 2): "no answer"}``: the
second submit reaches the venue and its answer is lost. Without an entry the call just works. The
product code is not changed for this.

The venue keeps the truth: what reached it, what it filled and when, and what is still open there.
An order without an answer can show up later than it was sent. ``World.sends``, ``cancels`` and
``orders`` are what the rules are checked against, never what the run believes.

Several commands can overlap in one world (``together``, for ``EXP-R18`` to ``EXP-R21``): each runs in a
thread of its own and waits for its turn, so a test decides in which order things happen.

``PYTHONPATH=tests:. python3 -m logic.profile_world <dir>`` records the runs of ``STORIES`` for the TLA+
model (``proofs/tla/ExecProfileRun.tla``), one event per line, at the moment at which it happens; with
``start`` after the folder it records ``START_STORIES`` for the model of the commands that overlap.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
import shutil
import sys
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from exec_algos import EvenSteps, in_core

from vector_trading.connectors.caller_limits import REFUSED_BY
from vector_trading.connectors.errors import (
    AccountHalted,
    CallerGone,
    ConnectorError,
    ConstraintViolation,
    OrderRejected,
    RateLimited,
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
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.execution import profile_journal
from vector_trading.services.execution.errors import ExecutionError, ExecutionParentConflict
from vector_trading.services.execution.journal import ExecJournal
from vector_trading.services.execution.profile_choice import Pick, wanted
from vector_trading.services.execution.profile_journal import Asked
from vector_trading.services.execution.profile_run import ProfileRun
from vector_trading.services.execution.profiles import starting, store
from vector_trading.services.execution.profiles.starting import Ground, work_to_the_end
from vector_trading.services.settings import Settings, load_settings

ACCOUNT, SYMBOL, PARENT = "fake:main", "AAA", "p1"
START = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CONSTRAINTS = Constraints(
    symbol=SYMBOL,
    tick_size=Decimal("0.01"),
    step_size=Decimal(1),
    min_qty=Decimal(1),
    max_qty=Decimal(1000),
    min_notional=Decimal(0),
)
#: 10 in ten slices of a minute, at rest first; the largest slice is 2.
PROFILE: Mapping[str, str] = {
    "id": "try",
    "version": "1.0.0",
    "hours": "always",
    "window": "10m",
    "pace": "1m",
    "after": "14m",
    "before_close": "none",
    "pauses": "none",
    "at_end": "last-order",
    "last_order_before": "1m",
    "first": "passive",
    "rest_for": "20s",
    "cross_when_behind": "1",
    "share": "0.2",
    "value": "none",
    "volume_share": "none",
    "age": "3s",
}
SECOND = timedelta(seconds=1)
_OVER = ("FILLED", "CANCELED", "EXPIRED")
#: How long an order without an answer can be on its way.
LATE = timedelta(seconds=20)


def _seconds(text: str) -> int:
    return int(text[:-1]) * {"s": 1, "m": 60, "h": 3600}[text[-1]]


def profile_text(**changes: str) -> str:
    """The file of an execution profile; ``changes`` replace the values of ``PROFILE``."""
    v = {**PROFILE, **changes}
    return f"""\
schema: vt.exec.profile.v1
id: {v["id"]}
version: {v["version"]}
title: Try
summary: A profile of the tests.
algorithm: {{name: even-steps, version: "1", options: {{}}}}
timing:
  hours: {v["hours"]}
  window: {v["window"]}
  pace: {v["pace"]}
  latest_end: {{after: {v["after"]}, before_close: {v["before_close"]}}}
  pauses: {v["pauses"]}
  at_end: {v["at_end"]}
  last_order_before: {v["last_order_before"]}
price:
  first: {v["first"]}
  rest_for: {v["rest_for"]}
  cross_when_behind: {v["cross_when_behind"]}
size:
  largest_slice: {{share_of_order: {v["share"]}, value: {v["value"]}}}
  volume_share: {v["volume_share"]}
data: {{max_quote_age: {v["age"]}}}
"""


class Died(BaseException):
    """The process is killed here. Nothing of it runs on."""


@dataclass
class VenueOrder:
    """An order as the venue has it, whatever the run knows."""

    id: str
    qty: Decimal
    price: Decimal
    cross: bool
    placed_at: datetime
    seen_from: datetime
    filled: Decimal = Decimal(0)
    closed_at: datetime | None = None
    #: The answer of the send was not read, so the run cannot know that it is open.
    silent: bool = False
    shown: bool = True
    #: The cancel that is on its way.
    cancel_at: datetime | None = None
    coming: list[tuple[datetime, Decimal]] = field(default_factory=list)

    @property
    def index(self) -> int:
        return index_of(self.id)

    @property
    def open(self) -> bool:
        return self.closed_at is None

    @property
    def rest(self) -> Decimal:
        return self.qty - self.filled if self.open else Decimal(0)


@dataclass(frozen=True)
class Send:
    """An order that got its line in the send journal, and what the venue held then."""

    at: datetime
    id: str
    qty: Decimal
    price: Decimal
    limits: Any
    quote: Quote
    #: What was filled or could still be filled of every order before it, and since when.
    before: tuple[tuple[str, Decimal, Decimal, tuple[tuple[datetime, Decimal], ...]], ...]


@dataclass
class World:
    """One order from its first attempt to its end, with the faults of ``plan``."""

    plan: Mapping[tuple[str, int], str] = field(default_factory=dict)
    changes: Mapping[str, str] = field(default_factory=dict)
    qty: Decimal = Decimal(10)
    side: Side = Side.BUY
    limit: Decimal | None = None
    seed: int = 0
    #: What a resting order fills: ``all``, ``none``, or drawn.
    resting: str = "drawn"
    crossing: str = "all"
    finds: bool = False
    named: bool = False
    start: datetime = START
    #: Seconds after the start.
    stop_after: float | None = None
    halt_after: float | None = None
    #: The seconds without a fresh quote, as pairs.
    no_quote: tuple[tuple[float, float], ...] = ()
    #: The volume of each minute; ``None``: no bars are kept.
    minute_volume: Decimal | None = Decimal(1000)
    constraints: Constraints = CONSTRAINTS
    #: The seconds that a call of a port takes.
    latency: float = 0.0
    #: The seconds by which the list of fills is behind the list of open orders.
    lag: float = 0.0
    algo: type[EvenSteps] = EvenSteps

    def __post_init__(self) -> None:
        self.now = self.start
        values = {**PROFILE, **self.changes}
        #: How many slices the version has that the run starts with.
        self.slices = -(-_seconds(values["window"]) // _seconds(values["pace"]))
        self.random = random.Random(self.seed)  # noqa: S311 - a drawn world, no secret
        self.calls: Counter[str] = Counter()
        self.orders: dict[str, VenueOrder] = {}
        self.fills: list[tuple[str, str, Decimal, datetime]] = []
        self.sends: list[Send] = []
        self.cancels: list[tuple[datetime, str]] = []
        #: The same with those that no answer or a refusal kept from the venue.
        self.asked_back: list[tuple[datetime, str]] = []
        self.lines: dict[str, Any] = {}
        self.rows: list[dict[str, Any]] = []
        self.looks: list[datetime] = []
        self.progress: list[dict[str, Any]] = []
        #: What the recorder writes down, in the order in which it happened.
        self.events: list[dict[str, Any]] = []
        self.last_quote: Quote | None = None
        self.stopped_at: datetime | None = None
        self.halted_at: datetime | None = None
        self.attempts = 0
        self.kept: list[dict[str, Any]] | None = None
        self.home = Path(tempfile.mkdtemp(prefix="profile-world-"))
        self.settings: Settings = load_settings({"VT_HOME": str(self.home)})
        self.install(**self.changes)

    def emit(self, event: str, **fields: Any) -> None:
        self.events.append({"event": event, **fields})

    # ------------------------------------------------------------------ what a test does

    def install(self, **changes: str) -> store.Stored:
        """Store a version of the profile, as an update of a plugin or a person does."""
        if changes.get("version", "1.0.0") != "1.0.0":
            self.emit("update")
        text = profile_text(**changes).encode()
        with mock.patch.object(os, "fsync", return_value=None):
            return store.publish(self.settings, store.LOCAL, text, source={"kind": "file"})[0]

    @property
    def pick(self) -> Pick:
        return Pick("local/try", None, None, "order")

    @property
    def asked(self) -> Asked:
        return Asked(ACCOUNT, SYMBOL, self.side, self.qty, self.limit)

    def journal(self) -> list[dict[str, Any]]:
        return self.ground().journal(ACCOUNT).read() if self.kept is None else self.kept

    @property
    def decided(self) -> datetime:
        """The time of the decision, as the first row of the run has it."""
        found = [row for row in self.journal() if row["row"] == "profile_plan"]
        return datetime.fromisoformat(found[0]["decision"]["at"]) if found else self.now

    def ground(self) -> Ground:
        service: Any = Service(self)
        return Ground(service, Source(self), self.settings, lambda: self.now)

    def run(self, *, pick: Pick | None = None, parent_id: str | None = PARENT) -> ProfileRun | None:
        """One attempt of the command, ``None`` when its process died."""
        self.attempts += 1
        self.emit("start", pick="same" if pick in (None, self.pick) else "other")
        with quick(self):
            try:
                order = (self.ground(), self.asked, pick or self.pick, parent_id)
                return asyncio.run(work_to_the_end(*order, self._sleep, self._stop, self._tell))
            except ExecutionParentConflict:
                self.emit("refused")
                raise
            except Died:
                self.emit("crash")
                return None

    def to_the_end(self, most: int = 12, between: Callable[[], None] = lambda: None) -> ProfileRun:
        """The command, and the same command again after each crash."""
        for _ in range(most):
            run = self.run()
            if run is not None:
                return run
            between()
            self.now += timedelta(seconds=self.random.choice((0, 1, 7, 40)))
        raise AssertionError("the command died every time")

    def close(self) -> None:
        """Take the home away. What the run wrote can still be read."""
        self.kept = self.journal()
        shutil.rmtree(self.home, ignore_errors=True)

    # ------------------------------------------------------------------ the clock and the faults

    async def _sleep(self, due: datetime) -> None:
        assert due > self.now, "the run does not wait for the past"
        self.looks.append(due)
        self.now = due
        self.tick()

    def _stop(self) -> bool:
        self.tick()
        return self.stopped_at is not None

    def _tell(self, row: Mapping[str, Any]) -> None:
        self.progress.append(dict(row))

    def fate(self, port: str) -> str:
        """What happens to this call of a port."""
        _wait_for_turn(port)
        self.calls[port] += 1
        self.now += timedelta(seconds=self.latency)
        self.tick()
        said = self.plan.get((port, self.calls[port]), "")
        if said == "dies":
            raise Died
        if said == "slow":
            self.now += timedelta(seconds=6)
            self.tick()
            return ""
        return said

    def after(self, seconds: float | None) -> bool:
        return seconds is not None and self.now >= self.start + timedelta(seconds=seconds)

    def tick(self) -> None:
        """Everything that happened in the world until now."""
        if self.stopped_at is None and self.after(self.stop_after):
            self.stopped_at = self.now
            self.emit("stop")
        if self.halted_at is None and self.after(self.halt_after):
            self.halted_at = self.now
            self.emit("halt")
        for order in self.orders.values():
            if order.seen_from <= self.now and not order.shown:
                order.shown = True
                self.emit("show", order=order.index)
            while order.open and order.coming and order.coming[0][0] <= self.now:
                at, qty = order.coming[0]
                if order.cancel_at is not None and order.cancel_at <= at:
                    break
                order.coming.pop(0)
                self._fill(order, qty, at)
            if order.cancel_at is not None and order.cancel_at <= self.now:
                order.closed_at = order.closed_at or order.cancel_at
                order.cancel_at = None
                self.emit("land", order=order.index)

    def _fill(self, order: VenueOrder, qty: Decimal, at: datetime) -> None:
        qty = min(qty, order.qty - order.filled)
        if qty <= 0:
            return
        order.filled += qty
        self.emit("fill", order=order.index, qty=int(qty))
        order.closed_at = at if order.filled == order.qty else None
        self.fills.append((f"f{len(self.fills) + 1}", order.id, qty, at))

    # ------------------------------------------------------------------ the market

    def price(self) -> Decimal:
        """The middle of the touch: a slow wave of whole ticks."""
        return Decimal(100) + Decimal(int(self.now.timestamp()) % 7) / 100

    def quote(self) -> Quote | None:
        seconds = (self.now - self.start).total_seconds()
        for since, until in self.no_quote:
            if since <= seconds < until:
                old = self.start + timedelta(seconds=since)
                return None if self.seed % 2 else self._quote(old - 10 * SECOND)
        return self._quote(self.now)

    def _quote(self, at: datetime) -> Quote:
        middle = self.price()
        tick = Decimal("0.01")
        one = Decimal(1)
        return Quote(SYMBOL, middle - tick, middle + tick, one, one, at)

    # ------------------------------------------------------------------ the venue

    def place(self, request: OrderRequest, cross: bool, seen_from: datetime) -> VenueOrder:
        assert request.limit_price is not None
        order = VenueOrder(
            request.client_order_id, request.qty, request.limit_price, cross, self.now, seen_from
        )
        self.orders[order.id] = order
        order.shown = seen_from <= self.now
        if cross:
            part = request.qty if self.crossing == "all" else self._part(request.qty)
            self._fill(order, part, self.now)
            if request.tif is TimeInForce.IOC and order.open:
                order.closed_at = self.now
                self.emit("lapse", order=order.index)
        elif self.resting != "none":
            at, left = self.now, request.qty
            while left > 0 and (self.resting == "all" or self.random.random() < 0.7):
                at += timedelta(seconds=self.random.choice((1, 3, 8, 19, 25)))
                part = left if self.resting == "all" else self._part(left)
                order.coming.append((at, part))
                left -= part
        return order

    def _part(self, qty: Decimal) -> Decimal:
        steps = int(qty / self.constraints.step_size)
        return self.random.randint(1, max(1, steps)) * self.constraints.step_size

    def held(self) -> tuple[Any, ...]:
        """What the venue holds of every order so far."""
        found = []
        for order in self.orders.values():
            parts = tuple((at, qty) for _, id, qty, at in self.fills if id == order.id)
            found.append((order.id, order.filled, order.rest, parts))
        return tuple(found)


def watched(world: World) -> EvenSteps:
    """The algorithm is a port too: it sees by which version the run goes."""
    algo = world.algo()
    step = algo.next_step

    def next_step(view: Any) -> Any:
        world.emit("ask", version=1 if view.slices == world.slices else 2)
        return step(view)

    algo.next_step = next_step  # type: ignore[method-assign]
    return algo


@contextlib.contextmanager
def quick(world: World) -> Iterator[None]:
    """The algorithm is installed, the journal's rows are ports too, and no disk is waited for."""
    append = ExecJournal.append

    def row(self: ExecJournal, document: dict[str, Any]) -> None:
        fate = world.fate("row")
        append(self, document)
        world.emit("row", **told(document))
        if fate == "dies after":
            raise Died

    with (
        in_core(watched(world)),
        mock.patch.object(ExecJournal, "append", row),
        mock.patch.object(os, "fsync", return_value=None),
    ):
        yield


class Source:
    """The market of the world."""

    def __init__(self, world: World) -> None:
        self.world = world

    async def instrument(self, target: str, symbol: str) -> tuple[Constraints, str]:
        if self.world.fate("instrument") == "down":
            raise VenueUnavailable("the venue is down.")
        return replace(self.world.constraints, symbol=symbol), "USDT"

    async def quote(self, target: str, symbol: str, at: datetime) -> Quote | None:
        if self.world.fate("quote") == "down":
            raise VenueUnavailable("the venue is down.")
        found = self.world.quote()
        self.world.last_quote = None if found is None else replace(found, symbol=symbol)
        return self.world.last_quote

    def kept_since(self, symbol: str) -> datetime | None:
        return None if self.world.minute_volume is None else START - timedelta(days=5)

    def minutes(self, symbol: str, since: datetime, until: datetime) -> Any:
        volume = self.world.minute_volume
        assert volume is not None
        at = since.replace(second=0, microsecond=0) + timedelta(minutes=1)
        bars = []
        while at <= until:
            bars.append((at, Decimal(100), volume))
            at += timedelta(minutes=1)
        return tuple(bars)


class Service:
    """The connector service of the world, as the run uses it."""

    def __init__(self, world: World) -> None:
        self.world = world

    # ---- what needs no venue

    def halted(self, target: str) -> bool:
        self.world.tick()
        return self.world.halted_at is not None

    def supports_quote(self, target: str) -> bool:
        return True

    def order_forms(self, target: str) -> Any:
        return (OrderType.LIMIT, OrderType.MARKET), (TimeInForce.GTC, TimeInForce.IOC)

    def finds_orders(self, target: str, *, unanswered: bool = False) -> bool:
        return self.world.finds and (self.world.named or not unanswered)

    def send_journal(self, target: str) -> Any:
        return SimpleNamespace(read=lambda: dict(self.world.lines))

    def audit(self, target: str) -> Any:
        return SimpleNamespace(read=lambda: list(self.world.rows))

    def get_account(self, target: str) -> dict[str, Any]:
        return {"max_orders_per_day": None, "max_notional_per_day": None, "caps_currency": "USDT"}

    def sent_today(self, target: str) -> tuple[int, Decimal | None]:
        return len(self.world.lines), Decimal(0)

    # ---- the writes

    async def submit(
        self, target: str, order: OrderRequest, *, dry_run: bool, abandoned: Any, limits: Any
    ) -> dict[str, Any]:
        world = self.world
        assert not dry_run
        fate = world.fate("submit")
        row = {"action": "submit", "client_order_id": order.client_order_id, "sent": False}
        refusals: dict[str, ConnectorError] = {
            "cap": _guard("order_value", "the order is above the cap of the account."),
            "orders cap": _guard("max_orders_per_day", "no order is left today."),
            "run cap": _guard("run_cap", "the order is above the cap of the caller."),
            "old touch": _guard("valuation", "the touch is too old."),
            "not enabled": _guard("live_enabled", "the account may not trade."),
            "busy": RateLimited("busy."),
        }
        error = refusals.get(fate)
        if error is None and self.halted(target):
            error = AccountHalted("halted.", reason="halt")
        if error is None and abandoned():
            error = CallerGone("gone.", client_order_id=order.client_order_id)
        if error is not None:
            world.rows.append(row)
            world.emit("submit", says="no")
            raise error
        assert order.client_order_id not in world.lines, "an id is used once"
        assert order.limit_price is not None and world.last_quote is not None
        price, quote = order.limit_price, world.last_quote
        world.sends.append(
            Send(world.now, order.client_order_id, order.qty, price, limits, quote, world.held())
        )
        world.lines[order.client_order_id] = order
        late = fate == "late"
        heard = fate in ("", "rejected", "not audited")
        world.emit(
            "submit",
            says="unknown" if not heard else "rejected" if fate == "rejected" else "sent",
            placed=fate not in ("rejected", "lost", "dies after line"),
            hides=late,
        )
        if fate == "dies after line":
            raise Died
        row["sent"] = True
        buys = order.side is Side.BUY
        cross = price >= quote.ask if buys else price <= quote.bid
        world.rows.append(row)
        if fate == "rejected":
            row["error"] = {"code": "ORDER_REJECTED"}
            raise OrderRejected("the venue does not want it.")
        if fate == "lost":
            row["error"] = {"code": "ORDER_UNKNOWN"}
            raise UnknownOrderState("no answer.", client_order_id=order.client_order_id)
        placed = world.place(order, cross, world.now + (LATE if late else timedelta(0)))
        if fate == "dies after":
            raise Died
        placed.silent = late or fate in ("no answer", "says unknown")
        if late or fate == "no answer":
            row["error"] = {"code": "ORDER_UNKNOWN"}
            raise UnknownOrderState("no answer.", client_order_id=order.client_order_id)
        status = "NEW" if placed.open else "FILLED" if placed.filled == placed.qty else "CANCELED"
        if fate == "says unknown":
            status = "UNKNOWN"
        if fate == "not audited":  # the row of the answer is lost, as a power loss can do it
            world.rows.pop()
        ack = {
            "client_order_id": placed.id,
            "status": status,
            "submitted_at": world.now.isoformat(),
            "warnings": [],
            "duplicate": False,
        }
        row["result"] = ack
        if status == "FILLED":
            world.emit("answer", order=placed.index)
        return {"ack": ack, "risk": {"price": str(price)}}

    async def cancel(self, target: str, client_order_id: str, *, abandoned: Any) -> dict[str, Any]:
        world = self.world
        world.asked_back.append((world.now, client_order_id))
        fate = world.fate("cancel")
        row = {"action": "cancel", "client_order_id": client_order_id, "sent": False}
        world.rows.append(row)
        if fate == "busy" or abandoned():
            world.emit("cancel", says="no")
            if fate == "busy":
                raise RateLimited("busy.")
            raise CallerGone("gone.", client_order_id=client_order_id)
        row["sent"] = True
        world.cancels.append((world.now, client_order_id))
        order = world.orders[client_order_id]
        unknown = UnknownOrderState("no answer.", client_order_id=client_order_id)
        heard = fate == "" and order.open
        world.emit(
            "cancel",
            says="cancelled" if heard else "unknown",
            lands={"lost": "never", "late": "later"}.get(fate, "now"),
        )
        if fate == "lost":
            raise unknown
        if fate == "late":
            order.cancel_at = world.now + LATE
            raise unknown
        if not order.open:
            raise unknown
        order.closed_at = world.now
        if fate == "dies after":
            raise Died
        if fate == "no answer":
            raise unknown
        return {"canceled": True}

    # ---- the reads

    def _seen(self) -> list[VenueOrder]:
        return [one for one in self.world.orders.values() if one.seen_from <= self.world.now]

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        if self.world.fate("read") == "down":
            raise VenueUnavailable("the venue is down.")
        found = [one for one in self._seen() if one.open]
        self.world.emit("open", orders=[one.index for one in found])
        return [_state(one) for one in found]

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        fate = self.world.fate("fills")
        if fate == "down":
            raise VenueUnavailable("the venue is down.")
        seen = {one.id for one in self._seen()}
        late = self.world.now - timedelta(seconds=self.world.lag)
        found: list[tuple[str, str, Decimal, datetime]] = []
        for fill in self.world.fills:
            if fill[1] not in seen or (self.world.lag and fill[3] > late):
                break  # a venue hands its fills out in their order
            found.append(fill)
        first = int(cursor or 0)
        if fate == "twice":
            first = max(0, first - 2)
        page = found[first : first + 3]
        rows = [
            {"fill_id": id, "client_order_id": order, "qty": str(qty), "at": at.isoformat()}
            for id, order, qty, at in page
        ]
        if not page:  # the last one: this is all that the venue shows
            filled = {one.index: int(one.filled) for one in self._seen()}
            if self.world.lag:
                listed: Counter[int] = Counter()
                for _, order, qty, _ in found:
                    listed[index_of(order)] += int(qty)
                filled = {n: listed[n] for n in filled}
            self.world.emit(
                "fills", told=[filled.get(n, 0) for n in range(max(filled, default=-1) + 1)]
            )
        return {"fills": rows, "cursor": str(first + len(page))}

    async def find_order(self, target: str, client_order_id: str) -> dict[str, Any] | None:
        if self.world.fate("find") == "down":
            raise VenueUnavailable("the venue is down.")
        found = next((one for one in self._seen() if one.id == client_order_id), None)
        if found is not None:
            self.world.emit("find", order=found.index)
        return None if found is None else _state(found)


def index_of(client_order_id: str) -> int:
    return int(client_order_id.rpartition("-")[2])


def told(row: Mapping[str, Any]) -> dict[str, Any]:
    """A journal row as the model knows it."""
    kind = str(row["row"]).removeprefix("profile_")
    event: dict[str, Any] = {"row": kind}
    if "client_order_id" in row:
        event["order"] = index_of(row["client_order_id"])
    if kind == "plan":
        event["version"] = int(row["execution_profile"]["version"] != "1.0.0") + 1
    elif kind == "order":
        event |= {"qty": int(Decimal(row["qty"])), "last": row["last"]}
    elif kind == "sent":
        event |= {"known": row["order_status"] != "UNKNOWN", "over": row["order_status"] in _OVER}
    elif kind in ("filled", "settled"):
        event["filled"] = int(Decimal(row["filled_qty"]))
    elif kind in ("done", "expired", "stopped"):
        event |= {key: int(Decimal(row[f"{key}_qty"])) for key in ("filled", "unknown")}
    return event


def _state(order: VenueOrder) -> dict[str, Any]:
    status = "NEW" if order.open else "FILLED" if order.filled == order.qty else "CANCELED"
    if order.open and order.filled:
        status = "PARTIALLY_FILLED"
    return {"client_order_id": order.id, "status": status, "filled_qty": str(order.filled)}


def _guard(name: str, text: str) -> ConnectorError:
    """A refusal of a guard before the line of the send journal."""
    error = ConstraintViolation(text)
    error.details[REFUSED_BY] = name
    return error


# ---------------------------------------------------------------------- commands that overlap

#: The command that this thread runs, in a schedule of several.
_HERE: ContextVar[Command | None] = ContextVar("command", default=None)
#: How long a command has for one step before it counts as hung.
_HANGS = 30.0


def _wait_for_turn(step: str) -> None:
    """A command of a schedule waits here until it is its turn; a command alone goes on."""
    command = _HERE.get()
    if command is not None:
        command.wait_for_turn(step)


@dataclass(eq=False)
class Command:
    """One ``exec run --live`` by the profile, in a thread of its own."""

    qty: int = 10
    side: Side = Side.BUY
    symbol: str = SYMBOL
    limit: str | None = None
    #: As the command names it: with or without the owner and the version.
    profile: str = "local/try"
    parent_id: str | None = None

    def __post_init__(self) -> None:
        #: Its number and the log of the schedule, for the recorded runs.
        self.number, self.looks = 0, 0
        self.log: list[dict[str, Any]] = []
        self.noted: set[str] = set()
        #: What it waits to do; ``None`` once it is over.
        self.at: str | None = "start"
        #: The steps of the schedule in which it first looked or locked, and moved last. Before
        #: that it has seen nothing of the others, so it is like a command given later.
        self.began: int | None = None
        self.ended: int | None = None
        #: The step in which it wrote its first row.
        self.rowed: int | None = None
        #: ``done``, ``refused``, ``died`` or ``failed``.
        self.said: str | None = None
        #: The run it worked, when it is ``done``.
        self.result: ProfileRun | None = None
        self.error: BaseException | None = None
        self.sends: list[Send] = []
        self.stop = self.dying = False
        self.turn, self.waits = threading.Semaphore(0), threading.Semaphore(0)

    @property
    def order(self) -> tuple[str, Side, int, str | None, str]:
        """What makes two commands the same one: the order and the profile, its version named or
        not."""
        name = self.profile.partition("@")[0].rpartition("/")[2]
        return (self.symbol, self.side, self.qty, self.limit, name)

    def note(self, event: str, **fields: Any) -> None:
        self.noted.add(event)
        self.log.append({"event": event, "cmd": self.number, **fields})

    def wait_for_turn(self, step: str) -> None:
        self.at = step
        self.waits.release()
        self.turn.acquire()
        if self.dying:
            raise Died

    def work(self, world: World) -> None:
        """The thread of the command."""
        _HERE.set(self)
        limit = None if self.limit is None else Decimal(self.limit)
        asked = Asked(ACCOUNT, self.symbol, self.side, Decimal(self.qty), limit)

        async def sleep_until(due: datetime) -> None:
            assert due > world.now, "the run does not wait for the past"
            _wait_for_turn("wait")
            world.now = max(world.now, due)
            world.tick()

        def stopped() -> bool:
            world.tick()
            return self.stop

        try:
            self.turn.acquire()
            if self.dying:
                raise Died
            pick = wanted(world.settings, ACCOUNT, self.profile)  # as the command line does
            assert pick is not None
            order = (world.ground(), asked, pick, self.parent_id)
            self.result = asyncio.run(work_to_the_end(*order, sleep_until, stopped))
            self.said = "done"
        except ExecutionError as error:
            if "has ended" in str(error):  # under the lock of the run, before the second look
                self.note("second", there="ended", got=False)
            self.said, self.error = "refused", error
        except Died:
            if "start" in self.noted:
                self.note("crash")
            self.said = "died"
        except BaseException as error:  # the test reads it: a thread would only print it
            self.said, self.error = "failed", error
        finally:
            self.at = None
            self.waits.release()


class Together:
    """Commands that overlap in one world. Each waits before every call of a port, every wait for a
    time, every look for its run and every lock it takes, and only one of them moves at a time. A
    look at the lock of a start is no wait. ``log`` is what the model of the start (``StartSpec`` of
    ``ExecProfile.tla``) sees of it."""

    def __init__(self, world: World, commands: Sequence[Command]) -> None:
        self.world, self.commands = world, tuple(commands)
        self.steps = 0
        #: The command that wrote each row of the journal, in the order of the rows.
        self.writers: list[Command] = []
        self.log: list[dict[str, Any]] = []
        #: The seconds in which an id was derived, and the run of the model that each id means.
        self.seconds: list[datetime] = []
        self.runs: dict[str, int] = {PARENT: 0}
        for number, command in enumerate(self.commands, 1):
            command.number, command.log = number, self.log
            threading.Thread(target=command.work, args=(world,), daemon=True).start()

    def step(self, command: Command) -> str | None:
        """Let ``command`` do what it waits to do. What it waits to do then, ``None`` once it is
        over."""
        if command.at is None:
            return None
        if command.began is None and command.at in ("lock", "look"):
            command.began = self.steps
        sends, events = len(self.world.sends), len(self.world.events)
        command.turn.release()
        assert command.waits.acquire(timeout=_HANGS), f"{command} hangs after {command.at}"
        command.sends += self.world.sends[sends:]
        for one in self.world.events[events:]:
            self._wrote(command, one)
        if command.at is None:
            command.ended = self.steps
        self.steps += 1
        return command.at

    def _wrote(self, command: Command, one: Mapping[str, Any]) -> None:
        if one["event"] == "row":
            self.writers.append(command)
            if command.rowed is None:
                command.rowed = self.steps
            if one["row"] in ("done", "expired", "stopped"):
                command.note("end")
            elif one["row"] == "plan":
                command.note("plan")
            elif one["row"] == "started" and "plan" not in command.noted:
                command.note("again")
        elif one["event"] == "submit" and one["says"] != "no" and "send" not in command.noted:
            command.note("send")

    def looked(self, command: Command, journal: ExecJournal, found: Any) -> None:
        """A command has looked for its run: first to learn its id, then under the lock."""
        command.looks += 1
        if command.looks > 1:
            there = "none"
            if found is not None:
                rows = journal.read(found.parent_id)
                ends = [row for row in rows if row["row"] in _ENDS]
                over = any(row["parent_id"] == found.parent_id for row in ends)
                there = "ended" if over else "open"
            command.note("second", there=there, got=True)
        elif command.parent_id is not None:
            command.note("look", run=0)
        elif found is not None:
            command.note("look", run=self.runs.get(found.parent_id, found.parent_id))

    def derived(self, command: Command, name: str, decided: datetime) -> None:
        """A command that found no run has derived an id."""
        if decided not in self.seconds:
            self.seconds.append(decided)
            if len(self.seconds) > 1:
                self.log.append({"event": "tick"})
        self.runs[name] = len(self.seconds)
        command.note("look", run=len(self.seconds))

    def locked(self, command: Command, file: str, got: bool) -> None:
        """A command has tried a lock: of its order, of its start or of its run. One that has an id
        starts with the lock of its start; one without starts once it has seen that no such lock of
        the order is held (``checked``), or when the order is locked."""
        if ".exec-order." in file:
            if not got:
                command.note("start", named=False, got=False)
        elif ".exec-starting." in file:
            if got:
                command.note("start", named=True, got=True)
        else:
            run = file.rpartition(".exec-")[2].removesuffix(".lock")
            command.note("lock", run=self.runs.get(run, run), got=got)

    def checked(self, command: Command, one_starts: bool) -> None:
        """A command without an id has looked whether one with an id starts its order."""
        command.note("start", named=False, got=not one_starts)

    def until(self, command: Command, *steps: str) -> str | None:
        """Step it until it waits to do one of ``steps``, or is over."""
        while self.step(command) not in (None, *steps):
            pass
        return command.at

    def finish(self, *commands: Command) -> None:
        """Let each run to its end, one after the other; all of them when none is named."""
        for command in commands or self.commands:
            while self.step(command) is not None:
                pass

    def kill(self, command: Command) -> None:
        """Its process dies where it waits."""
        if command.at is not None:
            command.dying = True
            self.step(command)


@contextlib.contextmanager
def together(world: World, *commands: Command) -> Iterator[Together]:
    """The commands, each before its first step. They are all over when the block is left."""
    look, derive, take = starting.find_started, starting.derived_id, FileLock.try_acquire
    starts = profile_journal._one_starts

    def looked(journal: ExecJournal, *given: Any) -> Any:
        _wait_for_turn("look")
        found = look(journal, *given)
        schedule.looked(_command(), journal, found)
        return found

    def derived(asked: Asked, pick: Pick, decided: datetime) -> str:
        name = derive(asked, pick, decided)
        schedule.derived(_command(), name, decided)
        return name

    def taken(lock: FileLock) -> bool:
        name = lock.path.name  # the account comes first in it
        if ".exec-" not in name or (".exec-starting." in name and _command().parent_id is None):
            return take(lock)  # a look at the lock of a start is no step of its own
        _wait_for_turn("lock")
        got = take(lock)
        schedule.locked(_command(), name, got)
        return got

    def checked(*given: Any) -> bool:
        found = starts(*given)
        schedule.checked(_command(), found)
        return found

    with (
        quick(world),
        mock.patch.object(starting, "find_started", looked),
        mock.patch.object(starting, "derived_id", derived),
        mock.patch.object(profile_journal, "_one_starts", checked),
        mock.patch.object(FileLock, "try_acquire", taken),
    ):
        schedule = Together(world, commands)
        try:
            yield schedule
        finally:
            for command in commands:
                schedule.kill(command)


def _command() -> Command:
    command = _HERE.get()
    assert command is not None, "only a command of the schedule starts a run"
    return command


# ---------------------------------------------------------------------- the runs for the model

#: Three slices of ten seconds, the last order at 50 s and the end at 60 s.
SHORT = {
    "window": "30s", "pace": "10s", "after": "60s", "last_order_before": "10s", "share": "0.4",
    "rest_for": "5s",
}  # fmt: skip
#: Every order crosses and fills at once: a run is three orders and a few looks.
FILLS_AT_ONCE = {**SHORT, "first": "cross", "rest_for": "none", "cross_when_behind": "none"}
_ENDS = ("profile_done", "profile_expired", "profile_stopped")
#: The journal rows of the story ``rests``, and its writes: a process can die after each.
ROWS, SENDS, CANCELS = 24, 5, 2
OTHER = Pick("local/other", None, None, "order")


def _story(plan: Mapping[tuple[str, int], str] | None = None, **more: Any) -> dict[str, Any]:
    return {"changes": SHORT, "plan": plan or {}, "resting": "none", **more}


STORIES: dict[str, dict[str, Any]] = {
    "calm": _story(resting="all"),
    "rests": _story(),
    "crosses": _story(changes={**SHORT, "first": "cross", "rest_for": "none", "cross_when_behind": "none"}),
    "crosses_in_parts": _story(finds=True, named=True, crossing="drawn", seed=5),
    "fills_in_parts": _story(resting="drawn", seed=4),
    "looks_orders_up": _story(finds=True, named=True, resting="drawn", seed=2),
    "ends_with_cancel": _story(changes={**SHORT, "at_end": "cancel", "last_order_before": "none"}),
    "ends_with_leave": _story(
        changes={**SHORT, "at_end": "leave", "last_order_before": "none", "cross_when_behind": "none"}
    ),
    **{f"dies_after_row_{n}": _story({("row", n): "dies after"}) for n in range(1, ROWS + 1)},
    **{f"dies_in_row_{n}": _story({("row", n): "dies"}) for n in range(1, ROWS + 1)},
    **{f"dies_before_send_{n}": _story({("submit", n): "dies"}) for n in range(1, SENDS + 1)},
    **{f"dies_in_send_{n}": _story({("submit", n): "dies after line"}) for n in range(1, SENDS + 1)},
    **{f"dies_after_send_{n}": _story({("submit", n): "dies after"}) for n in range(1, SENDS + 1)},
    **{f"dies_before_cancel_{n}": _story({("cancel", n): "dies"}) for n in range(1, CANCELS + 1)},
    **{f"dies_after_cancel_{n}": _story({("cancel", n): "dies after"}) for n in range(1, CANCELS + 1)},
    "dies_three_times": _story(
        {("submit", 1): "dies after", ("cancel", 1): "dies after", ("row", 14): "dies after"}
    ),
    "send_comes_late": _story({("submit", 1): "late"}, finds=True, named=True),
    "send_is_lost": _story({("submit", 1): "lost"}),
    "send_has_no_answer": _story({("submit", 1): "no answer"}),
    "send_says_unknown": _story({("submit", 1): "says unknown"}),
    "send_is_rejected": _story({("submit", 2): "rejected"}),
    "cap": _story({("submit", 2): "orders cap"}),
    "venue_is_busy": _story({("submit", 1): "busy", ("cancel", 1): "busy"}),
    "cancel_comes_late": _story({("cancel", 1): "late"}, finds=True, named=True),
    "cancel_is_lost": _story({("cancel", 1): "lost"}),
    "cancel_has_no_answer": _story({("cancel", 1): "no answer"}, finds=True),
    "fills_come_twice": _story({("fills", 2): "twice", ("fills", 5): "twice"}, resting="all"),
    "reads_fail": _story({("read", 2): "down", ("fills", 3): "down"}),
    "halt": _story(halt_after=2),
    "halt_before_a_cancel": _story({("row", 5): "slow"}, halt_after=7),
    "halt_right_before_a_send": _story({("row", 3): "slow"}, halt_after=3),
    "halt_while_nothing_is_open": _story(resting="all", halt_after=29),
    "fills_are_behind": _story(lag=5.0),
    "dies_with_the_fills_behind": _story({("row", 14): "dies"}, lag=3600.0),
    "stop": _story(stop_after=2),
    "stop_right_before_a_send": _story(latency=0.2, stop_after=1.1),
    "stop_and_the_cancel_comes_late": _story(
        {("cancel", 1): "late"}, stop_after=2, finds=True, named=True
    ),
    "update": _story({("submit", 2): "dies after"}, update=True),
    "another_profile": _story({("submit", 2): "dies after"}, other=True),
    "its_profile_is_gone": _story({("submit", 2): "dies after"}, gone=True),
    "its_profile_is_changed": _story({("submit", 2): "dies after"}, changed=True),
}  # fmt: skip


def play(name: str) -> World:
    """One story to its end: the command again after each death."""
    story = dict(STORIES[name])
    update, other = story.pop("update", False), story.pop("other", False)
    gone, changed = story.pop("gone", False), story.pop("changed", False)
    world = World(**story)

    def between() -> None:
        if update:
            world.install(**{**SHORT, "version": "1.1.0", "pace": "30s", "share": "1"})
        if other:
            with contextlib.suppress(ExecutionParentConflict):
                world.run(pick=OTHER)
        if gone or changed:
            store.discard(world.settings, store.LOCAL, "try", "1.0.0")
        if changed:
            world.install(**{**SHORT, "share": "1"})

    try:
        world.to_the_end(between=between)
    finally:
        world.close()
    return world


def _while_it_reads(schedule: Together) -> None:
    """The second comes a second later, while the first reads the instrument: no row is there."""
    first, second = schedule.commands
    schedule.until(first, "instrument")
    schedule.world.now += SECOND
    schedule.finish(second, first)


def _while_it_works(schedule: Together) -> None:
    first, second = schedule.commands
    schedule.until(first, "submit")
    schedule.finish(second, first)


def _one_after_the_other(schedule: Together) -> None:
    first, second = schedule.commands
    schedule.finish(first)
    schedule.world.now += SECOND
    schedule.finish(second)


def _dies_and_goes_on(schedule: Together) -> None:
    first, second = schedule.commands
    schedule.until(first, "submit")
    schedule.kill(first)
    schedule.world.now += SECOND
    schedule.finish(second)


def _dies_before_its_first_row(schedule: Together) -> None:
    first, second = schedule.commands
    schedule.until(first, "instrument")
    schedule.kill(first)
    schedule.world.now += SECOND
    schedule.finish(second)


def _ends_between(schedule: Together) -> None:
    """The second looks while the first runs, and locks after a person has stopped the first."""
    first, second = schedule.commands
    schedule.until(first, "submit")
    schedule.step(first)  # its first order is out
    schedule.until(second, "look")
    schedule.step(second)  # it has looked and found the run
    first.stop = True
    schedule.finish(first, second)


def _in_the_same_second(schedule: Together) -> None:
    """The first is stopped at once, and the second derives the id of its run."""
    first, second = schedule.commands
    first.stop = True
    schedule.finish(first, second)


def _in_turn(schedule: Together) -> None:
    schedule.finish()


_NAMED = {"parent_id": PARENT}
#: The commands of a story, and who moves when.
START_STORIES: dict[str, tuple[tuple[dict[str, Any], ...], Callable[[Together], None]]] = {
    "while_it_reads": (({}, {}), _while_it_reads),
    "while_it_works": (({}, {}), _while_it_works),
    "version_named": (({}, {"profile": "local/try@1.0.0"}), _while_it_reads),
    "one_after_the_other": (({}, {}), _one_after_the_other),
    "dies_and_goes_on": (({}, {}), _dies_and_goes_on),
    "dies_before_its_first_row": (({}, {}), _dies_before_its_first_row),
    "named_beside": ((_NAMED, {}), _while_it_works),
    "named_ends_between": ((_NAMED, {}), _ends_between),
    "the_same_second": (({}, {}), _in_the_same_second),
    "named_twice": ((_NAMED, _NAMED), _in_turn),
    "named_while_it_reads": ((_NAMED, {}), _while_it_reads),
    "named_while_another_reads": (({}, _NAMED), _while_it_reads),
    "named_dies_before_its_first_row": ((_NAMED, {}), _dies_before_its_first_row),
}


def record_start() -> dict[str, list[dict[str, Any]]]:
    """What the commands of each story did, as the model of the start sees it."""
    runs = {}
    for name, (commands, story) in START_STORIES.items():
        world = World(changes=FILLS_AT_ONCE, resting="all")
        try:
            with together(world, *(Command(**one) for one in commands)) as schedule:
                story(schedule)
                log = list(schedule.log)
        finally:
            world.close()
        seconds = max(1, len(schedule.seconds))
        runs[name] = [{"event": "run", "commands": len(commands), "seconds": seconds}, *log]
    return runs


def record() -> dict[str, list[dict[str, Any]]]:
    """The events of every run, the same each time."""
    runs = {}
    for name in STORIES:
        world = play(name)
        made = sum(one == {**one, "event": "row", "row": "order"} for one in world.events)
        runs[name] = [
            {"event": "run", "qty": int(world.qty), "orders": max(1, made)},
            *world.events,
        ]
    return runs


def main(folder: Path, which: Sequence[str] = ()) -> None:
    for name, events in (record_start() if "start" in which else record()).items():
        lines = "".join(json.dumps(event) + "\n" for event in events)
        (folder / f"{name}.ndjson").write_text(lines, encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
