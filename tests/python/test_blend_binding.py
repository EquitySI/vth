"""``_core.blend_weights`` (Spec 40 section 4) as Python calls it: the shape of the answer, the
named problems, the errors and the same bits on every run and in another process.

The methods and limits themselves are tested in ``crates/vt-core/src/blend.rs``.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

import pytest

from vector_trading import _core
from vector_trading.errors import ConfigError

RETURNS = {
    "trend": [0.010, -0.012, 0.018, -0.020, 0.011, 0.004, -0.007],
    "carry": [0.030, -0.020, 0.050, -0.030, 0.001, 0.012, -0.015],
    "reversal": [-0.004, 0.006, 0.001, 0.003, -0.009, 0.002, 0.005],
}
PREVIOUS = {"trend": 0.4, "carry": 0.4, "reversal": 0.2}


def blend(
    returns: Mapping[str, Sequence[float]] = RETURNS,
    method: str = "risk_parity",
    cap: float = 0.8,
    floor: float = 0.01,
    max_change: float = 0.1,
    previous: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    return _core.blend_weights(returns, method, cap, floor, max_change, previous)


def hexed(found: dict[str, Any]) -> dict[str, Any]:
    """Every number as its exact bits."""
    return {
        key: {name: value.hex() for name, value in found[key].items()}
        for key in ("weights", "risk_shares")
    }


def test_the_answer_has_the_four_keys_and_members_in_name_order() -> None:
    found = blend()
    assert list(found) == ["weights", "risk_shares", "fallback", "problems"]
    assert list(found["weights"]) == ["carry", "reversal", "trend"]
    assert list(found["risk_shares"]) == ["carry", "reversal", "trend"]
    assert found["fallback"] is None
    assert found["problems"] == []
    assert math.isclose(sum(found["weights"].values()), 1.0, abs_tol=1e-12)
    for share in found["risk_shares"].values():
        assert math.isclose(share, 1 / 3, abs_tol=1e-8)


def test_each_method_and_any_mapping() -> None:
    equal = blend(MappingProxyType(RETURNS), "equal", cap=1.0)
    assert equal["weights"] == pytest.approx(dict.fromkeys(RETURNS, 1 / 3))
    inverse = blend({k: tuple(v) for k, v in RETURNS.items()}, "inverse_vol", cap=1.0)
    assert inverse["weights"]["reversal"] > inverse["weights"]["carry"]


def test_the_cap_the_floor_and_the_change_cap() -> None:
    capped = blend(method="inverse_vol", cap=0.4)
    assert max(capped["weights"].values()) <= 0.4 + 1e-12
    stepped = blend(method="inverse_vol", cap=0.8, previous=PREVIOUS)
    moves = [abs(stepped["weights"][k] - PREVIOUS[k]) for k in PREVIOUS]
    assert max(moves) == pytest.approx(0.1)
    floored = blend(method="inverse_vol", cap=0.8, floor=0.2)
    assert list(floored["weights"]) == ["reversal", "trend"]


def test_a_singular_covariance_names_its_fallback() -> None:
    twice = [2 * x for x in RETURNS["trend"]]
    found = blend({"a": RETURNS["trend"], "b": twice}, cap=1.0)
    assert found["fallback"] == "inverse_vol"
    assert found["weights"] == pytest.approx({"a": 2 / 3, "b": 1 / 3})


@pytest.mark.parametrize(
    ("returns", "options", "problem"),
    [
        ({}, {}, "there are no members"),
        ({"a": []}, {}, "'a' has 0 return(s)"),
        ({"a": [0.1, math.nan], "b": [0.1, 0.2]}, {}, "'a' has a return that is not a finite"),
        ({"a": [0.1, 0.2], "b": [math.inf, 0.2]}, {}, "'b' has a return that is not a finite"),
        ({"a": [0.1, -math.inf]}, {}, "not a finite number at position 1"),
        ({"a": [0.1, 0.2, 0.3], "b": [0.1, 0.2]}, {}, "different numbers of returns"),
        ({"a": [0.0, 0.0, 0.0], "b": [0.1, 0.2, 0.1]}, {}, "'a' does not move"),
        ({"a": [0.1, 0.2]}, {"cap": 0.2}, "cannot meet a cap of 0.2"),
        (RETURNS, {"cap": 0.2}, "raise the cap to 0.3334 or more"),
        (RETURNS, {"cap": 0.8, "floor": 0.2, "method": "inverse_vol"}, None),
        (
            {f"m{i}": [0.1, 0.2, 0.1] for i in range(10)},
            {"floor": 0.2, "method": "equal"},
            "every member is below the floor",
        ),
        (RETURNS, {"previous": {"trend": 0.5}}, "add up to 0.5"),
    ],
)
def test_what_cannot_be_weighted_gives_a_named_problem_and_no_weight(
    returns: dict[str, list[float]], options: dict[str, Any], problem: str | None
) -> None:
    found = blend(returns, **options)
    if problem is None:  # the floor drops a member and the rest can still be weighted
        assert found["problems"] == []
        return
    assert found["weights"] == {}
    assert found["risk_shares"] == {}
    assert found["fallback"] is None
    assert any(problem in line for line in found["problems"]), found["problems"]


@pytest.mark.parametrize(
    ("options", "text"),
    [
        ({"method": "min_variance"}, "min_variance"),
        ({"cap": 0.0}, "weights.cap"),
        ({"cap": math.nan}, "weights.cap"),
        ({"floor": 0.5}, "weights.floor"),
        ({"cap": 0.1, "floor": 0.1}, "below weights.cap"),
        ({"max_change": 0.0}, "weights.max_change"),
    ],
)
def test_an_argument_out_of_range_is_a_config_error(options: dict[str, Any], text: str) -> None:
    with pytest.raises(ConfigError, match=text):
        blend(**options)


def test_a_return_that_is_no_number_is_a_type_error() -> None:
    with pytest.raises(TypeError):
        blend({"a": [0.1, None]})  # type: ignore[list-item]


def test_the_same_input_gives_the_same_bits_twice_and_in_other_processes() -> None:
    first = hexed(blend(previous=PREVIOUS))
    assert hexed(blend(previous=PREVIOUS)) == first
    # the order of the mapping does not matter: members are processed in name order
    backwards = dict(reversed(list(RETURNS.items())))
    assert hexed(blend(backwards, previous=PREVIOUS)) == first
    script = (
        "import json, sys\n"
        "from vector_trading import _core\n"
        "returns, previous = json.load(sys.stdin)\n"
        "found = _core.blend_weights(returns, 'risk_parity', 0.8, 0.01, 0.1, previous)\n"
        "print(json.dumps({k: {n: v.hex() for n, v in found[k].items()}\n"
        "                  for k in ('weights', 'risk_shares')}))\n"
    )
    for _ in range(2):
        done = subprocess.run(  # noqa: S603 (this interpreter, a script of this test)
            [sys.executable, "-c", script],
            input=json.dumps([backwards, PREVIOUS]),
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(done.stdout) == first
