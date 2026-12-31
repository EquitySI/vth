"""Breaks PKG-EXE-R4: what it waits for depends on the process."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Protocol

from vector_trading.services.execution import (
    Child,
    Decision,
    ExecutionParam,
    Finish,
    OrderType,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    Step,
    StepView,
    TimeInForce,
    Wait,
    follow,
)

__all__ = ["StepsNotPure"]


class _Constraints(Protocol):
    @property
    def step_size(self) -> Decimal: ...


class StepsNotPure:
    """A first part at the start of the window, the rest at its middle, both at the market."""

    name = "fixture-steps-not-pure"
    version = "0.1.0"
    options_schema: Mapping[str, str] = MappingProxyType({})
    contract_revision = 2
    plan_with_history = None

    def validate(self, parent: ParentOrder, constraints: _Constraints) -> None:
        if parent.qty % constraints.step_size:
            raise ExecutionParam("qty is not on step_size", details={"field": "qty"})
        if parent.limit_price is not None or parent.qty < 2 * constraints.step_size:
            raise ExecutionParam("two market orders of a step or more", details={"field": "qty"})

    def plan(self, parent: ParentOrder, constraints: _Constraints) -> tuple[Slice, ...]:
        window, first = parent.window, self._first(parent, constraints)
        middle = window.start + (window.end - window.start) / 2
        return (
            Slice(0, window.start, first, PriceRule.MARKET, None),
            Slice(1, middle, parent.qty - first, PriceRule.MARKET, None),
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        slices, index = self.plan(state.parent, snapshot.constraints), state.next_index
        if index >= len(slices):
            return Finish("plan-complete")
        if snapshot.at < slices[index].due_at:
            return Wait(slices[index].due_at)
        child = Child(index, slices[index].qty, None, OrderType.MARKET, TimeInForce.DAY)
        return Send(child)

    def next_step(self, view: StepView) -> Step:
        step = follow(view)
        if isinstance(step, Wait) and hash(view.at.isoformat()) % 2:
            return Wait(min(step.until, view.at + timedelta(seconds=1)))
        return step

    def _first(self, parent: ParentOrder, constraints: _Constraints) -> Decimal:
        step = constraints.step_size
        return parent.qty / 2 // step * step
