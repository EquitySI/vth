"""The price of a live session on a venue without MARKET orders: shared cases for the model and the real
code, one JSON object per line.

    python3 -m logic.limit_cases <count> <seed>        draws the cases     (in the folder tests)
    python3 -m logic.limit_cases                       answers them with the real code

One case is one intent of a bar. A quantity and a lot are whole numbers of 10^-q, a price and a tick of
10^-p, and the limit of an order of 10^-(q+p), so the model needs whole numbers only.
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from logic.exec_cases import Case, Draws, often
from vector_trading.connectors.models import Constraints, OrderRequest, OrderType, TimeInForce
from vector_trading.services.live_orders import at_the_close

ZERO = Decimal(0)


def on_the_tick(case: Case) -> int:
    """The price of the case, for a limit near its value. The rule is judged elsewhere."""
    ticks, rest = divmod(case["close"], case["tick"])
    return int((ticks + (case["side"] == "BUY" and rest > 0)) * case["tick"])


def draw(rng: Draws) -> Case:
    """Most closes lie on a tick or one unit beside it, and most limits at the value or beside it."""
    tick, lot = rng.choice((1, 5, 100, 1_000, 25_000)), rng.choice((1, 10, 100, 10**6))
    close = rng.randint(0, rng.choice((3, 500, 10**6, 10**9))) * tick
    close += rng.choice((0, 0, 1, -1, rng.randint(0, tick)))
    qty = rng.randint(1, rng.choice((3, 500, 10**6))) * lot
    if often(rng, 12):
        qty = rng.choice((0, -lot, qty + 1, qty - 1))
    case: Case = {
        "kind": "limit",
        "q": rng.choice((0, 1, 6)),
        "p": rng.choice((0, 2, 4)),
        "side": rng.choice(("BUY", "SELL")),
        "qty": qty,
        "close": max(1, close),
        "tick": tick,
        "lot": lot,
    }
    value = qty * rng.choice((on_the_tick(case), on_the_tick(case), case["close"]))
    near = rng.choice((0, 0, 1, -1, qty * tick, -qty * tick, 10**12))
    return {**case, "most": max(1, value + near)}


def exact(units: int, places: int) -> Decimal:
    """``units`` of 10^-places."""
    return Decimal(f"{units}E-{places}")


def answer(case: Case) -> dict[str, Any]:
    """What the real code makes of the intent: the order at the close, or its first problem."""
    q, p = case["q"], case["p"]
    request = OrderRequest("limit-1", "HPG", case["side"], OrderType.MARKET, exact(case["qty"], q))
    limits = Constraints("HPG", exact(case["tick"], p), exact(case["lot"], q), ZERO, ZERO, ZERO)
    most = exact(case["most"], q + p)
    order, problems = at_the_close(request, exact(case["close"], p), limits, most)
    if problems:
        return {"outcome": problems[0]["field"]}
    price = order.limit_price
    assert price is not None and (order.type, order.tif) == (OrderType.LIMIT, TimeInForce.DAY)
    assert (order.qty, order.side, order.symbol) == (request.qty, request.side, request.symbol)
    return {"outcome": "at the close", "price": int(price.scaleb(p))}


def cases(count: int, seed: int) -> Iterator[Case]:
    rng = random.Random(seed)  # noqa: S311 - cases, no secret
    for _ in range(count):
        yield draw(rng)


def main(arguments: list[str]) -> None:
    if arguments:
        for case in cases(int(arguments[0]), int(arguments[1])):
            print(json.dumps(case))
        return
    for line in sys.stdin:
        print(json.dumps(answer(json.loads(line))))


if __name__ == "__main__":
    main(sys.argv[1:])
