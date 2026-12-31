"""The help text of ``vth data sample`` (Spec 13): it says what ``generate_sample`` writes, and the
period of ``data bars`` and ``data query`` (docs/cli/01_conventions.md section 11)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app, root_command


def test_the_sample_help_describes_the_synthetic_panel() -> None:
    sample = root_command().commands["data"].commands["sample"]  # type: ignore[attr-defined]
    assert sample.help == (
        "Write the seeded synthetic sample panel (geometric random walks, volatility regimes)."
    )
    assert "fictional" not in sample.help


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A home with 120 daily bars of one symbol, stamped 2024-01-02 to 2024-04-30 at 00:00 UTC."""
    times = [datetime(2024, 1, 2, tzinfo=UTC) + timedelta(days=i) for i in range(120)]
    prices = {name: 1.0 for name in ("open", "high", "low", "close", "volume")}
    (tmp_path / "data").mkdir()
    pl.DataFrame({"datetime": times, "symbol": "AAA"} | prices).write_parquet(
        tmp_path / "data" / "daily.parquet"
    )
    return tmp_path


def _vth(home: Path, *args: str) -> Any:
    done = CliRunner().invoke(app, ["data", *args, "--home", str(home), "--json"])
    return json.loads(done.stdout)


@pytest.mark.parametrize(
    ("end", "bars"),
    [
        ("2024-04-30", 120),
        ("2024-03-31", 91),
        ("2024-03-31T00:00:00", 90),
        ("2024-03-31T00:00:00Z", 90),
        ("2024-03-31T00:00:00+07:00", 89),
    ],
)
def test_bars_query_and_stats_keep_the_same_bars(home: Path, end: str, bars: int) -> None:
    chart = _vth(home, "bars", "daily", "--symbol", "AAA", "--to", end)["data"]
    assert len(chart["datetime"]) == bars
    assert _vth(home, "query", "daily", "--to", end)["data"]["total"] == bars
    assert _vth(home, "stats", "daily", "--to", end)["data"]["rows"] == bars


@pytest.mark.parametrize("command", [("bars", "daily", "--symbol", "AAA"), ("query", "daily")])
def test_an_end_that_is_no_time_is_a_config_error(home: Path, command: tuple[str, ...]) -> None:
    answer = _vth(home, *command, "--to", "1711843200")
    assert answer["ok"] is False and answer["error"]["code"] == "CONFIG_ERROR"
