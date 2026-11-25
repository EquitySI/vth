"""``twap``: the interval grid, equal slices, remainder last (Spec 35 section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from vector_trading.connectors.models import Constraints
from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION, HistoryPlanner
from vector_trading.services.execution.algos.common import (
    check_parent,
    grid,
    parse_options,
    resolve_standard,
    standard_slices,
)
from vector_trading.services.execution.models import (
    Decision,
    Finish,
    ParentOrder,
    ParentState,
    PriceRule,
    Slice,
    Snapshot,
    Wait,
)
from vector_trading.services.execution.plan import floor_to_step

__all__ = ["TwapAlgo"]


class TwapAlgo:
    """``n = floor(span / interval)`` slices, ``floor_to_step(qty / n)`` each, remainder last."""

    name = "twap"
    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType({})
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        parse_options(self.name, self.options_schema, parent.options)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        if parent.limit_price is not None:
            rule = PriceRule.LIMIT
            price = parent.limit_price
        else:
            rule = PriceRule.MARKET
            price = None
        return standard_slices(parent, constraints, algo=self.name, price_rule=rule, price=price)

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        parent = state.parent
        interval = parent.window.require_interval(self.name)
        n = int((parent.window.end - parent.window.start) // interval)
        index = state.next_index
        if index >= n:
            return Finish("plan-complete")
        if snapshot.at >= parent.window.end:
            return Finish("window-end")
        due = parent.window.start + interval * index
        if snapshot.at < due:
            return Wait(due)
        step = snapshot.constraints.step_size
        planned = floor_to_step(parent.qty / Decimal(n), step)
        qty = parent.qty - planned * (n - 1) if index == n - 1 else planned
        if parent.limit_price is not None:
            rule = PriceRule.LIMIT
            price = parent.limit_price
        else:
            rule = PriceRule.MARKET
            price = None
        slice_ = Slice(index=index, due_at=due, qty=qty, price_rule=rule, price=price)
        return resolve_standard(parent, slice_, snapshot, planned_count=n)
