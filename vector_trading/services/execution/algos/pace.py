"""The whole answer of an algorithm that follows a pace (Spec 44 section 11).

The pace follows the real position, never the clock alone: what is missing is what is due less what
is filled, open or unknown. An algorithm hands over its curve, or nothing for an even pace::

    def next_step(self, view: StepView) -> Step:
        return follow(view)
"""

from __future__ import annotations

import bisect
import itertools
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Final

from vector_trading.services.execution.models import Finish, Wait
from vector_trading.services.execution.step_check import OpenOrder, Place, Step, StepView, TakeBack
from vector_trading.services.execution.trading_clock import due_qty, times

__all__ = ["follow"]

_SECOND: Final = timedelta(seconds=1)


def follow(view: StepView, curve: Sequence[int | Decimal] | None = None) -> Step:
    """The step of now for an even pace, or for ``curve``: the weight of each of the
    ``view.slices`` slices, never below 0 and together above 0.

    While an own order is open or its result is not known, nothing new goes out. The order of now is
    what is missing, at most what may go out. It crosses when the run is behind by
    ``cross_when_behind`` slices or more, for the last order, and always with ``first: cross``;
    else it rests at the best price of the own side for ``rest_for``. When the limit of the order
    forbids to cross, a profile that rests goes on resting and one that only crosses waits.
    """
    parts = _parts(view, curve)
    if view.orders:
        return _with_open_order(view, view.orders[0])
    if view.unknown > 0:
        return Wait(min(view.at + _SECOND, view.wait_limit))
    smallest = view.smallest
    left = Fraction(view.qty) - Fraction(view.filled)
    if left <= 0 or (smallest is not None and left < smallest):
        return Finish(
            "the order is filled" if left <= 0 else "the rest is below the smallest order"
        )
    missing = Fraction(_due(view, parts, view.slice)) - Fraction(view.filled)
    price = view.cross_price if _crosses(view, parts) else None
    cross = price is not None
    if price is None and view.may_rest and view.price.rest_for is not None:
        price = view.passive_price
    if price is None or smallest is None or missing < smallest or view.may_place <= 0:
        return Wait(view.next_at)
    step = view.constraints.step_size
    qty = min(view.may_place, times(step, missing // Fraction(step)))
    return Place(qty, price, cross=cross)


def _with_open_order(view: StepView, order: OpenOrder) -> Step:
    """Take the order back when its time is over or the last order can cross now, else wait."""
    rest = view.price.rest_for
    if order.cross or rest is None or order.age >= rest or not view.may_rest:
        return TakeBack(order.client_order_id)
    if view.last and view.cross_price is not None:
        return TakeBack(order.client_order_id)
    return Wait(min(view.next_at, view.at + (rest - order.age)))


def _parts(view: StepView, curve: Sequence[int | Decimal] | None) -> list[Fraction]:
    """The weight of the slices up to each one."""
    if curve is None:
        return [Fraction(slice_) for slice_ in range(1, view.slices + 1)]
    if any(type(weight) not in (int, Decimal) for weight in curve):
        raise TypeError("a curve holds whole numbers and Decimals only")
    parts = list(itertools.accumulate(Fraction(weight) for weight in curve))
    if len(parts) != view.slices or min(curve) < 0 or parts[-1] <= 0:
        raise ValueError(f"a curve holds {view.slices} weights, none below 0 and one above 0")
    return parts


def _due(view: StepView, parts: list[Fraction], slice_: int) -> Decimal:
    return due_qty(view.qty, parts[slice_ - 1], parts[-1], view.constraints.step_size)


def _crosses(view: StepView, parts: list[Fraction]) -> bool:
    if view.price.first == "cross" or view.last:
        return True
    most = view.price.cross_when_behind
    return most is not None and _behind(view, parts) >= most


def _behind(view: StepView, parts: list[Fraction]) -> int:
    """How many slices are over and not filled."""
    past = range(1, view.past + 1)
    return view.past - bisect.bisect_right(past, view.filled, key=lambda k: _due(view, parts, k))
