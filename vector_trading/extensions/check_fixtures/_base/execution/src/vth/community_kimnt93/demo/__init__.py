"""A demo execution algorithm: one market slice for the whole order."""

from decimal import Decimal
from typing import Any, ClassVar

from vector_trading.extensions.contracts import Finish, Slice
from vector_trading.services.execution.models import PriceRule


class DemoSlicer:
    name = "demo-slicer"
    version = "1.0.0"
    options_schema: ClassVar[dict[str, str]] = {}
    contract_revision = 1
    plan_with_history = None

    def validate(self, parent: Any, constraints: Any) -> None:
        return None

    def plan(self, parent: Any, constraints: Any) -> tuple[Slice, ...]:
        return (Slice(0, parent.window.start, parent.qty, PriceRule.MARKET, None),)

    def decide(self, snapshot: Any, state: Any) -> Finish:
        return Finish("plan-complete") if Decimal("0") < state.remaining_qty else Finish("done")
