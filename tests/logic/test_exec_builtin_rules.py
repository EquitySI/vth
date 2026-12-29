"""The rule EXE-R15 (Spec 43 section 3) on the real code: a change of how an algorithm is asked changes no
order of the five built-ins. The answers were saved by ``builtin_orders`` with the code of the base commit
of issue 1196, before the first change of it."""

from __future__ import annotations

import pytest

from logic import builtin_orders
from logic.exec_adapter import constraints_of, parent_of, units
from vector_trading.services.execution.algos import BUILTIN_ALGOS

ADVICE = (
    "A bug: fix the code. The saved answers are the code before the change; making them again would "
    "hide what changed."
)


@pytest.fixture(scope="module")
def saved() -> dict[str, list]:
    _, found = builtin_orders.saved()
    return {algo: [row for row in found if row[0]["algo"] == algo] for algo in builtin_orders.ALGOS}


@pytest.mark.parametrize("algo", builtin_orders.ALGOS)
def test_exe_r15_a_built_in_plans_and_decides_as_before(algo: str, saved: dict[str, list]) -> None:
    rows = saved[algo]
    assert len(rows) == builtin_orders.PER_ALGO
    for case, expected in rows:
        got = builtin_orders.answer(case)
        assert got == expected, f"EXE-R15: {case}, expected {expected}, got {got}. {ADVICE}"


def test_exe_r15_ten_in_three_slices_are_3_3_and_4() -> None:
    """The example of the rule: ``twap``, quantity 10, step 1, three slices."""
    case = {"q": 0, "p": 0, "qty": 10, "step": 1, "min_qty": 1, "start": 0, "stop": 180}
    case["interval"] = 60
    slices = BUILTIN_ALGOS["twap"].plan(parent_of(case, "twap"), constraints_of(case))
    assert [units(item.qty, 0) for item in slices] == [3, 3, 4]


def test_the_saved_orders_show_every_kind_of_end(saved: dict[str, list]) -> None:
    """Refused orders alone would show nothing: at least two in five of each algorithm are planned, and they
    are the orders of the generator, of no hand."""
    assert set(saved) == set(builtin_orders.ALGOS)
    for algo, rows in saved.items():
        planned = [answer for _, answer in rows if isinstance(answer["plan"], list)]
        assert len(planned) >= 400, algo
        assert {"DONE", "EXEC_UNFILLED"} <= {answer["end"] for answer in planned}, algo
        assert [case for case, _ in rows] == list(builtin_orders.orders(algo)), algo
