"""``alphas library --since --until``: each alpha with the runs and metrics of a window.

Every test seeds a store in a temporary home; no alpha runs and nothing is downloaded.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

ALPHA = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="{name}")
def {name}(df: DataFrame, k: int = 3) -> Series:
    return df["close"] * 0.0
"""

#: (id, alpha, state, created, sharpe)
RUNS = [
    ("r1", "lib_mom", "succeeded", "2026-01-05T10:00:00Z", 0.5),
    ("r2", "lib_mom", "succeeded", "2026-02-03T10:00:00Z", 1.5),
    ("r3", "lib_mom", "failed", "2026-02-20T09:00:00Z", None),
    ("r4", "lib_rev", "succeeded", "2026-01-10T08:00:00Z", 2.0),
]


@pytest.fixture(autouse=True)
def own_names() -> Iterator[None]:
    names = ("lib_mom", "lib_rev")
    saved = {n: registry.ALPHAS.pop(n) for n in names if n in registry.ALPHAS}
    yield
    for name in names:
        registry.ALPHAS.pop(name, None)
    registry.ALPHAS.update(saved)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "vt"
    (home / "alphas").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VT_HOME", str(home))
    for name in ("lib_mom", "lib_rev"):
        (home / "alphas" / f"{name}.py").write_text(ALPHA.format(name=name), encoding="utf-8")
    db = load_settings({"VT_HOME": str(home)}).db_path
    store = Store(db)
    for run_id, alpha, state, _created, sharpe in RUNS:
        store.create_run(run_id, "backtest", {"alpha": alpha}, alpha=alpha, dataset="d1")
        metrics = {"sharpe_ratio": sharpe} if sharpe is not None else None
        store.finish_run(run_id, state, 1, metrics=metrics, error="x" if sharpe is None else None)
    store.close()
    conn = sqlite3.connect(db)
    for run_id, _alpha, _state, created, _sharpe in RUNS:
        conn.execute("UPDATE runs SET created=? WHERE id=?", (created, run_id))
    conn.commit()
    conn.close()
    return home


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, ["alphas", "library", *args, "--home", str(home)])

    return run


def _rows(result: Any) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    assert result.exit_code == 0, result.stdout + result.stderr
    document = json.loads(result.stdout)
    assert document["schema"] == "vt.alphas.library.v1"
    data: dict[str, Any] = document["data"]
    return data, {row["name"]: row for row in data["items"]}


def test_february_counts_only_its_runs_and_shows_its_latest_metrics(
    vth: Callable[..., Any],
) -> None:
    data, rows = _rows(vth("--since", "2026-02-01", "--until", "2026-02-28", "--json"))
    assert (data["since"], data["until"]) == ("2026-02-01T00:00:00Z", "2026-02-28T23:59:59Z")
    mom, rev = rows["lib_mom"], rows["lib_rev"]
    assert (mom["runs"], mom["succeeded"], mom["metrics_run"]) == (2, 1, "r2")
    assert mom["last_run"]["id"] == "r3" and mom["best_sharpe"] == 1.5
    assert (rev["runs"], rev["succeeded"], rev["metrics"], rev["last_run"]) == (0, 0, None, None)


def test_january_and_no_window(vth: Callable[..., Any]) -> None:
    _data, rows = _rows(vth("--until", "2026-01-31", "--json"))
    assert (rows["lib_mom"]["runs"], rows["lib_mom"]["metrics_run"]) == (1, "r1")
    assert rows["lib_rev"]["best_sharpe"] == 2.0
    data, rows = _rows(vth("--json"))
    assert (data["since"], data["until"]) == (None, None)
    assert (rows["lib_mom"]["runs"], rows["lib_mom"]["best_sharpe"]) == (3, 1.5)


def test_a_naive_time_is_refused(vth: Callable[..., Any]) -> None:
    result = vth("--since", "2026-02-01T09:00:00", "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == "CONFIG_ERROR"
