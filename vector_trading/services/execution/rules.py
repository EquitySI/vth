"""The hard rules of an execution profile (Spec 44 section 10): the largest order that may go
out now and the rule that sets it.

They are asked for every single order, whatever the algorithm answers, and nothing here can be
switched off by a file or a class. What is not known gets the strict answer: an order without a
known result counts with its whole rest, a fill without a time counts everywhere, and a quote that
nobody can date, a volume that is not known or an order whose value is not known allow nothing.

The module is pure: the caller hands over the time, the quote, the orders and the bars. A run hands
over its own orders, and a live session those of its earlier runs too.
"""

from __future__ import annotations

import bisect
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Final, Literal

from vector_trading.connectors.models import Constraints, OrderRequest, OrderType, Quote, Side
from vector_trading.connectors.valuation import QUOTE_MAX_AGE, touch_problem, trusted_price
from vector_trading.services.execution.models import History, _datetime, _decimal, _enum, _text
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.trading_clock import (
    Piece,
    Schedule,
    as_decimal,
    look_back,
    times,
)
from vector_trading.services.live_cut import cut_qty

__all__ = [
    "Allowed",
    "Fill",
    "HardRule",
    "Work",
    "WorkOrder",
    "largest",
    "smallest_order",
    "usable_quote",
    "value_price",
]

#: A hard rule by the name of its field in the file. ``order`` is the order itself, and ``venue``
#: the largest order that the venue takes.
HardRule = Literal[
    "timing.hours",
    "timing.pauses",
    "timing.latest_end",
    "data.max_quote_age",
    "order",
    "size.largest_slice",
    "size.volume_share",
    "venue",
]
#: ``unknown``: it was sent and nobody knows what became of it. ``settled``: its final state was
#: read.
OrderState = Literal["open", "unknown", "settled"]

_NONE: Final = Decimal(0)
_MINUTE: Final = timedelta(minutes=1)


# ---------------------------------------------------------------------- what the caller hands over


@dataclass(frozen=True)
class Fill:
    """A part of an order that was filled, and when."""

    at: datetime
    qty: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", _datetime("fill.at", self.at))
        _amount("fill.qty", self.qty)


@dataclass(frozen=True)
class WorkOrder:
    """One order that was sent, or that may have been.

    ``value_price`` is the price that valued it when it went out (:func:`value_price`), ``None``
    when that is not known. ``filled`` is all that is known to be filled; the part of it that
    ``fills`` does not list has no known time.
    """

    client_order_id: str
    sent_at: datetime
    qty: Decimal
    price: Decimal
    value_price: Decimal | None
    state: OrderState
    filled: Decimal = _NONE
    fills: tuple[Fill, ...] = ()
    cross: bool = False

    def __post_init__(self) -> None:
        _text("client_order_id", self.client_order_id)
        object.__setattr__(self, "sent_at", _datetime("sent_at", self.sent_at))
        _amount("qty", self.qty)
        _amount("filled", self.filled)
        _decimal("price", self.price)
        _decimal("value_price", self.value_price, optional=True)
        if self.state not in ("open", "unknown", "settled"):
            raise ValueError(f"state must be open, unknown or settled, got {self.state!r}.")

    @property
    def done(self) -> Fraction:
        """All that is filled."""
        return max(Fraction(self.filled), _sum(fill.qty for fill in self.fills))

    @property
    def rest(self) -> Fraction:
        """What may still be filled: all that is left until the final state is read."""
        return (
            Fraction(0)
            if self.state == "settled"
            else max(Fraction(0), Fraction(self.qty) - self.done)
        )

    def counts_since(self, since: datetime | None) -> Fraction:
        """What the order takes of a limit that began at ``since``: what was filled from then on or
        at a time that is not known, and all that may still be filled."""
        before = _sum(fill.qty for fill in self.fills if since is not None and fill.at < since)
        return self.done - before + self.rest


@dataclass(frozen=True)
class Work:
    """What is known at ``at`` about one order that a profile works.

    ``earlier`` are the orders of earlier runs that count for the largest slice and for the volume,
    never for the order. ``bars`` are the 1-minute bars of the symbol, and they are complete from
    ``bars_since`` on: a minute after it without a bar had no volume. With ``None`` no volume is
    known.
    """

    at: datetime
    side: Side
    qty: Decimal
    limit_price: Decimal | None
    constraints: Constraints
    quote: Quote | None
    orders: tuple[WorkOrder, ...] = ()
    earlier: tuple[WorkOrder, ...] = ()
    bars: History = ()
    bars_since: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", _datetime("at", self.at))
        object.__setattr__(self, "side", _enum(Side, "side", self.side))
        _amount("qty", self.qty)
        _decimal("limit_price", self.limit_price, optional=True)
        if self.constraints.step_size <= 0 or self.constraints.tick_size <= 0:
            raise ValueError(f"{self.constraints.symbol}: step_size and tick_size must be > 0.")
        _datetime("bars_since", self.bars_since, optional=True)


def _amount(name: str, value: Decimal) -> None:
    _decimal(name, value)
    if value < 0:
        raise ValueError(f"{name} must be >= 0, got {value}.")


def _sum(amounts: Iterable[Decimal | Fraction]) -> Fraction:
    """Exactly: a sum of ``Decimal`` would round to the digits of the context."""
    return sum((Fraction(amount) for amount in amounts), Fraction(0))


# ---------------------------------------------------------------------- the rules


@dataclass(frozen=True)
class Allowed:
    """The largest order that may go out now, 0 for none, and the rule that sets it."""

    qty: Decimal
    rule: HardRule


def usable_quote(profile: ExecutionProfile, work: Work) -> Quote | None:
    """The quote when an order may go out on it: ``EXP-R9``. It is at most ``max_quote_age`` old,
    and never one that the service would refuse."""
    age = min(profile.max_quote_age, QUOTE_MAX_AGE)
    symbol = work.constraints.symbol
    problem = touch_problem(work.quote, symbol=symbol, now=work.at, max_age=age)
    return work.quote if problem is None else None


def value_price(side: Side, symbol: str, price: Decimal, quote: Quote | None) -> Decimal:
    """The price that values an order at ``price``: the trusted price of the caps, which is the
    limit of a BUY and the larger of limit and bid of a SELL."""
    request = OrderRequest("value", symbol, side, OrderType.LIMIT, Decimal(1), price)
    trusted = trusted_price(request, quote, None)
    return price if trusted is None else trusted[0]


def smallest_order(constraints: Constraints, price: Decimal) -> Decimal:
    """The smallest order that the venue takes at ``price``, in whole steps."""
    step = Fraction(constraints.step_size)
    steps = max(1, -(-Fraction(constraints.min_qty) // step))
    if constraints.min_notional > 0:
        steps = max(steps, -(-Fraction(constraints.min_notional) // (step * Fraction(price))))
    return times(constraints.step_size, steps)


def largest(profile: ExecutionProfile, plan: Schedule, work: Work, price: Decimal) -> Allowed:
    """The largest order at ``price`` that may go out now, by every hard rule of the profile, in
    whole steps. It is 0 when what is left is below the smallest order of the venue."""
    closed = plan.closed(work.at)
    if closed is not None:
        return Allowed(_NONE, closed)
    quote = usable_quote(profile, work)
    if quote is None:
        return Allowed(_NONE, "data.max_quote_age")
    step = work.constraints.step_size
    rooms: list[tuple[Fraction, HardRule]] = [
        (_order_room(work), "order"),
        (_slice_room(profile, plan, work), "size.largest_slice"),
        (_value_room(profile, plan, work, price, quote), "size.largest_slice"),
        (_volume_room(profile, work), "size.volume_share"),
        (Fraction(work.constraints.max_qty) or _ENDLESS, "venue"),
    ]
    steps, rule = min(((room // Fraction(step), rule) for room, rule in rooms), key=_steps)
    qty = times(step, max(0, steps))
    return Allowed(qty if qty >= smallest_order(work.constraints, price) else _NONE, rule)


def _steps(room: tuple[int, HardRule]) -> int:
    """Whole steps are compared, and of two rules that give the same the first one is named."""
    return room[0]


#: More than any order, for a rule that the file does not set.
_ENDLESS: Final = Fraction(10**100)


def _order_room(work: Work) -> Fraction:
    """``EXP-R4``: filled, open, unknown and the new order are never more than the order."""
    return Fraction(work.qty) - _sum(order.done + order.rest for order in work.orders)


def _in_interval(
    profile: ExecutionProfile, plan: Schedule, work: Work
) -> list[tuple[WorkOrder, Fraction]]:
    """What each order takes of the largest slice now. The orders of this run count from the start
    of the interval. Those of earlier runs, whose intervals began elsewhere, count for one whole
    pace, so a new run opens no new room."""
    since = plan.interval(work.at)[0]
    counted = [(order, order.counts_since(since)) for order in work.orders]
    if work.earlier:
        before = look_back(profile.timing, work.at, plan.pace)
        since_before = before[0][0] if before else None
        counted += [(order, order.counts_since(since_before)) for order in work.earlier]
    return counted


def _slice_room(profile: ExecutionProfile, plan: Schedule, work: Work) -> Fraction:
    """``EXP-R5`` by share: all orders of one interval are at most the largest slice."""
    used = _sum(taken for _, taken in _in_interval(profile, plan, work))
    return Fraction(profile.size.share_of_order) * Fraction(work.qty) - used


def _value_room(
    profile: ExecutionProfile, plan: Schedule, work: Work, price: Decimal, quote: Quote
) -> Fraction:
    """``EXP-R5`` by value: each order at the price that valued it when it went out."""
    cap = profile.size.value
    if cap is None:
        return _ENDLESS
    left = Fraction(cap)
    for order, taken in _in_interval(profile, plan, work):
        if taken and order.value_price is None:
            return Fraction(0)
        left -= taken * Fraction(order.value_price or 0)
    if left <= 0:
        return Fraction(0)
    trusted = value_price(work.side, work.constraints.symbol, price, quote)
    try:
        return Fraction(cut_qty(as_decimal(left), trusted, work.constraints.step_size))
    except ArithmeticError:  # no exact answer
        return Fraction(0)


def _volume_room(profile: ExecutionProfile, work: Work) -> Fraction:
    """``EXP-R6``: the share of the volume of the last ``over`` of trading time, less what the run
    filled in it and all that may still be filled."""
    rule = profile.size.volume_share
    if rule is None:
        return _ENDLESS
    if work.bars_since is None:
        return Fraction(0)
    pieces = look_back(profile.timing, work.at, rule.over, work.bars_since)
    if pieces is None:
        return Fraction(0)
    since = pieces[0][0]
    used = _sum(order.counts_since(since) for order in work.orders + work.earlier)
    return Fraction(rule.share) * _volume(work.bars, pieces) - used


def _volume(bars: History, pieces: tuple[Piece, ...]) -> Fraction:
    """The volume of the closed 1-minute bars that lie whole inside ``pieces``. A minute without a
    bar counts 0, and one that is there twice counts with the smaller volume."""
    starts = [start for start, _ in pieces]
    volumes: dict[datetime, Decimal] = {}
    for end, _, volume in bars:
        index = bisect.bisect_right(starts, end - _MINUTE) - 1
        if index >= 0 and end <= pieces[index][1]:
            volumes[end] = min(volume, volumes.get(end, volume))
    return _sum(volumes.values())
