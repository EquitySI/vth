"""The rules of an execution package, PKG-EXE-R1 to PKG-EXE-R5 (Spec 43 section 5), on the check that
judges a package: its judges against drawn answers, the walk of a run, and the whole check on the
fixtures."""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

import pytest

import vector_trading
from logic.every import AT_ONCE, CASES, drawn, every, examples_of
from logic.exec_adapter import answer
from logic.exec_cases import Draws, judge_decision_case, judge_plan_case
from logic.test_exec_profile_rules import SHAPE, EvenPace, Look, look
from logic.test_exec_rules import CAPPED, HALVES, describes, is_next_slice, text
from vector_trading.extensions.logic import process, step_wire
from vector_trading.extensions.logic.execution import RULES, check
from vector_trading.extensions.logic.report import BROKEN, HOLDS
from vector_trading.extensions.logic.steps import STEP_RULES, known_run, run_case, walk
from vector_trading.services.execution.algos.pace import follow
from vector_trading.services.execution.models import Finish, Wait
from vector_trading.services.execution.rules import Work, largest
from vector_trading.services.execution.step_check import (
    Place,
    RefusedStep,
    Step,
    StepView,
    TakeBack,
    check_step,
)

Case = dict[str, Any]
FIXTURES = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/execution"
SEED = 20261223
ALL_RULES = RULES + STEP_RULES
OLD_CALLS = {"validate", "plan", "decide"}
ALL_CALLS = OLD_CALLS | {"next_step"}


def verdicts(name: str) -> dict[str, str]:
    report = check(FIXTURES / name, count=60, seed=SEED)
    return {rule: report.state(rule) for rule in report.rules}


def broken(rule: str) -> dict[str, str]:
    return dict.fromkeys(RULES, HOLDS) | {rule: BROKEN}


def test_a_package_that_keeps_every_rule_passes() -> None:
    assert verdicts("good") == dict.fromkeys(RULES, HOLDS)
    assert verdicts("steps") == dict.fromkeys(ALL_RULES, HOLDS)


@pytest.mark.parametrize(("name", "calls"), [("good", OLD_CALLS), ("steps", ALL_CALLS)])
def test_only_a_package_of_revision_2_is_asked_for_a_step(name: str, calls: set[str]) -> None:
    asked = set()
    real = process.Process.ask

    def ask_(self: Any, request: str) -> Any:
        asked.add(json.loads(request)["call"])
        return real(self, request)

    with mock.patch.object(process.Process, "ask", ask_):
        check(FIXTURES / name, count=20, seed=SEED)
    assert asked == calls


def test_pkg_exe_r1_the_same_question_has_the_same_answer_in_two_processes() -> None:
    got = verdicts("not-pure")
    assert got == broken("PKG-EXE-R1"), f"PKG-EXE-R1: not-pure, expected it broken, got {got}"


@pytest.mark.parametrize("name", ["off-step", "short-plan"])
def test_pkg_exe_r2_a_package_that_plans_wrong_is_refused(name: str) -> None:
    got = verdicts(name)
    assert got == broken("PKG-EXE-R2"), f"PKG-EXE-R2: {name}, expected it broken, got {got}"


@pytest.mark.parametrize("name", ["wait-past", "send-other-slice"])
def test_pkg_exe_r3_a_package_that_decides_wrong_is_refused(name: str) -> None:
    got = verdicts(name)
    assert got == broken("PKG-EXE-R3"), f"PKG-EXE-R3: {name}, expected it broken, got {got}"


@pytest.mark.parametrize("name", ["steps-too-much", "steps-wait-past", "steps-not-pure"])
def test_pkg_exe_r4_a_package_that_steps_wrong_is_refused(name: str) -> None:
    got = verdicts(name)
    expected = dict.fromkeys(ALL_RULES, HOLDS) | {"PKG-EXE-R4": BROKEN}
    assert got == expected, f"PKG-EXE-R4: {name}, expected it broken, got {got}"


def test_pkg_exe_r5_a_package_whose_run_never_ends_is_refused() -> None:
    got = verdicts("steps-short")
    expected = dict.fromkeys(ALL_RULES, HOLDS) | {"PKG-EXE-R5": BROKEN}
    assert got == expected, f"PKG-EXE-R5: steps-short, expected it broken, got {got}"


JUDGED = HALVES | {"kind": "judge-plan", "validate": "returned", "plan": "returned"}
HALF = [[0, 0, 50, "market", None], [1, 300, 50, "market", None]]


@every(
    drawn(judge_plan_case),
    JUDGED | {"qty": 100, "slices": HALF},
    JUDGED | {"qty": 105, "slices": [HALF[0], [1, 300, 55, "market", None]]},
    JUDGED | {"qty": 110, "slices": HALF},
)
def test_pkg_exe_r2_the_judge_of_a_plan(case: Case) -> None:
    if case["qty"] % case["step"]:
        kept = case["validate"] == "EXEC_PARAM"
    elif case["validate"] != "returned" or case["plan"] != "returned":
        first = next(case[name] for name in ("validate", "plan") if case[name] != "returned")
        kept = first != "raised"
    else:
        kept = describes(case["slices"], case)
    got = answer(case)["outcome"]
    assert (got == "plan rule kept") == kept, text("PKG-EXE-R2", case, kept, got)


ASKED = CAPPED | {"kind": "judge-decision", "at": 80, "child": [0, 5, 9_995, "LIMIT"]}


@every(
    drawn(judge_decision_case),
    ASKED | {"decided": "wait", "until": 90},
    ASKED | {"decided": "wait", "until": 80},
    ASKED | {"decided": "send", "next": 1},
    ASKED | {"decided": "send"},
    ASKED | {"decided": "nothing"},
)
def test_pkg_exe_r3_the_judge_of_a_decision(case: Case) -> None:
    kept = {
        "wait": lambda: case["until"] > case["at"],
        "send": lambda: is_next_slice(case),
        "finish": lambda: True,
        "refuse": lambda: True,
        "nothing": lambda: False,
    }[case["decided"]]()
    got = answer(case)["outcome"]
    assert (got == "decision rule kept") == kept, text("PKG-EXE-R3", case, kept, got)


# ---------------------------------------------------------------------- contract revision 2


class Answered(NamedTuple):
    """A look at a run, and what an algorithm answers."""

    look: Look
    work: Work
    answer: Any


def answered(rng: Draws) -> Answered:
    case = look(rng)
    assert case.run.work.quote is not None
    quote = replace(case.run.work.quote, at=case.at)
    work = replace(case.run.work, at=case.at, orders=case.orders, qty=case.qty, quote=quote)
    rules, plan = work.constraints, case.run.plan
    price = rng.choice((quote.bid, quote.ask, quote.bid + rules.tick_size / 2, Decimal(0)))
    if price > 0 and rng.randint(0, 9):
        most = largest(case.run.profile, plan, work, price).qty
    else:
        most = rules.step_size
    qty = most + rules.step_size * rng.choice((0, 0, 0, 1, -1, Decimal("0.5")))
    limits = [end - timedelta(seconds=1) for _, end in plan.pieces] + [plan.end]
    until = rng.choice((*limits, case.at)) + rng.choice((0, 0, 1, -1)) * timedelta(microseconds=1)
    names = [order.client_order_id for order in case.orders]
    return Answered(
        case,
        work,
        rng.choice(
            (
                Place(qty, price, cross=bool(rng.randint(0, 1))),
                Place(qty, price, cross=bool(rng.randint(0, 1))),
                TakeBack(rng.choice((*names, "another"))),
                Wait(until),
                Finish("done"),
                None,
                "place",
            )
        ),
    )


def is_legal(case: Answered) -> bool:
    """Whether the answer is one legal step, from the rule itself."""
    work, plan, step = case.work, case.look.run.plan, case.answer
    rules, at = work.constraints, work.at
    if isinstance(step, Place):
        limit, buys = work.limit_price, work.side.value == "BUY"
        if step.price <= 0 or step.price % rules.tick_size:
            return False
        if limit is not None and (step.price > limit if buys else step.price < limit):
            return False
        if step.qty <= 0 or step.qty % rules.step_size or step.qty < rules.min_qty:
            return False
        if step.qty * step.price < rules.min_notional:
            return False
        second = timedelta(seconds=1)
        rests = any(start <= at and at + second < end for start, end in plan.pieces)
        most = largest(case.look.run.profile, plan, work, step.price).qty
        return step.qty <= most and (step.cross or rests)
    if isinstance(step, TakeBack):
        opened = {one.client_order_id for one in work.orders if one.state == "open"}
        return step.client_order_id in opened
    if isinstance(step, Wait):
        shuts = [end - timedelta(seconds=1) for _, end in plan.pieces]
        return at < step.until <= next((shut for shut in shuts if at < shut), plan.end)
    if isinstance(step, Finish):
        left = work.qty - sum((one.filled for one in work.orders), Decimal(0))
        touch = work.quote
        assert touch is not None
        settled = all(one.state == "settled" or one.qty == one.filled for one in work.orders)
        return settled and not any(
            left >= rules.min_qty and left >= rules.step_size and left * price >= rules.min_notional
            for price in (touch.bid if work.limit_price is None else _cheapest(work),)
        )
    return False


def _cheapest(work: Work) -> Decimal:
    """The lowest price at which the profile would place."""
    assert work.quote is not None and work.limit_price is not None
    if work.side.value == "BUY":
        return min(work.quote.bid, work.limit_price)
    if work.quote.bid >= work.limit_price:
        return work.quote.bid
    return max(work.quote.ask, work.limit_price)


@every(drawn(answered, size=128), parts=2)
def test_pkg_exe_r4_the_judge_of_a_step(case: Answered) -> None:
    run = case.look.run
    got = check_step(run.profile, run.plan, case.work, case.answer)
    legal = is_legal(case)
    said = f"PKG-EXE-R4: {run.about()} at {case.work.at} with {case.look.orders}: {case.answer}"
    assert isinstance(got, RefusedStep) != legal, f"{said}, legal: {legal}, got {got}"
    assert not legal or got == case.answer, f"{said}, got {got}"


#: One run is walked for so many of the cases that the gate asks for: it is a view, an answer and a
#: judgement at every look, 22 of them on average where anything may happen.
CASES_OF_A_RUN = 5


def every_run(test: Callable[[int], None]) -> Callable[[], None]:
    """The test on drawn runs, each by the seed that makes it again."""
    count = math.ceil(CASES / AT_ONCE / CASES_OF_A_RUN)
    return examples_of(test, drawn(lambda rng: rng.randint(0, 2**40)), (), count)


def broken_by(algo: Any, seed: int, *, smooth: bool, known: bool = False) -> dict[str, str]:
    """What the walk of one run finds, over the wire as a package answers."""
    rng, found = random.Random(seed), {}  # noqa: S311 - cases, no secret
    run = known_run(SHAPE, smooth=smooth)
    if not known:
        run = run_case(rng, SHAPE, 1, smooth=smooth)

    def question(view: StepView) -> dict[str, Any]:
        crossed = step_wire.read_view(json.loads(json.dumps(step_wire.write_view(view))))
        assert crossed == view, "a view changed on its way"
        return {"step": json.loads(json.dumps(step_wire.write_step(algo.next_step(crossed))))}

    walk(rng, run, question, lambda rule, said, state: found.update({rule: f"{state}: {said}"}))
    return found


@every_run
def test_pkg_exe_r4_an_even_pace_steps_legally_in_every_run(seed: int) -> None:
    found = broken_by(EvenPace(), seed, smooth=False)
    assert not found, f"PKG-EXE-R4: seed {seed}: {found}"


@every_run
def test_pkg_exe_r5_an_even_pace_places_the_whole_order_in_every_run(seed: int) -> None:
    found = broken_by(EvenPace(), seed, smooth=True)
    assert not found, f"PKG-EXE-R5: seed {seed}: {found}"


class Forgets(EvenPace):
    """It never places the last slice."""

    def next_step(self, view: StepView) -> Step:
        step = follow(view)
        return Wait(view.next_at) if view.past + 1 >= view.slices and _places(step) else step


def _places(step: Step) -> bool:
    return isinstance(step, Place)


@every_run
def test_pkg_exe_r5_a_run_that_never_places_the_last_slice_is_found(seed: int) -> None:
    found = broken_by(Forgets(), seed, smooth=True)
    assert set(found) == {"PKG-EXE-R5"}, f"PKG-EXE-R5: seed {seed}, expected it broken: {found}"


def test_pkg_exe_r4_the_example_of_the_rule() -> None:
    """2 is missing and 1 may go out: placing 1 is the step."""
    assert broken_by(EvenPace(), 1, smooth=False, known=True) == {}
