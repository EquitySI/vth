# Spec 07: Market Profiles and Trading Calendar

| | |
|---|---|
| **Status** | Ready. Market facts in section 5 must be verified before release (task `PRF-08`). |
| **Milestone** | M1 |
| **Owner lane** | PRF |
| **Code** | Rust: `crates/vt-core/src/{profile,calendar,rules}.rs` (rules and validation); Python over `_core`: `vector_trading/services/profiles.py` (YAML, `extends`, directories, kinds), `vector_trading/profiles/*.yaml` (the built-in, shipped as a file), `vector_trading/cli/commands/profiles.py` (the `profiles` commands) |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md) |
| **Scope decision** | [D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md): simulation and paper trading only. [D-113](24_DECISIONS_AND_OPEN_QUESTIONS.md) amends it: settlement, a sell tax, margin and contract multipliers belong to the `stock` and `future` kinds, in backtests only. No price-limit rules. |

---

## 1. Purpose

A **market profile** describes the trading rules of one venue that the simulation needs: how small a
trade can be, what it costs, whether short positions are allowed, and when bars exist. The engine
reads these rules. It contains no venue-specific `if` statements.

The core ships one built-in profile, `binance_spot`, the default (section 5), and supports **custom
profiles** written as YAML files. Five more are official plugins (section 5.0). All six are of kind
`spot`: instant settlement, no margin, no multiplier.

Settlement, margin and contract multipliers are modelled for the `stock` and `future` kinds
(section 2.6), in backtests only ([D-113](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Their profiles load,
list and validate, and they trade only as legs of a book (section 10, [Spec 10](10_BACKTEST_ENGINE.md)
section 13); every other command that runs a profile (a single backtest, an optimization, paper
trading) refuses the two kinds. Everything else a real venue can have (funding, borrow cost,
daily price limits, other taxes) is out of scope. See "What a profile does not describe" below.

A profile describes **the venue**, not the strategy. Whether a strategy is long-only or
market-neutral is a **position mode** in `RiskConfig` ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md)),
not a profile field.

A market profile is not an **execution profile**. That one is a file of its own that says how an order is worked: the
algorithm, the timing, the price, the sizes ([Spec 44](44_EXECUTION_PROFILES.md)). `vth profiles` and `--profile` mean a
market profile. An execution profile states its hours itself and names no market profile.

### What a profile does not describe (and why that is fine)

| Not modelled | Consequence for results |
|---|---|
| Settlement delay, share lots, margin calls, liquidation (kind `spot`) | The simulated account can always sell what it holds and is never liquidated. Leverage above 1 is a simple limit (section 2.3), with no interest and no liquidation. |
| Funding rates, borrow cost | A simulated short position is free to hold. Results with shorts are optimistic and the report says so. |
| Taxes (other than the `sell_tax_bps` of a `stock` profile) | None are charged. |
| Daily price limits, trading halts, auctions | Fills use bar prices only. |
| Order book depth | Slippage is a flat number of basis points; a volume cap limits size. |

Every backtest and paper session prints these assumptions ([Spec 10](10_BACKTEST_ENGINE.md), section 6.1).

## 2. `MarketProfile` fields

A Rust struct (`profile.rs`, `serde`). Field names are the YAML keys. `vector_trading/services/profiles.py`
reads the YAML (including `extends`, the user directory and the built-ins) and `vt-core` validates the
merged map (`MarketProfile.from_dict`);
every validation rule and its message exists once, in `profile.rs`. The fields of sections 2.1 to 2.4
belong to every kind; section 2.6 adds `kind` and the fields only one kind has.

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
| Removed keys give a pointer | Keys such as `account_model`, `settlement_trading_days`, `price_band_pct`, `tax_on_sell_bps`, `price_scale` fail with "Field 'x' is not supported in this version (see Spec 07, section 1)." |
| A key of one kind needs that kind (section 2.6) | "Field 'contract_multiplier' needs kind: future." (also for `initial_margin_pct` and the other keys of section 2.6, whatever their value) |

### 2.6 Kinds

`kind` says what is traded. Every other field of sections 2.1 to 2.4 keeps its meaning for every
kind.

| Field | Kind | Type | Required | Rule | Meaning |
|---|---|---|---|---|---|
| `kind` | all | str | no, default `spot` | `spot`, `stock` or `future` | What is traded |
| `settlement_days` | `stock` | int | yes | 0 to 5 | T+n: sold cash becomes usable, and bought shares become sellable, `n` trading days after the fill |
| `sell_tax_bps` | `stock` | float | yes | `>= 0`; write `0` when there is none | Tax on the value of every sell, in basis points |
| `allow_short` | `stock` | bool | yes | must be `false` | Short stock needs borrow data |
| `contract_multiplier` | `future` | float | yes | `> 0` | Currency per 1.0 of price per contract |
| `initial_margin_pct` | `future` | float | yes | `> 0` and `<= 1` | Margin needed to open, as a fraction of the contract value |
| `maintenance_margin_pct` | `future` | float | yes | `> 0` and `<= initial_margin_pct` | Below it the position is in shortfall |
| `fee_per_contract` | `future` | float | no, default `0` | `>= 0` | Fee per contract traded, added to the `taker_fee_bps` fee |
| `at_expiry` | `future` | str | yes | `roll` or `close` | What happens to a position when its contract ends |
| `lot_size` | `future` | float | yes | a whole number `>= 1` | Contracts trade in whole lots |

Messages, besides those of section 2.5: "settlement_days: required for kind stock.",
"allow_short: kind stock must be false in this version (short stock needs borrow data).",
"maintenance_margin_pct must not exceed initial_margin_pct." and "lot_size: kind future trades whole
contracts." A `null` or non-finite value of a required field counts as missing; of
`fee_per_contract` it is refused rather than read as 0.

`to_dict()` gives a `stock` or `future` profile its `kind` and the fields of that kind. A `spot`
profile's dictionary has no `kind` key: it is the same dictionary as before kinds existed, so stored
runs and their `config_hash` do not change.

`MarketProfile.profile_hash` is the first 16 hex characters of the SHA-256 of the canonical JSON of
`to_dict()` (sorted keys, no spaces). It is the same in every process and for any order of the YAML
keys, and changes with any field. Numbers are written as the engine writes them (`0.00001`, `10.0`).

Only a caller that asks for them gets a `stock` or `future` profile: `get_profile` takes
`kinds=("spot",)` unless told otherwise and refuses the rest with "Profile '<id>' is kind <kind>;
<use> takes kind spot profiles in this version."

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

## 4. Trading calendar (`crates/vt-core/src/calendar.rs`)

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

## 5. The built-in profile and the official plugins

Shipped as YAML in `vector_trading/profiles/`; every `*.yaml` file there is a built-in profile, named
by its file name. `binance_spot` is the only one.

### 5.0 The profiles that left the core (CCR-07-2, FINAL-5514)

`profiles.MOVED_PROFILES` gives each of the other five ids the catalog id of its official plugin. The
plugin holds the same setup, so the id, the content and the `profile_hash` are those the core had: a
saved run, a strategy version and a report do not change.

| `market_id` | Plugin | First 16 digits of the `profile_hash` |
|---|---|---|
| `binance_perp` | `equitysi/binance-perp` | `cd4266d0552ab0ed` |
| `vn_futures_vn30` | `equitysi/vn-futures-vn30` | `4e6c73bfd9ba6e8c` |
| `vn_stock_hose` | `equitysi/vn-stock-hose` | `b36cbcfa051f01df` |
| `vn_stock_hnx` | `equitysi/vn-stock-hnx` | `f06ab408e29b2a73` |
| `vn_stock_upcom` | `equitysi/vn-stock-upcom` | `123031a78c5ac7db` |

`vn_futures_vn30` is the exception: its plugin 1.2.0 opens at 08:45, where the core and 1.1.0 (hash
`a4455c67f4b5839f`) opened at 09:00. A saved run keeps its numbers; the same run started again is
computed anew.

- A command that needs a missing one stops with the sentence of
  [Spec 37](37_PLUGIN_PACKAGES.md) section 16: `The market profile 'vn_stock_hnx' is in the plugin
  'equitysi/vn-stock-hnx'. Run: vth plugins install equitysi/vn-stock-hnx`. When a file needs it
  through `extends`, the message ends with the name of that file: `(my_hnx.yaml extends it)`.
- A row never hides a file that a person has: a file with such a `market_id` in the profiles folder is
  read as before.
- Only the official plugin of the row may bring the id. A catalog item of another owner, and the same
  name from another address or a folder, is refused and writes nothing.

The values of all six, as the core and the plugins ship them:

| `market_id` | Short | Max leverage | Lot | Min notional | Fees | Sessions | Days per year |
|---|---|---|---|---|---|---|---|
| `binance_spot` | no | 1 | 0.00001 | 5 | taker 10 bps, maker 10 bps | `00:00-24:00` UTC, 7 days | 365 |
| `binance_perp` | yes | 3 | 0.001 | 5 | taker 5 bps, maker 2 bps | `00:00-24:00` UTC, 7 days | 365 |
| `vn_stock_hose` | no | 1 | 100 | 0 | taker 15 bps, maker 15 bps | `09:00-11:30`, `13:00-14:45` Asia/Ho_Chi_Minh, Monday to Friday | 250 |
| `vn_stock_hnx` | no | 1 | 100 | 0 | taker 15 bps, maker 15 bps | `09:00-11:30`, `13:00-14:45` Asia/Ho_Chi_Minh, Monday to Friday | 250 |
| `vn_stock_upcom` | no | 1 | 100 | 0 | taker 20 bps, maker 20 bps | `09:00-11:30`, `13:00-15:00` Asia/Ho_Chi_Minh, Monday to Friday | 250 |
| `vn_futures_vn30` | yes | 5 | 1 | 0 | taker 0.5 bps, maker 0.5 bps | `08:45-11:30`, `13:00-14:45` Asia/Ho_Chi_Minh, Monday to Friday | 250 |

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
  modelled in version 1. The plugins `vn_futures_vn30` and `binance_perp` approximate them within
  section 2 and accept the assumptions in section 1; a custom profile can do the same.
- **Other venues.** Vietnamese stocks and VN30 futures are official plugins (section 5.0, [D-60](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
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

> Note (CCR-41-7, [Spec 41](41_EXTENSION_INTERFACES.md) section 17). A profile may also come from
> the community catalog: a self-contained `kind: spot` profile (no `extends`, no `stock` or `future`
> field) that `vth plugins install` copies into the profiles folder under its `market_id` after the
> loader above has validated it. `binance_spot` is listed there as an official entry with a
> built-in locator and nothing to install. Nothing in the model, the fields or the
> validation of this spec changes.
>
> Note (CCR-41-16, [Spec 41](41_EXTENSION_INTERFACES.md) section 17.3). A catalog `profile.yaml`
> of version 2 (`schema: vth.profile.v1`) holds the setup object of this spec under `profile`, of
> kind `spot`, `stock` or `future` (section 10.2), self-contained (no `extends`), beside a markdown
> `description`, a `changelog` and optional `assets` that only the catalog shows. A futures profile
> brings its margin, price step and lot with it. In the `src/` of a release (CCR-41-18) the file has
> `schema: vth.profile.v2`, the `version` of the release and `profile`, and nothing else: the setup
> object is the same.
>
> Note (CCR-07-1, FINAL-5511). An **official** catalog profile may take the id of a built-in when
> its name says it: `equitysi/vn-stock-hose` takes `vn_stock_hose` (`-` read as `_`). Its file goes
> to the profiles folder, where it wins over the core's as any profile of a person does, and with
> the same setup it has the same `profile_hash`. Any other item with a built-in's id is refused by
> name. A file in the profiles folder that vth did not install from this item is never written over.
> Removing the item gives the id back to the core's profile, when the core has one. The same rule
> holds for the five ids that left the core (CCR-07-2). For example (the version folder form):
>
> ```yaml
> schema: vth.profile.v1
> profile:
>   market_id: vn30_futures
>   kind: future
>   currency: VND
>   timezone: Asia/Ho_Chi_Minh
>   trading_sessions: ["08:45-11:30", "13:00-14:45"]
>   tick_size: 0.1
>   lot_size: 1
>   contract_multiplier: 100000
>   initial_margin_pct: 0.0588
>   maintenance_margin_pct: 0.047
>   at_expiry: roll
>   # ... the other fields of section 2
> description: |
>   Margin 5.88 % of the contract value.
> changelog:
>   "1.0.0": First release.
> ```
>
> The install writes the `profile` object alone into the profiles folder, after the loader of
> section 3 validated it; a field this spec does not define is refused there. The fields, the
> validation and the kinds of this spec are unchanged.

## 7. CLI

```bash
vth profiles list [--json]
vth profiles show binance_spot [--json]
vth profiles show profiles/my_exchange.yaml
vth profiles validate profiles/my_exchange.yaml [--json]
vth profiles init -o profiles/my_exchange.yaml [--extends binance_spot]
vth profiles calendar binance_spot --from 2026-01-01 --to 2026-01-31   # list trading days
```

`list`, `show` and `validate` take every kind and print `kind` and `profile_hash` (section 2.6):
they are additive fields of `vt.profiles.list.v1`, `vt.profiles.show.v1` and the data of a valid
`vt.profiles.validate.v1`. A `list` row also has `settlement_days`, null but for a `stock` profile.
The row of a file that does not load has the kind it names (`spot` when none), an empty
`profile_hash` and a null `settlement_days`. `calendar` takes kind `spot` profiles.

`paper start` refuses a `stock` or `future` profile with a message that says "paper trading takes
kind spot profiles in this version".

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

## 10. Several profiles in one book (issue #583)

> Built ([D-112](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-113](24_DECISIONS_AND_OPEN_QUESTIONS.md)):
> the kinds are section 2.6, and a book's legs take every kind (`vector_trading/services/book.py`).
> The engine side is [Spec 10](10_BACKTEST_ENGINE.md) section 13 and the risk side
> [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 12.

A **book** is one backtest whose capital is split into **legs**, each leg trading on its own
profile: for example long stocks on a stock profile and short index futures on a futures profile.

### 10.1 Rules

1. **A profile is one self-contained market.** It holds every rule of its market: currency,
   calendar and sessions, lot and tick, fees and taxes, and, by kind, settlement, margin, the contract
   multiplier and what happens at expiry. A book only adds its legs up. No leg reads another leg's
   profile, and no book setting changes a profile rule.
2. **An instrument is `(profile, symbol)`.** The same ticker on two profiles is two instruments
   with two positions.
3. **Profiles live in one place.** The engine loads and validates them (sections 2 to 6). A client
   (the UI, a bot, a script) picks a profile by id; it never defines or edits one inside a run.
4. **Each leg names its profile.** A book has no default profile and no alias; an unknown id is an
   error.
5. **Incomplete means refused.** A leg whose profile lacks a field its kind needs, or uses a kind or
   a value that books cannot model yet, is refused before any computation, with every problem listed.
   The engine never fills a gap with a guess.
6. **Versioned with the result.** A run stores each leg's merged profile and its `profile_hash`: the
   first 16 hex characters of the SHA-256 of the profile's canonical JSON (sorted keys, no spaces).
   A result can be reproduced after the profile file changed.
7. **No holiday patching.** A day without a bar for a leg is a day that leg does not run. Nothing is
   filled forward into a leg's prices or returns.
8. **Session edges belong to the profile.** An order decided before a session opens fills at that
   session's open; one decided in the closing window fills at the close. Being flat at each close, or
   holding through a contract roll, is a property of a profile, never of a book: two behaviours are two
   profiles.
9. **Every kind is proven.** A new kind or field ships with a small example alpha and book that
   exercise it ([Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8.2).

### 10.2 `kind` and the fields each kind needs

A profile gains the field `kind`. Every other field of section 2 keeps its meaning for every kind.

| Field | Kind | Type | Required | Rule | Meaning |
|---|---|---|---|---|---|
| `kind` | all | str | no, default `spot` | `spot`, `stock` or `future` | What is traded. `spot` is today's profile, unchanged: instant settlement, no margin, no multiplier |
| `settlement_days` | `stock` | int | yes | 0 to 5 | T+n: sold cash becomes usable, and bought shares become sellable, `n` trading days of the profile's calendar after the fill |
| `sell_tax_bps` | `stock` | float | yes | `>= 0`; write `0` when there is none | Tax on the value of every sell, in basis points, paid in the profile currency |
| `allow_short` | `stock` | bool | yes | must be `false` (version 1 of books) | Short stock needs borrow, which has no data yet ([Q-22](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| `contract_multiplier` | `future` | float | yes | `> 0` | Currency per 1.0 of price per contract. The leg's dataset stores prices unscaled (`scale` 1, in points for VN30 futures; [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10.3), so the multiplier counts once |
| `initial_margin_pct` | `future` | float | yes | `> 0` and `<= 1` | Margin needed to open, as a fraction of `abs(qty) * price * contract_multiplier` |
| `maintenance_margin_pct` | `future` | float | yes | `> 0` and `<= initial_margin_pct` | Below it the leg is in shortfall ([Spec 10](10_BACKTEST_ENGINE.md) section 13.4) |
| `fee_per_contract` | `future` | float | no, default `0` | `>= 0` | Fee per contract traded, in the profile currency, added to the `taker_fee_bps` fee |
| `at_expiry` | `future` | str | yes | `roll` or `close` | `roll`: a position held into a new contract is closed on the old contract and opened on the new one; `close`: the position is closed on the last bar of its contract |
| `lot_size` | `future` | float | yes | a whole number `>= 1` | Contracts trade in whole lots |

`allow_short`, `max_leverage` and the size fields of section 2.3 apply to every kind. A `future`
profile ignores `max_leverage`: its margin limits it.

The keys of section 2.5 that a `spot` profile refuses are accepted only under their kind: on a `spot` profile,
`contract_multiplier` fails with "Field 'contract_multiplier' needs kind: future." Taxes other than
`sell_tax_bps`, financing and funding stay out ([Q-25](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and
corporate actions stay out (D-33): every leg trades on raw prices, and the summary says so.

### 10.3 Two examples

Illustrative custom profiles for the book of [Spec 10](10_BACKTEST_ENGINE.md) section 13.2. They are
not built-ins; their market facts are examples and must be checked like section 5.3 before use.

```yaml
market_id: vn_stock_example
description: Vietnam stocks, long only (example values)
kind: stock
currency: VND
timezone: Asia/Ho_Chi_Minh
trading_sessions: ["09:00-11:30", "13:00-14:45"]
weekmask: "1111100"
holidays: []
trading_days_per_year: 250
allow_short: false
lot_size: 100
min_notional: 0
taker_fee_bps: 15
settlement_days: 2
sell_tax_bps: 10
```

```yaml
market_id: vn30_future_roll_example
description: VN30 index futures, front month, rolled at expiry (example values)
kind: future
currency: VND
timezone: Asia/Ho_Chi_Minh
trading_sessions: ["08:45-11:30", "13:00-14:45"]
weekmask: "1111100"
holidays: []
trading_days_per_year: 250
allow_short: true
lot_size: 1
taker_fee_bps: 0
fee_per_contract: 20000
contract_multiplier: 100000
initial_margin_pct: 0.17
maintenance_margin_pct: 0.136
at_expiry: roll
```

### 10.4 Validation

Section 3 collects every problem before it raises, as today. New messages:

| Rule | Message |
|---|---|
| A field of another kind | "Field 'settlement_days' needs kind: stock." |
| A field the kind requires is missing | "settlement_days: required for kind stock." |
| `allow_short: true` on a `stock` profile | "allow_short: kind stock must be false in this version (short stock needs borrow data)." |
| `maintenance_margin_pct > initial_margin_pct` | "maintenance_margin_pct must not exceed initial_margin_pct." |
| `lot_size` of a `future` not a whole number | "lot_size: kind future trades whole contracts." |

`vth profiles show` and `vth profiles list` print `kind` and `profile_hash` (additive fields of
`vt.profiles.show.v1` and `vt.profiles.list.v1`).

### 10.5 What the build changed here

| Section | Became |
|---|---|
| 1 | The scope line: settlement, margin and contract multipliers are modelled for the `stock` and `future` kinds in backtests (D-113); the table of section 1 keeps the rest |
| 2 | Section 2.6, the kinds of 10.2 |
| 2.5 | The removed keys of 10.2 move to their kind |
| 7 | `profiles show` and `list` print `kind` and `profile_hash` |

Paper trading and live accounts keep `spot` profiles: `vth paper start` refuses a `stock` or
`future` profile with "paper trading takes kind spot profiles in this version" until a later card
plans it.
