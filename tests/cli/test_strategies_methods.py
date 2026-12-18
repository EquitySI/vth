"""``strategies methods`` and ``strategies method-check``: the built-in combine methods with
their parameters, and the check of a method written as code, which never runs it."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.strategies import method_check, methods
from vector_trading.services.strategies.errors import StrategyInvalid
from vector_trading.services.strategies.request import DEFAULTS, METHODS, normalise

GOOD = """from __future__ import annotations

from typing import Literal

from vector_trading import register_method


@register_method(name="equal_floor", description="Equal weight, no member below the floor")
def method(returns, previous, floor: float = 0.02, cap: float = 0.4, steps: int = 3,
           keep: bool = True, basis: Literal["daily", "weekly"] = "daily", label="x"):
    members = list(returns)
    return {member: 1 / len(members) for member in members}
"""


# -- strategies methods ---------------------------------------------------------------------------


def test_methods_lists_the_three_built_ins_with_the_shared_parameters(
    pbt: Callable[..., Any],
) -> None:
    out = pbt("strategies", "methods", "--json")
    assert out.code == 0, out.stdout
    data = out.json()["data"]

    assert [m["id"] for m in data["items"]] == list(METHODS) == ["equal", "inverse_vol",
                                                                  "risk_parity"]  # fmt: skip
    assert data["default"] == DEFAULTS["weights"]["method"]
    for item in data["items"]:
        assert item["source"] == "builtin" and item["name"] and item["summary"]
        assert [p["name"] for p in item["params"]] == ["cap", "floor", "max_change"]
        for param in item["params"]:
            assert set(param) == {"name", "label", "type", "default", "choices", "min",
                                  "minExclusive", "max", "step", "help"}  # fmt: skip
            assert param["type"] == "float"
            assert param["default"] == DEFAULTS["weights"][param["name"]]
    assert {s["id"]: s["available"] for s in data["sources"]} == {
        "builtin": True, "plugin": False, "code": False,
    }  # fmt: skip
    text = pbt("strategies", "methods")
    assert text.code == 0 and "inverse_vol" in text.stdout and "max_change" in text.stdout


def _weights(**values: float) -> dict[str, Any]:
    return {"dataset": "d", "profile": "p", "candidates": [{"alpha": "a"}], "weights": values}


@pytest.mark.parametrize("param", methods.PARAMS, ids=lambda p: p["name"])
def test_each_parameter_range_is_the_range_the_fit_accepts(param: dict[str, Any]) -> None:
    """The schema's bounds are those ``request.normalise`` checks: the maximum and an inclusive
    minimum are accepted, an exclusive minimum and anything outside are refused."""
    name = param["name"]
    base = {"cap": 1.0, "floor": 0.0, "max_change": 0.5}

    normalise(_weights(**{**base, name: param["max"]}))
    if param["minExclusive"]:
        with pytest.raises(StrategyInvalid, match=f"weights.{name}"):
            normalise(_weights(**{**base, name: param["min"]}))
        normalise(_weights(**{**base, name: param["min"] + param["step"]}))
    else:
        normalise(_weights(**{**base, name: param["min"]}))
        with pytest.raises(StrategyInvalid, match=f"weights.{name}"):
            normalise(_weights(**{**base, name: param["min"] - param["step"]}))
    with pytest.raises(StrategyInvalid, match=f"weights.{name}"):
        normalise(_weights(**{**base, name: param["max"] + param["step"]}))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_parameter_that_is_not_a_finite_number_is_refused_by_the_fit(value: float) -> None:
    for name in ("cap", "floor", "max_change"):
        with pytest.raises(StrategyInvalid, match=f"weights.{name}"):
            normalise(_weights(**{name: value}))


# -- strategies method-check ----------------------------------------------------------------------


def check(pbt: Callable[..., Any], source: str) -> Any:
    return pbt("strategies", "method-check", "-", "--json", input=source)


def test_a_good_method_passes_with_its_parameters_and_a_hash(pbt: Callable[..., Any]) -> None:
    out = check(pbt, GOOD)
    assert out.code == 0, out.stdout
    data = out.json()["data"]

    assert data["ok"] is True and data["ran"] is False and data["problems"] == []
    assert data["members"] == [] and data["sum"] is None and data["rerun"] is None
    assert len(data["hash"]) == 16
    assert [(p["name"], p["type"], p["default"]) for p in data["params"]] == [
        ("floor", "float", "0.02"),
        ("cap", "float", "0.4"),
        ("steps", "int", "3"),
        ("keep", "bool", "True"),
        ("basis", "choice", "daily"),
        ("label", "str", "x"),
    ]
    assert data["params"][4]["choices"] == ["daily", "weekly"]


def test_the_check_never_runs_the_code(pbt: Callable[..., Any], tmp_path: Path) -> None:
    """Code that writes a file when it is imported, when the method is defined (a decorator
    and a default) and when it is called: the check reports it and the file never appears."""
    marker = tmp_path / "ran.txt"
    source = f"""import os
import pathlib
pathlib.Path({str(marker)!r}).write_text("import")
os.system("touch {marker}")


def side(value):
    pathlib.Path({str(marker)!r}).write_text("decorator")
    return value


@side
def method(returns, previous, cap: float = pathlib.Path({str(marker)!r}).write_text("default")):
    open({str(marker)!r}, "w").write("call")
    return {{}}


method({{}}, {{}})
"""
    out = check(pbt, source)
    data = out.json()["data"]

    assert out.code == 1 and data["ok"] is False and data["ran"] is False
    assert not marker.exists()
    codes = {p["code"] for p in data["problems"]}
    assert {"banned-import", "banned-call", "no_register"} <= codes
    assert method_check.check(source)["ok"] is False and not marker.exists()


def test_the_check_reads_the_text_with_no_compile_or_exec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the check must not run the source")

    monkeypatch.setattr(builtins, "exec", refuse)
    monkeypatch.setattr(builtins, "eval", refuse)
    assert method_check.check(GOOD)["ok"] is True


@pytest.mark.parametrize(
    ("source", "code", "line"),
    [
        ("def method(returns, previous):\n    return {}\n", "no_register", 1),
        ("x = 1\n", "no_method", 1),
        (GOOD.replace("def method(returns, previous,", "def method(previous, returns,"),
         "signature", 9),
        (GOOD.replace("floor: float = 0.02", "floor: float"), "param_default", 9),
        (GOOD.replace("steps: int = 3", "steps: list = []"), "param_type", 9),
        (GOOD.replace("    members = list(returns)", "    members = get_alpha('x')"),
         "get_alpha", 11),
        (GOOD.replace("    members = list(returns)", "    members = returns.shift(-1)"),
         "look_ahead", 11),
        (GOOD.replace("    members = list(returns)", "    members = list(future)"),
         "look_ahead", 11),
        (GOOD.replace("    return {member", "    x = {member"), "no_return", 9),
        (GOOD.replace("    members = list(returns)", "    members = returns._data"),
         "private-access", 11),
        ("def method(returns, previous:\n", "syntax", 1),
    ],
)  # fmt: skip
def test_each_problem_names_its_rule_and_line(source: str, code: str, line: int) -> None:
    data = method_check.check(source)

    found = [p for p in data["problems"] if p["code"] == code]
    assert found, data["problems"]
    assert found[0]["line"] == line and found[0]["column"] >= 1
    assert set(found[0]) == {"severity", "code", "message", "line", "column", "fix"}
    assert data["ok"] is False and data["hash"] is None


def test_hash_and_id_are_warned_as_not_reproducible() -> None:
    source = GOOD.replace("    members = list(returns)", "    members = sorted(returns, key=hash)\n"
                          "    seed = id(returns)")  # fmt: skip
    data = method_check.check(source)
    warned = [p for p in data["problems"] if p["code"] == "not_reproducible"]
    assert [p["severity"] for p in warned] == ["warning"]
    assert data["ok"] is True  # a warning alone does not fail the check


@pytest.mark.parametrize(
    "variant",
    [
        GOOD.replace("\n", "\r\n"),
        "﻿" + GOOD,
        "﻿" + GOOD.replace("\n", "\r\n"),
        GOOD.replace("\n", "\r"),
    ],
    ids=["crlf", "bom", "bom-crlf", "cr"],
)
def test_crlf_and_a_byte_order_mark_read_as_plain_text(
    pbt: Callable[..., Any], variant: str
) -> None:
    plain = method_check.check(GOOD)
    data = method_check.check(variant)
    assert data == plain and data["ok"] is True
    out = check(pbt, variant)
    assert out.code == 0 and out.json()["data"]["hash"] == plain["hash"]


def test_a_problem_on_a_crlf_line_keeps_its_line_number() -> None:
    source = GOOD.replace("floor: float = 0.02", "floor: float").replace("\n", "\r\n")
    found = [p for p in method_check.check(source)["problems"] if p["code"] == "param_default"]
    assert found[0]["line"] == 9


def test_an_empty_or_oversized_source_is_a_problem_not_a_crash(pbt: Callable[..., Any]) -> None:
    empty = check(pbt, "")
    assert empty.code == 1 and empty.json()["data"]["problems"][0]["code"] == "no_method"
    huge = method_check.check("x = 1\n" * 40_000)
    assert [p["code"] for p in huge["problems"]] == ["too_long"]


def test_the_text_form_says_it_was_not_run(pbt: Callable[..., Any]) -> None:
    out = pbt("strategies", "method-check", "-", input=GOOD)
    assert out.code == 0 and "Not run: check only." in out.stdout
    bad = pbt("strategies", "method-check", "-", input="x = 1\n")
    assert bad.code == 1 and "no_method" in bad.stdout


def test_the_alpha_rules_are_worded_for_a_method() -> None:
    problems = method_check.check("import os\n" + GOOD)["problems"]
    found = next(p for p in problems if p["code"] == "banned-import")
    assert "in a method" in found["message"] and "unsafe-imports" not in found["message"]
