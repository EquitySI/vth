"""A good external algorithm: two MARKET halves at the window start and its midpoint."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_DOWN
from typing import Any

from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Child,
    Decision,
    Finish,
    OrderType,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    TimeInForce,
    Wait,
)


class HalvesAlgo:
    """Two MARKET/DAY slices; the remainder of the step rides the second one."""

    name = "xp-halves"
    version = "1.0.0"
    options_schema: Mapping[str, str] = {}
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history = None

    def validate(self, parent: ParentOrder, constraints: Any) -> None:
        del parent, constraints

    def plan(self, parent: ParentOrder, constraints: Any) -> tuple[Slice, ...]:
        step = constraints.step_size
        first = (parent.qty / 2 / step).to_integral_value(rounding=ROUND_DOWN) * step
        middle = parent.window.start + (parent.window.end - parent.window.start) / 2
        return (
            Slice(0, parent.window.start, first, PriceRule.MARKET, None),
            Slice(1, middle, parent.qty - first, PriceRule.MARKET, None),
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        slices = self.plan(state.parent, snapshot.constraints)
        if state.next_index >= len(slices):
            return Finish("plan-complete")
        due = slices[state.next_index]
        if snapshot.at < due.due_at:
            return Wait(due.due_at)
        return Send(Child(due.index, due.qty, None, OrderType.MARKET, TimeInForce.DAY))


ALGORITHM = HalvesAlgo()


def algorithms() -> list[HalvesAlgo]:
    """The zero-argument callable shape of the entry point."""
    return [ALGORITHM]
