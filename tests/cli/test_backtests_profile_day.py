"""``vth backtest`` with a profile whose trading day starts at +7 h, and with none.

The alpha holds every symbol for the bar that starts a session (``ta.session_start``); its order
fills at the next bar. On hourly 24/7 bars from 2024-01-01T01:00:00Z the session buys fill at
18:00 UTC with ``--profile all_day_hcm`` (Asia/Ho_Chi_Minh: the session starts at the bar that
ends 17:00 UTC, the profile's midnight) and at 01:00 UTC with no profile (the UTC day). A run with
no profile and one with the UTC profile ``binance_spot`` print the same result.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading.host import registry
from vector_trading.services import data as data_service
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

DATASET = "hourly"
SOURCE = """from vector_trading import register_alpha, ta


@register_alpha(name="session_flag", lookback=2)
def session_flag(df):
    return ta.session_start(df["close"]) * 1.0
"""
PROFILE = "extends: binance_spot\nmarket_id: all_day_hcm\ntimezone: Asia/Ho_Chi_Minh\n"
SHIPPED = Path(vector_trading.__file__).resolve().parent / "profiles"
#: What two runs of the same request may print differently.
OWN = ("run_id", "duration_ms")


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "flag.py").write_text(SOURCE)
    (tmp_path / "profiles").mkdir()
    shutil.copy(SHIPPED / "binance_spot.yaml", tmp_path / "profiles" / "binance_spot.yaml")
    (tmp_path / "profiles" / "all_day_hcm.yaml").write_text(PROFILE)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=2, bars_per_symbol=72)
    yield tmp_path
    registry.clear()
    clear_custom()


def backtest(pbt: Callable[..., Any], *profile: str) -> dict[str, Any]:
    out = pbt("backtest", "--alpha", "session_flag", "--dataset", DATASET, *profile, "--json")
    assert out.code == 0, out.stderr
    data: dict[str, Any] = out.json()["data"]
    return data


def buys(pbt: Callable[..., Any], run_id: str) -> list[str]:
    """The times of the run's buys after its first bar."""
    out = pbt("runs", "export", run_id, "--what", "trades", "--format", "json")
    assert out.code == 0, out.stderr
    trades = json.loads(out.stdout)
    times = [t for t, side in zip(trades["datetime"], trades["side"], strict=True) if side == "BUY"]
    return sorted(set(times))[1:]


def test_the_session_follows_the_profile_day(pbt: Callable[..., Any]) -> None:
    plus7 = backtest(pbt, "--profile", "all_day_hcm")
    plain = backtest(pbt)

    assert plus7["profile"] == "all_day_hcm"
    assert buys(pbt, plus7["run_id"]) == [
        "2024-01-01T18:00:00Z",
        "2024-01-02T18:00:00Z",
        "2024-01-03T18:00:00Z",
    ]
    assert buys(pbt, plain["run_id"]) == ["2024-01-02T01:00:00Z", "2024-01-03T01:00:00Z"]


def test_no_profile_and_the_utc_profile_print_the_same_run(pbt: Callable[..., Any]) -> None:
    plain = backtest(pbt)
    utc = backtest(pbt, "--profile", "binance_spot", "--rerun")

    assert {k: v for k, v in plain.items() if k not in OWN} == {
        k: v for k, v in utc.items() if k not in OWN
    }
    export = ("runs", "export")
    for what in ("trades", "positions", "equity"):
        tables = [
            pbt(*export, run["run_id"], "--what", what, "--format", "json").stdout
            for run in (plain, utc)
        ]
        assert tables[0] == tables[1], what
