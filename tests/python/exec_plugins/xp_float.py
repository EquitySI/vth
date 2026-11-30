"""Plans a float quantity: discovery accepts it, the core ``Slice`` refuses it with TypeError."""

from __future__ import annotations

from typing import Any

from xp_good import HalvesAlgo


class FloatAlgo(HalvesAlgo):
    name = "xp-float"

    def plan(self, parent: Any, constraints: Any) -> Any:
        from vector_trading.services.execution import PriceRule, Slice

        return (Slice(0, parent.window.start, float(parent.qty), PriceRule.MARKET, None),)
