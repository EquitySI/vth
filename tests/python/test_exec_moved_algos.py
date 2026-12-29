"""The algorithms that moved to plugins (``twap``, ``vwap``, ``best-bid-ask``): ``scripts/compare_algos.py``
and the rule EXE-R16 (Spec 43 section 3). No venue, no account and no network."""

from __future__ import annotations

import importlib.util
import json
import random
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest
from logic.every import drawn, every

from vector_trading.services.execution import plugins
from vector_trading.services.execution.algos import BUILTIN_ALGOS, get_algo

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "compare_algos.py"
MOVED = ("twap", "vwap", "best-bid-ask")

_spec = importlib.util.spec_from_file_location("compare_algos", SCRIPT)
assert _spec is not None and _spec.loader is not None
compare_algos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare_algos)


@contextmanager
def moved(name: str, algo: Any) -> Iterator[None]:
    """The core without ``name``, and ``algo`` under it as its official package ``equitysi.<name>``."""
    entry = SimpleNamespace(
        name=name, value="moved:Algo", dist=SimpleNamespace(name=f"equitysi.{name}")
    )
    core = {key: item for key, item in BUILTIN_ALGOS.items() if key != name}
    with (
        mock.patch.dict(BUILTIN_ALGOS, core, clear=True),
        mock.patch.object(plugins, "_entry_points", return_value=[entry]),
        mock.patch.object(plugins, "_load_entry", return_value=[algo]),
    ):
        yield


def orders(name: str) -> Any:
    """Random orders of ``name``; a failure prints its order whole, so nothing is made smaller."""
    schema = BUILTIN_ALGOS[name].options_schema
    return drawn(lambda rng: compare_algos.draw(random.Random(rng.randint(0, 2**63)), schema), 8)  # noqa: S311


class RestFirst:
    """A planted fault: the rest of the division on the first slice instead of the last, 4, 3, 3."""

    def __init__(self, algo: Any) -> None:
        self._algo = algo

    def __getattr__(self, name: str) -> Any:
        return getattr(self._algo, name)

    def validate(self, parent: Any, constraints: Any) -> None:
        self._algo.validate(parent, constraints)

    def plan(self, parent: Any, constraints: Any) -> tuple[Any, ...]:
        rows = self._algo.plan(parent, constraints)
        sizes = [rows[-1].qty, *(item.qty for item in rows[1:-1]), rows[0].qty]
        return tuple(replace(row, qty=qty) for row, qty in zip(rows, sizes, strict=False))

    def decide(self, snapshot: Any, state: Any) -> Any:
        decision = self._algo.decide(snapshot, state)
        rows = self.plan(state.parent, snapshot.constraints)
        child = getattr(decision, "child", None)
        if child is None:
            return decision
        return type(decision)(replace(child, qty=rows[child.index].qty))


# ---------------------------------------------------------------------- EXE-R16


@pytest.mark.parametrize("name", MOVED)
def test_exe_r16_the_core_and_the_plugin_make_the_same_of_an_order(name: str) -> None:
    core = BUILTIN_ALGOS[name]

    @every(orders(name))
    def holds(order: dict[str, Any]) -> None:
        expected = compare_algos.answer(name, order)
        with moved(name, type(core)()):
            assert get_algo(name) is not core
            got = compare_algos.answer(name, order)
        assert got == expected, f"EXE-R16: {name}, {order}, expected {expected}, got {got}"

    holds()


# ---------------------------------------------------------------------- the script


def answers(name: str, count: int = 300) -> list[dict[str, Any]]:
    return [json.loads(line) for line in compare_algos.lines(name, count, 5517)]


def test_a_rest_on_the_first_slice_is_noticed() -> None:
    """The refused case of the rule, 3, 3, 4 from the one and 4, 3, 3 from the other."""
    expected = answers("twap")
    uneven = [row["plan"][0]["qty"] != row["plan"][-1]["qty"] for row in expected if row["hash"]]
    with mock.patch.dict(BUILTIN_ALGOS, {"twap": RestFirst(BUILTIN_ALGOS["twap"])}):
        got = answers("twap")
    different = sum(one != other for one, other in zip(expected, got, strict=True))
    assert different == sum(uneven) > 20


@pytest.mark.parametrize("name", MOVED)
def test_the_orders_show_every_kind_of_end(name: str) -> None:
    """Refused orders alone would show nothing."""
    rows = answers(name, 400)
    ends = [(row["refusal"] or [{"code": row["end"][0]}])[-1]["code"] for row in rows]
    assert {"DONE", "EXEC_UNFILLED", "EXEC_PARAM", "EXEC_SLICE_TOO_SMALL"} <= set(ends)
    assert {"vwap": "EXEC_NO_PROFILE", "best-bid-ask": "EXEC_NO_QUOTE"}.get(name, "DONE") in ends
    assert ends.count("DONE") >= 100
    assert sum(len(row["children"]) for row in rows) > 400
    assert all(row["hash"] == row["run_hash"] for row in rows)


def test_the_command_writes_a_line_for_each_order_and_the_same_for_the_same_seed() -> None:
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, str(SCRIPT), *args]
        return subprocess.run(command, capture_output=True, text=True, check=False, timeout=100)

    first = run("limit", "--count", "20", "--seed", "1")
    assert (first.returncode, len(first.stdout.splitlines())) == (0, 20), first.stderr
    assert first.stderr.startswith("limit: vector_trading.services.execution.algos.limit.LimitAlgo")
    assert first.stdout == run("limit", "--count", "20", "--seed", "1").stdout
    assert first.stdout != run("limit", "--count", "20", "--seed", "2").stdout
    nobody = run("nobody-has-this", "--count", "1")
    assert (nobody.returncode, nobody.stdout) == (1, "")
    assert "nobody-has-this" in nobody.stderr
