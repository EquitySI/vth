"""The example profiles and the example book of ``vth examples generate`` (Spec 18 section 8.2,
Spec 07 section 10.1 rule 9).

A book of two legs on simulated data: long stocks (the demo momentum alpha on ``example_sim``, a
profile of kind ``stock``) hedged by a short index future (``example_fut``, a profile of kind
``future`` whose contract rolls each month). The backtests of the demo alphas use a third profile,
of kind ``spot``, that allows shorts. All three are examples: they are copied into the home's
profiles, as the demo alphas are copied into its alphas, and every number in them is made up. The
text lives here, not in YAML files, so that it ships with the Python package.
"""

from __future__ import annotations

from typing import Any

BOOK_NAME = "example_hedged"
#: The profile of the demo alphas: shorts, leverage 3.
PERP_PROFILE = "sim_perp_example"
STOCK_PROFILE = "sim_stock_example"
FUTURE_PROFILE = "sim_future_roll_example"
FUTURES_DATASET = "example_fut"
FUTURES_SYMBOL = "SIMF1M"
#: The first and last day of ``example_sim`` and ``example_fut`` (Spec 18 section 8.2).
DATA_START = "2021-01-01"
DATA_END = "2024-12-31"

PROFILES: dict[str, str] = {
    PERP_PROFILE: f"""\
# An example profile of kind spot that allows shorts and leverage 3 (Spec 07 section 2). Every value
# is made up for the simulated data of the examples; check them like section 5.3 before you use the
# profile for anything else.
market_id: {PERP_PROFILE}
description: Simulated perpetual futures, shorts and leverage 3 (values made up for the examples)
kind: spot
currency: USDT
timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365
allow_short: true
max_leverage: 3.0
lot_size: 0.001
min_notional: 5.0
tick_size: 0.1
taker_fee_bps: 5.0
maker_fee_bps: 2.0
""",
    STOCK_PROFILE: f"""\
# An example profile of kind stock (Spec 07 section 10): long only, a sell tax and T+2 settlement.
# Every value is made up for the simulated data of the examples; check them like section 5.3
# before you use the profile for anything else.
market_id: {STOCK_PROFILE}
description: Simulated stocks, long only, T+2 settlement (example values)
kind: stock
currency: USD
timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365
allow_short: false
lot_size: 1
min_notional: 0
taker_fee_bps: 10
settlement_days: 2
sell_tax_bps: 10
""",
    FUTURE_PROFILE: f"""\
# An example profile of kind future (Spec 07 section 10): daily settlement, margin, a contract
# multiplier and a roll at each expiry. Every value is made up for the simulated data of the
# examples; check them like section 5.3 before you use the profile for anything else.
market_id: {FUTURE_PROFILE}
description: Simulated index future, front month, rolled at expiry (example values)
kind: future
currency: USD
timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365
allow_short: true
lot_size: 1
taker_fee_bps: 0
fee_per_contract: 5
contract_multiplier: 10
initial_margin_pct: 0.1
maintenance_margin_pct: 0.05
at_expiry: roll
""",
}

BOOK_YAML = f"""\
# The example book (Spec 10 section 13.2): long stocks, hedged by a short index future.
# Run it with: vth backtest --book <this file>   or check it with --validate
book:
  name: {BOOK_NAME}
  currency: USD
  initial_cash: 1000000
  interval: 1d
  start: 2022-01-03
  end: 2024-12-30
  fill_at: NEXT_OPEN
  slippage_bps: 5
  legs:
    - id: stocks
      profile: {STOCK_PROFILE}
      dataset: example_sim
      alpha: demo_momentum
      params: {{lookback: 40}}
      weight: 0.8
      risk: {{max_gross_leverage: 1.0, max_asset_weight: 0.25}}
    - id: hedge
      profile: {FUTURE_PROFILE}
      dataset: {FUTURES_DATASET}
      hedge: {{leg: stocks, ratio: 1.0, symbol: {FUTURES_SYMBOL}}}
      weight: 0.2
"""


def book_mapping() -> dict[str, Any]:
    """The book of :data:`BOOK_YAML` as ``backtest --book-json`` takes it (dates as text)."""
    from vector_trading.services import book as book_service

    return book_service.parse_book_text(BOOK_YAML, "the example book")
