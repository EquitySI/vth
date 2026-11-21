"""`simulate()` and `BacktestResult`: the backtest ledger through the Python binding (Spec 10)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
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
