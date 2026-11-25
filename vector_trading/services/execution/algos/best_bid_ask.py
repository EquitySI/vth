"""``best-bid-ask``: join or take the touch on the TWAP grid (Spec 35 section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from vector_trading.connectors.models import Constraints, OrderType, Side, TimeInForce
from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION, HistoryPlanner
from vector_trading.services.execution.algos.common import (
    check_parent,
    grid,
    parse_options,
    standard_slices,
)
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.models import (
    Child,
    Decision,
    Finish,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
)
from vector_trading.services.execution.plan import ceil_to_step, floor_to_step

__all__ = ["BestBidAskAlgo"]

_TOUCHES = ("join", "take")


class BestBidAskAlgo:
    """Join the passive side (GTC) or take the aggressive side (IOC), clamped to the cap."""

    name = "best-bid-ask"
    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType({"touch": "enum"})
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None = None

    def _touch(self, parent: ParentOrder) -> str:
        values = parse_options(self.name, self.options_schema, parent.options)
        touch = values.get("touch", "join")
        if touch not in _TOUCHES:
            raise ExecutionParam(
                f"option 'touch' of 'best-bid-ask' must be one of "
                f"{', '.join(_TOUCHES)}, got {touch!r}.",
                details={"field": "touch", "value": str(touch)},
            )
        assert isinstance(touch, str)  # noqa: S101 - parse_options guarantees it
        return touch

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        self._touch(parent)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        touch = self._touch(parent)
        if parent.limit_price is not None:
            rule = PriceRule.TOUCH_CLAMPED
        elif touch == "take":
            rule = PriceRule.TOUCH_TAKE
        else:
            rule = PriceRule.TOUCH_JOIN
        return standard_slices(parent, constraints, algo=self.name, price_rule=rule, price=None)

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
        quote = snapshot.quote
        if quote is None:
            return Refuse(
                "EXEC_NO_QUOTE",
                f"algorithm 'best-bid-ask' has no touch for {parent.symbol}; "
                "nothing was submitted.",
            )
        if quote.bid <= 0 or quote.ask <= 0 or quote.bid >= quote.ask:
            return Refuse(
                "EXEC_NO_QUOTE",
                f"algorithm 'best-bid-ask' read an inverted touch for {parent.symbol} "
                f"(bid {quote.bid}, ask {quote.ask}); nothing was submitted.",
            )
        touch = self._touch(parent)
        tick = snapshot.constraints.tick_size
        buy = parent.side is Side.BUY
        if touch == "take":
            price = ceil_to_step(quote.ask, tick) if buy else floor_to_step(quote.bid, tick)
        else:
            price = floor_to_step(quote.bid, tick) if buy else ceil_to_step(quote.ask, tick)
        if parent.limit_price is not None:
            cap = parent.limit_price
            price = min(price, cap) if buy else max(price, cap)
        if price <= 0:
            return Refuse(
                "EXEC_NO_QUOTE",
                f"algorithm 'best-bid-ask' resolved a non-positive price for {parent.symbol}.",
            )
        step = snapshot.constraints.step_size
        planned = floor_to_step(parent.qty / Decimal(n), step)
        qty = parent.qty - planned * (n - 1) if index == n - 1 else planned
        if qty <= 0:
            return Refuse(
                "EXEC_SLICE_TOO_SMALL",
                f"algorithm 'best-bid-ask' planned an empty slice {index} for {parent.symbol}.",
            )
        price_rule = (
            PriceRule.TOUCH_CLAMPED
            if parent.limit_price is not None
            else (PriceRule.TOUCH_TAKE if touch == "take" else PriceRule.TOUCH_JOIN)
        )
        slice_ = Slice(index=index, due_at=due, qty=qty, price_rule=price_rule, price=None)
        return Send(
            Child(
                index=slice_.index,
                qty=slice_.qty,
                price=price,
                order_type=OrderType.LIMIT,
                tif=TimeInForce.IOC if touch == "take" else TimeInForce.GTC,
            )
        )
