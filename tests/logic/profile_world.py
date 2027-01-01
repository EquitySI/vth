"""Runs the real run by an execution profile (Spec 44 section 13) in a world where any step can go
wrong, for ``EXP-R4`` to ``EXP-R10``, ``EXP-R15`` and ``EXP-R16``. The tests and the recorder share it.

The run talks to the connector service, the market source, the clock and the journal's file through
ports. Each port call looks up its number in a plan, such as ``{("submit", 2): "no answer"}``: the
second submit reaches the venue and its answer is lost. Without an entry the call just works. The
product code is not changed for this.

The venue keeps the truth: what reached it, what it filled and when, and what is still open there.
An order without an answer can show up later than it was sent. ``World.sends``, ``cancels`` and
``after`` are what the rules are checked against, never what the run believes.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import random
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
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
from vector_trading.services.execution.journal import ExecJournal
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.execution.profile_journal import Asked
from vector_trading.services.execution.profile_run import ProfileRun
from vector_trading.services.execution.profiles import store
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
#: How long an order without an answer can be on its way.
LATE = timedelta(seconds=20)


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
    #: The cancel that is on its way.
    cancel_at: datetime | None = None
    coming: list[tuple[datetime, Decimal]] = field(default_factory=list)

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

    def __post_init__(self) -> None:
        self.now = self.start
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

    # ------------------------------------------------------------------ what a test does

    def install(self, **changes: str) -> store.Stored:
        """Store a version of the profile, as an update of a plugin or a person does."""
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
        with quick(self):
            try:
                order = (self.ground(), self.asked, pick or self.pick, parent_id)
                return asyncio.run(work_to_the_end(*order, self._sleep, self._stop, self._tell))
            except Died:
                self.events.append({"event": "crash"})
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
        if self.halted_at is None and self.after(self.halt_after):
            self.halted_at = self.now
        for order in self.orders.values():
            while order.open and order.coming and order.coming[0][0] <= self.now:
                at, qty = order.coming[0]
                if order.cancel_at is not None and order.cancel_at <= at:
                    break
                order.coming.pop(0)
                self._fill(order, qty, at)
            if order.open and order.cancel_at is not None and order.cancel_at <= self.now:
                order.closed_at = order.cancel_at

    def _fill(self, order: VenueOrder, qty: Decimal, at: datetime) -> None:
        qty = min(qty, order.qty - order.filled)
        if qty <= 0:
            return
        order.filled += qty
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
        if cross:
            part = request.qty if self.crossing == "all" else self._part(request.qty)
            self._fill(order, part, self.now)
            if request.tif is TimeInForce.IOC:
                order.closed_at = order.closed_at or self.now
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


@contextlib.contextmanager
def quick(world: World) -> Iterator[None]:
    """The algorithm is installed, the journal's rows are ports too, and no disk is waited for."""
    append = ExecJournal.append

    def row(self: ExecJournal, document: dict[str, Any]) -> None:
        fate = world.fate("row")
        append(self, document)
        world.events.append({"event": "row", "row": document["row"]})
        if fate == "dies after":
            raise Died

    with (
        in_core(EvenSteps()),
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
        return self.world.constraints, "USDT"

    async def quote(self, target: str, symbol: str, at: datetime) -> Quote | None:
        if self.world.fate("quote") == "down":
            raise VenueUnavailable("the venue is down.")
        self.world.last_quote = self.world.quote()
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
        if fate in refusals:
            world.rows.append(row)
            raise refusals[fate]
        if self.halted(target):
            world.rows.append(row)
            raise AccountHalted("halted.", reason="halt")
        if abandoned():
            world.rows.append(row)
            raise CallerGone("gone.", client_order_id=order.client_order_id)
        assert order.client_order_id not in world.lines, "an id is used once"
        assert order.limit_price is not None and world.last_quote is not None
        price, quote = order.limit_price, world.last_quote
        world.sends.append(
            Send(world.now, order.client_order_id, order.qty, price, limits, quote, world.held())
        )
        world.lines[order.client_order_id] = order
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
        late = fate == "late"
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
        ack = {"client_order_id": placed.id, "status": status, "warnings": [], "duplicate": False}
        row["result"] = ack
        return {"ack": ack, "risk": {"price": str(price)}}

    async def cancel(self, target: str, client_order_id: str, *, abandoned: Any) -> dict[str, Any]:
        world = self.world
        world.asked_back.append((world.now, client_order_id))
        fate = world.fate("cancel")
        row = {"action": "cancel", "client_order_id": client_order_id, "sent": False}
        world.rows.append(row)
        if fate == "busy":
            raise RateLimited("busy.")
        if abandoned():
            raise CallerGone("gone.", client_order_id=client_order_id)
        row["sent"] = True
        world.cancels.append((world.now, client_order_id))
        order = world.orders[client_order_id]
        unknown = UnknownOrderState("no answer.", client_order_id=client_order_id)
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
        return [_state(one) for one in self._seen() if one.open]

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        fate = self.world.fate("fills")
        if fate == "down":
            raise VenueUnavailable("the venue is down.")
        seen = {one.id for one in self._seen()}
        found: list[tuple[str, str, Decimal, datetime]] = []
        for fill in self.world.fills:
            if fill[1] not in seen:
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
        return {"fills": rows, "cursor": str(first + len(page))}

    async def find_order(self, target: str, client_order_id: str) -> dict[str, Any] | None:
        if self.world.fate("find") == "down":
            raise VenueUnavailable("the venue is down.")
        found = next((one for one in self._seen() if one.id == client_order_id), None)
        return None if found is None else _state(found)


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
