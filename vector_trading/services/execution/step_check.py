"""One step of a run by an execution profile (Spec 44 section 11): the names only."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.rules import Work
from vector_trading.services.execution.trading_clock import Schedule, due_qty

__all__ = ["Place", "StepView", "view_of"]


@dataclass(frozen=True)
class Place:
    qty: Decimal
    price: Decimal
    cross: bool


@dataclass(frozen=True)
class StepView:
    slice: int
    slices: int
    due: Decimal
    filled: Decimal
    may_place: Decimal
    ask: Decimal


def view_of(profile: ExecutionProfile, plan: Schedule, work: Work) -> StepView:
    assert work.quote is not None  # noqa: S101
    now = plan.slice_at(work.at)
    return StepView(
        slice=now,
        slices=plan.slices,
        due=due_qty(work.qty, now, plan.slices, work.constraints.step_size),
        filled=sum((item.filled for item in work.orders), Decimal(0)),
        may_place=work.qty,
        ask=work.quote.ask,
    )
