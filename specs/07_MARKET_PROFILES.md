# Spec 07: Market Profiles and Trading Calendar

| | |
|---|---|
| **Status** | Ready. Market facts in section 5 must be verified before release (task `PRF-08`). |
| **Milestone** | M1 |
| **Owner lane** | PRF |
| **Code** | Rust: `crates/vt-core/src/{profile,calendar,rules}.rs` (rules and validation), `crates/vt-io/src/profile_loader.rs` (YAML, `extends`, directories), `crates/vt-core/profiles/*.yaml` (built-ins, embedded); Python: `vector_trading/cli/commands/profiles.py` (the `profiles` commands) |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md) |
| **Scope decision** | [D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md): simulation and paper trading only. No settlement, margin, tax or price-limit rules. |

---

## 1. Purpose

A **market profile** describes the trading rules of one venue that the simulation needs: how small a
trade can be, what it costs, whether short positions are allowed, and when bars exist. The engine
reads these rules. It contains no venue-specific `if` statements.

Version 1 ships six built-in profiles (section 5) and supports **custom profiles** written as YAML
files. Everything else a real venue can have (settlement locks, margin, funding, taxes, daily
price limits, contract multipliers) is out of scope. See "What a profile does not describe" below.

A profile describes **the venue**, not the strategy. Whether a strategy is long-only or
market-neutral is a **position mode** in `RiskConfig` ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)),
not a profile field.

### What a profile does not describe (and why that is fine)

| Not modelled | Consequence for results |
|---|---|
| Settlement delay, share lots, margin calls, liquidation | The simulated account can always sell what it holds and is never liquidated. Leverage above 1 is a simple limit (section 2.3), with no interest and no liquidation. |
| Funding rates, borrow cost | A simulated short position is free to hold. Results with shorts are optimistic and the report says so. |
| Taxes | None are charged. |
| Daily price limits, trading halts, auctions | Fills use bar prices only. |
| Order book depth | Slippage is a flat number of basis points; a volume cap limits size. |

Every backtest and paper session prints these assumptions ([Spec 10](10_BACKTEST_ENGINE.md), section 6.1).

## 2. `MarketProfile` fields

A Rust struct (`profile.rs`, `serde`). Field names are the YAML keys. `vt-io` reads the YAML
(including `extends`, the user directory and the built-ins) and `vt-core` validates the merged map;
every validation rule and its message exists once, in `profile.rs`.

### 2.1 Identity

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `market_id` | str | yes | `^[a-z0-9_]+$` | Canonical id, lowercase snake case. Lookup is case-insensitive. |
| `description` | str | no | | One line for listings |
| `currency` | str | yes | 3 to 5 upper-case letters | Account (quote) currency, for example `USDT`, `USD` |

### 2.2 Calendar

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `timezone` | str | yes | IANA name | Time zone of sessions. Binance uses `UTC`. |
| `trading_sessions` | list[str] | yes | Non-empty, each `HH:MM-HH:MM`, increasing, non-overlapping. `00:00-24:00` means all day. | Local time |
| `weekmask` | str | no, default `"1111111"` | 7 characters of `0`/`1`, Monday first | Trading weekdays |
| `holidays` | list[date] | no, default `[]` | ISO dates | Non-trading days |
| `trading_days_per_year` | int | yes | 1 to 366 | Used to annualize metrics. 365 for a market that never closes. |

### 2.3 Trading rules

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `allow_short` | bool | yes | | May a position be negative? Simulated only (no borrow cost). |
| `max_leverage` | float | no, default `1.0` | `>= 1` | Highest gross leverage (sum of absolute position values divided by equity) the simulated account may reach. `1.0` means no borrowing. |
| `lot_size` | float | yes | `> 0` | Quantity step. Orders are multiples of it. |
| `min_qty` | float | no, default = `lot_size` | `>= lot_size` | Smallest order quantity |
| `min_notional` | float | no, default `0` | `>= 0` | Smallest order value in account currency. An order below it is dropped (`BELOW_MIN_NOTIONAL`). Exits are exempt. |
| `tick_size` | float | no | `> 0` | Price step. Informational in version 1; limit orders are not simulated. |

`lot_size`, `min_qty`, `min_notional` and `tick_size` are **defaults**. A per-symbol value in the
instruments table ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 2) overrides them. This is how
Binance's per-symbol filters are used (section 5.2).

### 2.4 Costs

| Field | Type | Required | Rule | Meaning |
|---|---|---|---|---|
| `taker_fee_bps` | float | yes | `>= 0` | Fee on traded value for market orders, in basis points |
| `maker_fee_bps` | float | no, default = taker | `>= 0` | Fee for passive limit orders. Reserved; version 1 simulates market orders only. |

Fee of one fill: `value * taker_fee_bps / 10000`, where `value = qty * price`. The fee is paid in
the account currency (the simulation does not model paying fees in a third asset).

### 2.5 Cross-field rules

| Rule | Error text |
|---|---|
| `min_qty >= lot_size` | "min_qty must be at least lot_size." |
| `max_leverage >= 1` | "max_leverage must be 1.0 or more." |
| Unknown keys are rejected | "Unknown field 'board_lot'. Did you mean 'lot_size'?" (suggest the closest known key) |
| Removed keys give a pointer | Keys such as `account_model`, `settlement_trading_days`, `price_band_pct`, `tax_on_sell_bps`, `initial_margin_pct`, `contract_multiplier`, `price_scale` fail with "Field 'x' is not supported in this version (see Spec 07, section 1)." |

## 3. Validation

`validate_profile_dict(d) -> MarketProfile` checks every rule above and collects **all** problems
before raising one `ProfileValidationError`:

```text
ProfileValidationError: profile 'my_exchange' is invalid (3 problems):
  - lot_size: must be > 0, got 0
  - trading_sessions[1]: '9am-5pm' is not HH:MM-HH:MM
  - board_lot: unknown field; did you mean 'lot_size'?
```

The exception has a `.problems` list of `(field, message)` pairs, which the CLI prints as JSON with
`--json`.

## 4. Trading calendar (`core/calendar.py`)

`TradingCalendar(profile)` (Rust `calendar.rs`) provides the time arithmetic. All inputs and outputs are timezone-aware
UTC datetimes unless the name says `local`.

| Method | Meaning |
|---|---|
| `is_trading_day(date)` | Weekmask and holidays |
| `trading_date(ts)` | The local trading date that `ts` belongs to |
| `next_trading_day(date, n=1)` | Advance `n` trading days |
| `session_open(date)`, `session_close(date)` | First open and last close of that date, as UTC. For `00:00-24:00` the close is the next local midnight. |
| `is_open(ts)` | Inside a session on a trading day |
| `bar_start(bar_end, interval)` | Start time of a bar ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.3) |
| `daily_bar_end(date)` | The `datetime` stamp of the daily bar of a trading date: the session close of that date |

There is no settlement rule. Whatever the account holds can be sold at the next fill.

Worked examples for `binance_spot` (UTC, 24x7):

| Question | Answer |
|---|---|
| `daily_bar_end(2026-03-02)` | `2026-03-03T00:00:00Z` |
| `bar_start(2026-03-02T13:00:00Z, "60m")` | `2026-03-02T12:00:00Z` |
| `is_trading_day(2026-03-01)` (a Sunday) | `True` |
| `next_trading_day(2026-12-31)` | `2027-01-01` |

For a custom profile with sessions such as `["09:00-11:30", "13:00-15:00"]` and a weekday mask,
`daily_bar_end` is the close of the last session (15:00 local converted to UTC), and weekends are
skipped by `next_trading_day`.

## 5. Built-in profiles

Shipped as YAML in `vector_trading/profiles/`; every `*.yaml` file there is a built-in profile, named
by its file name. The files of the five profiles other than `binance_spot` also state in a header
comment what they do not model, besides the list in section 1.

| `market_id` | Short | Max leverage | Lot | Min notional | Fees | Sessions | Days per year |
|---|---|---|---|---|---|---|---|
| `binance_spot` | no | 1 | 0.00001 | 5 | taker 10 bps, maker 10 bps | `00:00-24:00` UTC, 7 days | 365 |
| `binance_perp` | yes | 3 | 0.001 | 5 | taker 5 bps, maker 2 bps | `00:00-24:00` UTC, 7 days | 365 |
| `vn_stock_hose` | no | 1 | 100 | 0 | taker 15 bps, maker 15 bps | `09:00-11:30`, `13:00-14:45` Asia/Ho_Chi_Minh, Monday to Friday | 250 |
| `vn_stock_hnx` | no | 1 | 100 | 0 | taker 15 bps, maker 15 bps | `09:00-11:30`, `13:00-14:45` Asia/Ho_Chi_Minh, Monday to Friday | 250 |
| `vn_stock_upcom` | no | 1 | 100 | 0 | taker 20 bps, maker 20 bps | `09:00-11:30`, `13:00-15:00` Asia/Ho_Chi_Minh, Monday to Friday | 250 |
| `vn_futures_vn30` | yes | 5 | 1 | 0 | taker 0.5 bps, maker 0.5 bps | `09:00-11:30`, `13:00-14:45` Asia/Ho_Chi_Minh, Monday to Friday | 250 |

What each one does not model:

| `market_id` | Not modelled |
|---|---|
| `binance_spot` | Nothing beyond section 1. |
| `binance_perp` | Funding payments, margin calls, liquidation, the gap between mark price and last price. Leverage 3 stands in for the margin requirement. It is a no-funding approximation of a perpetual contract ([D-95](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| `vn_stock_hose` | T+2 settlement, the 0.1% tax on sales, the +/-7% daily price band, margin ([D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-60](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Fees are the broker commission only. |
| `vn_stock_hnx` | T+2 settlement, the 0.1% tax on sales, the +/-10% daily price band, margin. Fees are the broker commission only. |
| `vn_stock_upcom` | T+2 settlement, the 0.1% tax on sales, the +/-15% daily price band, margin. |
| `vn_futures_vn30` | Initial and maintenance margin, daily settlement, the +/-7% price band. There is no contract multiplier, so prices must be downloaded scaled by 100,000 VND per index point ([D-61](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a price is the value of one contract and a quantity is a number of contracts. Leverage 5 stands in for the margin requirement. |

### 5.1 Example file

```yaml
# vector_trading/profiles/binance_spot.yaml
market_id: binance_spot
description: Binance spot market, default fee tier, USDT quote
currency: USDT

timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365

allow_short: false
max_leverage: 1.0
lot_size: 0.00001            # default; per-symbol values come from the instruments table
min_notional: 5.0            # default; per-symbol values come from the instruments table
tick_size: 0.01

taker_fee_bps: 10.0
maker_fee_bps: 10.0
# source: <url of the fee page>, checked <date>   <- filled by task PRF-08
```

### 5.2 Design notes

- **Per-symbol filters.** Binance publishes, for each symbol, a price step (tick), a quantity step,
  a minimum quantity and a minimum order value. The data fetcher ([Spec 14](14_DATA_LOADING_AND_INGESTION.md),
  section 8) writes them into the instruments table as `tick_size`, `lot_size`, `min_qty`,
  `min_notional`. The profile values are only defaults for symbols not in that table.
- **Shorting.** Spot has no shorting. To research a long-short idea in the simulator, use a custom
  profile: `extends: binance_spot` and `allow_short: true`. The report states that short holding
  is free.
- **Futures and perpetual contracts** (funding, margin, liquidation, daily settlement) are not
  modelled in version 1. The built-in `vn_futures_vn30` and `binance_perp` approximate them within
  section 2 and accept the assumptions in section 1; a custom profile can do the same.
- **Other venues.** Vietnamese stocks and VN30 futures are built in ([D-60](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
  The profile mechanism is generic, so a custom YAML works for any other market whose rules fit
  section 2.

### 5.3 Facts to verify before release (task `PRF-08`)

The numbers above are starting values. Before a release, a person checks each against the venue's
documentation and records the source and date in the YAML file as a comment.

| Item | What to confirm |
|---|---|
| Default fee tier | Regular user spot maker and taker fee in basis points |
| Quantity step and minimum order value | Typical values for the symbols in the sample set, and that the instruments table (not the profile) is what the simulation uses |
| Tick size | Typical value for the symbols in the sample set |
| Bar boundaries | Daily bars open at 00:00 UTC; the close time convention of a bar (the end of the bar is its open time plus the interval) |
| Time zone | UTC |

## 6. Custom profiles

- Put a YAML file in `./profiles/` (or the directory given by `--profiles-dir`).
- `get_profile(id)` looks in the user directory first, then in the built-ins. A user profile with
  the same `market_id` as a built-in **overrides** it, and the CLI prints a one-line notice.
- `--profile` also accepts a file path.
- `extends: binance_spot` at the top of a custom file copies every field from that profile, then
  applies the fields in the file. This is how a user changes only the fee or turns on shorting.
  `market_id` must still be given and must be different. Cycles are rejected.

Example:

```yaml
# profiles/binance_spot_longshort.yaml
extends: binance_spot
market_id: binance_spot_longshort
description: Research profile that allows free short positions (not realistic)
allow_short: true
max_leverage: 2.0
```

## 7. CLI

```bash
vth profiles list [--json]
vth profiles show binance_spot [--json]
vth profiles show profiles/my_exchange.yaml
vth profiles validate profiles/my_exchange.yaml [--json]
vth profiles init -o profiles/my_exchange.yaml [--extends binance_spot]
vth profiles calendar binance_spot --from 2026-01-01 --to 2026-01-31   # list trading days
```

## 8. Acceptance checklist

- [ ] The built-in `binance_spot` YAML file loads and validates.
- [ ] `validate_profile_dict` reports every problem at once, with field names.
- [ ] An unknown key is rejected with a "did you mean" hint, and a removed key (for example `account_model`) with the "not supported" pointer.
- [ ] The worked examples in section 4 are unit tests and pass.
- [ ] `TradingCalendar` works for a 24x7 profile and for a session-based weekday profile (holiday, weekend, year boundary).
- [ ] A user profile overrides a built-in of the same id and the CLI says so.
- [ ] `extends` works and cycles are rejected.
- [ ] `MarketProfile` has no `position_mode` field and none of the removed fields of section 2.5.
- [ ] `MarketProfile.to_dict()` output is stable (same key order every time), so its hash is stable.

## 9. Tasks

`PRF-01` to `PRF-08` on the [task board](23_TASK_BOARD.md).
