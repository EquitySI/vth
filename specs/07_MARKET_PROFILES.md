# Spec 07: Market Profiles and Trading Calendar

| | |
|---|---|
| **Status** | Ready. Market facts in section 5 must be verified before release (task `PRF-08`). |
| **Milestone** | M1 |
| **Owner lane** | PRF |
| **Code** | `vector_trading/core/profile.py`, `core/calendar.py`, `vector_trading/profiles/*.yaml`, `cli/cmd_profiles.py` |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md) |

---

## 1. Purpose

A **market profile** describes the rules of one market: what can be traded, in what sizes, at what
cost, and when a purchase becomes sellable. The engine reads these rules. It contains no
market-specific `if` statements.

A profile describes **the market**, not the strategy. Whether a strategy is long-only or
market-neutral is a **position mode** in `RiskConfig` ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)),
not a profile field.

## 2. `MarketProfile` fields

Frozen dataclass. Field names are the YAML keys.

### 2.1 Identity

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `market_id` | str | yes | `^[a-z0-9_]+$` | Canonical id, lowercase snake case. Lookup is case-insensitive. |
| `description` | str | no | | One line for listings |
| `currency` | str | yes | 3 to 5 upper-case letters | Account currency, for example `VND`, `USD`, `USDT` |
| `account_model` | str | yes | `cash` or `margin` | Which account class the engine uses ([Spec 08](08_ACCOUNTS_AND_RECONCILER.md)) |

### 2.2 Calendar

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `timezone` | str | yes | IANA name | Time zone of sessions and settlement times |
| `trading_sessions` | list[str] | yes | Non-empty, each `HH:MM-HH:MM`, increasing, non-overlapping. `00:00-24:00` means all day. | Local time |
| `weekmask` | str | no, default `"1111100"` | 7 characters of `0`/`1`, Monday first | Trading weekdays |
| `holidays` | list[date] | no, default `[]` | ISO dates | Non-trading days |
| `trading_days_per_year` | int | yes | 1 to 366 | Used to annualize metrics |

### 2.3 Trading rules

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `allow_short` | bool | yes | | May a position be negative? |
| `lot_size` | float | yes | `> 0` | Quantity step. Orders are multiples of it. |
| `min_qty` | float | no, default = `lot_size` | `>= lot_size` | Smallest order |
| `tick_size` | float or list | no | `> 0`, or a list of `[upper_price_bound, tick]` rows with a final `[null, tick]` | Price step. Used for limit prices in live mode. Not applied to backtest fills in v1. |
| `price_scale` | float | no, default `1.0` | `> 0` | Multiply a quoted price by this to get currency units. Use `1000` when data is quoted in thousands. |
| `contract_multiplier` | float | no, default `1.0` | `> 0` | Currency value of one price point for one contract |
| `price_band_pct` | float or null | no | `0 < x <= 1` | Daily limit up/down around the previous close. `null` means no limit. |

### 2.4 Settlement

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `settlement_trading_days` | int | yes | `>= 0` | Trading days after the purchase date before the position can be sold |
| `settlement_time` | str or null | no | `HH:MM` local | Time on that day from which it can be sold. `null` means the first session open. |

Only cash accounts use settlement. For `account_model: margin` both must be `0` / `null`.

`settlement_trading_days: 0` with `settlement_time: null` means "sellable immediately".

### 2.5 Costs

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `taker_fee_bps` | float | yes | `>= 0` | Fee on traded value for market orders, in basis points |
| `maker_fee_bps` | float | no, default = taker | `>= 0` | Fee for passive limit orders (live mode) |
| `fee_per_contract` | float | no, default `0` | `>= 0` | Fixed fee per unit of quantity per side, in account currency |
| `min_fee` | float | no, default `0` | `>= 0` | Minimum fee per order |
| `tax_on_sell_bps` | float | no, default `0` | `>= 0` | Tax on the value of sells |

Fee of one fill: `max(min_fee, value * fee_bps / 10000 + qty * fee_per_contract)`.
`value = qty * price * price_scale * contract_multiplier`.

### 2.6 Margin (margin accounts)

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `initial_margin_pct` | float | yes for margin | `0 < x <= 1` | Margin needed to open, as a fraction of notional. Maximum leverage is `1 / initial_margin_pct`. |
| `maintenance_margin_pct` | float | no, default = `initial_margin_pct * 0.8` | `0 < x <= initial` | Below this the account is liquidated |

For cash accounts `initial_margin_pct` is fixed at `1.0` and may be omitted.

### 2.7 Cross-field rules

| Rule | Error text |
|---|---|
| `account_model: cash` requires `allow_short: false` | "A cash account cannot hold short positions. Use account_model: margin." |
| `account_model: margin` requires `settlement_trading_days: 0` | "Settlement locks apply to cash accounts only." |
| `maintenance_margin_pct <= initial_margin_pct` | |
| Unknown keys are rejected | "Unknown field 'board_lot'. Did you mean 'lot_size'?" (suggest the closest known key) |

## 3. Validation

`validate_profile_dict(d) -> MarketProfile` checks every rule above and collects **all** problems
before raising one `ProfileValidationError`:

```text
ProfileValidationError: profile 'my_exchange' is invalid (4 problems):
  - lot_size: must be > 0, got 0
  - trading_sessions[1]: '9am-5pm' is not HH:MM-HH:MM
  - allow_short: a cash account cannot hold short positions; use account_model: margin
  - board_lot: unknown field; did you mean 'lot_size'?
```

The exception has a `.problems` list of `(field, message)` pairs, which the CLI prints as JSON with
`--json`.

## 4. Trading calendar (`core/calendar.py`)

`TradingCalendar(profile)` provides the time arithmetic. All inputs and outputs are timezone-aware
UTC datetimes unless the name says `local`.

| Method | Meaning |
|---|---|
| `is_trading_day(date)` | Weekmask and holidays |
| `trading_date(ts)` | The local trading date that `ts` belongs to |
| `next_trading_day(date, n=1)` | Advance `n` trading days |
| `session_open(date)`, `session_close(date)` | First open and last close of that date, as UTC |
| `is_open(ts)` | Inside a session on a trading day |
| `bar_start(bar_end, interval)` | Start time of a bar ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.3) |
| `sellable_from(fill_ts)` | Settlement rule, see below |

### 4.1 Settlement rule

```
d0 = trading_date(fill_ts)
dN = next_trading_day(d0, settlement_trading_days)
sellable_from = local(dN, settlement_time or first session open)  ->  UTC
```

Worked examples for `vn_stock_hsx` (`settlement_trading_days: 2`, `settlement_time: "13:00"`,
local time shown):

| Bought | Sellable from |
|---|---|
| Monday 09:15 | Wednesday 13:00 |
| Monday 14:30 | Wednesday 13:00 |
| Thursday 10:00 | Monday 13:00 |
| Friday 10:00 | Tuesday 13:00 |
| Friday before a Monday holiday | Wednesday 13:00 |

This rule is what traders in Vietnam call "T+2.5": the shares arrive around midday of the second
trading day and can be sold in that afternoon session.

### 4.2 Effect on daily-bar backtests

With daily bars and `fill_at: next_open`, a buy fills at the morning open of day D and is sellable
from D+2 at 13:00. The next daily open after that is D+3. So the shortest holding period is three
trading days. With `fill_at: next_close` the buy fills at the close of D and can be sold at the
close of D+2. The backtest report states which convention was used.

## 5. Built-in profiles

Shipped as YAML in `vector_trading/profiles/`. One file per market.

| `market_id` | Model | Short | Lot | Settlement | Band | Fees | Margin | Sessions (local) |
|---|---|---|---|---|---|---|---|---|
| `vn_stock_hsx` | cash | no | 100 | 2 days, 13:00 | 7% | 15 bps, sell tax 10 bps | - | 09:00-11:30, 13:00-14:45 |
| `vn_stock_hnx` | cash | no | 100 | 2 days, 13:00 | 10% | 15 bps, sell tax 10 bps | - | 09:00-11:30, 13:00-14:45 |
| `vn_stock_upcom` | cash | no | 100 | 2 days, 13:00 | 15% | 15 bps, sell tax 10 bps | - | 09:00-11:30, 13:00-15:00 |
| `vn_futures_vn30` | margin | yes | 1 | none | 7% | per contract, see file | 17% initial | 08:45-11:30, 13:00-14:45 |
| `crypto_spot_binance` | cash | no | 0.00001 | none | none | 10 bps | - | 00:00-24:00, 7 days |
| `crypto_perp_binance` | margin | yes | 0.001 | none | none | maker 2, taker 5 bps | 5% initial | 00:00-24:00, 7 days |
| `us_equity` | margin | yes | 1 | none | none | 1 bps | 50% initial | 09:30-16:00 New York |

Other values: `vn_futures_vn30` has `contract_multiplier: 100000` and `tick_size: 0.1`.
`trading_days_per_year` is 250 for Vietnam, 252 for the US, 365 for crypto.

### 5.1 Example file

```yaml
# vector_trading/profiles/vn_stock_hsx.yaml
market_id: vn_stock_hsx
description: Vietnam stocks listed on the Ho Chi Minh exchange
currency: VND
account_model: cash

timezone: Asia/Ho_Chi_Minh
trading_sessions: ["09:00-11:30", "13:00-14:45"]
weekmask: "1111100"
holidays: []                 # filled by task PRF-08
trading_days_per_year: 250

allow_short: false
lot_size: 100
tick_size:                   # [upper price bound in VND, tick]
  - [10000, 10]
  - [50000, 50]
  - [null, 100]
price_scale: 1.0             # set to 1000 if your data is quoted in thousand VND
price_band_pct: 0.07

settlement_trading_days: 2
settlement_time: "13:00"

taker_fee_bps: 15.0
maker_fee_bps: 15.0
tax_on_sell_bps: 10.0
```

### 5.2 Design notes on specific markets

- **US stocks** use `account_model: margin` with `settlement_trading_days: 0`. Settlement in the US
  affects when cash can be withdrawn, not when shares can be sold, so a share lock would be wrong.
  A long-only US strategy sets `position_mode: long_only` and `max_gross_leverage: 1.0` in
  `RiskConfig`.
- **Crypto spot** uses a cash account with a small `lot_size`. Per-symbol lot sizes come from the
  instruments table when precision matters.
- **Perpetual funding** is read from an optional `funding_rate` column in the panel
  ([Spec 08](08_ACCOUNTS_AND_RECONCILER.md), section 4.4). Without the column, funding is zero and
  the report says so.
- **Forex and spot commodities** are not built in. They need a financing (swap) model that version 1
  does not have. A user may define them as custom profiles and accept that financing is ignored.

### 5.3 Facts to verify before release (task `PRF-08`)

The numbers above are starting values. Before a release, a person checks each against the exchange
or broker documentation and records the source and date in the YAML file as a comment.

| Item | Profile | What to confirm |
|---|---|---|
| Settlement rule | `vn_stock_*` | Sellable from the afternoon session of the second trading day |
| Lot size, odd-lot handling | `vn_stock_*` | 100 shares on all three boards |
| Tick size table | `vn_stock_hsx` | Bands and values; different rule for ETFs |
| Price band | `vn_stock_*` | 7% / 10% / 15%; special cases on first trading day |
| Fees and sell tax | `vn_stock_*` | Broker fee is broker-specific; sell tax rate |
| Session times | `vn_stock_upcom`, `vn_futures_vn30` | Open and close, auction periods |
| Initial margin rate | `vn_futures_vn30` | Clearing house rate plus the broker's own add-on |
| Fee per contract and tax | `vn_futures_vn30` | Exchange fee, broker fee and tax are charged per contract |
| Price band, tick, multiplier | `vn_futures_vn30` | 7%, 0.1 point, 100,000 VND per point |
| Fee tiers | `crypto_*` | Default tier maker and taker |
| Holidays | all | Current-year holiday lists |

## 6. Custom profiles

- Put a YAML file in `./profiles/` (or the directory given by `--profiles-dir`).
- `get_profile(id)` looks in the user directory first, then in the built-ins. A user profile with
  the same `market_id` as a built-in **overrides** it, and the CLI prints a one-line notice.
- `--profile` also accepts a file path.
- `extends: vn_stock_hsx` at the top of a custom file copies every field from that profile, then
  applies the fields in the file. This is how a user changes only the fee. `market_id` must still
  be given and must be different.

## 7. CLI

```bash
pbt profiles list [--json]
pbt profiles show vn_futures_vn30 [--json]
pbt profiles show profiles/my_exchange.yaml
pbt profiles validate profiles/my_exchange.yaml [--json]
pbt profiles init -o profiles/my_exchange.yaml [--extends vn_stock_hsx]
pbt profiles calendar vn_stock_hsx --from 2026-01-01 --to 2026-01-31   # list trading days
pbt profiles sellable vn_stock_hsx --bought "2026-03-06 10:00"         # prints sellable_from
```

`pbt profiles sellable` exists so a user can check the settlement rule against a real example.

## 8. Acceptance checklist

- [ ] All seven built-in YAML files load and validate.
- [ ] `validate_profile_dict` reports every problem at once, with field names.
- [ ] An unknown key is rejected with a "did you mean" hint.
- [ ] The five settlement examples in section 4.1 are unit tests and pass.
- [ ] `TradingCalendar` handles a holiday inside the settlement period and a weekend.
- [ ] A 24x7 profile (`weekmask: "1111111"`, `00:00-24:00`) works with every calendar method.
- [ ] A user profile overrides a built-in of the same id and the CLI says so.
- [ ] `extends` works and cycles are rejected.
- [ ] `MarketProfile` has no `position_mode` field.
- [ ] `MarketProfile.to_dict()` output is stable (same key order every time), so its hash is stable.

## 9. Tasks

`PRF-01` to `PRF-08` on the [task board](23_TASK_BOARD.md).
