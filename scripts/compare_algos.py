#!/usr/bin/env python3
"""What an execution algorithm makes of random orders, one line for each order (rule EXE-R16).

    python scripts/compare_algos.py twap --count 1000 --seed 5517 > twap.txt

The algorithm is the one that a run of its name gets: the core's, else the installed plugin's. So the
same command on a core that has the algorithm and on one with the plugin writes the same bytes when
the two send the same orders; ``cmp`` tells. Which class answered is written to stderr.

A line has the order, the plan, its hash, the decisions, the children that the connector service was
handed, the cancels, a digest of the journal, the end of the run and the refusal. The script uses the public names of
``vector_trading.services.execution`` only. The service and the market are scripted: no venue, no
account, no network, and a journal in a temporary folder.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import re
import sys
import tempfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vector_trading.connectors.models import Quote
from vector_trading.services.execution import (
    Bar,
    Constraints,
    Decision,
    ExecutionAlgo,
    ExecutionError,
    ExecutionRuntime,
    ExecutionUnfilled,
    OrderType,
    ParentOrder,
    Refuse,
    Send,
    Side,
    Snapshot,
    TimeInForce,
    Wait,
    Window,
    content_hash,
    get_algo,
    history_planner,
    journal_path,
    run_algo,
)

Order = dict[str, Any]
SYMBOL = "BTCUSDT"
DAY = 86_400
#: The last one is so late that a long window ends on the next day.
STARTS = ("2026-01-05T09:00:00+00:00", "2026-01-05T02:15:00+00:00", "2026-01-05T23:30:00+00:00")
MEMORY = Path("/dev/shm")  # noqa: S108 - TemporaryDirectory makes a private folder in it


# ---------------------------------------------------------------------- drawing an order


def often(rng: random.Random, percent: int) -> bool:
    return rng.randint(1, 100) <= percent


def draw(rng: random.Random, options_schema: Any) -> Order:
    """One order and its market, most often one that the algorithm can plan. Money is decimal text, a
    time is in seconds after the window's start."""
    step, tick = (
        Decimal(rng.choice(("1", "0.1", "0.001"))),
        Decimal(rng.choice(("0.01", "0.05", "1"))),
    )
    slices = rng.choice((1, 2, 3, rng.randint(1, 12), rng.randint(4, 30)))
    interval = rng.choice((1, 7, 60, 900))
    price = tick * rng.randint(20, 2_000)
    lots = max(1, slices * rng.randint(1, 40) + rng.choice((0, 0, 1, -1, rng.randint(0, slices))))
    qty, limit = step * lots, None if often(rng, 45) else price
    if often(rng, 5):
        qty += step / rng.choice((2, 10))
    if limit is not None and often(rng, 4):
        limit += tick / 2
    options: Order = {}
    if "touch" in options_schema and often(rng, 75):
        options["touch"] = "middle" if often(rng, 3) else rng.choice(("join", "take"))
    if "lookback_days" in options_schema and often(rng, 40):
        options["lookback_days"] = rng.choice((1, 3, 3, 4, 5, 6, 20, 21))
    if "fallback" in options_schema and often(rng, 40):
        options["fallback"] = "market" if often(rng, 3) else "twap"
    if often(rng, 2):
        options["speed"] = 1
    return {
        "side": rng.choice(("BUY", "SELL")),
        "qty": str(qty),
        "limit": None if limit is None else str(limit),
        "step": str(step),
        "tick": str(tick),
        "min_qty": str(rng.choice((Decimal(0), step, step, step * (lots // slices), step * 3 / 2))),
        "min_notional": str(rng.choice((Decimal(0), Decimal(0), step * price, step * price * 2))),
        "start": rng.choice(STARTS),
        "span": max(1, interval * slices + rng.choice((0, 0, 1, interval - 1, -1))),
        "interval": None if often(rng, 1) else interval,
        "options": options,
        "days": rng.choice((0, 2, 3, 4, 5, 6, 6, 6)),
        "volumes": [0 if often(rng, 1) else rng.randint(1, 9) for _ in range(slices)],
        "price": None if often(rng, 4) else str(price),
        "quotes": [quote(rng, price, tick) for _ in range(slices + 1)],
        "early": rng.choice((0, 0, 1, 30)),
        "late": rng.choice((0, 0, 0, 1, interval // 2)),
        "fills": often(rng, 75),
    }


def quote(rng: random.Random, price: Decimal, tick: Decimal) -> list[Any] | None:
    """The touch while one slice is due: bid, ask and its age in seconds. Often on the limit price,
    often off the tick; rarely none, inverted or too old."""
    kind = rng.randint(1, 60)
    if kind == 1:
        return None
    if kind == 2:
        return [str(price), str(price - rng.choice((Decimal(0), tick))), 0]
    bid = max(tick / 2, price + tick * rng.randint(-3, 3) + tick * rng.choice((0, 0, 2, 7)) / 10)
    ask = bid + tick * rng.choice((1, 1, 2, 5)) / rng.choice((1, 1, 5))
    return [str(bid), str(ask), 6 if kind == 3 else rng.choice((0, 0, 1, 5))]


# ---------------------------------------------------------------------- the world of one order


def money(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def parent_of(order: Order, algo: str) -> ParentOrder:
    start, interval = datetime.fromisoformat(order["start"]), order["interval"]
    return ParentOrder(
        parent_id="order-1",
        account="fake:main",
        symbol=SYMBOL,
        side=Side(order["side"]),
        qty=Decimal(order["qty"]),
        limit_price=money(order["limit"]),
        window=Window(
            start,
            start + timedelta(seconds=order["span"]),
            None if interval is None else timedelta(seconds=interval),
        ),
        algo=algo,
        options=order["options"],
    )


class Market:
    """The market source: what is read depends on the time alone, so every run reads the same."""

    def __init__(self, order: Order) -> None:
        self.order, self.start = order, datetime.fromisoformat(order["start"])
        self.rules = Constraints(
            symbol=SYMBOL,
            tick_size=Decimal(order["tick"]),
            step_size=Decimal(order["step"]),
            min_qty=Decimal(order["min_qty"]),
            max_qty=Decimal(10) ** 9,
            min_notional=Decimal(order["min_notional"]),
        )
        self.every = order["interval"] or order["span"]

    async def constraints(self, target: str, symbol: str) -> Constraints:
        return self.rules

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Bar, ...]:
        return tuple(bar for bar in self.bars() if bar[0] < before)

    def bars(self) -> Iterator[Bar]:
        """Earlier days with one volume for each slice, which differs from day to day."""
        for day in range(self.order["days"], 0, -1):
            for index, volume in enumerate(self.order["volumes"]):
                end = self.start + timedelta(seconds=self.every * (index + 1) - DAY * day)
                yield end, Decimal(100), Decimal(volume * (7 + day % 3))

    def reading(self, at: datetime, history: tuple[Bar, ...] = ()) -> Snapshot:
        quotes = self.order["quotes"]
        slot = max(0, (at - self.start) // timedelta(seconds=self.every))
        found, touch = quotes[min(slot, len(quotes) - 1)], None
        if found is not None:
            bid, ask, age = found
            stamp = at - timedelta(seconds=age)
            touch = Quote(SYMBOL, Decimal(bid), Decimal(ask), Decimal(1), Decimal(1), stamp)
        return Snapshot(at, self.rules, touch, history, money(self.order["price"]))

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        return self.reading(at)


class Service:
    """A connector service that takes every order and writes it down; its venue fills all or none."""

    def __init__(self, fills: bool) -> None:
        self.fill = fills
        self.children: list[list[Any]] = []
        self.cancels: list[str] = []
        self.quantities: dict[str, Decimal] = {}

    async def submit(
        self, target: str, request: Any, *, dry_run: bool, reference_price: Any = None
    ) -> dict[str, Any]:
        self.children.append(
            [
                request.client_order_id,
                request.symbol,
                request.side.value,
                request.type.value,
                str(request.qty),
                text(request.limit_price),
                request.tif.value,
                request.reduce_only,
                request.note,
                text(reference_price),
            ]
        )
        self.quantities[request.client_order_id] = request.qty
        return {"ack": {"status": "FILLED" if self.fill else "NEW", "duplicate": False}}

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        gone = self.quantities if self.fill else self.cancels
        return [{"client_order_id": i, "status": "NEW"} for i in self.quantities if i not in gone]

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        rows = self.quantities.items() if self.fill and cursor is None else ()
        found = [{"fill_id": i, "client_order_id": i, "qty": str(qty)} for i, qty in rows]
        return {"fills": found, "cursor": "end"}

    async def cancel(self, target: str, client_order_id: str) -> None:
        self.cancels.append(client_order_id)

    def halted(self, target: str) -> bool:
        return False

    def supports_quote(self, target: str) -> bool:
        return True

    def order_forms(self, target: str) -> tuple[Any, Any]:
        return tuple(OrderType), tuple(TimeInForce)


# ---------------------------------------------------------------------- the answer to an order


def decided(algo: ExecutionAlgo, order: Order) -> tuple[str, list[Any], list[Any]]:
    """The hash of the plan, the plan, and every decision, asked of the algorithm itself."""
    market, parent = Market(order), parent_of(order, algo.name)
    algo.validate(parent, market.rules)
    history = tuple(bar for bar in market.bars() if bar[0] < parent.window.start)
    planner = history_planner(algo)
    slices = (
        algo.plan(parent, market.rules)
        if planner is None
        else planner(parent, market.rules, history)
    )
    late = timedelta(seconds=order["late"])
    moments = [item.due_at + late for item in slices]
    if order["early"]:
        moments.insert(0, parent.window.start - timedelta(seconds=order["early"]))
    readings = [market.reading(at, history) for at in (*moments, parent.window.end)]
    decisions = [written(item, market.start) for item in run_algo(algo, parent, readings)]
    return content_hash(parent, slices), [item.to_dict() for item in slices], decisions


def written(decision: Decision, start: datetime) -> list[Any]:
    if isinstance(decision, Send):
        child = decision.child
        kind = [child.order_type.value, child.tif.value]
        return ["send", child.index, str(child.qty), text(child.price), *kind]
    if isinstance(decision, Wait):
        return ["wait", (decision.until - start).total_seconds()]
    if isinstance(decision, Refuse):
        return ["refuse", decision.code, decision.message]
    return ["finish", decision.reason]


async def run(algo: str, order: Order, home: Path) -> tuple[dict[str, Any], Service]:
    """The whole live run through the runtime, with a journal on disk: its report, or its refusal."""
    service, market = Service(order["fills"]), Market(order)
    clock = [market.start - timedelta(seconds=order["early"])]

    async def sleep_until(moment: datetime) -> None:
        clock[0] = moment + timedelta(seconds=order["late"])

    runtime = ExecutionRuntime(service, market, lambda: clock[0], sleep_until, home)
    try:
        report = await runtime.run(parent_of(order, algo), dry_run=False)
    except ExecutionUnfilled as error:
        report = error.details
    except ExecutionError as error:
        report = {"errors": [error.to_dict()]}
    return report, service


def answer(algo: str, order: Order) -> dict[str, Any]:
    """The line of one order."""
    try:
        digest, plan, decisions = decided(get_algo(algo), order)
    except ExecutionError as error:
        digest, plan, decisions = None, error.code, []
    folder = MEMORY if MEMORY.is_dir() else None
    with tempfile.TemporaryDirectory(dir=folder, prefix="vth-compare-") as name:
        report, service = asyncio.run(run(algo, order, Path(name)))
        journal = journal_path(Path(name), "fake", "main")
        rows = journal.read_text("utf-8") if journal.is_file() else ""
    # The revision of the connector contract is in the plan row; it is not the algorithm's.
    rows = re.sub(r'"contract_revision":\d+', "", rows)
    return {
        "order": order,
        "plan": plan,
        "hash": digest,
        "decisions": decisions,
        "children": service.children,
        "cancels": service.cancels,
        "journal": hashlib.sha256(rows.encode()).hexdigest() if rows else None,
        "end": [report.get(key) for key in ("state", "profile", "filled_qty")],
        "run_hash": report.get("journal", {}).get("plan_hash"),
        "refusal": report["errors"] or None,
    }


def lines(algo: str, count: int, seed: int) -> Iterator[str]:
    """One JSON object for each of ``count`` orders; the same for the same ``seed``."""
    rng = random.Random(f"{algo} {seed}")  # noqa: S311 - repeatable orders, no secret
    schema = get_algo(algo).options_schema
    for _ in range(count):
        yield json.dumps(answer(algo, draw(rng, schema)), sort_keys=True, separators=(",", ":"))


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("algorithm", help="the name that --algo of `vth exec run` takes")
    parser.add_argument("--count", type=int, default=1_000)
    parser.add_argument("--seed", type=int, default=5517)
    args = parser.parse_args()
    try:
        found = type(get_algo(args.algorithm))
    except ExecutionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"{args.algorithm}: {found.__module__}.{found.__qualname__}", file=sys.stderr)
    for line in lines(args.algorithm, args.count, args.seed):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
