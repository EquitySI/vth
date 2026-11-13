"""Enums, records and configuration objects (Spec 03, sections 5 and 7)."""

from __future__ import annotations

import enum
from datetime import UTC, datetime
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors

SPOT: dict[str, Any] = {
    "market_id": "binance_spot",
    "description": "Binance spot market, default fee tier, USDT quote",
    "currency": "USDT",
    "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"],
    "trading_days_per_year": 365,
    "allow_short": False,
    "lot_size": 0.00001,
    "min_notional": 5.0,
    "tick_size": 0.01,
    "taker_fee_bps": 10.0,
    "maker_fee_bps": 10.0,
}

ENUMS = {
    "OrderSide": ["BUY", "SELL"],
    "OrderType": ["MARKET", "LIMIT"],
    "OrderStatus": ["NEW", "SUBMITTED", "PARTIALLY_FILLED", "FILLED", "CANCELLED", "REJECTED"],
    "PositionMode": ["LONG_ONLY", "SHORT_ONLY", "LONG_SHORT", "LONG_SHORT_BALANCED"],
    "FillAt": ["NEXT_OPEN", "NEXT_CLOSE"],
    "StopExecution": ["INTRABAR", "NEXT_BAR"],
    "ReasonCode": [
        "REBALANCE",
        "STOP_LOSS",
        "TAKE_PROFIT",
        "TRAILING_STOP",
        "TIME_STOP",
        "BREAKER_FLATTEN",
    ],
    "RejectCode": [
        "NO_SHORT",
        "NO_CASH",
        "VOLUME_CAP",
        "BELOW_TOLERANCE",
        "BELOW_MIN_QTY",
        "BELOW_MIN_NOTIONAL",
        "NO_PRICE",
    ],
    "RuleCode": [
        "NONE",
        "STOPPED",
        "HALTED",
        "MODE_CLIP",
        "ASSET_CAP",
        "SECTOR_CAP",
        "BALANCE",
        "GROSS_SCALE",
    ],
}


@pytest.mark.parametrize("name", list(ENUMS))
def test_enums_are_str_enums_with_the_documented_members(name: str) -> None:
    cls = getattr(_core, name)
    assert issubclass(cls, enum.StrEnum)
    assert [m.name for m in cls] == ENUMS[name]
    assert all(m.value == m.name for m in cls)


# ------------------------------------------------------------------ records


def test_order_round_trip_and_validation() -> None:
    created = datetime(2026, 3, 2, 7, 45, tzinfo=UTC)
    order = _core.Order("c1", "BTCUSDT", "BUY", 0.5, created)
    assert order.side is _core.OrderSide.BUY
    assert order.order_type is _core.OrderType.MARKET
    assert order.reason is _core.ReasonCode.REBALANCE
    assert order.limit_price is None and order.qty == 0.5  # noqa: PT018
    assert order.created_at == created
    assert order.to_dict()["created_at"] == "2026-03-02T07:45:00Z"
    assert order == _core.Order("c1", "BTCUSDT", _core.OrderSide.BUY, 0.5, created)
    with pytest.raises(errors.ConfigError, match="positive"):
        _core.Order("c1", "BTCUSDT", "BUY", 0.0, created)
    with pytest.raises(errors.ConfigError, match="limit_price"):
        _core.Order("c1", "BTCUSDT", "BUY", 1.0, created, order_type="LIMIT")
    with pytest.raises(errors.ConfigError, match="BUY, SELL"):
        _core.Order("c1", "BTCUSDT", "UP", 1.0, created)
    with pytest.raises(AttributeError):
        order.qty = 2.0  # type: ignore[misc]


def test_fill_intent_rejection_position_snapshot() -> None:
    when = datetime(2026, 3, 2, 8, tzinfo=UTC)
    fill = _core.Fill("f1", "c1", "BTCUSDT", "SELL", 2.0, 100.0, 0.2, when, "STOP_LOSS")
    assert fill.side is _core.OrderSide.SELL and fill.reason is _core.ReasonCode.STOP_LOSS  # noqa: PT018
    assert fill.timestamp == when and fill.fee == 0.2  # noqa: PT018
    with pytest.raises(errors.ConfigError):
        _core.Fill("f1", "c1", "BTCUSDT", "SELL", 2.0, 100.0, -1.0, when)

    intent = _core.OrderIntent("BTCUSDT", -1.5, "TIME_STOP")
    assert intent.delta_qty == -1.5 and intent.reason is _core.ReasonCode.TIME_STOP  # noqa: PT018

    rejection = _core.Rejection(when, "BTCUSDT", 1.0, 0.0, "NO_CASH")
    assert rejection.code is _core.RejectCode.NO_CASH and rejection.datetime == when  # noqa: PT018
    assert rejection.to_dict()["datetime"] == "2026-03-02T08:00:00Z"

    position = _core.PositionView("BTCUSDT", 1.0, 100.0, 110.0, 110.0, 10.0)
    snapshot = _core.AccountSnapshot(when, 1010.0, 900.0, 110.0, 0.0, 1.0, 0.1, 0.1, [position])
    assert snapshot.positions == (position,)
    assert snapshot.equity == 1010.0 and snapshot.datetime == when  # noqa: PT018
    assert snapshot.to_dict()["datetime"] == "2026-03-02T08:00:00Z"
    assert _core.AccountSnapshot(when, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0).positions == ()


# ------------------------------------------------------------------ MarketProfile


def test_market_profile_defaults_and_round_trip() -> None:
    profile = _core.MarketProfile(**SPOT)
    assert profile.market_id == "binance_spot"
    assert profile.min_qty == profile.lot_size
    assert profile.weekmask == "1111111"
    assert profile.max_leverage == 1.0
    assert profile.taker_fee(1000.0) == pytest.approx(1.0)
    again = _core.MarketProfile.from_dict(profile.to_dict())
    assert again == profile
    assert list(profile.to_dict()) == sorted(profile.to_dict())
    assert hash(again) == hash(profile)
    with pytest.raises(AttributeError):
        profile.position_mode  # type: ignore[attr-defined]  # noqa: B018


def test_market_profile_reports_every_problem_with_hints() -> None:
    with pytest.raises(errors.ProfileValidationError) as caught:
        _core.MarketProfile(
            **{
                **SPOT,
                "lot_size": 0,
                "trading_sessions": ["00:00-24:00", "9am-5pm"],
                "board_lot": 1,
            }
        )
    problems = dict(caught.value.problems)
    assert len(problems) == 3
    assert "'9am-5pm' is not HH:MM-HH:MM" in problems["trading_sessions[1]"]
    assert "profile 'binance_spot' is invalid (3 problems)" in str(caught.value)


def test_removed_profile_keys_point_to_the_spec() -> None:
    with pytest.raises(errors.ProfileValidationError, match="not supported in this version"):
        _core.MarketProfile(**{**SPOT, "account_model": "cash"})


# ------------------------------------------------------------------ RiskConfig


def test_risk_config_defaults_and_enums() -> None:
    config = _core.RiskConfig()
    assert config.position_mode is None
    assert config.max_gross_leverage == 1.0
    assert config.stop_execution is _core.StopExecution.INTRABAR
    assert config.atr_stop_period == 14
    custom = _core.RiskConfig(
        position_mode="long_short_balanced", stop_loss_pct=0.05, max_gross_leverage=2.0
    )
    assert custom.position_mode is _core.PositionMode.LONG_SHORT_BALANCED
    assert _core.RiskConfig(position_mode=_core.PositionMode.LONG_ONLY).position_mode == "LONG_ONLY"


def test_risk_config_validation_messages() -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.RiskConfig(stop_loss_pct=1.5, max_gross_leverage=0, typo_field=1)  # type: ignore[call-arg]
    fields = {field for field, _ in caught.value.problems}
    assert fields == {"stop_loss_pct", "max_gross_leverage", "typo_field"}
    with pytest.raises(errors.ConfigError):
        _core.RiskConfig(stop_execution="SOMETIME")


def test_risk_config_against_a_profile() -> None:
    spot = _core.MarketProfile(**SPOT)
    shorting = _core.MarketProfile(
        **{**SPOT, "market_id": "research", "allow_short": True, "max_leverage": 2.0}
    )
    _core.RiskConfig().validate(spot)
    with pytest.raises(errors.ConfigError, match="does not allow short positions"):
        _core.RiskConfig(position_mode="LONG_SHORT").validate(spot)
    _core.RiskConfig(position_mode="LONG_SHORT", max_gross_leverage=2.0).validate(shorting)
    with pytest.raises(errors.ConfigError, match="ceiling"):
        _core.RiskConfig(max_gross_leverage=3.0).validate(shorting)
    with pytest.raises(errors.ConfigError, match="sector"):
        _core.RiskConfig(max_sector_weight=0.3).validate(spot)
    _core.RiskConfig(max_sector_weight=0.3).validate(spot, has_sector_column=True)


def test_risk_config_is_frozen_and_replace_makes_a_copy() -> None:
    config = _core.RiskConfig(stop_loss_pct=0.05)
    with pytest.raises(AttributeError):
        config.stop_loss_pct = 0.1  # type: ignore[misc]
    other = config.replace(stop_loss_pct=0.1, take_profit_pct=0.2)
    assert (config.stop_loss_pct, other.stop_loss_pct, other.take_profit_pct) == (0.05, 0.1, 0.2)
    with pytest.raises(errors.ConfigError):
        config.replace(stop_loss_pct=2.0)


# ------------------------------------------------------------------ BacktestConfig


def test_backtest_config_defaults_match_spec_10() -> None:
    c = _core.BacktestConfig()
    assert (c.initial_cash, c.slippage_bps, c.max_volume_pct) == (10_000.0, 5.0, None)
    assert c.fill_at is _core.FillAt.NEXT_OPEN
    assert (c.rebalance_tolerance_pct, c.cash_buffer_pct, c.risk_free_rate) == (0.0025, 0.002, 0.0)
    assert (c.check, c.check_samples, c.record_positions) == (True, 5, True)
    assert (c.start, c.end) == (None, None)


def test_backtest_config_times_are_utc_datetimes() -> None:
    c = _core.BacktestConfig(start="2026-01-01", end=datetime(2026, 3, 2, 7, 45, tzinfo=UTC))
    assert c.start == datetime(2026, 1, 1, tzinfo=UTC)
    assert c.end == datetime(2026, 3, 2, 7, 45, tzinfo=UTC)
    assert c.to_dict()["start"] == "2026-01-01T00:00:00Z"
    with pytest.raises(errors.ConfigError, match="is after end"):
        _core.BacktestConfig(start="2026-03-02", end="2026-01-01")
    with pytest.raises(errors.ConfigError):
        _core.BacktestConfig(start=datetime(2026, 1, 1))  # naive  # noqa: DTZ001


def test_backtest_config_validation_and_hints() -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.BacktestConfig(initial_cash=0, slipage_bps=2, fill_at="LATER")  # type: ignore[call-arg]
    problems = dict(caught.value.problems)
    assert set(problems) == {"initial_cash", "slipage_bps", "fill_at"}
    assert "'slippage_bps'" in problems["slipage_bps"]


@pytest.mark.parametrize(
    "config",
    [
        _core.MarketProfile(**SPOT),
        _core.RiskConfig(
            position_mode="LONG_SHORT_BALANCED",
            max_gross_leverage=2.0,
            atr_stop_mult=2.5,
            max_holding_bars=30,
        ),
        _core.BacktestConfig(
            fill_at="NEXT_CLOSE", max_volume_pct=0.2, start="2026-01-01", end="2026-02-01T10:00:00Z"
        ),
    ],
)
def test_every_configuration_object_round_trips(
    config: _core.MarketProfile | _core.RiskConfig | _core.BacktestConfig,
) -> None:
    cls = type(config)
    again = cls.from_dict(config.to_dict())
    assert again == config
    assert str(again.to_dict()) == str(config.to_dict())
