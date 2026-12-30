"""The services trading period acts like ``BacktestConfig.start`` (Spec 10 section 3): the alpha
sees every bar before ``range.from``, so indicators are warm when the account starts trading."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import compare as compare_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

ALPHA = """
from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="warm_sma", description="Long once a 20-bar SMA exists")
def warm_sma(df: DataFrame, window: int = 20) -> Series:
    return ta.ts_sma(df["close"], window=window).notna() * 1.0
"""

FIRST = datetime(2024, 1, 1, 1, tzinfo=UTC)
BARS = 200
T_INDEX = 60
T = FIRST + timedelta(hours=T_INDEX)
T_TEXT = T.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "warm_sma.py").write_text(ALPHA)
    return tmp_path


@pytest.fixture
def settings(home: Path) -> Settings:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    data_service.generate_sample(settings, symbols=1, bars_per_symbol=BARS)
    return settings


def request(**extra: Any) -> dict[str, Any]:
    return {"alpha": "warm_sma", "dataset": "sample_panel", **extra}


def backtest(settings: Settings, **extra: Any) -> dict[str, Any]:
    store = Store(settings.db_path)
    out = backtest_service.run_backtest(settings, store, request(**extra))
    return {
        "out": out,
        "equity": store.get_series(out["run_id"], "equity"),
        "trades": store.get_series(out["run_id"], "trades"),
    }


# ---- the helper ------------------------------------------------------------------------------


def test_from_becomes_the_config_start() -> None:
    config = window_service.trading_config(request(range={"from": T_TEXT}))
    assert config == {"start": T_TEXT}


def test_a_config_start_wins_over_from() -> None:
    later = "2024-01-05T00:00:00Z"
    config = window_service.trading_config(
        request(range={"from": T_TEXT}, config={"start": later, "slippage_bps": 1.0})
    )
    assert config == {"start": later, "slippage_bps": 1.0}


def test_from_is_written_as_iso_utc() -> None:
    for given in ("2024-01-03", "2024-01-03T00:00:00+00:00", "2024-01-03T07:00:00+07:00"):
        config = window_service.trading_config(request(range={"from": given}))
        assert config == {"start": "2024-01-03T00:00:00Z"}


def test_no_range_leaves_the_config_as_given() -> None:
    given = {"initial_cash": 5_000.0}
    assert window_service.trading_config(request(config=given)) == given
    assert window_service.trading_config(request(range={"to": T_TEXT})) == {}


def test_the_panel_keeps_every_bar_before_from_and_none_after_to(settings: Settings) -> None:
    to = FIRST + timedelta(hours=150)
    df, _ = window_service.load_window(
        settings,
        "sample_panel",
        request(range={"from": T_TEXT, "to": to.strftime("%Y-%m-%dT%H:%M:%SZ")}),
    )
    times = df["datetime"].to_list()
    assert min(times) == FIRST
    assert max(times) == to


# ---- the end of the period and the time zone of the computer ----------------------------------

ZONES = ("UTC", "Asia/Ho_Chi_Minh", "America/New_York")


@pytest.fixture(params=ZONES)
def zone(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """This process on a computer in the zone: the test sets it, vth never does."""
    if not hasattr(time, "tzset"):
        pytest.skip("this system has no time.tzset")
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()


def dataset(settings: Settings, name: str, first: datetime, step: timedelta, bars: int) -> str:
    """``bars`` made-up bars of one symbol, the first one stamped ``first``."""
    prices = [100.0 + i % 7 for i in range(bars)]
    pl.DataFrame(
        {"datetime": [first + step * i for i in range(bars)], "symbol": ["AAA"] * bars}
        | {name: prices for name in ("open", "high", "low", "close", "volume")}
    ).write_parquet(settings.data_dir / f"{name}.parquet")
    return name


def daily(settings: Settings) -> str:
    """120 daily bars stamped 2024-01-02 to 2024-04-30, each at 00:00 UTC."""
    return dataset(settings, "daily", datetime(2024, 1, 2, tzinfo=UTC), timedelta(days=1), 120)


def test_an_end_date_reads_the_same_bars_in_every_zone(settings: Settings, zone: str) -> None:
    df, _ = window_service.load_window(settings, daily(settings), {"range": {"to": "2024-04-30"}})
    assert len(df) == 120


@pytest.mark.parametrize(
    ("end", "midnight", "close", "hourly"),
    [
        (None, 120, 120, 2_880),
        ("2024-04-30", 120, 120, 2_880),
        ("2024-04-29", 120, 120, 2_880),  # the day of the last stamp at 07:45
        ("2024-03-31", 91, 91, 2_184),
        ("2024-03-31T00:00:00", 90, 90, 2_160),
        ("2024-03-31T00:00:00Z", 90, 90, 2_160),
        ("2024-03-31T00:00:00+07:00", 89, 90, 2_153),
    ],
)
def test_how_many_bars_an_end_keeps(
    settings: Settings, zone: str, end: str | None, midnight: int, close: int, hourly: int
) -> None:
    """The same 120 days three times: stamped at midnight, at 07:45 UTC (a market that closes at
    14:45 in Vietnam) and once an hour."""
    day, hour = timedelta(days=1), timedelta(hours=1)
    made = [
        daily(settings),
        dataset(settings, "close", datetime(2024, 1, 1, 7, 45, tzinfo=UTC), day, 120),
        dataset(settings, "hourly", datetime(2024, 1, 1, 1, tzinfo=UTC), hour, 2_880),
    ]
    for load in (window_service.load_window, optimize_service.sweep_window):
        kept = [len(load(settings, name, {"range": {"to": end}})[0]) for name in made]
        assert kept == [midnight, close, hourly], load.__name__


def test_a_backtest_a_compare_and_a_sweep_end_on_the_same_bar(
    settings: Settings, zone: str
) -> None:
    ran = {"dataset": daily(settings), "range": {"to": "2024-03-31"}}
    out = backtest(settings, **ran)["out"]
    assert out["period"]["bars"] == 91 and out["period"]["end"] == "2024-04-01T00:00:00Z"
    compared = compare_service.compare_backtest(settings, request(**ran))
    assert compared["variants"]["raw"]["diagnostics"]["bars"] == 91
    assert optimize(settings, **ran)["diagnostics"]["bars"] == 91
    assert check_service.check_alpha(settings, request(**ran))["causal"] is True


# ---- the end in the key of a run ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("end", "instant"),
    [
        ("2024-03-31", "2024-04-01T00:00:00Z"),
        ("2024-12-31", "2025-01-01T00:00:00Z"),
        ("9999-12-31", "9999-12-31T23:59:59Z"),
        ("2024-03-31T00:00:00", "2024-03-31T00:00:00Z"),
        ("2024-03-31 07:45", "2024-03-31T07:45:00Z"),
        ("2024-03-31T00:00:00+07:00", "2024-03-30T17:00:00Z"),
        ("2024-03-31T00:00:00.250000+00:00", "2024-03-31T00:00:00.250000Z"),
        # the form of the key stays as it is written: the hash of a run stored with it
        ("2024-03-31T00:00:00Z", "2024-03-31T00:00:00Z"),
        ("2024-03-31T00:00:00.000Z", "2024-03-31T00:00:00.000Z"),
        (None, None),
        ("", ""),
    ],
)
def test_the_key_holds_the_instant_of_the_end(end: str | None, instant: str | None) -> None:
    assert window_service.end_instant({"to": end}) == instant


def test_a_request_without_a_range_has_no_end_in_its_key() -> None:
    assert window_service.end_instant({}) is None


# ---- the services ----------------------------------------------------------------------------


def test_range_from_equals_config_start(settings: Settings) -> None:
    by_range = backtest(settings, range={"from": T_TEXT})
    by_config = backtest(settings, config={"start": T_TEXT})
    assert by_range["equity"] == by_config["equity"]
    assert by_range["trades"] == by_config["trades"]
    assert by_range["out"]["metrics"] == by_config["out"]["metrics"]
    assert by_range["out"]["period"]["start"] == T_TEXT


def test_the_first_fill_after_from_is_on_the_next_bar(settings: Settings) -> None:
    run = backtest(settings, range={"from": T_TEXT})
    first_fill = run["trades"]["datetime"][0]
    assert first_fill == (T + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_compare_with_from_equals_compare_with_config_start(settings: Settings) -> None:
    by_range = compare_service.compare_backtest(settings, request(range={"from": T_TEXT}))
    by_config = compare_service.compare_backtest(settings, request(config={"start": T_TEXT}))
    for name in ("raw", "managed", "benchmark"):
        assert by_range["variants"][name]["metrics"] == by_config["variants"][name]["metrics"]
    assert by_range["variants"]["raw"]["diagnostics"]["bars"] == BARS - T_INDEX


def test_the_prefix_check_evaluates_on_all_loaded_data(settings: Settings) -> None:
    with_from = check_service.check_alpha(settings, request(range={"from": T_TEXT}))
    without = check_service.check_alpha(settings, request())
    assert with_from["causal"] is True
    assert with_from["rows_checked"] == without["rows_checked"]


def optimize(settings: Settings, **extra: Any) -> dict[str, Any]:
    store = Store(settings.db_path)
    out = optimize_service.run_optimization(
        settings, store, request(grid={"window": [20]}, **extra)
    )
    run = store.get_run(out["run_id"]) or {}
    return {"summary": out["summary"], "diagnostics": run.get("diagnostics")}


@pytest.mark.parametrize("extra", [{"range": {"from": T_TEXT}}, {"config": {"start": T_TEXT}}])
def test_the_optimizer_splits_the_bars_from_start_on(
    settings: Settings, extra: dict[str, Any]
) -> None:
    trading = BARS - T_INDEX
    split = T + timedelta(hours=int(trading * (1 - 0.3)))
    run = optimize(settings, **extra)
    assert run["summary"]["split_time"] == split.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert run["diagnostics"]["bars"] == trading


# ---- the command line ------------------------------------------------------------------------


def pbt(home: Path, *args: str) -> dict[str, Any]:
    result = CliRunner().invoke(app, [*args, "--json", "--home", str(home)])
    assert result.exit_code == 0, result.stderr
    data: dict[str, Any] = json.loads(result.stdout)["data"]
    return data


def test_pbt_backtest_from_equals_config_start(settings: Settings, home: Path) -> None:
    args = ("backtest", "-a", "warm_sma", "-d", "sample_panel")
    by_from = pbt(home, *args, "--from", T_TEXT)
    by_config = pbt(home, *args, "--config", json.dumps({"start": T_TEXT}))
    assert by_from["metrics"] == by_config["metrics"]
    assert by_from["period"] == by_config["period"]
    assert by_from["period"]["start"] == T_TEXT
    store = Store(settings.db_path)
    trades = store.get_series(by_from["run_id"], "trades") or {}
    assert trades["datetime"][0] == (T + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_pbt_optimize_from_splits_the_bars_from_start_on(settings: Settings, home: Path) -> None:
    out = pbt(home, "optimize", "-a", "warm_sma", "-d", "sample_panel", "--from", T_TEXT)
    split = T + timedelta(hours=int((BARS - T_INDEX) * (1 - 0.3)))
    assert out["summary"]["split_time"] == split.strftime("%Y-%m-%dT%H:%M:%SZ")
