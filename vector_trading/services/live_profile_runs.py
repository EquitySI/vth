"""The runs of one account: each order that a bar decides, worked by the execution profile in force
(Spec 44 section 15). ``services.live_profile_session`` drives them in a live session,
``services.live_profile`` in ``vth live run``.

- ``EXP-R13``: a run follows the newest decision. Before a bar is decided it takes back its open
  order and reads the result; the same side still wanted lets it go on by the clock it started
  with, for what it filled and what is still wanted; any other decision ends it. A run that opens
  or enlarges a position begins when the runs that make one smaller have ended.
- ``EXP-R5``, ``EXP-R6``: a run counts what the runs before it sent and filled, also after a
  restart.

An order is named by the ``client_order_id`` that the order of its symbol has at the bar it goes
out in, with ``-0000``, ``-0001`` and so on. Nothing here decides when to look; the caller does.
"""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Final

from vector_trading.connectors.caller_limits import CallerLimits
from vector_trading.connectors.errors import ConnectorError, UnknownOrderState
from vector_trading.connectors.models import OrderRequest, Side
from vector_trading.errors import VectorTradingError
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParentConflict,
    ExecutionProfileAlgo,
    ExecutionProfileInvalid,
    ExecutionProfileMissing,
    ExecutionSuperseded,
)
from vector_trading.services.execution.models import iso_z
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.execution.profile_journal import (
    Asked,
    RunJournal,
    close_past,
    past_runs,
)
from vector_trading.services.execution.profile_run import ProfileRun, error_entry
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.profiles.own_orders import OwnOrder, OwnOrders
from vector_trading.services.execution.profiles.starting import Ground, Ready, prepare
from vector_trading.services.execution.rules import (
    Fill,
    Work,
    WorkOrder,
    largest,
    smallest_order,
    value_price,
)
from vector_trading.services.execution.step_check import Place
from vector_trading.services.execution.trading_clock import Schedule, as_decimal, look_back
from vector_trading.services.live_cut import cut_qty

__all__ = ["BROKEN", "Item", "Runs", "Wanted", "ready_for", "wants_of"]

Row = dict[str, Any]
Step = Callable[[], Awaitable[None]]
Holdings = Mapping[str, tuple[float, float]]
Accepted = Sequence[tuple[OrderRequest, Decimal]]
#: A profile that cannot be followed at all: that is no refusal of one order.
BROKEN: Final = (ExecutionProfileMissing, ExecutionProfileInvalid, ExecutionProfileAlgo)
#: ``prepare`` wants an id as a person types one; the id of the order of the bar replaces it.
_NAME: Final = "x-session"
#: Why a run ends that a newer decision, or the end of its session, leaves behind.
_NEWER: Final = "the run gave way to a newer decision, so nothing more of it is sent."
_ENDED: Final = "the session ended, so nothing more of the run is sent."
_HUGE: Final = Decimal(10) ** 30


# -- what a bar wants ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Wanted:
    """The order that a bar wants for one symbol, with the id that order has at that bar."""

    symbol: str
    side: Side
    qty: Decimal
    #: The close of the bar: the price of the decision.
    price: Decimal
    order_id: str
    reason: str
    #: It makes the position smaller, by its absolute size.
    reducing: bool

    def rejected(self, error: VectorTradingError) -> Row:
        """The row of ``rejected`` for an order that a rule refuses."""
        moved = self.qty if self.side is Side.BUY else -self.qty
        return {
            "client_order_id": self.order_id,
            "symbol": self.symbol,
            "delta_qty": float(moved),
            "reason": self.reason,
            "reference_price": str(self.price),
            "code": str(getattr(error, "code", "EXEC_ERROR")),
            "problems": [{"field": "execution_profile", "message": str(error)}],
        }


def wants_of(accepted: Accepted, holdings: Holdings) -> list[Wanted]:
    """What the accepted orders of a bar want, against what the account held at the decision."""
    found = []
    for order, price in accepted:
        held = Decimal(str(holdings.get(order.symbol, (0.0, 0.0))[0]))
        after = held + (order.qty if order.side is Side.BUY else -order.qty)
        note, less = order.note or "", abs(after) < abs(held)
        found.append(
            Wanted(order.symbol, order.side, order.qty, price, order.client_order_id, note, less)
        )
    return found


async def ready_for(ground: Ground, account: str, want: Wanted, pick: Pick) -> Ready:
    """Look at the order of ``want`` as its run would start it, without writing or sending. What
    refuses it now is raised."""
    asked = Asked(account, want.symbol, want.side, want.qty, None)
    ready = await prepare(ground, asked, pick, _NAME)
    if ready.refused or ready.plan is None:
        raise ready.refused[0]
    return ready


# -- one order and its run -------------------------------------------------------------------------


@dataclass(eq=False)
class Item:
    """One order that a bar wants, and its run once it may begin."""

    want: Wanted
    #: When it was first wanted.
    since: datetime
    #: The orders that make a position smaller, whose runs end before this one begins.
    waits_for: tuple[Item, ...] = ()
    run: ProfileRun | None = None
    due: datetime | None = None
    #: It is not wanted any more, or a rule refused it, before it had a run.
    dropped: bool = False
    waited: int = 0
    #: How many errors of the run were handed on, and its orders that were counted.
    told: int = 0
    counted: set[str] = field(default_factory=set)

    @property
    def ended(self) -> bool:
        """Nothing of it is open, and nothing of it goes out any more."""
        if self.run is None:
            return self.dropped
        return self.run.state is not None and not self.run.own.outstanding


class _Bounds:
    """What the run of one item may not pass because of what else was sent (``profile_run``)."""

    def __init__(self, runs: Runs, item: Item) -> None:
        self._runs, self._item = runs, item

    def earlier(self, side: Side) -> tuple[WorkOrder, ...]:
        """The other orders of the symbol on ``side``: they count for the slice and the volume."""
        return tuple(one.work() for told, one in self._runs.others(self._item) if told is side)

    def fit(
        self, profile: ExecutionProfile, plan: Schedule, work: Work, step: Place
    ) -> Place | tuple[str, str]:
        """``step`` inside the cap of the run and the volume that every order of the symbol left, on
        both sides. Nothing goes out while a newer bar is there or the decided one is old."""
        runs = self._runs
        if runs.held():
            return "EXEC_RULE_TIME", "next_bar"
        rules = work.constraints
        price = value_price(work.side, self._item.want.symbol, step.price, work.quote)
        why = ("EXEC_RULE_SLICE", "max_order_value")
        try:
            qty = min(step.qty, cut_qty(runs.cap, price, rules.step_size))
        except ArithmeticError:
            return why
        if profile.size.volume_share is not None and (others := runs.others(self._item)):
            size = replace(profile.size, share_of_order=Decimal(1), value=None)
            rest = replace(work, qty=_HUGE, earlier=tuple(one.work() for _, one in others))
            left = largest(replace(profile, size=size), plan, rest, step.price).qty
            if left < qty:
                qty, why = left, ("EXEC_RULE_VOLUME", "size.volume_share")
        if qty < smallest_order(rules, step.price):
            return why
        return step if qty == step.qty else replace(step, qty=qty)

    def limits(self, limits: CallerLimits) -> CallerLimits:
        """The cap of the run holds for each order of it."""
        most, cap = limits.max_order_value, self._runs.cap
        return replace(limits, max_order_value=cap if most is None else min(most, cap))


# -- the runs of one account -----------------------------------------------------------------------


class Runs:
    """The runs of one account, and the orders that runs before them sent.

    ``stopped`` says that nothing of any run goes out any more; ``held`` that nothing does now.
    ``by`` and ``session`` are written into the first row of each run.
    """

    def __init__(
        self,
        ground: Ground,
        account: str,
        pick: Pick,
        cap: Decimal,
        by: str,
        session: str | None,
        stopped: Callable[[], bool],
        held: Callable[[], bool] = lambda: False,
    ) -> None:
        self.ground, self.account, self.pick, self.cap = ground, account, pick, cap
        self.by, self.session, self.stopped, self.held = by, session, stopped, held
        self.items: dict[str, Item] = {}
        #: Ended by a newer decision while a result of theirs was missing.
        self.closing: list[Item] = []
        #: The items that got a run, for the report of ``live run``.
        self.began: list[Item] = []
        #: The orders of the runs that are over, by symbol.
        self.earlier: dict[str, list[tuple[Side, OwnOrder]]] = {}
        self.rejected: list[Row] = []
        self.errors: list[Row] = []
        self.sent: list[str] = []

    # -- a decision --

    def follow(self, wants: Sequence[Wanted]) -> None:
        """Take the decision of a bar: the runs go on, end or begin as ``EXP-R13`` says."""
        wanted = {want.symbol: want for want in wants}
        for symbol, item in list(self.items.items()):
            want = wanted.get(symbol)
            if item.ended or want is None or want.side is not item.want.side:
                self._end(symbol, _NEWER)
        now = self.ground.clock()
        for want in sorted(wants, key=lambda one: not one.reducing):  # the smaller ones first
            kept = self.items.get(want.symbol)
            if kept is None:
                smaller = tuple(
                    one
                    for one in self.items.values()
                    if wanted[one.want.symbol].reducing and not one.ended
                )
                self.items[want.symbol] = Item(want, now, () if want.reducing else smaller)
                continue
            kept.want = want
            if want.reducing:
                kept.waits_for = ()
            if kept.run is not None:
                filled = Fraction(kept.run.own.filled)
                kept.run.resize(as_decimal(filled + Fraction(want.qty)))
                kept.run.name_by(want.order_id)
                kept.due = now
        self._forget(now)

    def _end(self, symbol: str, said: str) -> None:
        item = self.items.pop(symbol)
        if item.run is None:
            item.dropped = True  # so nothing waits for it
            return
        item.run.end(ExecutionSuperseded(said))
        if item.run.state is None:
            item.due = self.ground.clock()
            self.closing.append(item)
        else:
            self._keep(item)

    def _keep(self, item: Item) -> None:
        """Move the orders of a run that is over to those that count for the next ones. One without
        a result is taken as one of an earlier run, as after a restart."""
        assert item.run is not None  # noqa: S101 - only a run has orders
        self._collect(item)
        now = self.ground.clock()
        for one in item.run.own.orders:
            if one.state != "settled":
                one.earlier = one.earlier or one.since or now
            _dated(one, now)
            self.earlier.setdefault(item.want.symbol, []).append((item.want.side, one))

    def _collect(self, item: Item) -> None:
        if item.run is None:
            return
        named = {"client_order_id": item.run.started.parent_id}
        self.errors += [{**error, **named} for error in item.run.errors[item.told :]]
        item.told = len(item.run.errors)
        for one in item.run.own.orders:
            if one.handed and one.client_order_id not in item.counted:
                item.counted.add(one.client_order_id)
                self.sent.append(one.client_order_id)

    def _forget(self, now: datetime) -> None:
        """Drop the orders that no limit can count any more."""
        if (since := self._since(now)) is None:
            return
        for symbol, kept in self.earlier.items():
            self.earlier[symbol] = [
                (side, one)
                for side, one in kept
                if one.state != "settled"
                or max([one.sent_at, *(fill.at for fill in one.fills.values())]) >= since
            ]

    def _since(self, now: datetime) -> datetime | None:
        """From when on an earlier order can still count: the longer of the pace and the time that
        the volume share looks back, in trading time. ``None`` when that cannot be told."""
        try:
            profile = profile_choice.take(self.ground.settings, self.pick).profile
        except ExecutionError:
            return None
        share = profile.size.volume_share
        over = max(profile.timing.pace, timedelta(0) if share is None else share.over)
        pieces = look_back(profile.timing, now, over)
        return None if pieces is None else pieces[0][0]

    # -- the work --

    def _ordered(self) -> list[Item]:
        """The items, those that make a position smaller first."""
        return sorted(self.items.values(), key=lambda item: not item.want.reducing)

    def due(self, now: datetime) -> list[Step]:
        """The looks that are due."""
        return [
            functools.partial(self._look, item)
            for item in [*self._ordered(), *self.closing]
            if item.run is not None
            and item.run.state is None
            and (item.due is None or item.due <= now)
        ]

    def startable(self, tried: set[Item]) -> Step | None:
        """The start of the next run that may begin, or ``None``. After a stop or a Halt, and while
        a newer bar is there, nothing begins."""
        if self.stopped() or self.held() or self.ground.service.halted(self.account):
            return None
        for item in self._ordered():
            waiting = item.run is None and not item.dropped and item not in tried
            if waiting and all(one.ended for one in item.waits_for):
                tried.add(item)
                return functools.partial(self._start, item)
        return None

    def next_due(self) -> datetime | None:
        moments = [
            item.due
            for item in [*self.items.values(), *self.closing]
            if item.run is not None and item.run.state is None and item.due is not None
        ]
        return min(moments, default=None)

    def working(self) -> bool:
        """Whether a run has something left to do: it waits to begin, or it goes on."""
        return any(
            not item.dropped if item.run is None else item.run.state is None
            for item in [*self.items.values(), *self.closing]
        )

    def stop_all(self) -> None:
        """Nothing that has not begun begins any more, and every run is looked at now."""
        for item in [*self.items.values(), *self.closing]:
            item.due = None
            item.dropped = item.dropped or item.run is None

    def drop_stuck(self) -> None:
        """A run that waits for one which gave up without a result never begins."""
        for item in self.items.values():
            gave_up = any(
                one.run is not None and one.run.state is not None and one.run.own.outstanding
                for one in item.waits_for
            )
            if item.run is None and not item.dropped and gave_up:
                item.dropped = True
                said = "the result of the order that makes room for it is not known."
                self.rejected.append(item.want.rejected(UnknownOrderState(said)))

    async def _look(self, item: Item) -> None:
        assert item.run is not None  # noqa: S101 - only a run is looked at
        item.due = await item.run.look()
        self._collect(item)
        if item.run.state is not None and item in self.closing:
            self.closing.remove(item)
            self._keep(item)

    async def _start(self, item: Item) -> None:
        """Begin the run of ``item``: nothing is written before every check has passed, as for a
        run of ``vth exec``. What a rule refuses is a rejected row, anything else an error."""
        want, ground = item.want, self.ground
        try:
            ready = await ready_for(ground, self.account, want, self.pick)
            used = ground.service.send_journal(self.account).read()
            if any(key == want.order_id or key.startswith(f"{want.order_id}-") for key in used):
                said = f"orders of '{want.order_id}' were sent before: no bar is worked twice."
                raise ExecutionParentConflict(said)
        except VectorTradingError as error:
            item.dropped = True
            if isinstance(error, ExecutionError) and not isinstance(error, BROKEN):
                self.rejected.append(want.rejected(error))
            else:
                self.errors.append({**error_entry(error), "client_order_id": want.order_id})
            return
        assert ready.plan is not None  # noqa: S101 - ready_for raises without one
        now = ground.clock()
        item.waited = int((now - item.since).total_seconds())
        started = replace(ready.started, parent_id=want.order_id, price=want.price)
        rows = RunJournal(ground.journal(self.account), want.order_id)
        rows.write(
            "profile_plan",
            started.decided,
            **started.row(),
            by=self.by,
            session=self.session,
            waited_seconds=item.waited,
        )
        rows.write("profile_started", now)
        item.run = ProfileRun(
            ground.service,
            ground.source,
            ground.clock,
            rows,
            started,
            ready.plan,
            ready.algo,
            ready.work.constraints,
            stopped=self.stopped,
            bounds=_Bounds(self, item),
        )
        self.began.append(item)
        await self._look(item)

    # -- the orders --

    def _orders(self) -> Iterator[tuple[str, Side, OwnOrder]]:
        for item in [*self.items.values(), *self.closing]:
            if item.run is not None:
                for one in item.run.own.orders:
                    yield item.want.symbol, item.want.side, one
        for symbol, kept in self.earlier.items():
            for side, one in kept:
                yield symbol, side, one

    def others(self, item: Item) -> list[tuple[Side, OwnOrder]]:
        """The orders of the symbol of ``item`` that its run did not send."""
        own = set() if item.run is None else {id(one) for one in item.run.own.orders}
        return [
            (side, one)
            for symbol, side, one in self._orders()
            if symbol == item.want.symbol and id(one) not in own
        ]

    def open_ids(self) -> list[str]:
        """The orders without a final result."""
        return sorted(one.client_order_id for _, _, one in self._orders() if one.state != "settled")

    def take(self) -> tuple[list[Row], list[str]]:
        """The errors since the last take, and the orders that went out."""
        for item in [*self.items.values(), *self.closing]:
            self._collect(item)
        errors, sent = self.errors, self.sent
        self.errors, self.sent = [], []
        return errors, sent

    def rows(self) -> list[Row]:
        """What ``live status`` says of each run that works, or waits to begin."""
        now, held, found = self.ground.clock(), self.held(), []
        for item in self._ordered():
            run = item.run
            if item.dropped or (run is not None and run.state is not None):
                continue
            waits = "smaller_first" if run is None else run.waits
            if waits == "next_bar" and not held:
                waits = None
            waited = item.waited if run is not None else int((now - item.since).total_seconds())
            found.append(
                {
                    "symbol": item.want.symbol,
                    "side": item.want.side.value,
                    "qty": str(item.want.qty if run is None else run.qty),
                    "filled_qty": "0" if run is None else str(run.own.filled),
                    "latest_end": None if run is None else iso_z(run.plan.end),
                    "waits": waits,
                    "waited_seconds": waited,
                }
            )
        return found

    def order_rows(self) -> list[Row]:
        """The orders of the runs as the report of ``live run`` shows them."""
        return [
            {
                "client_order_id": one.client_order_id,
                "symbol": item.want.symbol,
                "side": item.want.side.value,
                "type": "LIMIT",
                "qty": str(one.qty),
                "limit_price": str(one.price),
                "status": one.status,
                "filled_qty": str(one.filled),
                "dry_run": False,
                "duplicate": False,
            }
            for item in self.began
            if item.run is not None
            for one in item.run.own.orders
            if one.handed
        ]

    # -- between the bars --

    async def stand_down(self, settled: Mapping[str, Mapping[str, Any]]) -> None:
        """Take back what is open and read every result (``LIV-R22``, ``EXP-R13``). ``settled`` are
        the words of the session journal on orders that had no answer."""
        for item in [*self.items.values(), *self.closing]:
            if item.run is not None:
                await item.run.stand_down()
        for symbol, item in list(self.items.items()):
            if item.run is not None and item.run.state is not None:
                del self.items[symbol]
                self._keep(item)
        for item in [one for one in self.closing if one.run and one.run.state is not None]:
            self.closing.remove(item)
            self._keep(item)
        self._take_word(settled)
        await self._read_earlier()

    def _take_word(self, settled: Mapping[str, Mapping[str, Any]]) -> None:
        """An order that was found not to be at the venue, or that a person settled, is final."""
        for _, _, one in self._orders():
            line = settled.get(one.client_order_id)
            if one.state != "settled" and line is not None and line["result"] != "at_venue":
                one.settle()

    async def _read_earlier(self) -> None:
        """Read what became of the orders of runs that are over; one that cannot be read keeps its
        whole rest."""
        left = [one for kept in self.earlier.values() for _, one in kept if one.state != "settled"]
        if not left:
            return
        reader = OwnOrders(self.ground.service, self.account)
        reader.orders, now = left, self.ground.clock()
        with contextlib.suppress(ConnectorError):
            await reader.read(now)
        for one in left:
            _dated(one, now)

    async def end_all(self, settled: Mapping[str, Mapping[str, Any]]) -> None:
        """Take back the open orders of every run, and end them (``EXP-R13``)."""
        await self.stand_down(settled)
        for symbol in list(self.items):
            self._end(symbol, _ENDED)

    async def recover(self, settled: Mapping[str, Mapping[str, Any]]) -> None:
        """Count the orders that an earlier process sent, and end its runs: no process goes on with
        them (``EXP-R5``, ``EXP-R6``)."""
        journal = self.ground.journal(self.account)
        past, now = past_runs(journal), self.ground.clock()
        since = self._since(now)
        for run in past:
            self.earlier.setdefault(run.symbol, []).extend(
                (run.side, one)
                for one in run.orders
                if one.handed
                and (since is None or one.state != "settled" or (one.earlier or now) >= since)
            )
        self._take_word(settled)
        await self._read_earlier()
        for _, _, one in self._orders():
            _dated(one, now)
        for run in past:
            if not run.ended:
                close_past(journal, run, now, ExecutionSuperseded.code)


def _dated(one: OwnOrder, now: datetime) -> None:
    """Give what is known filled of a final order, without a fill of its own, the latest time it can
    be from: it then counts for as long as a fill of that time does."""
    if one.state != "settled":
        return
    listed = sum((Fraction(fill.qty) for fill in one.fills.values()), Fraction(0))
    if (rest := Fraction(one.told) - listed) > 0:
        one.fills["told"] = Fill(at=one.earlier or now, qty=as_decimal(rest))
