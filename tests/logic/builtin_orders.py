"""What the five built-in algorithms planned and decided on the base commit of issue 1196, for EXE-R15.

    python3 -m logic.builtin_orders <commit>        (in the folder tests)

writes ``saved/builtin_orders.jsonl`` with the code that is checked out: 1,000 random orders of each
algorithm, each with its plan, its decisions and a digest of everything else a run leaves behind. The file
is a record of the code **before** a change, so it is made once, on the base commit, and never again to
make a failing test pass.

An order goes through the real ``ExecutionRuntime``, dry and then live, over a real journal file and a
scripted service. The first line of the file names the commit. In a line, quantities and prices are whole
units of the order's own places, and times are seconds after the window's start.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import sys
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

from exec_algos import SAVED_NAMES, in_core, stand_in

from logic.exec_adapter import SYMBOL, at, constraints_of, number, parent_of, units
from logic.exec_cases import Case, Draws, often, twap_case
from vector_trading.connectors.models import (
    Constraints,
    OrderRequest,
    OrderType,
    Quote,
    TimeInForce,
)
from vector_trading.services.execution import runtime
from vector_trading.services.execution.errors import ExecutionError
from vector_trading.services.execution.models import (
    Decision,
    History,
    ParentOrder,
    ParentState,
    Refuse,
    Send,
    Snapshot,
    Wait,
)

ALGOS = SAVED_NAMES
PER_ALGO = 1_000
SAVED = Path(__file__).parent / "saved" / "builtin_orders.jsonl"
MEMORY = Path("/dev/shm")  # noqa: S108 - TemporaryDirectory makes a private folder in it
DAY = 86_400
#: What makes an order at the venue. A field that ``OrderRequest`` gets later is no change of these runs.
HANDED = (
    "client_order_id",
    "symbol",
    "side",
    "type",
    "qty",
    "limit_price",
    "tif",
    "reduce_only",
    "note",
)


# ---------------------------------------------------------------------- the orders


def order_case(rng: Draws, algo: str) -> Case:
    """One order of ``algo`` and its market, most often one the algorithm can plan."""
    case = twap_case(rng)
    while (case["stop"] - case["start"]) // case["interval"] > 12:
        case = twap_case(rng)
    if algo == "market" and not often(rng, 5):
        case["limit"] = None
    if algo == "limit" and case["limit"] is None and not often(rng, 5):
        case["limit"] = case["tick"] * rng.randint(1, 1_000)
    options: dict[str, Any] = {}
    if algo == "best-bid-ask" and often(rng, 70):
        options["touch"] = "wrong" if often(rng, 3) else rng.choice(("join", "take"))
    if algo == "vwap":
        if often(rng, 60):
            options["lookback_days"] = rng.choice((1, 3, 3, 4, 5, 6, 20, 21))
        if often(rng, 40):
            options["fallback"] = "twap"
        case["days"] = rng.choice((0, 3, 4, 5, 6, 6, 7))
        case["volumes"] = rng.randint(1, 10_000)
    if often(rng, 2):
        options["unknown"] = 1
    price = case["limit"] or case["tick"] * rng.randint(1, 1_000)
    case["bid"] = max(1, price + rng.choice((0, 0, 1, -1, 7, -7)))
    case["spread"] = rng.choice((1, 1, 2, case["tick"], 3 * case["tick"], 0, -1))
    if case["spread"] <= 0 and not often(rng, 20):
        case["spread"] = 1
    case["drift"] = rng.choice((0, 1, -1, case["tick"]))
    case["age"] = rng.choice((0, 0, 0, 0, 1, 5, 6)) if often(rng, 95) else None
    case["reference"] = None if often(rng, 8) else price
    case["late"] = rng.choice((0, 0, 0, 1, case["interval"] // 2))
    case["fills"] = often(rng, 75)
    del case["kind"]
    return {"algo": algo, "side": rng.choice(("BUY", "SELL")), "options": options} | case


def orders(algo: str) -> Iterator[Case]:
    """The 1,000 orders of one algorithm."""
    rng = random.Random(f"vth issue 1196, {algo}")  # noqa: S311 - repeatable cases, no secret
    for _ in range(PER_ALGO):
        yield order_case(rng, algo)


# ---------------------------------------------------------------------- the world of one order


def history(case: Case) -> History:
    """Earlier days with a volume in every slice, now and then with an empty one."""
    count = max(1, (case["stop"] - case["start"]) // case["interval"])
    rows = []
    for day in range(case.get("days", 0), 0, -1):
        for slot in range(count):
            volume = (case["volumes"] * (slot + 1) * (day + 2)) % 997
            when = at(case["start"] - DAY * day + case["interval"] * slot + 1)
            rows.append((when, Decimal(1), Decimal(volume)))
    return tuple(rows)


class Market:
    """The market source of one order: its touch moves with every reading."""

    def __init__(self, case: Case) -> None:
        self.case, self.bars, self.rules = case, history(case), constraints_of(case)
        self.readings = 0

    async def constraints(self, target: str, symbol: str) -> Constraints:
        return self.rules

    async def history(self, target: str, symbol: str, *, before: datetime) -> History:
        return tuple(bar for bar in self.bars if bar[0] < before)

    async def snapshot(self, target: str, symbol: str, moment: datetime) -> Snapshot:
        case, quote = self.case, None
        if case["age"] is not None:
            bid = max(1, case["bid"] + case["drift"] * self.readings)
            sides = number(bid, case["p"]), number(max(1, bid + case["spread"]), case["p"])
            stamp = moment - timedelta(seconds=case["age"])
            quote = Quote(SYMBOL, *sides, Decimal(1), Decimal(1), stamp)
        self.readings += 1
        return Snapshot(moment, self.rules, quote, (), number(case["reference"], case["p"]))


class Venue:
    """A connector service that takes every order; ``fills`` says whether they fill at once."""

    def __init__(self, fills: bool) -> None:
        self.fill, self.handed = fills, []
        self.book: dict[str, OrderRequest] = {}
        self.cancelled: list[str] = []

    async def submit(
        self, target: str, request: OrderRequest, *, dry_run: bool, reference_price: Any = None
    ) -> dict[str, Any]:
        values = [str(getattr(request, name)) for name in HANDED]
        self.handed.append([dry_run, *values, str(reference_price)])
        if dry_run:
            return {"would_submit": True, "risk": {"checks": []}}
        self.book[request.client_order_id] = request
        return {"ack": {"status": "FILLED" if self.fill else "NEW", "duplicate": False}}

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        gone = self.book if self.fill else self.cancelled
        return [{"client_order_id": key, "status": "NEW"} for key in self.book if key not in gone]

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        rows = self.book.items() if self.fill else ()
        fills = [{"fill_id": key, "client_order_id": key, "qty": str(r.qty)} for key, r in rows]
        return {"fills": fills if cursor is None else [], "cursor": "end"}

    async def cancel(self, target: str, client_order_id: str) -> None:
        self.cancelled.append(client_order_id)

    def halted(self, target: str) -> bool:
        return False

    def supports_quote(self, target: str) -> bool:
        return True

    def order_forms(self, target: str) -> tuple[Any, Any]:
        return tuple(OrderType), tuple(TimeInForce)


class Watched:
    """A built-in algorithm whose plan and decisions are written down as they are returned. Every other
    name is the algorithm's own."""

    def __init__(self, algo: Any) -> None:
        self._algo = algo
        self.plans: list[Any] = []
        self.decisions: list[Decision] = []
        planner = algo.plan_with_history
        self.plan_with_history = None if planner is None else self._watch(planner)
        self.plan = self._watch(algo.plan)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._algo, name)

    def _watch(self, planner: Any) -> Any:
        def plan(*args: Any) -> Any:
            self.plans.append(planner(*args))
            return self.plans[-1]

        return plan

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        decision = self._algo.decide(snapshot, state)
        self.decisions.append(decision)
        return decision


# ---------------------------------------------------------------------- the answers


def _seconds(moment: datetime, case: Case) -> int:
    """A time as whole seconds after the window's start; a part of a second fails."""
    seconds, rest = divmod(moment - at(case["start"]), timedelta(seconds=1))
    if rest:
        raise ValueError(f"{moment} is not a whole second of the window")
    return seconds


def written(decision: Decision, case: Case) -> list[Any]:
    """One decision in a few numbers."""
    if isinstance(decision, Send):
        child = decision.child
        kind = f"{child.order_type.value} {child.tif.value}"
        return [child.index, units(child.qty, case["q"]), units(child.price, case["p"]), kind]
    if isinstance(decision, Wait):
        return ["wait", _seconds(decision.until, case)]
    if isinstance(decision, Refuse):
        return ["refuse", decision.code]
    return ["finish", decision.reason]


def _document(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


async def _run(case: Case, parent: ParentOrder, home: Path, watched: Watched, dry: bool) -> Any:
    clock = [at(case["start"] - (1 if case["late"] else 0))]

    async def sleep_until(moment: datetime) -> None:
        clock[0] = moment + timedelta(seconds=case["late"])

    venue = Venue(case["fills"])
    engine = runtime.ExecutionRuntime(venue, Market(case), lambda: clock[0], sleep_until, home)
    with in_core(watched), mock.patch.object(runtime, "get_algo", return_value=watched):
        try:
            report = await engine.run(parent, dry_run=dry)
            plain: Any = report
        except ExecutionError as error:
            report = {"error": error.code, "message": str(error), "details": error.details}
            plain = error.details  # the whole report, of a run that left a rest
    if plain.get("schema") == "vt.exec.run.v1":
        # The one key that came later (EXP-R3). It is null here, and all the rest is as saved.
        assert plain.pop("execution_profile") is None
    text = _document([report, venue.handed, venue.cancelled]).replace(str(home), "<home>")
    return report, text


def answer(case: Case) -> dict[str, Any]:
    """What the code that is checked out makes of one order: the ``plan`` or the code of its refusal,
    the ``decisions`` of the live run, its ``state``, and the ``digest`` of both reports, of what was
    handed to the service and of the journal, which holds the plan's hash."""
    algo = stand_in(case["algo"])
    parent = replace(parent_of(case, algo.name), options=case["options"])
    folder = MEMORY if MEMORY.is_dir() else None
    with tempfile.TemporaryDirectory(dir=folder, prefix="vth-orders-") as name:
        home, dry, live = Path(name), Watched(algo), Watched(algo)
        first, text = asyncio.run(_run(case, parent, home, dry, True))
        second, more = asyncio.run(_run(case, parent, home, live, False))
        rows = [path.read_text("utf-8") for path in sorted(home.rglob("*.jsonl"))]
    # The revision of the connector contract is in the plan row; it is not the execution's to keep.
    left = re.sub(r'"contract_revision":\d+', "", "\n".join((text, more, *rows)))
    digest = hashlib.sha256(left.encode()).hexdigest()
    plan: Any = first.get("error")
    if live.plans:
        plan = [
            [
                _seconds(item.due_at, case),
                units(item.qty, case["q"]),
                item.price_rule.value,
                units(item.price, case["p"]),
            ]
            for item in live.plans[0]
        ]
    end = second.get("state") or second["error"]
    return {
        "plan": plan,
        "decisions": [written(item, case) for item in live.decisions],
        "end": end,
        "digest": digest[:20],
    }


# ---------------------------------------------------------------------- the file


def saved() -> tuple[str, list[tuple[Case, Mapping[str, Any]]]]:
    """The commit the file was made on, and each order with its answer."""
    first, *lines = SAVED.read_text("utf-8").splitlines()
    head = json.loads(first)
    columns = head["columns"]
    found = []
    for line in lines:
        values, answered = json.loads(line)
        case = {key: value for key, value in zip(columns, values, strict=True) if value != "-"}
        found.append((case, answered))
    return head["commit"], found


def main(commit: str) -> None:
    cases = [case for algo in ALGOS for case in orders(algo)]
    columns = list(dict.fromkeys(key for case in cases for key in case))
    with SAVED.open("w", encoding="utf-8") as file:
        file.write(_document({"commit": commit, "columns": columns}) + "\n")
        for case in cases:
            values = [case.get(key, "-") for key in columns]
            file.write(_document([values, answer(case)]) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
