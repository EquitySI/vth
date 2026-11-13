"""Tests for portfolio reconciler position modes: long_only, short_only, long_short_balanced."""

from datetime import datetime, timezone
import pytest
from vector_trading.core.types import OrderSide
from vector_trading.core.profile import MarketProfile
from vector_trading.core.reconciler import PortfolioReconciler


@pytest.fixture
def base_profile_kwargs():
    return {
        "market_id": "TEST_RECONCILER",
        "allow_short": True,
        "settlement_days": 0.0,
        "board_lot": 1,
        "price_band_pct": None,
        "tax_on_sell_bps": 0.0,
        "maker_fee_bps": 0.0,
        "taker_fee_bps": 5.0,
        "initial_margin_pct": 1.0,  # 1.0x cash
        "trading_sessions": ["00:00-24:00"],
    }


def test_reconciler_long_only_mode(base_profile_kwargs):
    profile = MarketProfile(**base_profile_kwargs, position_mode="long_only")
    reconciler = PortfolioReconciler(profile)

    current_holdings = {}
    current_prices = {"AAPL": 100.0, "TSLA": 200.0}
    # Alpha emits +50% on AAPL and -50% on TSLA
    target_weights = {"AAPL": 0.5, "TSLA": -0.5}
    cash = 100_000.0
    ts = datetime.now(timezone.utc)

    orders = reconciler.reconcile(current_holdings, current_prices, target_weights, cash, ts)

    # In long_only mode, TSLA's negative weight should be ignored/clipped to 0
    symbols_ordered = [o.symbol for o in orders]
    assert "AAPL" in symbols_ordered
    assert "TSLA" not in symbols_ordered
    aapl_order = [o for o in orders if o.symbol == "AAPL"][0]
    assert aapl_order.side == OrderSide.BUY
    assert aapl_order.qty == 500  # (100,000 * 0.5) / 100 = 500 shares


def test_reconciler_short_only_mode(base_profile_kwargs):
    profile = MarketProfile(**base_profile_kwargs, position_mode="short_only")
    reconciler = PortfolioReconciler(profile)

    current_holdings = {}
    current_prices = {"AAPL": 100.0, "TSLA": 200.0}
    target_weights = {"AAPL": 0.5, "TSLA": -0.5}
    cash = 100_000.0
    ts = datetime.now(timezone.utc)

    orders = reconciler.reconcile(current_holdings, current_prices, target_weights, cash, ts)

    # In short_only mode, AAPL's positive weight should be ignored/clipped to 0
    symbols_ordered = [o.symbol for o in orders]
    assert "TSLA" in symbols_ordered
    assert "AAPL" not in symbols_ordered
    tsla_order = [o for o in orders if o.symbol == "TSLA"][0]
    assert tsla_order.side == OrderSide.SELL
    assert tsla_order.qty == 250  # (100,000 * 0.5) / 200 = 250 shares


def test_reconciler_long_short_balanced_mode(base_profile_kwargs):
    profile = MarketProfile(**base_profile_kwargs, position_mode="long_short_balanced")
    reconciler = PortfolioReconciler(profile)

    current_holdings = {}
    current_prices = {"A": 10.0, "B": 20.0, "C": 50.0}
    # Alpha emits uneven raw weights: A: +0.6, B: +0.4 (sum pos = 1.0), C: -0.2 (sum neg = 0.2)
    target_weights = {"A": 0.6, "B": 0.4, "C": -0.2}
    cash = 100_000.0
    ts = datetime.now(timezone.utc)

    orders = reconciler.reconcile(current_holdings, current_prices, target_weights, cash, ts)

    # With total gross = 1.0, balanced mode sets long leg target = 0.5, short leg target = 0.5
    # Long leg: A gets (0.6/1.0)*0.5 = 0.3 -> $30,000 / 10 = 3000 shares
    #           B gets (0.4/1.0)*0.5 = 0.2 -> $20,000 / 20 = 1000 shares
    #           Total Long Value = $50,000 (50% of NAV)
    # Short leg: C gets (0.2/0.2)*0.5 = 0.5 -> $50,000 / 50 = 1000 shares
    #           Total Short Value = -$50,000 (-50% of NAV)
    # Net Exposure = 0.0 (Dollar Neutral!)
    order_dict = {o.symbol: o for o in orders}
    assert order_dict["A"].side == OrderSide.BUY
    assert order_dict["A"].qty == 3000

    assert order_dict["B"].side == OrderSide.BUY
    assert order_dict["B"].qty == 1000

    assert order_dict["C"].side == OrderSide.SELL
    assert order_dict["C"].qty == 1000
