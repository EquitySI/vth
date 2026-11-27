"""The trusted price of an order (Spec 33 D8): its own limit, or the venue touch, never less.

The service values every order with these functions before any cap is checked:

| Order       | Trusted price                 | Touch read |
|-------------|-------------------------------|------------|
| BUY LIMIT   | ``limit_price``               | no         |
| SELL LIMIT  | ``max(limit_price, bid)``     | yes        |
| BUY MARKET  | ``max(ask, reference_price)`` | yes        |
| SELL MARKET | ``max(bid, reference_price)`` | yes        |

The caller's ``reference_price`` is a floor: it can raise a MARKET order's value, never lower
it. A touch is usable only when it is for the order's symbol, its bid and ask are finite and
positive with ``bid < ask``, and it is at most ``QUOTE_MAX_AGE`` away from the service clock in
either direction. Values and sums use one exact context: a result that would round raises
``InexactValue`` instead.

What the value bounds: a BUY LIMIT fills at or below its limit. A SELL is valued at its proceeds
at the read, and a gap or an auction can fill it higher. A BUY MARKET has no upper bound: only
level 1 is read, a larger order walks the book and the price can move before the match, so its
value is a lower bound of its cost. Fees are not in the value.
"""

from __future__ import annotations

import decimal
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Context, Decimal, localcontext
from typing import Final

from vector_trading.connectors.models import OrderRequest, OrderType, Quote, Side

__all__ = [
    "EXACT",
    "QUOTE_MAX_AGE",
    "InexactValue",
    "exact_sum",
    "exactly",
    "needs_touch",
    "order_value",
    "touch_problem",
    "trusted_price",
]

#: The oldest (or most future-dated) touch an order may be valued at.
QUOTE_MAX_AGE: Final = timedelta(seconds=5)

#: Sixty digits, and a result that would round is an error, never a rounded value.
EXACT: Final = Context(
    prec=60,
    rounding=decimal.ROUND_HALF_EVEN,
    traps=[
        decimal.InvalidOperation,
        decimal.DivisionByZero,
        decimal.Overflow,
        decimal.Inexact,
        decimal.Rounded,
    ],
)


class InexactValue(ArithmeticError):
    """An order value or a daily sum that cannot be held exactly in ``EXACT``."""


@contextmanager
def exactly() -> Iterator[None]:
    """Run the block in ``EXACT``; a rounded or inexact result raises ``InexactValue``."""
    try:
        with localcontext(EXACT):
            yield
    except (decimal.Inexact, decimal.Rounded):
        raise InexactValue("the value would need rounding") from None


def needs_touch(request: OrderRequest) -> bool:
    """Whether the order is valued at the venue touch: every order except a BUY LIMIT."""
    return request.type is OrderType.MARKET or request.side is Side.SELL


def touch_problem(
    quote: Quote | None, *, symbol: str, now: datetime, max_age: timedelta = QUOTE_MAX_AGE
) -> str | None:
    """Why ``quote`` cannot value an order for ``symbol`` at ``now``, or ``None`` when it can.

    The reasons are ``missing``, ``symbol``, ``inverted`` (a bid or ask that is not finite and
    positive, or ``bid >= ask``) and ``stale`` (more than ``max_age`` from ``now``, either way).
    """
    if quote is None:
        return "missing"
    if quote.symbol != symbol:
        return "symbol"
    bid, ask = quote.bid, quote.ask
    if not (bid.is_finite() and ask.is_finite()) or bid <= 0 or ask <= 0 or bid >= ask:
        return "inverted"
    if abs(now - quote.at) > max_age:
        return "stale"
    return None


def trusted_price(
    request: OrderRequest, quote: Quote | None, reference_price: Decimal | None
) -> tuple[Decimal, str] | None:
    """The price that values ``request`` and its source, or ``None`` when there is none.

    The source is ``limit``, ``bid``, ``ask`` or ``reference_price``; on a tie the limit or the
    touch is named. ``quote`` must be a usable touch whenever ``needs_touch(request)``. A
    ``reference_price`` counts only for a MARKET order.
    """
    candidates: list[tuple[Decimal, str]] = []
    if request.type is OrderType.LIMIT:
        if request.limit_price is not None:
            candidates.append((request.limit_price, "limit"))
        if request.side is Side.SELL and quote is not None:
            candidates.append((quote.bid, "bid"))
    else:
        if quote is not None:
            side = (quote.ask, "ask") if request.side is Side.BUY else (quote.bid, "bid")
            candidates.append(side)
        if reference_price is not None:
            candidates.append((reference_price, "reference_price"))
    best: tuple[Decimal, str] | None = None
    for price, source in candidates:
        if best is None or price > best[0]:
            best = (price, source)
    return best


def order_value(qty: Decimal, price: Decimal) -> Decimal:
    """``qty * price`` exactly; ``InexactValue`` when it would round."""
    with exactly():
        return qty * price


def exact_sum(values: Iterable[Decimal]) -> Decimal:
    """The exact sum of ``values``; ``InexactValue`` when it would round."""
    total = Decimal("0")
    with exactly():
        for value in values:
            total += value
    return total
