"""`simulate()` and `BacktestResult`: the backtest ledger through the Python binding (Spec 10)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from panels import make_panel

from vector_trading import _core
from vector_trading._core import errors

SPOT: dict[str, Any] = {
    "market_id": "binance_spot",
    "currency": "USDT",
    "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"],
    "trading_days_per_year": 365,
    "allow_short": False,
    "lot_size": 0.01,
    "min_notional": 5.0,
    "taker_fee_bps": 10.0,
}

METRIC_KEYS = [
    "total_return",
    "cagr",
    "annual_volatility",
    "sharpe_ratio",
    "sortino_ratio",
    "max_drawdown",
    "max_drawdown_days",
    "calmar_ratio",
    "var_95",
    "trades",
    "round_trips",
    "win_rate",
    "profit_factor",
    "avg_win_loss_ratio",
    "turnover",
    "avg_gross_exposure",
    "avg_net_exposure",
    "fees_paid",
    "fee_rate",
]


def rising(n: int = 48) -> _core.DataFrame:
    """One symbol, hourly bars, closes 100, 101, ..."""
    return make_panel([("A", h, 100.0 + h) for h in range(1, n + 1)])


def full_weight(df: _core.DataFrame, weight: float = 1.0) -> _core.Series:
    return df["close"] * 0.0 + weight


def config(**kwargs: Any) -> _core.BacktestConfig:
    kwargs.setdefault("slippage_bps", 0.0)
    kwargs.setdefault("check", False)
    return _core.BacktestConfig(**kwargs)


def run(df: _core.DataFrame, weights: _core.Series, **kwargs: Any) -> _core.BacktestResult:
    kwargs.setdefault("config", config())
    return _core.simulate(df, weights, _core.MarketProfile(**SPOT), **kwargs)


def test_buy_and_hold_trades_once_and_tracks_the_price() -> None:
    df = rising()
    result = run(df, full_weight(df))
    assert result.trades["symbol"] == ["A"]
    assert result.trades["side"] == ["BUY"]
    assert result.trades["pnl"] == [None]
    equity = result.equity["equity"]
    assert equity[0] == 10_000.0
    assert len(equity) == 48
    assert equity[-1] > equity[0]
    assert all(d <= 0.0 for d in result.equity["drawdown"])


def test_the_first_fill_is_after_the_first_decision() -> None:
    df = rising()
    result = run(df, full_weight(df))
    assert result.trades["datetime"][0] > result.equity["datetime"][0]
    assert result.positions is not None
    assert result.positions["datetime"][0] == result.equity["datetime"][0]
    pairs = zip(result.positions["price_time"], result.positions["datetime"], strict=True)
    assert all(price_time <= decided for price_time, decided in pairs)


def test_tables_are_column_dicts_with_utc_datetimes() -> None:
    df = rising()
    result = run(df, full_weight(df))
    assert list(result.equity) == [
        "datetime",
        "cash",
        "positions_value",
        "equity",
        "drawdown",
        "gross_exposure",
        "net_exposure",
    ]
    first = result.equity["datetime"][0]
    assert isinstance(first, datetime)
    assert first.tzinfo is not None
    assert first == datetime(2026, 1, 1, 1, tzinfo=UTC)
    expected = {"datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason"}
    assert set(result.trades) >= expected


def test_metrics_cover_the_registry_and_use_none_when_undefined() -> None:
    df = rising()
    result = run(df, full_weight(df))
    assert list(result.metrics) == METRIC_KEYS
    assert result.metrics["sharpe_ratio"] is None  # two days of returns: too short
    assert result.metrics["profit_factor"] is None
    assert result.metrics["trades"] == 1.0
    assert result.metrics["total_return"] is not None
    assert result.diagnostics["too_short"] is True


def test_diagnostics_and_summary() -> None:
    df = rising()
    result = run(df, full_weight(df))
    assert result.diagnostics["bars"] == 48
    assert result.diagnostics["symbols"] == 1
    assert result.diagnostics["interval"] == "60m"
    assert result.diagnostics["fill_at"] == "NEXT_OPEN"
    assert result.diagnostics["checked"] is False
    text = result.summary()
    assert "Assumptions: profile binance_spot, fills at next open" in text
    assert text.splitlines()[0] == "Backtest summary"
    assert result.assumptions()[0].startswith("Assumptions:")


def test_the_result_is_read_only_and_json_safe() -> None:
    df = rising()
    result = run(df, full_weight(df))
    with pytest.raises(AttributeError):
        result.metrics = {}  # type: ignore[misc]
    dumped = json.dumps(result.to_dict())
    assert "equity" in json.loads(dumped)
    assert "BacktestResult(" in repr(result)


def test_the_configs_that_were_used_are_returned() -> None:
    df = rising()
    cfg = config(initial_cash=5_000)
    result = run(df, full_weight(df), config=cfg)
    assert result.config == cfg
    assert result.profile.market_id == "binance_spot"
    assert result.risk == _core.RiskConfig()
    assert result.equity["equity"][0] == 5_000.0


def test_config_and_risk_may_be_dicts_and_default_when_omitted() -> None:
    df = rising()
    from_dict = run(df, full_weight(df), config={"slippage_bps": 0.0, "check": False})
    explicit = run(df, full_weight(df))
    assert from_dict.equity == explicit.equity
    default = _core.simulate(df, full_weight(df), SPOT)
    assert default.config == _core.BacktestConfig()
    assert default.diagnostics["bars"] == 48


def test_weights_must_come_from_the_same_data() -> None:
    df = rising()
    other = rising()
    with pytest.raises(errors.AlphaOutputError):
        run(df, full_weight(other))


def test_division_by_zero_gives_null_weights_that_trade_nothing() -> None:
    df = rising()
    weights = full_weight(df) / (df["close"] - df["close"])
    result = run(df, weights)
    assert result.trades["symbol"] == []


def test_null_weights_count_as_zero() -> None:
    df = rising()
    weights = df["close"].where(df["close"] < 0, None)
    result = run(df, weights)
    assert result.trades["symbol"] == []
    assert result.metrics["total_return"] == 0.0


def test_boolean_weights_are_read_as_one_and_zero() -> None:
    df = rising()
    result = run(df, df["close"] > 0.0)
    assert result.trades["symbol"] == ["A"]


def test_a_stop_loss_closes_the_position_and_is_reported() -> None:
    falling = make_panel(
        [("A", h, 100.0) for h in range(1, 4)]
        + [("A", h, 100.0 - 3 * (h - 3)) for h in range(4, 12)]
    )
    result = run(falling, full_weight(falling), risk=_core.RiskConfig(stop_loss_pct=0.05))
    assert "STOP_LOSS" in result.trades["reason"]
    assert result.events[0]["type"] == "STOP"
    # The alpha keeps asking for the stopped side, so the symbol is not bought again.
    assert result.trades["side"].count("BUY") == 1


def test_the_position_mode_and_asset_cap_come_from_the_risk_config() -> None:
    df = make_panel([("A", h, 100.0) for h in range(1, 6)])
    capped = run(df, full_weight(df), risk=_core.RiskConfig(max_asset_weight=0.25))
    full = run(df, full_weight(df))
    assert capped.trades["qty"][0] < 0.3 * full.trades["qty"][0]
    assert capped.diagnostics["rule_counts"].get("ASSET_CAP", 0) > 0


def test_sectors_are_needed_for_a_sector_cap() -> None:
    df = rising()
    risk = _core.RiskConfig(max_sector_weight=0.3)
    with pytest.raises(errors.ConfigError, match="max_sector_weight"):
        run(df, full_weight(df), risk=risk)
    result = _core.simulate(
        df, full_weight(df), SPOT, config=config(), risk=risk, sectors={"A": "tech"}
    )
    assert result.diagnostics["rule_counts"].get("SECTOR_CAP", 0) > 0


def test_the_risk_leverage_limit_is_applied() -> None:
    df = rising()
    full = run(df, full_weight(df))
    half = run(df, full_weight(df), risk=_core.RiskConfig(max_gross_leverage=0.5))
    assert half.trades["qty"][0] < 0.6 * full.trades["qty"][0]


def test_instruments_override_the_lot_size() -> None:
    df = rising()
    plain = run(df, full_weight(df))
    coarse = run(df, full_weight(df), instruments={"A": {"lot_size": 1.0, "min_qty": 1.0}})
    assert coarse.trades["qty"][0] == float(int(coarse.trades["qty"][0]))
    assert plain.trades["qty"][0] != coarse.trades["qty"][0]


def test_a_cancelled_token_stops_the_run() -> None:
    df = rising()
    token = _core.CancelToken()
    token.cancel()
    with pytest.raises(errors.CancelledError):
        run(df, full_weight(df), cancel=token)


def test_wrong_argument_types_raise_type_error() -> None:
    df = rising()
    with pytest.raises(TypeError):
        _core.simulate(df, full_weight(df), 42)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        _core.simulate(df, full_weight(df), SPOT, config=42)  # type: ignore[arg-type]


def test_an_invalid_config_reports_the_problem() -> None:
    df = rising()
    with pytest.raises(errors.ConfigError):
        run(df, full_weight(df), config={"initial_cash": -5})


def test_two_symbols_are_traded_in_sorted_order() -> None:
    rows = [(s, h, p + h) for s, p in (("B", 50.0), ("A", 100.0)) for h in range(1, 6)]
    df = make_panel(rows)
    weights = full_weight(df, 0.4)
    result = run(df, weights)
    assert result.trades["symbol"][:2] == ["A", "B"]
    assert set(result.trades["symbol"]) == {"A", "B"}
    assert result.diagnostics["symbols"] == 2


def test_running_twice_gives_equal_tables() -> None:
    df = rising()
    first = run(df, full_weight(df, 0.7))
    second = run(df, full_weight(df, 0.7))
    assert first.equity == second.equity
    assert first.trades == second.trades
    assert first.metrics == second.metrics


# ---- run weights (Spec 03 section 4.1) ---------------------------------------------------------

SHORTS = {**SPOT, "market_id": "test_shorts", "allow_short": True, "max_leverage": 1.5}

#: A long on its first two bars then short; B flat; C long from its third bar.
WEIGHT_ROWS = [
    ("A", 1, 100.0, 0.6),
    ("A", 2, 104.0, 0.6),
    ("A", 3, 106.0, -0.5),
    ("A", 4, 103.0, -0.5),
    ("A", 5, 101.0, -0.5),
    ("B", 1, 50.0, 0.0),
    ("B", 2, 51.0, 0.0),
    ("B", 3, 52.0, 0.0),
    ("B", 4, 53.0, 0.0),
    ("B", 5, 54.0, 0.0),
    ("C", 1, 20.0, 0.0),
    ("C", 2, 21.0, 0.0),
    ("C", 3, 22.0, 0.3),
    ("C", 4, 23.0, 0.3),
    ("C", 5, 24.0, 0.3),
]


def weights_run() -> _core.BacktestResult:
    rows = [(s, h, c) for s, h, c, _ in WEIGHT_ROWS]
    df = make_panel(rows, weight=[w for *_, w in WEIGHT_ROWS])
    weights = df["weight"] * 1.0
    risk = {"max_gross_leverage": 1.5}
    return _core.simulate(df, weights, _core.MarketProfile(**SHORTS), config=config(), risk=risk)


def test_the_run_weights_are_the_held_symbols_after_each_bars_fills() -> None:
    result = weights_run()
    weights = result.weights
    assert weights is not None
    assert list(weights) == ["datetime", "symbol", "quantity", "market_value", "weight"]
    rows = list(zip(*weights.values(), strict=True))
    times = result.equity["datetime"]
    assert {r[0] for r in rows} == set(times[1:]), "the first bar holds nothing; the last does"
    assert all(isinstance(r[0], datetime) and r[0].tzinfo is not None for r in rows)
    assert "B" not in weights["symbol"], "a flat symbol has no row"
    by_bar = {(r[0], r[1]): r for r in rows}
    assert by_bar[(times[1], "A")][2] > 0 and by_bar[(times[3], "A")][2] < 0
    assert by_bar[(times[3], "A")][4] < 0, "a short has a negative weight"
    assert [s for t, s in by_bar if t == times[-1]] == ["A", "C"]
    closes = {(s, h): c for s, h, c, _ in WEIGHT_ROWS}
    for when, symbol, quantity, value, weight in rows:
        hour = times.index(when) + 1
        assert value == pytest.approx(quantity * closes[(symbol, hour)], rel=1e-12)
        assert weight == pytest.approx(value / result.equity["equity"][hour - 1], rel=1e-12)


def test_the_run_weights_of_each_bar_sum_to_its_net_and_gross_exposure() -> None:
    result = weights_run()
    weights = result.weights
    assert weights is not None
    for i, when in enumerate(result.equity["datetime"]):
        bar = [w for t, w in zip(weights["datetime"], weights["weight"], strict=True) if t == when]
        assert sum(bar) == pytest.approx(result.equity["net_exposure"][i], abs=1e-12)
        gross = sum(abs(w) for w in bar)
        assert gross == pytest.approx(result.equity["gross_exposure"][i], abs=1e-12)


def test_the_run_weights_stay_out_of_the_result_dictionary() -> None:
    assert "weights" not in weights_run().to_dict()


#: An alpha that trades the panel's ``weight`` column.
WEIGHT_ALPHA = """
from vector_trading import register_alpha


@register_alpha(name="column_weight")
def column_weight(df):
    return df["weight"] * 1.0
"""


def test_a_stored_backtest_keeps_the_run_weights_of_its_result(tmp_path: Path) -> None:
    import yaml

    from vector_trading.services import backtest as backtest_service
    from vector_trading.services.settings import Settings
    from vector_trading.services.store import Store

    settings = Settings(
        home=tmp_path,
        data_dir=tmp_path / "data",
        alphas_dir=tmp_path / "alphas",
        profiles_dir=tmp_path / "profiles",
        db_path=tmp_path / "data" / "vt.sqlite",
        max_jobs=1,
        max_upload_mb=10,
    ).ensure()
    lines = ["datetime,symbol,open,high,low,close,volume,weight"]
    for symbol, hour, close, weight in sorted(WEIGHT_ROWS):
        when = datetime(2026, 1, hour + 1, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f"{when},{symbol},{close},{close},{close},{close},1000000,{weight}")
    (settings.data_dir / "weights_panel.csv").write_text("\n".join(lines) + "\n")
    profile = {**SHORTS, "trading_sessions": ["00:00-24:00"]}
    (settings.profiles_dir / "test_shorts.yaml").write_text(yaml.safe_dump(profile))
    request = {
        "alpha": "column_weight",
        "source": WEIGHT_ALPHA,
        "dataset": "weights_panel",
        "profile": "test_shorts",
        "config": {"slippage_bps": 0.0, "check": False},
        "risk": {"max_gross_leverage": 1.5},
    }
    store = Store(settings.db_path)
    try:
        results: dict[str, Any] = {}
        out = backtest_service.run_backtest(settings, store, request, results=results)
        stored = store.get_series(out["run_id"], "weights")
        equity = store.get_series(out["run_id"], "equity")
    finally:
        store.close()
    assert stored is not None and stored["symbol"], "the run stores its run weights"
    assert stored == backtest_service.iso_table(results["main"].weights)
    assert stored["datetime"][-1] == equity["datetime"][-1], "the last bar has rows"
    for i, when in enumerate(equity["datetime"]):
        bar = [w for t, w in zip(stored["datetime"], stored["weight"], strict=True) if t == when]
        assert sum(bar) == pytest.approx(equity["net_exposure"][i], abs=1e-12)
        assert sum(map(abs, bar)) == pytest.approx(equity["gross_exposure"][i], abs=1e-12)


# -- --interval on the run commands (Spec 13 section 4.1) ----------------------------------------

BY_INTERVAL = (
    "from vector_trading import DataFrame, Series, register_alpha\n\n"
    "@register_alpha(name='by_interval')\n"
    "def by_interval(df: DataFrame) -> Series:\n"
    "    return df['close'] * 0.0 + (1.0 if df.interval == '1d' else 0.0)\n"
)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A temporary ``VT_HOME`` with an hourly sample and an alpha that holds only on daily bars."""
    from vector_trading.host import registry
    from vector_trading.services import data as data_service
    from vector_trading.services.settings import load_settings

    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    settings = load_settings().ensure()
    data_service.generate_sample(settings, symbols=2, bars_per_symbol=80)
    settings.alphas_dir.mkdir(parents=True, exist_ok=True)
    (settings.alphas_dir / "by_interval.py").write_text(BY_INTERVAL)
    registry.clear()
    yield settings
    registry.clear()


def _vth(*args: str) -> tuple[int, dict[str, Any]]:
    from typer.testing import CliRunner

    from vector_trading.cli.main import app

    result = CliRunner().invoke(app, [*args, "--json"])
    return result.exit_code, json.loads(result.stdout)


def test_a_backtest_runs_on_the_interval_it_is_given(home: Any) -> None:
    run = ("backtest", "-a", "by_interval", "-d", "sample_panel", "--no-check", "--no-save")
    code, inferred = _vth(*run)
    assert code == 0, inferred
    assert inferred["data"]["metrics"]["trades"] == 0
    code, daily = _vth(*run, "--interval", "1d")
    assert code == 0, daily
    assert daily["data"]["metrics"]["trades"] > 0
    code, refused = _vth("backtest", "--strategy", "mine@1", "--interval", "1d")
    assert code != 0
    assert "--strategy cannot be used with --interval" in refused["error"]["message"]


def test_every_run_window_takes_the_interval_of_the_request(home: Any) -> None:
    from vector_trading.services import optimize, window
    from vector_trading.services.dispatch import rules

    assert window.load_window(home, "sample_panel", {})[0].interval == "60m"
    for load in (window.load_window, optimize.sweep_window):
        panel, _ = load(home, "sample_panel", {"interval": "1d"})
        assert panel.interval == "1d", load
    argv = rules.build_argv("backtest", {"alpha": "by_interval", "interval": "1d"})
    assert argv[argv.index("--interval") + 1] == "1d"


# -- callable alphas in the Python API (Spec 10 section 2, Spec 06 section 3.7) -------------------

HOLD = (
    "from vector_trading import DataFrame, Series, register_alpha\n\n"
    "@register_alpha(name='hold')\n"
    "def hold(df: DataFrame) -> Series:\n"
    "    return df['close'] * 0.0 + 1.0\n"
)
UNCHECKED = {"check": False, "slippage_bps": 0.0}


def _files(root: Path) -> dict[str, int]:
    """Every file under ``root`` but the data cache's status file of this process, which moves
    to the data folder a run reads (``services/data_cache.py``)."""
    found = (p for p in root.rglob("*") if p.is_file() and ".cache" not in p.parts)
    return {str(p.relative_to(root)): p.stat().st_size for p in found}


def _panel(settings: Any) -> _core.DataFrame:
    from vector_trading.services import data as data_service

    return data_service.load_panel(settings, "sample_panel")


def test_a_callable_alpha_runs_unchecked_and_stores_nothing(home: Any) -> None:
    import vector_trading as vt

    df = _panel(home)
    before = _files(home.home)
    result = vt.backtest(df, lambda d: full_weight(d, 0.5), config=UNCHECKED)
    assert _files(home.home) == before, "a callable run writes nothing under VT_HOME"
    profile = vt.get_profile("binance_spot")
    direct = _core.simulate(df, full_weight(df, 0.5), profile, config=UNCHECKED)
    assert result.metrics == direct.metrics
    assert result.metrics["trades"] > 0
    assert result.alpha_name == "<lambda>"


def test_a_callable_gets_params_as_keyword_arguments(home: Any) -> None:
    import vector_trading as vt

    def scaled(df: _core.DataFrame, level: float = 1.0) -> _core.Series:
        return full_weight(df, level)

    df = _panel(home)
    engine = vt.BacktestEngine(config=UNCHECKED)
    quarter = engine.run(df, scaled, {"level": 0.25})
    direct = vt.backtest(df, lambda d: full_weight(d, 0.25), config=UNCHECKED)
    assert quarter.metrics == direct.metrics
    assert quarter.metrics != engine.run(df, scaled).metrics, "two symbols at 0.25: gross 0.5"
    assert quarter.alpha_name == "scaled"


def test_the_blend_of_combine_alphas_runs_as_its_registered_alpha(home: Any) -> None:
    import vector_trading as vt

    (home.alphas_dir / "hold.py").write_text(HOLD)
    vt.discover_alphas(home.alphas_dir)
    df = _panel(home)
    blend = vt.combine_alphas({"hold": 1.0})
    blended = vt.backtest(df, blend, config=_core.BacktestConfig(**UNCHECKED))
    registered = vt.backtest(df, "hold", config=UNCHECKED)
    assert blended.metrics == registered.metrics
    assert blended.metrics["trades"] > 0


def test_a_callable_with_the_check_on_is_refused(home: Any) -> None:
    import vector_trading as vt
    from vector_trading.errors import ConfigError

    df = _panel(home)
    hold = lambda d: full_weight(d)  # noqa: E731
    for checked in (None, {"slippage_bps": 0.0}, {"check": True}, _core.BacktestConfig()):
        with pytest.raises(ConfigError, match=r"check=False"):
            vt.backtest(df, hold, config=checked)
    with pytest.raises(ConfigError, match=r"callable alpha runs only in backtest\(\)"):
        vt.check_alpha(df, hold)
    with pytest.raises(ConfigError, match=r"callable alpha runs only in backtest\(\)"):
        vt.optimize(df, hold, {"level": [1.0]}, config=UNCHECKED)
    with pytest.raises(ConfigError, match=r"got int"):
        vt.backtest(df, 3, config=UNCHECKED)  # type: ignore[arg-type]


def test_an_error_in_a_callable_is_an_alpha_error(home: Any) -> None:
    import vector_trading as vt
    from vector_trading.errors import AlphaError

    def broken(df: _core.DataFrame) -> _core.Series:
        raise ValueError("no weights today")

    with pytest.raises(AlphaError, match="no weights today"):
        vt.backtest(_panel(home), broken, config=UNCHECKED)
