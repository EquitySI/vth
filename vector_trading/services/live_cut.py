"""The quantity of a MARKET order that is above the cap of its run (``CAP-R6``, Spec 33, 10.1).

Calculations only: nothing here reads a file, a clock or a venue. Lean proves the quantity for every
cap, price and step (``proofs/lean/Caps``), and the shared cases ask this code the same questions.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from typing import Any, Final

from vector_trading.connectors.models import Constraints, OrderRequest
from vector_trading.connectors.valuation import exactly

__all__ = ["ORDER_REDUCED", "cut_qty", "reduced"]

#: The code of a quantity that was cut, as in the simulator (Spec 15 section 7).
ORDER_REDUCED: Final = "ORDER_REDUCED"


def cut_qty(most: Decimal, price: Decimal, step: Decimal) -> Decimal:
    """The largest whole number of ``step`` that is worth at most ``most`` at ``price``; 0 when one
    step is worth more. All three are above 0. ``ArithmeticError``: it has no exact answer."""
    with exactly():
        return most // (price * step) * step


def reduced(
    request: OrderRequest, most: Decimal, price: Decimal, rules: Constraints
) -> tuple[OrderRequest, list[dict[str, Any]]]:
    """``request`` with the quantity that fits into ``most`` at ``price``, and what forbids it: it
    is below the smallest order of the venue. An order with a problem is not sent."""
    try:
        qty = cut_qty(most, price, rules.step_size)
    except ArithmeticError:
        said = f"no exact quantity of '{request.symbol}' fits into {most} at the price {price}."
        return request, [{"field": "qty", "message": said}]
    order = dataclasses.replace(request, qty=qty)
    return order, [problem for broken in rules.ok(order, price) for problem in broken.problems]
