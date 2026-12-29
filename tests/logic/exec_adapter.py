"""Answers the shared cases of ``exec_cases`` with the real code: one JSON object per line in and out.

python3 -m logic.exec_adapter        (in the folder tests)
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

from exec_algos import stand_in

import vector_trading
from vector_trading.connectors.models import Constraints, OrderType, TimeInForce
from vector_trading.extensions.logic.execution import Reply, judge_decision, judge_plan
from vector_trading.services.execution import plugins, runtime
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParam,
    ExecutionPluginError,
    ExecutionSliceTooSmall,
)
from vector_trading.services.execution.models import (
    Child,
    Decision,
    Finish,
    History,
    ParentOrder,
    Refuse,
    Send,
    Slice,
    Wait,
    Window,
)
from vector_trading.services.execution.plan import largest_workable_n, validate_plan
from vector_trading.services.execution.runtime import ExecutionRuntime

Case = dict[str, Any]
Answer = dict[str, Any]

# An installed core of another checkout would answer for the wrong code.
HERE = Path(__file__).resolve().parents[2]
if Path(vector_trading.__file__).resolve().parents[1] != HERE:
    raise RuntimeError(f"vector_trading is {vector_trading.__file__}, not the one in {HERE}")

SYMBOL = "BTCUSDT"
EXTERNAL = "outside"
START = datetime(2026, 1, 5, tzinfo=UTC)
PLENTY = Decimal(10) ** 15
REASONS = {
    "extra slice": "child extra slice",
    "plan deviation": "child plan deviation",
    "price rule": "child price rule",
}
#: The part of a plan or parent refusal's message that is only in the refusal it stands for.
WHY = {
    "planned no slice": "no slice",
    "not the parent's": "total",
    "planned slice index": "index",
    "outside the window": "due",
    "non-positive slice": "slice qty",
    "not a multiple of step_size": "qty",
}


def number(value: int | None, places: int) -> Decimal | None:
    """``value`` units of 10^-places, exactly."""
    return None if value is None else Decimal(value).scaleb(-places)


def units(value: Decimal | None, places: int) -> int | None:
    """The other way round; a part of a unit is an error of the code or of the case."""
    if value is None:
        return None
    whole = value.scaleb(places)
    if whole != int(whole):
        raise ValueError(f"{value} is not a whole number of 10^-{places}")
    return int(whole)


def at(seconds: int) -> datetime:
    return START + timedelta(seconds=seconds)


def slices_of(case: Case) -> tuple[Slice, ...]:
    return tuple(
        Slice(index, at(due), number(qty, case["q"]), rule, number(price, case["p"]))
        for index, due, qty, rule, price in case["slices"]
    )


def parent_of(case: Case, algo: str) -> ParentOrder:
    """The parent of a case. What a kind of case does not have cannot matter to its answer."""
    interval = case.get("interval")
    return ParentOrder(
        parent_id="p1",
        account="fake:main",
        symbol=SYMBOL,
        side=case.get("side", "BUY"),
        qty=number(case.get("qty", 1), case["q"]),
        limit_price=number(case.get("limit"), case["p"]),
        window=Window(
            at(case.get("start", 0)),
            at(case.get("stop", 600)),
            None if interval is None else timedelta(seconds=interval),
        ),
        algo=algo,
    )


def constraints_of(case: Case) -> Constraints:
    return Constraints(
        symbol=SYMBOL,
        tick_size=number(case.get("tick", 1), case["p"]),
        step_size=number(case["step"], case["q"]),
        min_qty=number(case.get("min_qty", 0), case["q"]),
        max_qty=PLENTY,
        min_notional=number(case.get("min_notional", 0), case["q"] + case["p"]),
    )


def child_of(case: Case) -> Child:
    index, qty, price, order_type = case["child"]
    return Child(
        index,
        number(qty, case["q"]),
        number(price, case["p"]),
        OrderType(order_type),
        TimeInForce.DAY,
    )


# ---------------------------------------------------------------------- the runtime's own path


class Accepted(Exception):
    """The runtime read its clock: the plan is accepted and its journal row is next."""


class External:
    """An installed algorithm that plans what the case says and refuses nothing, like one whose
    author forgot the step."""

    name = EXTERNAL
    version = "1"
    needs_touch = True  # the plans of the cases hold every price rule

    def __init__(self, slices: tuple[Slice, ...]) -> None:
        self._slices = slices

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        """Refuses nothing."""

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        return self._slices


class Source:
    """The market source of one parent: the constraints of the case and its bars."""

    def __init__(self, constraints: Constraints, bars: History) -> None:
        self._constraints = constraints
        self._bars = bars

    async def constraints(self, target: str, symbol: str) -> Constraints:
        return self._constraints

    async def history(self, target: str, symbol: str, *, before: datetime) -> History:
        return self._bars


class Declared:
    """All of the service that a plan reads: the venue takes every order."""

    def order_forms(self, target: str) -> tuple[Any, Any]:
        return tuple(OrderType), tuple(TimeInForce)


@contextmanager
def installed(algo: Any) -> Iterator[None]:
    """``algo`` as the one installed algorithm of the package ``community``."""
    with (
        mock.patch.dict(plugins._packages, {algo.name: "community"}),
        mock.patch.object(runtime, "get_algo", return_value=algo),
    ):
        yield


def planned(parent: ParentOrder, constraints: Constraints, bars: History = ()) -> None:
    """``ExecutionRuntime.run`` up to the plan row: returns when the plan is accepted, and raises what
    the runtime raises when it is refused. Nothing is written and nothing sent: the service only says
    what its venue takes, and the clock, which is read for the plan row, ends the run."""

    def clock() -> datetime:
        raise Accepted

    async def sleep(moment: datetime) -> None:
        raise AssertionError("the runtime slept before its plan")

    home = Path("/nonexistent/vth-logic")
    run = ExecutionRuntime(Declared(), Source(constraints, bars), clock, sleep, home).run(parent)
    try:
        run.send(None)
    except Accepted:
        return
    finally:
        run.close()
    raise AssertionError("the runtime neither accepted nor refused the plan")


def sent(parent: ParentOrder, child: Child, slices: tuple[Slice, ...], index: int) -> None:
    """``_check_child``: returns when the child may be sent. It reads nothing of the runtime."""
    object.__new__(ExecutionRuntime)._check_child(parent, child, slices, index)


# ---------------------------------------------------------------------- one answer per kind


def why_of(error: ExecutionError) -> str:
    return next(why for text, why in WHY.items() if text in str(error))


def child(case: Case) -> Answer:
    try:
        sent(parent_of(case, "twap"), child_of(case), slices_of(case), case["next"])
    except ExecutionPluginError as error:
        return {"outcome": REASONS[error.details["reason"]]}
    return {"outcome": "child sent"}


def plan(case: Case) -> Answer:
    try:
        with installed(External(slices_of(case))):
            planned(parent_of(case, EXTERNAL), constraints_of(case))
    except ExecutionError as error:
        return {"outcome": "plan refused", "code": error.code, "why": why_of(error)}
    return {"outcome": "plan accepted"}


def workable(case: Case) -> Answer:
    got = largest_workable_n(
        qty=number(case["qty"], case["q"]),
        step=number(case["step"], case["q"]),
        min_qty=number(case["min_qty"], case["q"]),
        min_notional=number(case["min_notional"], case["q"] + case["p"]),
        reference_price=number(case["price"], case["p"]),
        n=case["n"],
    )
    word = "none" if got <= 0 else "all" if got == case["n"] else "fewer"
    return {"outcome": f"workable {word}", "n": got}


def twap(case: Case) -> Answer:
    parent, constraints, algo = parent_of(case, "twap"), constraints_of(case), stand_in("twap")
    try:
        algo.validate(parent, constraints)
        slices = algo.plan(parent, constraints)
        validate_plan(parent, slices, algo.name)
    except ExecutionSliceTooSmall as error:
        return {"outcome": "twap too small", "n": error.details["max_n"]}
    except ExecutionParam as error:
        return {"outcome": "twap refused", "why": error.details["field"]}
    rows = [
        [
            item.index,
            int((item.due_at - START).total_seconds()),
            units(item.qty, case["q"]),
            item.price_rule.value,
            units(item.price, case["p"]),
        ]
        for item in slices
    ]
    return {"outcome": "twap planned", "slices": rows}


def reply_of(text: str) -> Reply:
    if text == "returned":
        return Reply()
    return Reply(raised="ValueError") if text == "raised" else Reply(code=text)


def package_plan(case: Case) -> Answer:
    parent, constraints = parent_of(case, EXTERNAL), constraints_of(case)
    replies = reply_of(case["validate"]), reply_of(case["plan"])
    broken = judge_plan(parent, constraints, *replies, slices_of(case))
    return {"outcome": "plan rule kept" if broken is None else "plan rule broken"}


def decision_of(case: Case) -> Decision | None:
    if case["decided"] == "send":
        return Send(child_of(case))
    if case["decided"] == "wait":
        return Wait(at(case["until"]))
    if case["decided"] == "finish":
        return Finish("plan-complete")
    return Refuse("EXEC_PARAM", "no") if case["decided"] == "refuse" else None


def package_decision(case: Case) -> Answer:
    parent, slices = parent_of(case, "twap"), slices_of(case)
    broken = judge_decision(parent, slices, case["next"], at(case["at"]), decision_of(case))
    return {"outcome": "decision rule kept" if broken is None else "decision rule broken"}


KINDS: dict[str, Callable[[Case], Answer]] = {
    "child": child,
    "plan": plan,
    "workable": workable,
    "twap": twap,
    "judge-plan": package_plan,
    "judge-decision": package_decision,
}


def answer(case: Case) -> Answer:
    return KINDS[case["kind"]](case)


if __name__ == "__main__":
    for line in sys.stdin:
        sys.stdout.write(json.dumps(answer(json.loads(line)), separators=(",", ":")) + "\n")
