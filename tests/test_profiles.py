"""Tests for market profiles validation and discovery."""

import pytest
from pathlib import Path
from vector_trading.core.profile import (
    MarketProfile,
    ProfileValidationError,
    validate_profile_dict,
    load_profile_file,
    get_profile,
    list_profiles,
    VN_STOCK_HSX,
    VN_FUTURES_VN30,
    CRYPTO_PERP,
    US_EQUITY,
)


def test_builtin_profiles_exist():
    assert VN_STOCK_HSX.market_id == "VN_STOCK_HSX"
    assert VN_STOCK_HSX.allow_short is False
    assert VN_STOCK_HSX.settlement_days == 2.5
    assert VN_STOCK_HSX.board_lot == 100
    assert VN_STOCK_HSX.tax_on_sell_bps == 10.0

    assert VN_FUTURES_VN30.allow_short is True
    assert VN_FUTURES_VN30.settlement_days == 0.0
    assert VN_FUTURES_VN30.board_lot == 1
    assert VN_FUTURES_VN30.initial_margin_pct == 0.17

    assert CRYPTO_PERP.allow_short is True
    assert US_EQUITY.settlement_days == 1.0


def test_validate_profile_dict_success():
    raw = {
        "market_id": "TEST_MARKET",
        "allow_short": True,
        "settlement_days": 1.0,
        "board_lot": 1,
        "price_band_pct": 0.05,
        "tax_on_sell_bps": 5.0,
        "maker_fee_bps": 2.0,
        "taker_fee_bps": 4.0,
        "initial_margin_pct": 0.5,
        "trading_sessions": ["09:00-11:30", "13:00-15:00"],
    }
    p = validate_profile_dict(raw, source="test")
    assert p.market_id == "TEST_MARKET"
    assert p.allow_short is True
    assert p.settlement_days == 1.0
    assert p.board_lot == 1
    assert p.price_band_pct == 0.05
    assert p.tax_on_sell_bps == 5.0
    assert p.maker_fee_bps == 2.0
    assert p.taker_fee_bps == 4.0
    assert p.initial_margin_pct == 0.5
    assert len(p.trading_sessions) == 2
    assert p.source == "test"


def test_validate_profile_dict_not_a_dict():
    with pytest.raises(ProfileValidationError, match="must be a dictionary"):
        validate_profile_dict(["not", "a", "dict"])


def test_validate_profile_dict_missing_and_invalid_fields():
    # Completely empty dict should trigger multiple validation errors
    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_dict({})
    err_msg = str(exc_info.value)
    assert "market_id" in err_msg
    assert "allow_short" in err_msg
    assert "settlement_days" in err_msg
    assert "board_lot" in err_msg
    assert "tax_on_sell_bps" in err_msg
    assert "taker_fee_bps" in err_msg
    assert "trading_sessions" in err_msg


def test_validate_profile_dict_invalid_bounds():
    # Negative settlement_days, 0 board lot, invalid margin
    bad_data = {
        "market_id": "BAD_EXCHANGE!",  # invalid chars
        "allow_short": "yes",          # should be boolean
        "settlement_days": -1.0,       # negative
        "board_lot": 0,                # < 1
        "price_band_pct": 2.5,         # > 1.0
        "tax_on_sell_bps": -5.0,       # negative
        "maker_fee_bps": -1.0,         # negative
        "taker_fee_bps": -2.0,         # negative
        "initial_margin_pct": 1.5,     # > 1.0
        "trading_sessions": ["9am to 5pm"], # invalid session format
    }
    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_dict(bad_data)
    err_msg = str(exc_info.value)
    assert "market_id" in err_msg
    assert "allow_short" in err_msg
    assert "settlement_days" in err_msg
    assert "board_lot" in err_msg
    assert "price_band_pct" in err_msg
    assert "tax_on_sell_bps" in err_msg
    assert "maker_fee_bps" in err_msg
    assert "taker_fee_bps" in err_msg
    assert "initial_margin_pct" in err_msg
    assert "trading_sessions" in err_msg or "Invalid trading session format" in err_msg


def test_load_profile_file_yaml(tmp_path):
    yaml_file = tmp_path / "custom.yaml"
    yaml_content = """
market_id: "TEMP_YAML_MARKET"
allow_short: false
settlement_days: 0.0
board_lot: 10
price_band_pct: 0.10
tax_on_sell_bps: 0.0
maker_fee_bps: 0.0
taker_fee_bps: 2.0
initial_margin_pct: 1.0
trading_sessions:
  - "09:30-16:00"
"""
    yaml_file.write_text(yaml_content, encoding="utf-8")
    profile = load_profile_file(yaml_file)
    assert profile.market_id == "TEMP_YAML_MARKET"
    assert profile.board_lot == 10

    # Retrieve via get_profile using path
    retrieved = get_profile(str(yaml_file))
    assert retrieved.market_id == "TEMP_YAML_MARKET"


def test_load_profile_file_json(tmp_path):
    json_file = tmp_path / "custom.json"
    json_content = """
{
  "market_id": "TEMP_JSON_MARKET",
  "allow_short": true,
  "settlement_days": 1.0,
  "board_lot": 1,
  "price_band_pct": null,
  "tax_on_sell_bps": 0.0,
  "maker_fee_bps": 1.0,
  "taker_fee_bps": 2.0,
  "initial_margin_pct": 0.25,
  "trading_sessions": ["00:00-24:00"]
}
"""
    json_file.write_text(json_content, encoding="utf-8")
    profile = load_profile_file(json_file)
    assert profile.market_id == "TEMP_JSON_MARKET"
    assert profile.initial_margin_pct == 0.25


def test_get_profile_lookup():
    p1 = get_profile("vn_stock_hsx")
    p2 = get_profile("VN_STOCK_HSX")
    assert p1.market_id == "VN_STOCK_HSX"
    assert p1 == p2

    with pytest.raises(KeyError, match="MarketProfile 'NON_EXISTENT' not found"):
        get_profile("NON_EXISTENT")


def test_validate_profile_dict_position_modes():
    base = {
        "market_id": "TEST_MODE",
        "allow_short": True,
        "settlement_days": 0.0,
        "board_lot": 1,
        "tax_on_sell_bps": 0.0,
        "taker_fee_bps": 2.0,
        "initial_margin_pct": 0.2,
        "trading_sessions": ["09:00-11:30"],
    }
    # Valid modes
    for mode in ["long_only", "short_only", "long_short", "long_short_balanced"]:
        p = validate_profile_dict({**base, "position_mode": mode})
        assert p.position_mode == mode

    # Invalid mode string
    with pytest.raises(ProfileValidationError, match="position_mode"):
        validate_profile_dict({**base, "position_mode": "invalid_mode"})

    # Incompatible: allow_short=False with short_only or long_short
    with pytest.raises(ProfileValidationError, match="allow_short=False cannot use position_mode 'short_only'"):
        validate_profile_dict({**base, "allow_short": False, "position_mode": "short_only"})

    with pytest.raises(ProfileValidationError, match="allow_short=False cannot use position_mode 'long_short'"):
        validate_profile_dict({**base, "allow_short": False, "position_mode": "long_short"})


def test_list_profiles_unique():
    profiles = list_profiles()
    assert len(profiles) >= 4
    ids = [p.market_id for p in profiles]
    assert len(ids) == len(set(ids))
