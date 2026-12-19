"""``research summary --since --until``: the runs, alphas and strategies of a window.

Every test seeds a store in a temporary home; nothing is loaded and nothing is downloaded.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services import research_summary
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

#: (id, kind, alpha, state, created, metrics)
RUNS = [
    ("r01", "backtest", "mom", "succeeded", "2026-01-05T10:00:00Z", {"sharpe_ratio": 0.5}),
    ("r02", "backtest", "mom", "succeeded", "2026-02-03T10:00:00Z", {"sharpe_ratio": 1.5}),
    ("r03", "backtest", "mom", "failed", "2026-02-04T09:00:00Z", None),
    ("r04", "optimization", "mom", "succeeded", "2026-02-05T09:00:00Z", {"objective": "x"}),
    ("r05", "backtest", "rev", "failed", "2026-02-10T08:00:00Z", None),
    ("r06", "strategy_fit", "core", "succeeded", "2026-02-11T08:00:00Z", None),
    ("r07", "backtest", "carry", "succeeded", "2026-03-01T00:00:00Z", {"sharpe_ratio": 2.0}),
]


def _seed(db: Path) -> None:
    store = Store(db)
    for run_id, kind, alpha, state, _created, metrics in RUNS:
        store.create_run(run_id, kind, {"alpha": alpha}, alpha=alpha, dataset="d1", profile="p1")
        store.finish_run(
            run_id, state, 1, metrics=metrics, error="x" if state == "failed" else None
        )
    store.close()
    conn = sqlite3.connect(db)
    for run_id, *_rest in RUNS:
        created = _rest[3]
        conn.execute("UPDATE runs SET created=? WHERE id=?", (created, run_id))
    for name, created in (("core", "2026-01-20T00:00:00Z"), ("tail", "2026-02-15T00:00:00Z")):
        conn.execute("INSERT INTO strategies (name, created) VALUES (?, ?)", (name, created))
    for name, version, created in (
        ("core", 1, "2026-01-20T00:00:00Z"),
        ("core", 2, "2026-02-12T00:00:00Z"),
        ("tail", 1, "2026-02-15T00:00:00Z"),
    ):
        conn.execute(
            "INSERT INTO strategy_versions (strategy, version, created, created_by, fit_run, "
            "pins_json) VALUES (?, ?, ?, 'test', 'r06', '{}')",
            (name, version, created),
        )
    conn.commit()
    conn.close()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "vt"
    (home / "alphas").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VT_HOME", str(home))
    _seed(load_settings({"VT_HOME": str(home)}).db_path)
    return home


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, ["research", "summary", *args, "--home", str(home)])

    return run


def _data(result: Any) -> dict[str, Any]:
    assert result.exit_code == 0, result.stdout + result.stderr
    document = json.loads(result.stdout)
    assert document["ok"] is True and document["schema"] == "vt.research.summary.v1"
    data: dict[str, Any] = document["data"]
    return data


def test_february_counts_runs_alphas_and_strategies(vth: Callable[..., Any]) -> None:
    data = _data(vth("--since", "2026-02-01", "--until", "2026-02-28", "--json"))
    assert (data["since"], data["until"]) == ("2026-02-01T00:00:00Z", "2026-02-28T23:59:59Z")
    runs = data["runs"]
    assert (runs["total"], runs["in_window"]) == (7, 5)
    assert runs["by_state"] == {"succeeded": 3, "failed": 2, "cancelled": 0, "running": 0}
    assert runs["by_kind"] == {"backtest": 3, "optimization": 1, "strategy_fit": 1}
    assert data["strategies"] == {"total": 2, "created": 1, "versions": 2}
    assert data["days"] == [
        {"day": "2026-02-03", "runs": 1, "failed": 0},
        {"day": "2026-02-04", "runs": 1, "failed": 1},
        {"day": "2026-02-05", "runs": 1, "failed": 0},
        {"day": "2026-02-10", "runs": 1, "failed": 1},
        {"day": "2026-02-11", "runs": 1, "failed": 0},
    ]


def test_each_alpha_has_its_latest_succeeded_backtest_inside_the_window(
    vth: Callable[..., Any],
) -> None:
    alphas = _data(vth("--since", "2026-02-01", "--until", "2026-02-28", "--json"))["alphas"]
    assert alphas["ran"] == 2
    rows = {item["alpha"]: item for item in alphas["items"]}
    assert [item["alpha"] for item in alphas["items"]] == ["rev", "mom"]
    assert (rows["mom"]["runs"], rows["mom"]["failed"]) == (3, 1)
    latest = rows["mom"]["latest"]
    assert (latest["id"], latest["kind"], latest["state"]) == ("r02", "backtest", "succeeded")
    assert latest["metrics"]["sharpe_ratio"] == 1.5
    assert latest["metrics"]["total_return"] is None
    assert rows["rev"]["latest"] is None
    assert "core" not in rows


def test_no_window_counts_everything(vth: Callable[..., Any]) -> None:
    data = _data(vth("--json"))
    assert (data["since"], data["until"]) == (None, None)
    assert data["runs"]["in_window"] == 7
    assert data["alphas"]["items"][0]["alpha"] == "carry"
    assert {item["alpha"] for item in data["alphas"]["items"]} == {"carry", "mom", "rev"}
    assert data["strategies"]["versions"] == 3


def test_an_empty_window_and_the_text(vth: Callable[..., Any]) -> None:
    data = _data(vth("--since", "2027-01-01", "--json"))
    assert data["runs"]["in_window"] == 0 and data["alphas"]["items"] == []
    assert data["days"] == []
    text = vth("--since", "2027-01-01").stdout
    assert "No alpha ran in this period." in text
    text = vth("--since", "2026-02-01", "--until", "2026-02-28").stdout
    assert "mom" in text and "r02" in text and "5 of 7" in text


@pytest.mark.parametrize("flag", ["--since", "--until"])
def test_a_naive_time_is_refused(vth: Callable[..., Any], flag: str) -> None:
    result = vth(flag, "2026-02-01T09:00:00", "--json")
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "CONFIG_ERROR" and flag in error["message"]


def test_the_window_values_are_bound_not_spliced(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)})
    data = research_summary.summary(settings, None, "' OR 1=1 --")
    assert data["runs"]["in_window"] == 0
    assert data["runs"]["total"] == 7


def _versions(home: Path, strategy: str, profiles: list[str]) -> None:
    """A strategy whose versions pin ``profiles``, oldest first (a version never changes)."""
    conn = sqlite3.connect(load_settings({"VT_HOME": str(home)}).db_path)
    created = "2026-02-20T00:00:00Z"
    conn.execute("INSERT INTO strategies (name, created) VALUES (?, ?)", (strategy, created))
    for number, profile in enumerate(profiles, start=1):
        conn.execute(
            "INSERT INTO strategy_versions (strategy, version, created, created_by, fit_run, "
            "pins_json) VALUES (?, ?, ?, 'test', 'r06', ?)",
            (strategy, number, created, json.dumps({"profile": {"id": profile}})),
        )
    conn.commit()
    conn.close()


def test_profiles_in_use_count_the_window_s_runs_and_the_strategies_newest_versions(
    home: Path, vth: Callable[..., Any]
) -> None:
    conn = sqlite3.connect(load_settings({"VT_HOME": str(home)}).db_path)
    conn.execute("UPDATE runs SET profile='p2' WHERE id='r07'")
    conn.commit()
    conn.close()
    _versions(home, "wide", ["p1", "p2"])  # version 1 is not what the strategy uses now
    february = _data(vth("--since", "2026-02-01", "--until", "2026-02-28", "--json"))
    assert february["profiles"] == [
        {"id": "p1", "runs": 5, "strategies": 0},
        {"id": "p2", "runs": 0, "strategies": 1},
    ]
    every = _data(vth("--json"))
    assert every["profiles"] == [
        {"id": "p1", "runs": 6, "strategies": 0},
        {"id": "p2", "runs": 1, "strategies": 1},
    ]
    text = vth("--since", "2026-02-01", "--until", "2026-02-28")
    assert text.exit_code == 0 and "p1 (5 runs, 0 strategies)" in text.stdout


def test_no_profile_in_use_is_an_empty_list(home: Path, vth: Callable[..., Any]) -> None:
    assert _data(vth("--since", "2027-01-01", "--json"))["profiles"] == []
