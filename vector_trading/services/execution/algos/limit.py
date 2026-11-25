"""``limit``: one GTC slice at ``window.start`` and ``limit_price`` (Spec 35 section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from vector_trading.connectors.models import Constraints, OrderType, TimeInForce
from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION, HistoryPlanner
from vector_trading.services.execution.algos.common import (
    check_parent,
    one_slice,
    parse_options,
)
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.models import (
    Child,
    Decision,
    Finish,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    Wait,
)

__all__ = ["LimitAlgo"]


class LimitAlgo:
    """Rest the whole parent at one limit price; the runtime cancels it at ``window.end``."""

    name = "limit"
    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType({})
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        parse_options(self.name, self.options_schema, parent.options)
        check_parent(parent, constraints)
        one_slice(parent, self.name)
        if parent.limit_price is None:
            raise ExecutionParam(
                "algorithm 'limit' needs a limit price.",
                details={"field": "limit_price", "value": None},
            )

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        price = parent.limit_price
        assert price is not None  # noqa: S101 - validate() required it
        return (
            Slice(
                index=0,
                due_at=parent.window.start,
                qty=parent.qty,
                price_rule=PriceRule.LIMIT,
                price=price,
            ),
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        parent = state.parent
        if state.next_index >= 1:
            return Finish("plan-complete")
        if snapshot.at >= parent.window.end:
            return Finish("window-end")
        due = parent.window.start
        if snapshot.at < due:
            return Wait(due)
        price = parent.limit_price
        if price is None:  # pragma: no cover - validate() refused it
            return Finish("no-limit")
        return Send(
            Child(
                index=0,
                qty=parent.qty,
                price=price,
                order_type=OrderType.LIMIT,
                tif=TimeInForce.GTC,
            )
        )
