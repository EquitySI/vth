"""Golden backtest scenarios through ``services.backtest`` with a Python alpha (Spec 10 section 9).

``crates/vt-core/tests/golden.rs`` runs the same ``tests/golden/backtest_*`` scenarios with a
Rust fake alpha against the same expected files, so both suites passing is the Rust and Python
parity check. Money and ratio cells are compared within 1e-6; text, times, ids and counts
exactly. The expected numbers were derived by hand; each scenario's ``README.md`` shows how.

``services.backtest`` neither returns nor stores the rejections (only their counts), so
``expected_rejections.csv`` is compared with the result of the ``_core.simulate`` call that the
backtest itself makes.
"""

from __future__ import annotations

import csv
import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.services import backtest as backtest_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

pytestmark = pytest.mark.golden

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
SCENARIOS = ["backtest_basic", "backtest_shorts", "backtest_stops"]
TOLERANCE = 1e-6

#: The Python alpha: one weight per row, read from the panel's ``weight`` column.
ALPHA_SOURCE = """
from vector_trading import register_alpha


@register_alpha(name="golden_weight")
def golden_weight(df):
    return df["weight"] * 1.0
"""

Rows = list[dict[str, str]]


def read_csv(name: str, file: str) -> Rows:
    with (GOLDEN / name / file).open(newline="") as handle:
        return list(csv.DictReader(handle))


def setup_value(key: str, text: str) -> Any:
    """A ``setup.csv`` value, read the way ``golden.rs`` reads it."""
    if key == "trading_sessions":
        return [text]
    if text in ("true", "false"):
        return text == "true"
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def setup(name: str) -> dict[str, dict[str, Any]]:
    sections: dict[str, dict[str, Any]] = {"profile": {}, "config": {}, "risk": {}}
    for row in read_csv(name, "setup.csv"):
        sections[row["section"]][row["key"]] = setup_value(row["key"], row["value"])
    return sections


def make_settings(root: Path) -> Settings:
    return Settings(
        home=root,
        data_dir=root / "data",
        alphas_dir=root / "alphas",
        profiles_dir=root / "profiles",
        db_path=root / "data" / "vt.sqlite",
        max_jobs=1,
        max_upload_mb=10,
    ).ensure()


def install(settings: Settings, name: str) -> dict[str, Any]:
    """Copy the scenario's panel and profile into ``settings``; return the backtest request."""
    parts = setup(name)
    profile_id = parts["profile"]["market_id"]
    shutil.copy(GOLDEN / name / "panel.csv", settings.data_dir / f"{name}.csv")
    (settings.profiles_dir / f"{profile_id}.yaml").write_text(yaml.safe_dump(parts["profile"]))
    return {
        "alpha": "golden_weight",
        "source": ALPHA_SOURCE,
        "dataset": name,
        "profile": profile_id,
        "config": parts["config"],
        "risk": parts["risk"],
    }


@pytest.fixture
def simulated(monkeypatch: pytest.MonkeyPatch) -> threading.local:
    """Passes every ``_core.simulate`` call through and keeps this thread's results."""
    seen = threading.local()
    simulate = _core.simulate

    def keep(*args: Any, **kwargs: Any) -> Any:
        result = simulate(*args, **kwargs)
        seen.results.append(result)
        return result

    monkeypatch.setattr(_core, "simulate", keep)
    return seen


def iso(value: Any) -> Any:
    """A time as the golden files and the stored tables spell it."""
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(value, datetime) else value


def run(
    settings: Settings, store: Store, request: dict[str, Any], simulated: threading.local
) -> dict[str, Any]:
    """Run and store one backtest; return its stored tables, diagnostics and events, and the
    rejections of the one simulation it made."""
    simulated.results = []
    out = backtest_service.run_backtest(settings, store, request)
    (result,) = simulated.results
    run_id = out["run_id"]
    stored = store.get_run(run_id)
    assert stored is not None and stored["state"] == "succeeded", stored
    return {
        "equity": store.get_series(run_id, "equity"),
        "trades": store.get_series(run_id, "trades"),
        "positions": store.get_series(run_id, "positions"),
        "rejections": {k: [iso(v) for v in values] for k, values in result.rejections.items()},
        "diagnostics": stored["diagnostics"],
        "events": stored["events"],
        "metrics": stored["metrics"],
    }


def cell_matches(expected: str, got: Any) -> bool:
    if expected == "":
        return got is None
    try:
        want = float(expected)
    except ValueError:
        return isinstance(got, str) and got == expected
    return isinstance(got, int | float) and abs(float(got) - want) <= TOLERANCE


def table_diff(file: str, expected: Rows, columns: dict[str, list[Any]]) -> list[str]:
    diffs: list[str] = []
    height = len(next(iter(columns.values()), []))
    if height != len(expected):
        diffs.append(f"{file}: {len(expected)} expected rows, engine has {height}")
    for i, row in enumerate(expected):
        for column, want in row.items():
            if column not in columns:
                diffs.append(f"{file}: the engine table has no column {column}")
                continue
            got = columns[column][i] if i < len(columns[column]) else None
            if not cell_matches(want, got):
                diffs.append(f"{file} row {i + 1} {column}: expected {want}, engine {got!r}")
    return diffs


def counts(output: dict[str, Any]) -> dict[tuple[str, str], int]:
    got: dict[tuple[str, str], int] = {}
    for code, n in output["diagnostics"]["rejection_counts"].items():
        got[("rejection", code)] = n
    for code, n in output["diagnostics"]["rule_counts"].items():
        got[("rule", code)] = n
    for event in output["events"]:
        key = ("event", event["type"])
        got[key] = got.get(key, 0) + 1
    return got


def scenario_diff(name: str, output: dict[str, Any]) -> list[str]:
    diffs = table_diff(
        "expected_equity.csv", read_csv(name, "expected_equity.csv"), output["equity"]
    )
    diffs += table_diff(
        "expected_trades.csv", read_csv(name, "expected_trades.csv"), output["trades"]
    )
    diffs += table_diff(
        "expected_rejections.csv",
        read_csv(name, "expected_rejections.csv"),
        output["rejections"],
    )
    want = {(r["kind"], r["code"]): int(r["count"]) for r in read_csv(name, "expected_counts.csv")}
    if counts(output) != want:
        diffs.append(f"expected_counts.csv: expected {want}, engine {counts(output)}")
    equity = output["equity"]
    for i, total in enumerate(equity["equity"]):
        if abs(total - (equity["cash"][i] + equity["positions_value"][i])) > TOLERANCE:
            diffs.append(f"equity != cash + positions_value on row {i + 1}")
    return diffs


@pytest.fixture
def env(tmp_path: Path) -> tuple[Settings, Store]:
    settings = make_settings(tmp_path)
    return settings, Store(settings.db_path)


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_python_alpha_reproduces_the_hand_arithmetic(
    env: tuple[Settings, Store], simulated: threading.local, name: str
) -> None:
    settings, store = env
    diffs = scenario_diff(name, run(settings, store, install(settings, name), simulated))
    assert not diffs, "\n".join(diffs)


def test_the_comparison_notices_a_wrong_cell_or_a_missing_row(
    env: tuple[Settings, Store], simulated: threading.local
) -> None:
    settings, store = env
    output = run(settings, store, install(settings, "backtest_basic"), simulated)
    trades = output["trades"]
    expected = read_csv("backtest_basic", "expected_trades.csv")
    assert table_diff("t", expected, trades) == []
    for column, wrong in (("fee", "3.000998"), ("side", "SELL"), ("pnl", "0")):
        changed = [dict(row) for row in expected]
        changed[0][column] = wrong
        assert len(table_diff("t", changed, trades)) == 1, column
    assert table_diff("t", expected[:-1], trades)
    rejections = output["rejections"]
    expected = read_csv("backtest_basic", "expected_rejections.csv")
    assert table_diff("r", expected, rejections) == []
    for column, wrong in (("symbol", "C"), ("allowed_qty", "41"), ("code", "NO_CASH")):
        changed = [dict(row) for row in expected]
        changed[0][column] = wrong
        assert len(table_diff("r", changed, rejections)) == 1, column
    assert table_diff("r", expected[:-1], rejections)
    # The whole scenario comparison reads the rejections too.
    codes = ["NO_CASH", *rejections["code"][1:]]
    broken = {**output, "rejections": {**rejections, "code": codes}}
    assert scenario_diff("backtest_basic", broken) == [
        "expected_rejections.csv row 1 code: expected VOLUME_CAP, engine 'NO_CASH'"
    ]


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_output_is_the_same_from_one_and_four_caller_threads(
    env: tuple[Settings, Store], simulated: threading.local, name: str
) -> None:
    settings, store = env
    request = install(settings, name)

    def stored() -> str:
        output = run(settings, store, request, simulated)
        output["diagnostics"].pop("alpha_ms")  # wall-clock time of the alpha, not a result
        assert output["positions"]["datetime"], "no positions table to compare"
        return json.dumps(output, sort_keys=True)

    alone = stored()
    with ThreadPoolExecutor(max_workers=4) as pool:
        together = list(pool.map(lambda _: stored(), range(4)))
    assert together == [alone] * 4
