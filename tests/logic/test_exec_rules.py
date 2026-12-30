"""The execution plan rules EXE-R3 to EXE-R8 (Spec 43 section 3) on the real code, one test per rule;
a failure starts with the rule. What a rule expects is worked out here from the whole numbers of the
case, never with the code under test."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from exec_algos import SAVED_NAMES, in_core, stand_in

from logic import saved
from logic.every import drawn, every
from logic.exec_adapter import (
    EXTERNAL,
    SYMBOL,
    External,
    answer,
    at,
    constraints_of,
    installed,
    number,
    parent_of,
    planned,
    slices_of,
    units,
)
from logic.exec_cases import child_case, plan_case, twap_case, workable_case
from vector_trading.connectors.models import Constraints, OrderType, Quote, TimeInForce
from vector_trading.services.execution.algos import history_planner
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParam,
    ExecutionPluginError,
)
from vector_trading.services.execution.models import (
    Child,
    Finish,
    ParentOrder,
    ParentState,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
)
from vector_trading.services.execution.plan import validate_plan
from vector_trading.services.execution.runtime import ExecutionRuntime
from vector_trading.services.execution.testing import FakeClock, ScriptedSource, run_algo

Case = dict[str, Any]
PLACES = {"q": 0, "p": 0}


def text(rule: str, case: Case, expected: object, got: object) -> str:
    return f"{rule}: {case}, expected {expected}, got {got}"


# ---------------------------------------------------------------------- the child of a slice


def is_next_slice(case: Case) -> bool:
    """The child is the next unsent slice, and its limit price no worse than the parent's."""
    if case["next"] >= len(case["slices"]):
        return False
    _, _, planned_qty, rule, planned_price = case["slices"][case["next"]]
    index, qty, price, order_type = case["child"]
    if (index, qty) != (case["next"], planned_qty):
        return False
    if rule == "market":
        return order_type == "MARKET"
    if order_type != "LIMIT" or planned_price not in (None, price):
        return False
    limit = case["limit"]
    if limit is None:
        return True
    return price <= limit if case["side"] == "BUY" else price >= limit


TOUCH = [[0, 0, 5, "touch-join", None]]
CAPPED = {"kind": "child", "side": "BUY", "limit": 10_000, "slices": TOUCH, "next": 0} | PLACES
CAPPED |= {"p": 2}


@every(
    drawn(child_case),
    CAPPED | {"child": [0, 5, 9_995, "LIMIT"]},
    CAPPED | {"child": [0, 5, 10_001, "LIMIT"]},
    CAPPED | {"child": [0, 6, 9_995, "LIMIT"]},
    CAPPED | {"child": [0, 5, 9_999, "LIMIT"], "side": "SELL"},
)
def test_exe_r3_only_the_next_slice_within_the_limit_is_sent(case: Case) -> None:
    expected = is_next_slice(case)
    got = answer(case)["outcome"]
    assert (got == "child sent") == expected, text("EXE-R3", case, expected, got)


class Venue:
    """A service that writes down what is submitted and refuses nothing."""

    def __init__(self) -> None:
        self.submitted: list[Any] = []

    async def submit(self, target: str, request: Any, **_: Any) -> dict[str, Any]:
        self.submitted.append(request)
        return {"status": "FILLED", "would_submit": True, "duplicate": False}

    def order_forms(self, target: str) -> tuple[Any, Any]:
        return tuple(OrderType), tuple(TimeInForce)

    async def fills(self, *_: Any, **__: Any) -> dict[str, Any]:
        return {"fills": [], "next_cursor": None}

    async def orders(self, *_: Any, **__: Any) -> dict[str, Any]:
        return {"orders": [], "next_cursor": None}


class Deviating(External):
    """Plans one touch-priced slice of 5 and sends the child it is given."""

    def __init__(self, qty: str, price: str) -> None:
        super().__init__((Slice(0, at(0), Decimal(5), "touch-join", None),))
        self._child = Child(0, Decimal(qty), Decimal(price), OrderType.LIMIT, TimeInForce.IOC)

    def decide(self, snapshot: Snapshot, state: ParentState) -> Send:
        return Send(self._child)


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(
    ("qty", "price"), [("5", "100.05"), ("6", "99.95")], ids=["price", "quantity"]
)
def test_exe_r3_a_deviating_child_is_refused_before_the_submit(
    tmp_path: Path, qty: str, price: str, dry_run: bool
) -> None:
    """The whole runtime with a journal on disk: ``EXEC_PLUGIN`` and 0 writes to the venue."""
    order = PLACES | {"p": 2, "qty": 5, "step": 1, "limit": 10_000, "stop": 600}
    parent, constraints = parent_of(order, EXTERNAL), constraints_of(order)
    touch = Quote(SYMBOL, Decimal("99.95"), Decimal("100.05"), Decimal(1), Decimal(1), at(0))
    market = Snapshot(at(0), constraints, touch, (), Decimal(100))
    clock, venue = FakeClock(at(0)), Venue()
    source = ScriptedSource([market])
    runtime = ExecutionRuntime(venue, source, clock, clock.sleep_until, tmp_path)
    with installed(Deviating(qty, price)), pytest.raises(ExecutionPluginError) as refused:
        asyncio.run(runtime.run(parent, dry_run=dry_run))
    assert (refused.value.code, venue.submitted) == ("EXEC_PLUGIN", [])
    reason = "price rule" if qty == "5" else "plan deviation"
    assert refused.value.details["reason"] == reason


# ---------------------------------------------------------------------- the plan of a parent


def describes(slices: Sequence[Sequence[Any]], case: Case) -> bool:
    """The rows sum to the quantity, are numbered from 0, due in the window and above 0."""
    return (
        len(slices) > 0
        and sum(row[2] for row in slices) == case["qty"]
        and all(
            row[0] == index and case["start"] <= row[1] < case["stop"] and row[2] > 0
            for index, row in enumerate(slices)
        )
    )


HALVES = PLACES | {"kind": "plan", "q": 2, "step": 10, "start": 0, "stop": 600}


@every(
    drawn(plan_case),
    HALVES | {"qty": 100, "slices": [[0, 0, 50, "market", None], [1, 300, 50, "market", None]]},
    HALVES | {"qty": 105, "slices": [[0, 0, 50, "market", None], [1, 300, 55, "market", None]]},
)
def test_exe_r4_an_accepted_plan_describes_a_parent_on_the_step(case: Case) -> None:
    got = answer(case)
    if case["qty"] % case["step"]:
        assert got.get("code") == "EXEC_PARAM", text("EXE-R4", case, "EXEC_PARAM", got)
    else:
        expected = describes(case["slices"], case)
        assert (got["outcome"] == "plan accepted") == expected, text("EXE-R4", case, expected, got)


class Unasked(External):
    """Fails when it is asked anything: the refusal is not its own."""

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        raise AssertionError("the algorithm was asked about a parent off the step")


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("algo", [External, Unasked])
def test_exe_r4_a_parent_off_the_step_leaves_no_plan_row_and_no_order(
    tmp_path: Path, algo: type[External], dry_run: bool
) -> None:
    """1.05 at step 0.1, planned as 0.5 + 0.55, through the whole runtime with a journal on disk."""
    order = PLACES | {"q": 2, "qty": 105, "step": 10, "stop": 600}
    parent, constraints = parent_of(order, EXTERNAL), constraints_of(order)
    halves = [[0, 0, 50, "market", None], [1, 300, 55, "market", None]]
    market = Snapshot(at(0), constraints, None, (), Decimal(100))
    clock, venue = FakeClock(at(0)), Venue()
    runtime = ExecutionRuntime(venue, ScriptedSource([market]), clock, clock.sleep_until, tmp_path)
    planned_by = algo(slices_of(order | {"slices": halves}))
    with installed(planned_by), pytest.raises(ExecutionParam) as refused:
        asyncio.run(runtime.run(parent, dry_run=dry_run))
    assert (refused.value.code, refused.value.details["field"]) == ("EXEC_PARAM", "qty")
    assert venue.submitted == []
    assert list(tmp_path.rglob("*")) == []


# ---------------------------------------------------------------------- the largest workable count


def largest(case: Case) -> int:
    """The smallest slice that clears both minimums is a whole number of steps; so many of them fit."""
    step, price, notional = case["step"], case["price"], case["min_notional"]
    lots = max(1, -(-case["min_qty"] // step))
    if price is not None:
        lots = max(lots, -(-notional // (step * price)))
    return min(case["n"], case["qty"] // (lots * step))


def walk_is_short(case: Case) -> bool:
    """At most 1,024 steps from the bound, which is the two divisions, down to the answer."""
    bound = case["n"]
    if case["min_qty"] > 0:
        bound = min(bound, case["qty"] // case["min_qty"])
    if case["price"] is not None and case["min_notional"] > 0:
        bound = min(bound, case["qty"] * case["price"] // case["min_notional"])
    return bound <= largest(case) + 1024


def check_largest(rule: str, case: Case) -> None:
    expected, got = largest(case), answer(case)["n"]
    assert got == expected, text(rule, case, expected, got)


ORDER = PLACES | {"kind": "workable", "q": 1, "step": 10, "min_qty": 15, "min_notional": 0}
ORDER |= {"price": None}
#: 3,000 at step 1 and minimum 1.5 over 2,000 slices: a walk of 500 steps to 1,500.
WALK_500 = ORDER | {"qty": 30_000, "n": 2_000}
#: 30,000 over 20,000 slices: a walk of 5,000 steps to 15,000.
WALK_5000 = ORDER | {"qty": 300_000, "n": 20_000}
#: 2 at step 1 with no minimum quantity over 3 slices: a slice is still a step at least, so 2.
NO_MINIMUM = ORDER | {"qty": 20, "min_qty": 0, "n": 3}


@every(drawn(workable_case), WALK_500, WALK_5000, NO_MINIMUM)
def test_exe_r5_the_largest_workable_count_is_named(case: Case) -> None:
    check_largest("EXE-R5", case)


@every(drawn(workable_case), WALK_500, NO_MINIMUM)
def test_exe_r7_the_largest_workable_count_after_a_short_walk(case: Case) -> None:
    if walk_is_short(case):
        check_largest("EXE-R7", case)


@every(drawn(workable_case), WALK_500)
def test_exe_r8_the_largest_workable_count_with_a_minimum_quantity(case: Case) -> None:
    if walk_is_short(case) and case["min_qty"] > 0:
        check_largest("EXE-R8", case)


# ---------------------------------------------------------------------- the built-in algorithms


def sessions(case: Case) -> tuple[tuple[datetime, Decimal, Decimal], ...]:
    """Four earlier days with a volume in every slice of the window, for ``vwap``."""
    count = (case["stop"] - case["start"]) // case["interval"]
    return tuple(
        (
            at(case["start"] - 86_400 * day + case["interval"] * slot + 1),
            Decimal(1),
            Decimal(volume),
        )
        for day in range(4, 0, -1)
        for slot in range(count)
        for volume in (1 + (slot * case["qty"] + day) % 5,)
    )


def builtin_case(rng: Any) -> Case:
    return twap_case(rng) | {"algo": rng.choice(SAVED_NAMES)}


TEN = PLACES | {"kind": "twap", "step": 10, "min_qty": 10, "min_notional": 0, "tick": 1}
TEN |= {"q": 1, "qty": 100, "limit": None, "start": 0, "stop": 180, "interval": 60, "algo": "twap"}


def rows(slices: Sequence[Slice], case: Case) -> list[list[int | None]]:
    seconds = [(item.due_at - at(0)) // timedelta(seconds=1) for item in slices]
    return [
        [item.index, due, units(item.qty, case["q"])]
        for item, due in zip(slices, seconds, strict=True)
    ]


@every(drawn(builtin_case), TEN, TEN | {"qty": 105}, *(TEN | {"algo": n} for n in SAVED_NAMES))
def test_exe_r6_every_built_in_plan_describes_its_parent(case: Case) -> None:
    algo, bars = stand_in(case["algo"]), ()
    planner = history_planner(algo)
    if planner is not None and case["stop"] - case["start"] >= case["interval"]:
        bars = sessions(case)
    parent, constraints = parent_of(case, algo.name), constraints_of(case)
    refused = None
    try:
        with in_core(algo):
            planned(parent, constraints, bars)
    except ExecutionError as error:
        refused = error.code
    if case["qty"] % case["step"]:
        assert refused == "EXEC_PARAM", text("EXE-R6", case, "EXEC_PARAM", refused or "accepted")
    if refused is not None:
        return
    slices = planner(parent, constraints, bars) if planner else algo.plan(parent, constraints)
    got = rows(slices, case)
    assert describes(got, case), text("EXE-R6", case, "a plan of the parent", got)


@every(drawn(twap_case), TEN)
def test_exe_r6_twap_gives_equal_slices_and_the_rest_to_the_last(case: Case) -> None:
    count = (case["stop"] - case["start"]) // case["interval"]
    each = case["qty"] // (count * case["step"]) * case["step"] if count else 0
    tick_ok = case["limit"] is None or case["limit"] % case["tick"] == 0
    plannable = tick_ok and case["qty"] % case["step"] == 0 and each >= max(1, case["min_qty"])
    got = answer(case)
    if not plannable:
        assert got["outcome"] != "twap planned", text("EXE-R6", case, "a refusal", got)
        return
    due = [case["start"] + case["interval"] * index for index in range(count)]
    sizes = [each] * (count - 1) + [case["qty"] - each * (count - 1)]
    expected = [[index, due[index], sizes[index]] for index in range(count)]
    found = [row[:3] for row in got.get("slices", [])]
    assert found == expected, text("EXE-R6", case, expected, found or got)


@every(drawn(twap_case), TEN)
def test_exe_r6_twap_sends_what_it_planned(case: Case) -> None:
    """The plan and the decisions are worked out apart, so the walk compares them."""
    if answer(case)["outcome"] != "twap planned":
        return
    algo, parent, constraints = stand_in("twap"), parent_of(case, "twap"), constraints_of(case)
    slices = algo.plan(parent, constraints)
    price = number(case["limit"] or 1, case["p"])
    moments = [at(case["start"] - 1), *(item.due_at for item in slices), parent.window.end]
    market = [Snapshot(moment, constraints, None, (), price) for moment in moments]
    decisions = run_algo(algo, parent, market)
    first, *sends = decisions
    assert first == Wait(slices[0].due_at), text("EXE-R6", case, "Wait", first)
    for item, decision in zip(slices, sends, strict=False):
        if isinstance(decision, Refuse):
            small = item.qty * price < constraints.min_notional
            assert small, text("EXE-R6", case, "Send", decision)
            return
        sent = (decision.child.index, decision.child.qty, decision.child.price)
        wanted = (item.index, item.qty, item.price)
        assert sent == wanted, text("EXE-R6", case, wanted, sent)
    assert sends[-1] == Finish("plan-complete"), text("EXE-R6", case, "Finish", sends[-1])


# ---------------------------------------------------------------------- the proved model


def test_saved_exec_answers() -> None:
    """The real code answers as the proved model did."""
    for case, expected in saved.answers("exec"):
        got = answer(case)
        assert got == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


def test_the_range_of_the_proofs_fits_the_decimal_context() -> None:
    """The model has whole numbers; the code divides Decimals of 28 digits. Largest case of the range:
    12 decimal places and a quantity one unit short of the next slice size."""
    case = TEN | {"q": 12, "p": 12, "step": 1, "min_qty": 0, "qty": 10**15 * 7 - 1, "stop": 420}
    got = answer(case)
    assert [row[2] for row in got["slices"]] == [10**15 - 1] * 6 + [10**15 + 5]
    parent = parent_of(case, "twap")
    validate_plan(parent, slices_of(case | got), "twap")
