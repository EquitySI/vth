"""The limits that a caller of ``ConnectorService.submit`` sets for its own orders (Spec 33 D8).

A caller can only tighten: the guard compares an order with the smaller one of the caller's cap and
the cap of the account (``CAP-R5``). A refusal names the cap that refused in ``problems[].of``, with
the price and the value it used. An execution profile reaches the guard through this value only, and
so it can only tighten too (``EXP-R12``): its largest value is a cap of the caller, and a touch
counts at the shorter one of its quote age and the age of the guard.

With limits, a refused submit also says in ``details.refused_by`` which guard refused before the
send journal line. ``RUN_CAP`` stands there only when nothing else refused the order, so a caller
may hand the same id over once more with a smaller quantity (``CAP-R6``, ``SEND-R4``). An error
after the line, or one of the connector, has no ``refused_by``, whatever its words are.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Final, NamedTuple

from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
)
from vector_trading.connectors.models import Constraints, OrderRequest
from vector_trading.connectors.valuation import QUOTE_MAX_AGE

__all__ = [
    "ACCOUNT",
    "REFUSED_BY",
    "RUN",
    "RUN_CAP",
    "SMALLEST_ORDER",
    "CallerLimits",
    "OrderCap",
    "OverCap",
    "name_guard",
    "quote_age",
    "smaller_cap",
    "too_small",
]

#: Whose cap it is, in ``problems[].of``.
RUN: Final = "run"
ACCOUNT: Final = "account"

#: The key in ``details``, and in the result of a dry run.
REFUSED_BY: Final = "refused_by"
#: The cap of the caller refused, and nothing else did.
RUN_CAP: Final = "run_cap"
#: The order is below the smallest quantity or the smallest value of its instrument, and nothing
#: else of it is wrong. Every other guard has the name of its check.
SMALLEST_ORDER: Final = "smallest_order"


@dataclass(frozen=True)
class CallerLimits:
    """What a caller allows for each of its orders. ``None`` sets no limit of its own."""

    max_order_value: Decimal | None = None
    #: The oldest touch that may value an order.
    max_quote_age: timedelta | None = None

    def __post_init__(self) -> None:
        age = self.max_quote_age
        if age is not None and (not isinstance(age, timedelta) or age <= timedelta(0)):
            raise ConnectorConfigError(
                "the max_quote_age of a caller must be a time greater than zero.",
                field="max_quote_age",
            )
        value = self.max_order_value
        if value is None:
            return
        if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
            raise ConnectorConfigError(
                "the max_order_value of a caller must be a decimal number greater than zero.",
                field="max_order_value",
            )


class OrderCap(NamedTuple):
    """The cap that an order is compared with, and whose it is."""

    value: Decimal
    of: str


def smaller_cap(limits: CallerLimits | None, account: Decimal | None) -> OrderCap | None:
    """The smaller one of the caller's cap and the account's; the caller's when both are equal.

    An account without a cap has none here either: it sends no order, whatever its caller allows.
    """
    if account is None:
        return None
    own = None if limits is None else limits.max_order_value
    if own is not None and own <= account:
        # An equal cap is written as the account has it: 1000000, not the 1000000.0 of a run.
        return OrderCap(account if own == account else own, RUN)
    return OrderCap(account, ACCOUNT)


def quote_age(limits: CallerLimits | None) -> timedelta:
    """The oldest touch that may value an order: the shorter one of the guard's own age and the
    caller's."""
    own = None if limits is None else limits.max_quote_age
    return QUOTE_MAX_AGE if own is None else min(own, QUOTE_MAX_AGE)


class OverCap(ConstraintViolation):
    """An order above ``cap``. Its difference must be exact: run it in ``valuation.exactly()``."""

    def __init__(
        self, request: OrderRequest, value: Decimal, price: Decimal, cap: OrderCap, key: str
    ) -> None:
        order_id, over = request.client_order_id, value - cap.value
        whose = "the run" if cap.of == RUN else f"'{key}'"
        told = f"order {order_id} is worth {value}, above max_order_value {cap.value} by {over}"
        if cap.of == RUN:
            told = (
                f"order {order_id} is worth {value} at the price {price}, above max_order_value "
                f"{cap.value} of the run by {over}"
            )
        super().__init__(
            f"order {order_id} is worth {value}, above the max_order_value {cap.value} of {whose}. "
            "Reduce the quantity.",
            problems=[{"field": "max_order_value", "message": told}],
        )
        self.of = cap.of
        self.problems[0].update(of=cap.of, price=str(price), value=str(value))


def too_small(constraints: Constraints, request: OrderRequest, price: Decimal | None) -> bool:
    """Whether the instrument refuses ``request`` for nothing but its smallest order."""
    zero = Decimal(0)
    any_size = replace(constraints, min_qty=zero, min_notional=zero)
    return bool(constraints.ok(request, price)) and not any_size.ok(request, price)


def name_guard(error: ConnectorError, limits: CallerLimits | None, guard: str | None) -> None:
    """Write ``guard`` into the ``details`` of an error for a caller with limits. ``None``: no guard
    refused before the line, so a name that somebody else wrote there goes."""
    if limits is None:
        return
    error.details.pop(REFUSED_BY, None)
    if guard is not None:
        error.details[REFUSED_BY] = guard
