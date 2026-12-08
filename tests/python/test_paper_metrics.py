"""The metrics line of a paper session (Spec 16 section 17.5, Spec 15).

Every test works in a temporary home on the generated sample; nothing is downloaded. A paper
session and a backtest step the same ``Simulator`` (D-42), so over the same bars they give the
same seven values.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading import _core, get_profile
from vector_trading.cli import metrics_line
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError
from vector_trading.services import data, paper
from vector_trading.services.settings import load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
#: Daily bars, so that a session has more than the 20 daily returns the Sharpe needs.
BARS = 160
FROM = 80

START = ("paper", "start", "-a", "sample_momentum", "--feed", "dataset:sample_panel")
LIMIT = ("--max-order-value", "1000000000", "--buffer-bars", "5000", "--quiet")
BACKTEST = ("backtest", "-a", "sample_momentum", "-d", "sample_panel")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "alphas").mkdir()
    shutil.copy(ALPHAS / "sample_momentum.py", tmp_path / "alphas" / "sample_momentum.py")
    return tmp_path


@pytest.fixture
def vth(home: Path) -> Callable[..., str]:
    runner = CliRunner()

    def run(*args: str) -> str:
        result = runner.invoke(app, [*args, "--home", str(home)])
        assert result.exit_code == 0, result.stdout + result.stderr
        return result.stdout

    run("data", "sample", "--bars", str(BARS), "--interval", "1d")
    return run


def _data(output: str) -> Any:
    return json.loads(output)["data"]


def _bar_ends(home: Path) -> list[str]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    frame = data.read_frame(settings, "sample_panel")
    return [t.strftime("%Y-%m-%dT%H:%M:%SZ") for t in sorted(set(frame["datetime"].to_list()))]


def _line_of(metrics: dict[str, Any]) -> dict[str, Any]:
    return {key: metrics[key] for key in metrics_line.KEYS}


def test_status_carries_the_seven_keys_of_the_backtest_of_the_same_bars(
    vth: Callable[..., str], home: Path
) -> None:
    start = _bar_ends(home)[FROM]
    vth(*START, *LIMIT, "--from", start)
    run = _data(vth(*BACKTEST, "--from", start, "--json"))
    status = _data(vth("paper", "status", "--json"))

    assert tuple(status["metrics"]) == metrics_line.KEYS
    expected = _line_of(run["metrics"])
    assert all(value is not None for value in expected.values()), expected
    assert status["metrics"] == pytest.approx(expected, rel=1e-9)
    assert status["counts"]["fills"] > 0

    line = metrics_line.text(status["metrics"])
    assert f"metrics     {line}" in vth("paper", "status").splitlines()


def test_a_replay_of_the_whole_dataset_equals_the_backtest_from_its_first_traded_bar(
    vth: Callable[..., str], home: Path
) -> None:
    vth(*START, *LIMIT)
    with sqlite3.connect(home / "data" / "paper.sqlite3") as conn:
        (first,) = conn.execute("SELECT MIN(datetime) FROM equity").fetchone()
    # The session takes no bar until the alpha has its history, so its ledger starts later.
    assert first > _bar_ends(home)[0]
    run = _data(vth(*BACKTEST, "--from", first, "--json"))
    status = _data(vth("paper", "status", "--json"))
    assert status["metrics"] == pytest.approx(_line_of(run["metrics"]), rel=1e-9)


def test_the_metrics_are_null_before_the_first_bar(vth: Callable[..., str]) -> None:
    vth(*START, *LIMIT, "--from", "2099-01-01")
    status = _data(vth("paper", "status", "--json"))
    assert status["session"] is not None
    assert status["metrics"] is None
    assert "metrics     -" in vth("paper", "status").splitlines()


def test_a_control_answer_does_not_carry_the_metrics(vth: Callable[..., str]) -> None:
    vth(*START, *LIMIT)
    for control in ("pause", "resume", "stop"):
        answer = _data(vth("paper", control, "--json"))
        assert "metrics" not in answer
        assert answer["equity"] is not None
    assert _data(vth("paper", "status", "--json"))["metrics"] is not None


def test_a_restarted_session_has_the_metrics_of_an_uninterrupted_one(
    vth: Callable[..., str], home: Path
) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()

    def run(db: Path, cancel: Any, emit: paper.Emit | None = None) -> None:
        options = paper.PaperOptions(
            alpha="sample_momentum",
            dataset="sample_panel",
            max_order_value=1e9,
            buffer_bars=5000,
            db=db,
        )
        paper.run_paper(
            settings, options, paper.DatasetFeed(settings, "sample_panel"), cancel, emit
        )

    run(home / "whole.sqlite3", _core.CancelToken())

    token = _core.CancelToken()
    seen: list[str] = []

    def stop_after_60(kind: str, payload: dict[str, Any]) -> None:
        if kind == "bar":
            seen.append(payload["datetime"])
            if len(seen) == 60:
                token.cancel()

    with pytest.raises(CancelledError):
        run(home / "halves.sqlite3", token, stop_after_60)
    halfway = paper.status(home / "halves.sqlite3")["metrics"]
    run(home / "halves.sqlite3", _core.CancelToken())

    whole = paper.status(home / "whole.sqlite3")["metrics"]
    assert halfway != whole
    assert paper.status(home / "halves.sqlite3")["metrics"] == whole


def test_the_simulator_gives_every_metric_of_the_engine() -> None:
    sim = _core.Simulator(get_profile("binance_spot"))
    for day in (2, 3):
        sim.step(f"2026-01-0{day}T00:00:00Z", {"A": (10.0, 11.0, 9.0, 10.0, 1e9)}, {"A": 1.0})
    metrics = sim.metrics()
    assert set(metrics) >= set(metrics_line.KEYS)
    assert metrics["sharpe_ratio"] is None
    assert metrics["win_rate"] is None
    assert metrics["round_trips"] == 0
    assert metrics["total_return"] < 0
