"""One step of a run by an execution profile: what the algorithm sees, what it may answer, and the
check of the answer (Spec 44 section 11).

:func:`ask` is the one way to a step. It shows the algorithm a :class:`StepView`, takes its answer
and asks the hard rules again for the order that it gives. An algorithm that raises, answers
something else or asks for more than may go out has given no step: the answer is a
:class:`RefusedStep` with a name, never an exception. The module is pure.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import TYPE_CHECKING, Any, Final, Literal, TypeVar

from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution.models import (
    Finish,
    Wait,
    _decimal,
    _text,
)
from vector_trading.services.execution.profiles.model import ExecutionProfile, Price
from vector_trading.services.execution.rules import (
    Allowed,
    HardRule,
    Work,
    WorkOrder,
    largest,
    smallest_order,
    usable_quote,
)
from vector_trading.services.execution.trading_clock import Schedule, as_decimal, due_qty, times

if TYPE_CHECKING:
    from vector_trading.services.execution.algos.base import SteppingAlgo

__all__ = [
    "OpenOrder",
    "Place",
    "RefusedStep",
    "Step",
    "StepView",
    "TakeBack",
    "ask",
    "check_step",
    "view_of",
]

_T = TypeVar("_T")
_SECOND: Final = timedelta(seconds=1)
_MINUTE: Final = timedelta(minutes=1)


# ---------------------------------------------------------------------- the answer


@dataclass(frozen=True)
class Place:
    """Send one LIMIT order. With ``cross`` it takes what it can at once and does not rest."""

    qty: Decimal
    price: Decimal
    cross: bool

    def __post_init__(self) -> None:
        _decimal("place.qty", self.qty)
        _decimal("place.price", self.price)
        if type(self.cross) is not bool:
            raise TypeError(f"place.cross must be bool, got {type(self.cross).__name__}.")


@dataclass(frozen=True)
class TakeBack:
    """Take back one own open order. Its final state is read before the next look."""

    client_order_id: str

    def __post_init__(self) -> None:
        _text("take_back.client_order_id", self.client_order_id)


#: The closed union of the answers: exactly one of the four.
Step = Place | TakeBack | Wait | Finish

Reason = Literal[
    "raised",
    "answer",
    "quantity",
    "price",
    "largest",
    "rests-too-late",
    "not-open",
    "wait",
    "finish",
]


@dataclass(frozen=True)
class RefusedStep:
    """An answer that is no legal step: why, in a word and in a sentence. ``rule`` is the hard rule
    that the order breaks."""

    reason: Reason
    message: str
    rule: HardRule | None = None


# ---------------------------------------------------------------------- what the algorithm sees


@dataclass(frozen=True)
class OpenOrder:
    """An own order that is open, and for how long."""

    client_order_id: str
    qty: Decimal
    filled: Decimal
    price: Decimal
    cross: bool
    sent_at: datetime
    age: timedelta


@dataclass(frozen=True)
class StepView:
    """All that ``next_step`` may know. No connector, account or clock is in it.

    ``quote`` is ``None`` when no order may go out on it. ``slice`` is the slice of now, from 1 to
    ``slices``, ``past`` how many are over, and ``due`` what an even pace has sent by now.
    ``may_place`` is the largest quantity that may go out now at the touch, within the limit of the
    order, and ``rule`` the hard rule that sets it. ``smallest`` is the smallest order of the venue
    there, ``None`` while no price is known and the venue asks for a value.
    """

    at: datetime
    #: The trading time since the start.
    elapsed: timedelta
    side: Side
    qty: Decimal
    limit_price: Decimal | None
    constraints: Constraints
    quote: Quote | None
    filled: Decimal
    open: Decimal
    unknown: Decimal
    orders: tuple[OpenOrder, ...]
    slice: int
    slices: int
    past: int
    due: Decimal
    may_place: Decimal
    rule: HardRule
    smallest: Decimal | None
    #: How the profile wants to be priced, and whether the time of the last order is reached.
    price: Price
    last: bool
    #: Whether an order may rest: not in the last second before the hours end, a pause or the end.
    may_rest: bool
    #: When there is something new to look at while nothing is open, and the latest moment that a
    #: step may wait for.
    next_at: datetime
    wait_limit: datetime
    #: The options of the profile, a decimal as its text, as ``ParentOrder.options`` has them.
    options: Mapping[str, Any]

    @property
    def passive_price(self) -> Decimal | None:
        """The best price of the own side, never worse than the limit of the order."""
        return _passive(self.side, self.limit_price, self.constraints, self.quote)

    @property
    def cross_price(self) -> Decimal | None:
        """The best price of the other side, or ``None`` when the limit of the order forbids it."""
        return _cross(self.side, self.limit_price, self.constraints, self.quote)


def _on_tick(price: Decimal, tick: Decimal, *, up: bool) -> Decimal:
    ticks = Fraction(price) / Fraction(tick)
    return times(tick, -(-ticks // 1) if up else ticks // 1)


def _worse(side: Side, price: Decimal, limit: Decimal | None) -> bool:
    """Whether ``price`` is worse than the limit of the order."""
    if limit is None:
        return False
    return price > limit if side is Side.BUY else price < limit


def _passive(
    side: Side, limit: Decimal | None, constraints: Constraints, quote: Quote | None
) -> Decimal | None:
    if quote is None:
        return None
    best = quote.bid if side is Side.BUY else quote.ask
    if limit is not None and _worse(side, best, limit):
        best = limit
    price = _on_tick(best, constraints.tick_size, up=side is Side.SELL)
    return price if price > 0 else None


def _cross(
    side: Side, limit: Decimal | None, constraints: Constraints, quote: Quote | None
) -> Decimal | None:
    if quote is None:
        return None
    best = quote.ask if side is Side.BUY else quote.bid
    price = _on_tick(best, constraints.tick_size, up=side is Side.BUY)
    return None if price <= 0 or _worse(side, price, limit) else price


def view_of(profile: ExecutionProfile, plan: Schedule, work: Work) -> StepView:
    """What the algorithm sees at ``work.at``."""
    quote = usable_quote(profile, work)
    allowed, smallest = _at_the_touch(profile, plan, work, quote)
    elapsed, slice_ = plan.elapsed(work.at), plan.slice_at(work.at)
    kept = [order for order in work.orders if order.state == "open"]
    lost = [order for order in work.orders if order.state == "unknown"]
    return StepView(
        at=work.at,
        elapsed=elapsed,
        side=work.side,
        qty=work.qty,
        limit_price=work.limit_price,
        constraints=work.constraints,
        quote=quote,
        filled=_total(order.done for order in work.orders),
        open=_total(order.rest for order in kept),
        unknown=_total(order.rest for order in lost),
        orders=tuple(_open(order, work.at) for order in kept),
        slice=slice_,
        slices=plan.slices,
        past=min(plan.slices, elapsed // plan.pace),
        due=due_qty(work.qty, slice_, plan.slices, work.constraints.step_size),
        may_place=allowed.qty,
        rule=allowed.rule,
        smallest=smallest,
        price=profile.price,
        last=plan.last_order_at is not None and work.at >= plan.last_order_at,
        may_rest=not _may_not_rest(plan, work.at),
        next_at=_next_at(plan, work.at, allowed),
        wait_limit=plan.wait_limit(work.at),
        options={
            name: str(value) if isinstance(value, Decimal) else value
            for name, value in profile.algorithm.options.items()
        },
    )


def _at_the_touch(
    profile: ExecutionProfile, plan: Schedule, work: Work, quote: Quote | None
) -> tuple[Allowed, Decimal | None]:
    """The largest and the smallest order at the prices of the profile, the stricter of the two."""
    of = (work.side, work.limit_price, work.constraints, quote)
    prices = {price for price in (_passive(*of), _cross(*of)) if price is not None}
    if not prices:
        needs_price = work.constraints.min_notional > 0
        smallest = None if needs_price else smallest_order(work.constraints, Decimal(1))
        return largest(profile, plan, work, Decimal(1)), smallest
    return (
        min((largest(profile, plan, work, price) for price in prices), key=lambda one: one.qty),
        max(smallest_order(work.constraints, price) for price in prices),
    )


def _total(amounts: Any) -> Decimal:
    return as_decimal(sum(amounts, Fraction(0)))


def _open(order: WorkOrder, at: datetime) -> OpenOrder:
    return OpenOrder(
        order.client_order_id,
        order.qty,
        as_decimal(order.done),
        order.price,
        order.cross,
        order.sent_at,
        at - order.sent_at,
    )


def _next_at(plan: Schedule, at: datetime, allowed: Allowed) -> datetime:
    """When something new may go out: the opening, the next quote, bar or slice."""
    opens = plan.opens(at)
    if opens is None:
        return plan.end
    if opens > at:
        return opens
    soon = plan.interval(at)[1]
    if allowed.qty == 0 and allowed.rule == "data.max_quote_age":
        soon = at + _SECOND
    elif allowed.qty == 0 and allowed.rule == "size.volume_share":
        soon = min(soon, at.replace(second=0, microsecond=0) + _MINUTE)
    if plan.last_order_at is not None and at < plan.last_order_at:
        soon = min(soon, plan.last_order_at)
    # Nothing rests in the last second of an open time, so the next opening is news as well.
    reopens = plan.opens(plan.closes(at)) or plan.end
    return min(soon, plan.wait_limit(at), reopens)


# ---------------------------------------------------------------------- the check


def ask(
    algo: SteppingAlgo, profile: ExecutionProfile, plan: Schedule, work: Work
) -> Step | RefusedStep:
    """The step of now. Two answers are never the algorithm's: an own order that may not rest any
    longer is taken back, and at the latest end the run is over."""
    kept = next((order for order in work.orders if order.state == "open"), None)
    if kept is not None and _may_not_rest(plan, work.at):
        return TakeBack(kept.client_order_id)
    if work.at >= plan.end:
        return Finish("timing.latest_end")
    view = view_of(profile, plan, work)
    try:
        answer = algo.next_step(view)
    except (Exception, SystemExit, GeneratorExit) as error:
        return RefusedStep("raised", f"next_step raised {type(error).__name__}.")
    return check_step(profile, plan, work, answer)


def _may_not_rest(plan: Schedule, at: datetime) -> bool:
    return plan.closed(at) is not None or at >= plan.take_back_at(at)


def check_step(
    profile: ExecutionProfile, plan: Schedule, work: Work, answer: object
) -> Step | RefusedStep:
    """``answer`` when it is a legal step now, built again from its own values, else why not."""
    try:
        step = _built_again(answer)
    except (AttributeError, TypeError, ValueError, ArithmeticError) as error:
        return RefusedStep("answer", f"next_step gave no whole {type(answer).__name__}: {error}")
    if isinstance(step, Place):
        return _check_place(profile, plan, work, step)
    if isinstance(step, TakeBack):
        return _check_take_back(work, step)
    if isinstance(step, Wait):
        return _check_wait(plan, work, step)
    if isinstance(step, Finish):
        return _check_finish(profile, plan, work, step)
    said = f"next_step gave {type(answer).__name__}, not Place, TakeBack, Wait or Finish."
    return RefusedStep("answer", said)


def _built_again(answer: Any) -> Step | None:
    """The same step from plain values only, so nothing of the algorithm runs from here on."""
    if type(answer) is Place:
        return Place(_only(Decimal, answer.qty), _only(Decimal, answer.price), answer.cross)
    if type(answer) is TakeBack:
        return TakeBack(_only(str, answer.client_order_id))
    if type(answer) is Wait:
        return Wait(_only(datetime, answer.until))
    if type(answer) is Finish:
        return Finish(_only(str, answer.reason))
    return None


def _only(kind: type[_T], value: object) -> _T:
    if type(value) is not kind:
        raise TypeError(f"{kind.__name__} is needed, not {type(value).__name__}")
    return value


def _check_place(
    profile: ExecutionProfile, plan: Schedule, work: Work, step: Place
) -> Place | RefusedStep:
    rules, qty, price = work.constraints, step.qty, step.price
    if price <= 0 or Fraction(price) % Fraction(rules.tick_size):
        return RefusedStep("price", f"the price {price} is not on the tick {rules.tick_size}.")
    if _worse(work.side, price, work.limit_price):
        said = f"the price {price} is worse than the limit {work.limit_price} of the order."
        return RefusedStep("price", said)
    if qty <= 0 or Fraction(qty) % Fraction(rules.step_size):
        said = f"the quantity {qty} is no whole number of steps of {rules.step_size}."
        return RefusedStep("quantity", said)
    smallest = smallest_order(rules, price)
    if qty < smallest:
        said = f"the quantity {qty} is below the smallest order {smallest} of the venue."
        return RefusedStep("quantity", said)
    allowed = largest(profile, plan, work, price)
    if qty > allowed.qty:
        said = f"{qty} is more than the {allowed.qty} that '{allowed.rule}' lets go out now."
        return RefusedStep("largest", said, allowed.rule)
    if not step.cross and _may_not_rest(plan, work.at):
        said = "no order may rest now: own orders are taken back before the hours, a pause or the "
        return RefusedStep("rests-too-late", said + "latest end.")
    return step


def _check_take_back(work: Work, step: TakeBack) -> TakeBack | RefusedStep:
    for order in work.orders:
        if order.client_order_id == step.client_order_id and order.state == "open":
            return step
    said = f"'{step.client_order_id}' is no open order of this run."
    return RefusedStep("not-open", said)


def _check_wait(plan: Schedule, work: Work, step: Wait) -> Wait | RefusedStep:
    limit = plan.wait_limit(work.at)
    if work.at < step.until <= limit:
        return step
    said = f"a step waits for a time after {work.at} and not after {limit}, not {step.until}."
    return RefusedStep("wait", said)


def _check_finish(
    profile: ExecutionProfile, plan: Schedule, work: Work, step: Finish
) -> Finish | RefusedStep:
    view = view_of(profile, plan, work)
    if view.open or view.unknown:
        return RefusedStep("finish", "an order is open or its result is not known.")
    left = Fraction(view.qty) - Fraction(view.filled)
    if left > 0 and (view.smallest is None or left >= view.smallest):
        said = f"{as_decimal(left)} of the order is not filled and can still go out."
        return RefusedStep("finish", said)
    return step
