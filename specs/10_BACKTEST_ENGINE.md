# Spec 10: Backtest Engine

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Basic loop, fills, metrics in M1. Stops, breakers, comparison in M2. |
| **Owner lane** | ENG |
| **Code** | Rust: `crates/vt-core/src/sim/` (config, fills, step, ledger, result), `metrics.rs`; Python over `_core`: `vector_trading/services/` (`backtest.py`, `compare.py`, `check.py`), `vector_trading/host/combine.py`, `vector_trading/api.py` (`BacktestEngine`) |
| **Depends on** | [03](03_DATA_MODEL_AND_CONTRACTS.md), [06](06_CAUSALITY_AND_PARITY.md), [07](07_MARKET_PROFILES.md), [08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md), [09](09_RISK_AND_WEIGHT_PIPELINE.md) |

---

## 1. What the engine does

It answers: "If this alpha had been run on this data under this venue's trading rules, what would the
simulated account have done?"

Two phases:

1. **Signal phase (vectorized).** The alpha (the user's Python function) is evaluated once on the
   whole panel through the `Series` API, whose operations run in Rust. This produces a raw weight
   for every `(symbol, datetime)`.
2. **Ledger phase (sequential).** The Rust core walks through the bar times in order. On each bar
   it executes the orders decided on the previous bar, checks stops, marks the account to market,
   and decides the orders for the next bar.

The ledger phase is a loop on purpose. Buying power, stops and breakers depend on the past state of
the account, so they cannot be computed in one vectorized pass. It does not call Polars per bar; the
panel and the raw weights are extracted into flat arrays once, before the loop
([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 5). Paper trading calls the same
`Simulator::step` that this loop repeats.

## 2. Entry points

```python
from vector_trading import backtest, BacktestConfig, RiskConfig

result = backtest(
    data,                               # DataFrame from load_data()
    alpha="sample_momentum",            # registered name, AlphaSpec, or a callable(df) -> Series
    params={"lookback": 25},            # overrides of the alpha's defaults
    profile="binance_spot",             # id, path, or MarketProfile
    config=BacktestConfig(initial_cash=10_000),
    risk=RiskConfig(max_asset_weight=0.10),
    instruments=None,                   # optional instruments table
)
print(result.summary())
```

`backtest()` is a thin function over `BacktestEngine(profile, config, risk, instruments).run(data, alpha, params)`
(Python over `_core`, `vector_trading/api.py` and `vector_trading/services/backtest.py`), which resolves the alpha, runs the pre-check, evaluates the alpha through the
`AlphaProvider` trait and runs the ledger (section 4.1). The same function is exposed to Python
scripts. There is no other way to run a backtest.

## 3. `BacktestConfig`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `initial_cash` | float | `10_000` | Starting cash in the profile currency |
| `fill_at` | `FillAt` | `NEXT_OPEN` | Orders decided at the close of bar *t* fill at the open of bar *t+1* (`NEXT_OPEN`) or at its close (`NEXT_CLOSE`) |
| `slippage_bps` | float | `5.0` | Buys fill this much above, sells this much below the reference price |
| `max_volume_pct` | float or None | `None` | If set, a fill cannot exceed this fraction of the bar's volume |
| `rebalance_tolerance_pct` | float | `0.0025` | See [Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md), section 5.4 |
| `cash_buffer_pct` | float | `0.002` | Same |
| `start` | datetime or None | `None` | First bar on which the account may trade. The alpha is still evaluated on all earlier data, so indicators are warm. |
| `end` | datetime or None | `None` | Last bar. Data after `end` is removed **before** the alpha is evaluated. |
| `risk_free_rate` | float | `0.0` | Annual, for Sharpe and Sortino |
| `check` | bool | `True` | Run the prefix pre-check ([Spec 06](06_CAUSALITY_AND_PARITY.md)) |
| `check_samples` | int | `5` | Bars sampled by the pre-check |
| `record_positions` | bool | `True` | Save the positions frame as an artifact |

`BacktestConfig` is a Rust struct; validation and defaults exist once, in `sim/config.rs`. Validation errors raise `ConfigError` before any computation.

## 4. The loop

### 4.1 Preparation

```
1. panel   = data restricted to datetime <= end
2. check   = prefix pre-check on the alpha (unless check=False)        -> LookaheadBiasError on FAIL
3. raw     = alpha(panel copy, **params)  [the user's Python function] -> validated per Spec 03 section 3
             and read as a column aligned with the panel (no conversion)
(the ledger, in vt-core:)
4. times   = sorted unique datetimes with start <= datetime <= end
5. account = SimAccount(profile, initial_cash, max_leverage=min(profile.max_leverage, risk.max_gross_leverage), cash_buffer_pct)
   rules   = SymbolRules(profile, instruments)
6. state   = RiskState(), pending = []
```

### 4.2 Per bar time `t`, in this exact order

| Step | Action |
|---|---|
| 1 | **Open fills.** If `fill_at == NEXT_OPEN`, execute `pending` at this bar's raw open (section 4.3). |
| 2 | **Stops.** For each open position, evaluate stop and target levels against this bar's raw open, high and low ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md), section 4). Execute exits. |
| 3 | **Close fills.** If `fill_at == NEXT_CLOSE`, execute `pending` at this bar's raw close. |
| 4 | **Mark to market** at raw closes. Append one equity row. Update `best_price`, `bars_held`, `peak_equity`. |
| 5 | **Breakers.** Circuit breakers ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md), section 5). |
| 6 | **Decide.** If `t` is the last bar time: `pending = []` and stop. Otherwise: take `raw[t]`, run the weight pipeline, call `reconcile(targets, raw closes at t, account, rules, config, at=t)`, store the intents in `pending`. Record positions-frame rows and rejections. |

Symbols without a bar at `t` are valued at their last known raw close in step 6 and are skipped in
steps 1, 2 and 3.

### 4.3 Fill model (`crates/vt-core/src/sim/fills.rs`)

For one `OrderIntent` on bar `t`:

```
ref   = raw open[t]  (NEXT_OPEN)  or  raw close[t]  (NEXT_CLOSE)
price = ref * (1 + slippage_bps/1e4)   for a buy
        ref * (1 - slippage_bps/1e4)   for a sell
```

Checks, in order. Each failure records a `Rejection` and reduces or drops the fill.

| Check | Rule | Code |
|---|---|---|
| Bar exists and volume > 0 | Otherwise no fill | `NO_PRICE` |
| Volume cap | `qty <= max_volume_pct * volume[t]`, rounded down to the lot size | `VOLUME_CAP` |
| Size floors | After any reduction, `qty >= min_qty` and `qty * price >= min_notional`, otherwise no fill (exits are exempt) | `BELOW_MIN_QTY` / `BELOW_MIN_NOTIONAL` |
| Affordability | If the fill price is higher than the decision price, reduce a buy (or a short sale) to what `account.max_open_qty` allows | `NO_CASH` |

Then `fee` is computed from the profile ([Spec 07](07_MARKET_PROFILES.md), section 2.4),
a `Fill` is created and `account.apply_fill(fill)` is called. Unfilled quantity is not carried
forward: the next bar's reconciliation starts from the real account state.

Fill ids and order ids are sequential counters (`F000001`), not random, so that a run is
reproducible byte for byte.

## 5. Metrics (`crates/vt-core/src/metrics.rs`)

Metrics use **daily** equity: the last equity value of each trading date in the profile time zone.
`D` is `profile.trading_days_per_year`, `r` the daily simple returns, `rf_d = risk_free_rate / D`.
This holds for every backtest, so a run of a combined alpha (section 7) uses the `D` of its profile.
A **pool** of stored runs ([Spec 26](26_PYTHON_API_AND_VITE_UI.md), section 5.6) does not: its Sharpe
and annual return, and each member's Sharpe, use a fixed 252-day year on UTC days
(`YEAR` in `vector_trading/services/pool.py`), whatever the members' profiles say.

| Key | Definition |
|---|---|
| `total_return` | `equity_end / initial_cash - 1` |
| `cagr` | `(equity_end / initial_cash) ** (365.25 / calendar_days) - 1` |
| `annual_volatility` | `std(r, ddof=1) * sqrt(D)` |
| `sharpe_ratio` | `mean(r - rf_d) / std(r, ddof=1) * sqrt(D)`; `null` when the std is zero |
| `sortino_ratio` | `mean(r - rf_d) / sqrt(mean(min(r - rf_d, 0)^2)) * sqrt(D)` |
| `max_drawdown` | Minimum of `equity / running_peak - 1`. A **negative** fraction. |
| `max_drawdown_days` | Longest stretch in calendar days between a peak and the recovery to it (or the end) |
| `calmar_ratio` | `cagr / abs(max_drawdown)`; `null` when drawdown is zero |
| `var_95` | 5th percentile of `r` |
| `trades` | Number of fills |
| `round_trips` | Number of fills that closed or reduced a position |
| `win_rate` | Share of round trips with realized PnL (net of fees) above zero |
| `profit_factor` | Sum of positive round-trip PnL divided by absolute sum of negative; `null` when there are no losses |
| `avg_win_loss_ratio` | Mean winning PnL divided by absolute mean losing PnL |
| `turnover` | `sum(abs(fill value)) / (2 * mean(equity)) * (365.25 / calendar_days)` |
| `avg_gross_exposure`, `avg_net_exposure` | Means over bars |
| `fees_paid` | Currency total |
| `fee_rate` | `fees_paid / initial_cash` |

Rules:

- A metric that cannot be computed is `null`, never `0` and never `inf`.
- Fewer than 20 daily returns: ratio metrics are `null` and the summary says "too short".
- New metrics are added to the `METRICS` registry in `metrics.py` with a name, a function and a
  one-line description. `vth metrics list` prints them.

## 6. `BacktestResult` (`engine/result.py`)

| Attribute | Type | Content |
|---|---|---|
| `equity` | `DataFrame` | `datetime, cash, positions_value, equity, drawdown, gross_exposure, net_exposure` (one row per bar time) |
| `trades` | `DataFrame` | `datetime, symbol, side, qty, price, value, fee, pnl, reason` (one row per fill; `pnl` is `null` for opening fills) |
| `positions` | `DataFrame` or None | Positions frame ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 4) |
| `metrics` | `dict[str, float | None]` | Section 5 |
| `diagnostics` | `dict` | See below |
| `events` | `list[dict]` | Stops, breaker triggers |
| `config`, `risk`, `profile` | config objects | Exactly what was used |
| `alpha_name`, `params`, `data_fingerprint`, `engine_version` | | For reproducibility |

`diagnostics` keys: `checked` (bool), `check_bars`, `rule_counts` (per `RuleCode`), `rejection_counts`
(per `RejectCode`), `bars`, `symbols`, `interval`, `fill_at`, `seconds_alpha`, `seconds_ledger`.

`BacktestResult` is a Rust struct (exposed read-only to Python) holding the `equity`, `trades` and
`positions` tables, `metrics`, `diagnostics`, `events`, the alpha name, parameters, data fingerprint
and configs. Methods: `summary() -> str`, `to_dict() -> dict` (JSON-safe, used by `--json`),
`to_parquet(directory)` (writes `equity.parquet`, `trades.parquet`, `positions.parquet`,
`result.json`).

### 6.1 The summary always states its assumptions

The text summary and the JSON both include a short assumptions block, for example:

```text
Assumptions: profile binance_spot, fills at next open, slippage 5.0 bps, fee 10.0 bps,
long-only, leverage 1.0, min order value 5.0 USDT (per-symbol values from the instruments table).
No taxes, funding, borrow cost, margin calls or price limits are modelled. Shorts (if enabled) are free to hold.
Look-ahead pre-check: PASS on 5 bars.
```

## 7. Combining alphas

`combine_alphas({"a": 0.4, "b": 0.6}, normalize=True)` returns a callable usable anywhere an alpha
is accepted.

- Each component is evaluated on the same `df`.
- With `normalize=True` each component output is first scaled per datetime to gross 1.0
  (`ta.cs_scale`), then multiplied by its blend weight and summed. Without it, outputs are blended
  as they are.
- Components must be valid on the same panel. Blending alphas built for different markets is not
  supported in version 1.

## 8. Determinism and reproducibility

- Same data, alpha source, parameters, profile, config and risk give byte-identical `equity.parquet`
  and `trades.parquet`. A test runs a backtest twice and compares file hashes.
- The engine uses no wall-clock time and no random numbers (`vt-core` has no access to either).
- Iteration over symbols is always in sorted order.
- The result does not depend on the number of threads used by the caller.
- All transcendental functions come from `libm`: ledger tables are byte-identical on every platform;
  metrics computed with `ln`/`pow` (`cagr`) agree across platforms within `1e-12` relative.

## 9. Worked scenario (golden test `tests/golden/backtest_basic/`)

A hand-checked scenario with 3 symbols and 12 daily bars on a small test profile
(`lot_size` 0.01, `min_notional` 5, fee 10 bps, slippage 5 bps):

- one buy that is rounded down to the lot size,
- one buy reduced by the volume cap,
- one order dropped because it is below the minimum notional,
- one sell funded buy (cash comes from the sale on the same bar),
- fee on each fill.

The expected equity and trade tables are stored as CSV next to a `README.md` that shows the
arithmetic for every row. Any change to engine behaviour must update this file in the same pull
request and explain why.

Further golden scenarios: `backtest_shorts/` (a custom profile with shorts allowed: long to short
flip, average-cost PnL, leverage cap) and `backtest_stops/` (gap through a stop, re-entry rule).

## 10. Acceptance checklist

- [ ] A constant alpha (`1.0` on one symbol) on a rising series produces buy-and-hold equity minus the documented costs.
- [ ] No fill ever uses a price from the decision bar: with `NEXT_OPEN`, every fill timestamp is later than its decision time.
- [ ] Data after `end` does not influence any result (test by appending garbage bars after `end`).
- [ ] `start` later than the first bar: the account does not trade before `start`, and indicators are already warm at `start`.
- [ ] All golden scenarios in section 9 pass.
- [ ] Metrics match hand-computed values on a 30-day fixture, including the `null` cases.
- [ ] `max_drawdown` is negative or zero in every output.
- [ ] Running the same backtest twice gives identical output files.
- [ ] The accounting identity holds on every bar: `equity == cash + positions_value` and `equity - initial_cash == realized + unrealized - fees`.
- [ ] The summary contains the assumptions block.
- [ ] Performance targets in [Spec 02](02_ARCHITECTURE.md), section 7 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md), section 14 are met.
- [ ] The golden scenarios give identical results through `cargo test` (Rust fake alphas) and through the Python `backtest()` (Python alphas).
- [ ] Output is identical for any number of caller threads.

## 11. Implementation notes

Decisions taken where this spec left a detail open, and the parts that are not built yet. They are
covered by tests in `crates/vt-core` (unit tests, `tests/backtest_ledger.rs`, `tests/metrics.rs`)
and `tests/python/test_backtest_api.py`.

| Topic | Decision |
|---|---|
| Entry point today | `run_backtest(BacktestInput, cancel)` in `crates/vt-core/src/sim/ledger.rs` takes the panel, **one raw weight per panel row**, the profile, `BacktestConfig`, `RiskConfig` and the instruments overrides, and returns a `BacktestResult`. Python: `_core.simulate(data, weights, profile, config, risk, instruments, cancel, sectors, check_bars)`, which evaluates no alpha and runs no pre-check. The `backtest` service (`vector_trading/services/backtest.py`) evaluates the alpha and, when `config.check` is on, first runs the prefix pre-check on `config.check_samples` bars ([Spec 06](06_CAUSALITY_AND_PARITY.md)); a failure raises `LookaheadBiasError` before anything is simulated. When the pre-check passed it passes `check_bars`, and the result reports `diagnostics.checked` and "Look-ahead pre-check: PASS on N bars."; otherwise the assumptions say "Look-ahead pre-check: not run." |
| Weights in | `None` and NaN count as `0.0`; an infinite value raises `AlphaOutputError`. A Python `Series` never holds infinity (`from_f64` turns it into null), so only Rust callers can trigger it. |
| Weight pipeline | `run_backtest` gives the `Simulator` a `RiskEngine` (`crates/vt-core/src/risk/`, [D-73](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the weight pipeline of [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 3 (`risk/weights.rs`) in step 6, the stops (`INTRABAR` and `NEXT_BAR`, `risk/stops.rs`) and the breakers (`risk/breakers.rs`) at the points of section 4.2. A `RiskConfig` that sets `position_mode`, `max_asset_weight`, `max_sector_weight`, a stop, `max_holding_bars` or a breaker is applied. `ConfigError` is raised for an invalid value and for what the profile or data cannot support: a position mode other than `LONG_ONLY` on a profile without `allow_short`, `max_gross_leverage` above the profile's `max_leverage`, `max_sector_weight` without a `sector` column. Each stop and breaker action is a `STOP` or `BREAKER` row of the result's `events`, which a saved run stores. The raw, risk-managed and benchmark comparison of Spec 09 section 7 is the `compare` command (`vector_trading/services/compare.py`). The `WeightPipeline` trait and its `PassThrough` in `sim/step.rs` remain for a `Simulator` without a `RiskEngine`. |
| Window | Bar times are those with `start <= datetime <= end`. Earlier rows are not simulated; the caller evaluates the alpha on them. The last bar time decides nothing. |
| Fill order of checks | Volume cap, then affordability, then size floors. The floors come last so that "after any reduction" holds for both reductions. The volume cap is shared by all orders of one symbol on a bar. |
| Reductions | Orders that lower the absolute position are exempt from the size floors (the reconciler already checked them), not only full exits. |
| Affordability | Applies to every order that increases exposure when the fill price is above the decision price (the raw close the reconciler sized with). |
| Order of fills | As the reconciler emitted them: reductions first, then increases, each sorted by symbol. Unfilled quantity is not carried to the next bar. |
| Ids | Order ids `O000001` and fill ids `F000001` are counters of one run. |
| `pnl` of a fill | Realized PnL of the closed part, net of the whole fee; `None` when the fill only opens or adds. A flip carries the closed part's PnL. |
| Drawdown | The running peak starts at `initial_cash`, so a loss on the first bar is a drawdown. `equity.drawdown` and `max_drawdown` use the same rule. |
| Metrics: daily series | A bar belongs to the trading date of its last instant (`datetime - 1 ns`) in the profile time zone, so a daily bar stamped at midnight UTC counts for the day it covers. The first daily return is measured against `initial_cash`. |
| Metrics: ratios | `sharpe_ratio`, `sortino_ratio` and `calmar_ratio` are `null` below 20 daily returns, when the standard deviation (or the downside deviation) is at most `1e-14`, and, for Calmar, when the drawdown is zero. `annual_volatility` and `var_95` are computed whenever they are defined. `var_95` interpolates linearly between order statistics. |
| Metrics: calendar | `calendar_days` is the inclusive count of dates from the first to the last bar. `cagr` is `-1` when final equity is zero or negative. `max_drawdown_days` runs from the last peak date to the recovery date, or to the last date when it never recovered. |
| Result tables | `equity`, `trades`, `positions` and `rejections` are column lists (`{column: [values]}`) in Python, with UTC `datetime` objects; `to_dict()` uses ISO strings. `trades` also carries `fill_id` and `client_id`. `to_parquet` belongs to `vt-io`. `seconds_alpha` and `seconds_ledger` are added by the application, because `vt-core` has no clock. |
| Not built yet | `BacktestEngine` and the Python `backtest()` function of section 2 (a run goes through the `backtest` command and service, see "Entry point today"), `combine_alphas` (section 7), the golden scenarios with their written arithmetic (section 9, ENG-14). |

## 12. Tasks

`ENG-01` to `ENG-15` on the [task board](23_TASK_BOARD.md).
