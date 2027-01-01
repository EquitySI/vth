"""The hard rules and the due amounts of an execution profile: shared cases for the model and the real
code, one JSON object per line.

    python3 -m logic.profile_cases <count> <seed>        draws the cases     (in the folder tests)
    python3 -m logic.profile_cases                       answers them with the real code

A quantity is a whole number of 10^-q, a price of 10^-p, a value of 10^-(q+p), a share of 1/scale and a
time of seconds, so the model needs whole numbers only. The hours are ``always``: sessions and pauses are
held by the property tests.
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from logic.exec_cases import Case, Draws, often
from logic.limit_cases import exact
from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution.profiles.model import (
    Algorithm,
    ExecutionProfile,
    LatestEnd,
    Price,
    Size,
    Timing,
    VolumeShare,
)
from vector_trading.services.execution.rules import Fill, Work, WorkOrder, largest
from vector_trading.services.execution.trading_clock import Schedule, due_qty, schedule

BASE = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
WORDS = {"size.largest_slice": "slice", "size.volume_share": "volume"}


# ---------------------------------------------------------------------- the draws


def near(rng: Draws, value: int) -> int:
    """``value``, or one beside it: that is where a mistake shows."""
    return max(0, value + rng.choice((0, 0, 0, 1, -1)))


def _order(rng: Draws, case: Case, step: int) -> list[Any]:
    """An order with fills around the start of the interval and of the volume's time."""
    qty = step * rng.randint(1, rng.choice((2, 5, 40)))
    now, whole = case["now"], (case["now"] - case["start"]) // case["pace"] * case["pace"]
    edges = (case["start"] + whole, now, now - rng.choice((60, 300, 1800)), rng.randint(0, now))
    fills = [
        [min(now, near(rng, rng.choice(edges))), step * rng.randint(0, max(1, qty // step // 2))]
        for _ in range(rng.randint(0, 2))
    ]
    listed = sum(part for _, part in fills)
    if listed > qty:
        fills, listed = [[now, qty]], qty
    filled = rng.choice((listed, listed, listed, min(qty, listed + step), 0))
    price = None if often(rng, 8) else near(rng, case["limit"])
    return [qty, filled, fills, rng.choice(("open", "unknown", "settled", "settled")), price]


def draw_rules(rng: Draws) -> Case:
    step = rng.choice((1, 1, 5, 100))
    start = rng.randint(0, 600)
    pace = rng.choice((1, 7, 60, 300))
    limit = rng.randint(1, rng.choice((9, 2_000, 10**6)))
    case: Case = {
        "kind": "profile_rules",
        "q": rng.choice((0, 3, 8)),
        "p": rng.choice((0, 1, 6)),
        "scale": 10 ** rng.choice((1, 2, 4, 12)),
        "now": start + rng.choice((0, pace - 1, pace, rng.randint(0, 7200))),
        "start": start,
        "pace": pace,
        "side": rng.choice(("BUY", "SELL")),
        "limit": limit,
        "bid": max(1, limit + rng.choice((-1, 0, 1))),
        "qty": step * rng.randint(1, rng.choice((10, 100, 5_000))) + (rng.randint(0, step)),
        "step": step,
    }
    orders = [_order(rng, case, step) for _ in range(rng.randint(0, 3))]
    room = step * rng.randint(0, 6)
    if often(rng, 40):
        case["qty"] = max(1, near(rng, sum(max(row[0], 0) for row in orders) + room))
    whole = rng.choice((1, 2, 5, 9, 10))
    case["share"] = max(1, near(rng, whole * case["scale"] // 10))
    price = max(limit, case["bid"]) if case["side"] == "SELL" else limit
    value = None
    if often(rng, 40):
        value = max(1, near(rng, price * step * rng.randint(0, 40)))
    volume = None
    if often(rng, 40):
        over = rng.choice((60, 300, 1800, 90))
        last = case["now"] // 60
        bars = [
            [60 * (last - back), step * rng.randint(0, 60)]
            for back in range(rng.choice((2, 6, 33)), -2, -1)
            if not often(rng, 10)
        ]
        volume = [max(1, near(rng, rng.choice((1, 3, 10)) * case["scale"] // 10)), over, bars]
    return case | {
        "value": value,
        "volume": volume,
        "least": rng.choice((0, step, step * 3, step + 1)),
        "most": rng.choice((0, 0, 0, step * rng.randint(1, 9), step * 7 + 1)),
        "orders": orders,
    }


def draw_due(rng: Draws) -> Case:
    pieces, at = [], rng.randint(0, 100)
    pace, slices = rng.choice((1, 7, 60, 300)), rng.randint(1, rng.choice((3, 12, 1_000)))
    for _ in range(rng.randint(1, 3)):
        end = at + rng.choice((1, pace, pace * slices, rng.randint(1, 9_000)))
        pieces.append([at, end])
        at = end + rng.randint(1, 5_400)
    step = rng.choice((1, 1, 7, 100))
    edges = [time for piece in pieces for time in piece]
    now = rng.choice((rng.choice(edges), pieces[0][0] + pace * rng.randint(0, slices)))
    return {
        "kind": "profile_due",
        "q": rng.choice((0, 3, 8)),
        "pieces": pieces,
        "pace": pace,
        "slices": slices,
        "qty": rng.randint(0, rng.choice((10, 100, 10**9))),
        "step": step,
        "now": max(0, now + rng.choice((0, 0, 1, -1, rng.randint(-500, 500)))),
    }


def draw(rng: Draws) -> Case:
    return draw_due(rng) if rng.randint(0, 3) == 0 else draw_rules(rng)


# ---------------------------------------------------------------------- the real code


def moment(seconds: int) -> datetime:
    return BASE + timedelta(seconds=seconds)


def profile_of(case: Case) -> ExecutionProfile:
    """The profile of a case of the hard rules, with no end in sight and no other rule."""
    q, p, scale = case["q"], case["p"], Decimal(case["scale"])
    volume, value = case["volume"], case["value"]
    pace = timedelta(seconds=case["pace"])
    return ExecutionProfile(
        id="case",
        version="1.0.0",
        title="A case",
        summary="A shared case.",
        algorithm=Algorithm("twap", "2", {}),
        timing=Timing(
            hours=None,
            window=pace * 10,
            pace=pace,
            latest_end=LatestEnd(timedelta(days=30), None),
            pauses=(),
            at_end="cancel",
            last_order_before=None,
        ),
        price=Price("passive", pace, None),
        size=Size(
            share_of_order=case["share"] / scale,
            value=None if value is None else exact(value, q + p),
            volume_share=None
            if volume is None
            else VolumeShare(volume[0] / scale, timedelta(seconds=volume[1])),
        ),
        max_quote_age=timedelta(seconds=3),
        values={},
    )


def order_of(case: Case, row: list[Any], number: int) -> WorkOrder:
    qty, filled, fills, state, price = row
    q, p = case["q"], case["p"]
    return WorkOrder(
        client_order_id=f"case-{number}",
        sent_at=moment(case["start"]),
        qty=exact(qty, q),
        price=exact(case["limit"], p),
        value_price=None if price is None else exact(price, p),
        state=state,
        filled=exact(filled, q),
        fills=tuple(Fill(moment(at), exact(part, q)) for at, part in fills),
    )


def work_of(case: Case) -> Work:
    q, p, volume = case["q"], case["p"], case["volume"]
    bid = exact(case["bid"], p)
    now = moment(case["now"])
    return Work(
        at=now,
        side=Side(case["side"]),
        qty=exact(case["qty"], q),
        limit_price=None,
        constraints=Constraints(
            "HPG",
            exact(1, p),
            exact(case["step"], q),
            exact(case["least"], q),
            exact(case["most"], q),
            Decimal(0),
        ),
        quote=Quote("HPG", bid, bid + exact(1, p), Decimal(1), Decimal(1), now),
        orders=tuple(order_of(case, row, index) for index, row in enumerate(case["orders"])),
        bars=()
        if volume is None
        else tuple((moment(end), bid, exact(amount, q)) for end, amount in volume[2]),
        bars_since=BASE - timedelta(days=1),
    )


def answer(case: Case) -> dict[str, Any]:
    """What the real code says: the largest order of now with its rule, or what is due."""
    q = case["q"]
    if case["kind"] == "profile_due":
        pieces = tuple((moment(start), moment(end)) for start, end in case["pieces"])
        pace = timedelta(seconds=case["pace"])
        plan = Schedule(pieces, (), pace, pace * case["slices"], case["slices"], None)
        at = moment(case["now"])
        slice_ = plan.slice_at(at)
        due = due_qty(exact(case["qty"], q), slice_, plan.slices, exact(case["step"], q))
        return {
            "outcome": "due whole" if slice_ == plan.slices else "due in part",
            "elapsed": plan.elapsed(at) // timedelta(seconds=1),
            "slice": slice_,
            "due": units(due, q),
        }
    profile, work = profile_of(case), work_of(case)
    plan = schedule(profile.timing, moment(case["start"]))
    assert plan is not None
    allowed = largest(profile, plan, work, exact(case["limit"], case["p"]))
    word = WORDS.get(allowed.rule, allowed.rule)
    return {
        "outcome": f"{'none' if allowed.qty == 0 else 'some'} by {word}",
        "qty": units(allowed.qty, q),
    }


def units(value: Decimal, places: int) -> int:
    top, bottom = value.as_integer_ratio()
    whole, rest = divmod(top * 10**places, bottom)
    assert rest == 0, f"{value} is no whole number of 10^-{places}"
    return whole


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
