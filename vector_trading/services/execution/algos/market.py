"""``market``: one slice at ``window.start``, ``MARKET/DAY`` (Spec 35 section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from vector_trading.connectors.models import Constraints
from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION, HistoryPlanner
from vector_trading.services.execution.algos.common import (
    check_parent,
    one_slice,
    parse_options,
    resolve_standard,
)
from vector_trading.services.execution.errors import ExecutionParam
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

__all__ = ["MarketAlgo"]


class MarketAlgo:
    """Buy or sell the whole parent now; a parent limit price is a parameter error."""

    name = "market"
    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType({})
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        parse_options(self.name, self.options_schema, parent.options)
        check_parent(parent, constraints)
        one_slice(parent, self.name)
        if parent.limit_price is not None:
            raise ExecutionParam(
                "algorithm 'market' does not take --limit-price; use 'limit' to rest at a price.",
                details={"field": "limit_price", "value": str(parent.limit_price)},
            )

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        return (
            Slice(
                index=0,
                due_at=parent.window.start,
                qty=parent.qty,
                price_rule=PriceRule.MARKET,
                price=None,
            ),
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        if state.next_index >= 1:
            return Finish("plan-complete")
        if snapshot.at >= state.parent.window.end:
            return Finish("window-end")
        due = state.parent.window.start
        if snapshot.at < due:
            return Wait(due)
        slice_ = Slice(
            index=0,
            due_at=due,
            qty=state.parent.qty,
            price_rule=PriceRule.MARKET,
            price=None,
        )
        return resolve_standard(state.parent, slice_, snapshot, planned_count=1)
