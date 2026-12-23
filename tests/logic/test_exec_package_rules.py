"""The rules of an execution package, PKG-EXE-R1 to PKG-EXE-R3 (Spec 43 section 5), on the check that
judges a package: its two judges against drawn answers, and the whole check on the fixtures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import vector_trading
from logic.every import drawn, every
from logic.exec_adapter import answer
from logic.exec_cases import judge_decision_case, judge_plan_case
from logic.test_exec_rules import CAPPED, HALVES, describes, is_next_slice, text
from vector_trading.extensions.logic.execution import RULES, check
from vector_trading.extensions.logic.report import BROKEN, HOLDS

Case = dict[str, Any]
FIXTURES = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/execution"
SEED = 20261223


def verdicts(name: str) -> dict[str, str]:
    report = check(FIXTURES / name, count=60, seed=SEED)
    return {rule: report.state(rule) for rule in RULES}


def broken(rule: str) -> dict[str, str]:
    return dict.fromkeys(RULES, HOLDS) | {rule: BROKEN}


def test_a_package_that_keeps_every_rule_passes() -> None:
    assert verdicts("good") == dict.fromkeys(RULES, HOLDS)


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
