"""Shared cases of the execution plan rules, one JSON object per line, for the model and the real code:

    python3 -m logic.exec_cases <count> <seed>        (in the folder tests)

A quantity is a whole number of 10^-q, a price of 10^-p, a notional of 10^-(q+p), a time of seconds,
so the model needs whole numbers only. Plain random numbers almost never meet a limit exactly, and
that is where the mistakes are, so most values are taken from another value of the same case.
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Sequence
from typing import Any, Protocol

Case = dict[str, Any]
RULES = ("market", "limit", "touch-join", "touch-take", "touch-clamped")
REPLIES = (
    "returned",
    "EXEC_PARAM",
    "EXEC_PLUGIN",
    "EXEC_SLICE_TOO_SMALL",
    "EXEC_NO_PROFILE",
    "raised",
)


class Draws(Protocol):
    """What the generators need of ``random.Random``; ``every.Drawn`` has the same two."""

    def randint(self, a: int, b: int) -> int: ...

    def choice(self, seq: Sequence[Any]) -> Any: ...


def often(rng: Draws, percent: int) -> bool:
    return rng.randint(1, 100) <= percent


def _places(rng: Draws) -> Case:
    return {"q": rng.choice((0, 1, 3, 8, 12)), "p": rng.choice((0, 2, 6, 12))}


def _step(rng: Draws) -> int:
    return rng.choice((1, 2, 5, 7, 10, 100, 1_000, 25_000))


def _slices(rng: Draws, step: int, start: int, stop: int, whole: bool) -> list[list[Any]]:
    """A plan of 1 to 6 slices as a sound algorithm makes one."""
    count = rng.randint(1, 6)
    price = rng.choice((None, rng.randint(1, 500)))
    slices = []
    for index in range(count):
        due = start + (stop - start) * index // count
        qty = step * rng.randint(1, rng.choice((3, 1_000))) + (0 if whole else rng.randint(0, step))
        rule = rng.choice(RULES)
        slices.append([index, due, qty, rule, None if rule == "market" else price])
    return slices


def _parent(rng: Draws) -> Case:
    """A parent and a plan for it, most often one that describes it, else with one thing wrong."""
    step, start = _step(rng), rng.randint(0, 1_000)
    stop = start + rng.randint(1, 3_600)
    slices = _slices(rng, step, start, stop, whole=often(rng, 70))
    qty = sum(item[2] for item in slices)
    if often(rng, 50):
        wrong = rng.randint(0, 6)
        item = rng.choice(slices)
        if wrong == 0:
            qty += rng.choice((1, step))
        elif wrong == 1:
            item[2] += rng.choice((1, step))
        elif wrong == 2:
            item[0] += 1
        elif wrong == 3:
            item[1] = rng.choice((stop, stop + 1, stop - 1))
        elif wrong == 4 and start > 0:
            item[1] = start - rng.randint(0, 1)
        elif wrong == 5:
            slices.pop(rng.randint(0, len(slices) - 1))
        else:
            slices = []
    return _places(rng) | {"step": step, "qty": qty, "start": start, "stop": stop, "slices": slices}


def _desk(rng: Draws) -> Case:
    """A plan, how far it is sent, and a child: most often the right one, else with one change."""
    slices = _slices(rng, _step(rng), 0, 600, whole=True)
    count = len(slices)
    index = count if often(rng, 8) else rng.randint(0, count - 1)
    of = slices[min(index, count - 1)]
    limit = None if often(rng, 25) else rng.randint(1, 500)
    planned = of[4]
    if limit is not None and planned is not None and often(rng, 75):
        limit = max(1, planned + rng.choice((0, 0, 1, -1, 2, -2)))
    price = planned
    if price is None and of[3] != "market":
        near = limit if limit is not None else rng.randint(1, 500)
        price = max(1, near + rng.choice((0, 0, 1, -1, 5, -5)))
    child = [index, of[2], price, "MARKET" if price is None else "LIMIT"]
    if often(rng, 30):
        wrong = rng.randint(0, 3)
        if wrong == 0:
            child[0] = rng.randint(0, count)
        elif wrong == 1:
            child[1] = rng.choice((of[2] + 1, max(1, of[2] - 1), slices[0][2]))
        elif wrong == 2:
            child[2:] = [None, "MARKET"] if price is not None else [rng.randint(1, 500), "LIMIT"]
        elif price is not None:
            child[2] = max(1, price + rng.choice((1, -1)))
    side = rng.choice(("BUY", "SELL"))
    return {"side": side, "limit": limit, "slices": slices, "next": index, "child": child}


def child_case(rng: Draws) -> Case:
    return {"kind": "child"} | _places(rng) | _desk(rng)


def plan_case(rng: Draws) -> Case:
    return {"kind": "plan"} | _parent(rng)


def workable_case(rng: Draws) -> Case:
    """An order and a count ``n`` near the largest workable one. ``n`` far above it makes the walk
    long, which is slow, so that is rare."""
    step = _step(rng)
    qty = step * rng.randint(1, rng.choice((10, 1_000, 100_000)))
    min_qty = rng.choice((0, step, 2 * step, step * 3 // 2, rng.randint(1, 3 * step), qty, qty + 1))
    price = None if often(rng, 30) else rng.randint(1, rng.choice((10, 100_000)))
    notional = 0
    if price is not None and often(rng, 60):
        notional = max(1, step * price * rng.randint(1, 4) + rng.choice((0, 1, -1)))
    largest = qty // max(step, min_qty)
    n = max(0, rng.choice((largest, rng.randint(1, 12), 2 * largest)) + rng.choice((0, 1, -1)))
    if n > largest + 60 and not often(rng, 3):
        n = largest + rng.randint(0, 60)
    order = {"qty": qty, "step": step, "min_qty": min_qty, "min_notional": notional}
    return {"kind": "workable"} | _places(rng) | order | {"price": price, "n": n}


def twap_case(rng: Draws) -> Case:
    """A parent for ``twap``, with a window of up to 12 slices and rarely of 200."""
    step, tick = _step(rng), rng.choice((1, 5, 50))
    count = 200 if often(rng, 1) else rng.randint(1, 12)
    interval = rng.choice((1, 7, 60, 900))
    start = rng.randint(0, 1_000)
    span = interval * count + rng.choice((0, 0, 1, interval - 1, -1))
    qty = step * count * rng.randint(1, 30) + step * rng.randint(0, count)
    if often(rng, 20):
        qty = step * rng.randint(1, count + 1)
    if often(rng, 15):
        qty += rng.randint(1, step)
    limit = None if often(rng, 40) else tick * rng.randint(1, 1_000) + (1 if often(rng, 10) else 0)
    return (
        {"kind": "twap"}
        | _places(rng)
        | {
            "qty": qty,
            "step": step,
            "min_qty": rng.choice((0, step, step, 2 * step, step * 3 // 2, qty // count)),
            "min_notional": rng.choice((0, 0, step * (limit or 1))),
            "tick": tick,
            "limit": limit,
            "start": start,
            "stop": start + max(1, span),
            "interval": interval,
        }
    )


def judge_plan_case(rng: Draws) -> Case:
    replies = {
        name: "returned" if often(rng, 65) else rng.choice(REPLIES) for name in ("validate", "plan")
    }
    return {"kind": "judge-plan"} | _parent(rng) | replies


def judge_decision_case(rng: Draws) -> Case:
    at = rng.randint(0, 600)
    decided = (
        "send" if often(rng, 55) else rng.choice(("wait", "wait", "finish", "refuse", "nothing"))
    )
    until = at + rng.choice((0, 1, -1, rng.randint(-600, 600)))
    more = {"at": at, "decided": decided, "until": until}
    return {"kind": "judge-decision"} | _places(rng) | _desk(rng) | more


KINDS = (child_case, plan_case, workable_case, twap_case, judge_plan_case, judge_decision_case)


def main(count: int, seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - repeatable cases, no secret
    for number in range(count):
        case = KINDS[number % len(KINDS)](rng)
        sys.stdout.write(json.dumps(case, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
