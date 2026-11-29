"""The look-ahead check sees an alpha that stores a future-dependent value as a column of its
input frame, and no evaluation sees columns written by an earlier one on the cached data."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import ta
from vector_trading.errors import LookaheadBiasError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

BARS = 300
SYMBOLS = 2

# A custom operator whose value is the number of rows it sees: it changes when later bars exist.
OPERATOR = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "def row_count(x: Series) -> Series:\n"
    "    return x * 0.0 + float(len(x))\n\n"
    "if 'ts_row_count' not in ta.CUSTOM:\n"
    "    ta.register_ta('ts_row_count')(row_count)\n\n"
)

# Computes the operator once and keeps it as a new column of the input frame.
STORES = OPERATOR + (
    "@register_alpha(name='stores')\n"
    "def stores(df: DataFrame) -> Series:\n"
    "    if 'x' not in df.columns:\n"
    "        df['x'] = ta.ts_row_count(df['close'])\n"
    "    return df['x']\n"
)

# Computes the operator once and writes it over an existing column of the input frame.
OVERWRITES = OPERATOR + (
    "@register_alpha(name='overwrites')\n"
    "def overwrites(df: DataFrame) -> Series:\n"
    "    if 'done' not in df.columns:\n"
    "        df['volume'] = ta.ts_row_count(df['close'])\n"
    "        df['done'] = df['close']\n"
    "    return df['volume'] * 1.0\n"
)

ALPHAS = {"stores": STORES, "overwrites": OVERWRITES}
EXIT_CHECK = 3


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    (tmp_path / "alphas").mkdir()
    for name, source in ALPHAS.items():
        (tmp_path / "alphas" / f"{name}.py").write_text(source)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=SYMBOLS, bars_per_symbol=BARS)
    return settings


def check(settings: Settings, alpha: str) -> check_service.CheckReport:
    request = {
        "alpha": None,
        "source": ALPHAS[alpha],
        "dataset": "sample_panel",
        "check": {"lookback": False},
    }
    return check_service.run_check(settings, request)


def vth(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DEBUG")
    }
    env["VT_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-c", "from vector_trading.cli.main import main; main()", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
        check=False,
    )


# ---- the check -------------------------------------------------------------------------------


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_the_check_fails_an_alpha_that_keeps_future_values_in_its_frame(
    settings: Settings, alpha: str
) -> None:
    report = check(settings, alpha)

    assert report.prefix_status == "FAIL", report.message
    assert not report.ok()
    assert report.prefix_mismatches


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_the_check_command_exits_3_on_an_alpha_that_keeps_future_values_in_its_frame(
    settings: Settings, alpha: str
) -> None:
    out = vth(settings.home, "check", "-a", alpha, "-d", "sample_panel", "--no-lookback", "--json")

    assert out.returncode == EXIT_CHECK, out.stdout + out.stderr
    data = json.loads(out.stdout)["data"]
    assert data["prefix_status"] == "FAIL"
    assert data["ok"] is False


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_the_lookback_measurement_sees_no_column_of_the_full_run(
    settings: Settings, alpha: str
) -> None:
    request = {"alpha": None, "source": ALPHAS[alpha], "dataset": "sample_panel"}
    report = check_service.run_check(settings, request)

    assert report.lookback_status == "UNBOUNDED", report.message


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_the_backtest_pre_check_refuses_an_alpha_that_keeps_future_values_in_its_frame(
    settings: Settings, alpha: str
) -> None:
    store = Store(settings.db_path)
    request = {"alpha": None, "source": ALPHAS[alpha], "dataset": "sample_panel"}

    with pytest.raises(LookaheadBiasError, match="Look-ahead pre-check: FAIL"):
        backtest_service.run_backtest(settings, store, request)


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_the_backtest_command_exits_3_on_an_alpha_that_keeps_future_values_in_its_frame(
    settings: Settings, alpha: str
) -> None:
    out = vth(settings.home, "backtest", "-a", alpha, "-d", "sample_panel", "--json")

    assert out.returncode == EXIT_CHECK, out.stdout + out.stderr
    assert '"LOOKAHEAD"' in out.stdout


# ---- the data cache --------------------------------------------------------------------------


def test_a_column_written_on_a_loaded_panel_does_not_reach_the_next_load(
    settings: Settings,
) -> None:
    first = data_service.load_panel(settings, "sample_panel")
    first["x"] = first["close"] * 2.0
    second = data_service.load_panel(settings, "sample_panel")

    assert "x" in first.columns
    assert "x" not in second.columns


def test_an_existing_column_changed_on_a_loaded_panel_is_unchanged_on_the_next_load(
    settings: Settings,
) -> None:
    first = data_service.load_panel(settings, "sample_panel")
    close = first["close"].to_list()
    first["close"] = first["close"] * 0.0
    second = data_service.load_panel(settings, "sample_panel")

    assert second["close"].to_list() == close


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_two_evaluations_on_the_same_cached_data_share_no_written_column(
    settings: Settings, alpha: str
) -> None:
    before, _ = window_service.load_window(settings, "sample_panel", {})
    columns = before.columns
    volumes = before["volume"].to_list()

    check(settings, alpha)
    check(settings, alpha)
    after, _ = window_service.load_window(settings, "sample_panel", {})

    assert after.columns == columns
    assert after["volume"].to_list() == volumes


@pytest.mark.parametrize("alpha", sorted(ALPHAS))
def test_a_second_check_in_one_process_still_fails(settings: Settings, alpha: str) -> None:
    check(settings, alpha)

    assert check(settings, alpha).prefix_status == "FAIL"
