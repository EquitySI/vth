# Spec 10: Backtest Engine

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Basic loop, fills, metrics in M1. Price band, corporate actions, stops, comparison in M2. |
| **Owner lane** | ENG |
| **Code** | `vector_trading/engine/` |
| **Depends on** | [03](03_DATA_MODEL_AND_CONTRACTS.md), [06](06_CAUSALITY_AND_PARITY.md), [07](07_MARKET_PROFILES.md), [08](08_ACCOUNTS_AND_RECONCILER.md), [09](09_RISK_AND_WEIGHT_PIPELINE.md) |

---

## 1. What the engine does

It answers: "If this alpha had been run on this data under this market's rules, what would the
account have done?"

Two phases:

1. **Signal phase (vectorized).** The alpha is evaluated once on the whole panel. This produces a
   raw weight for every `(symbol, datetime)`.
2. **Ledger phase (sequential).** The engine walks through the bar times in order. On each bar it
   executes the orders decided on the previous bar, checks stops, marks the account to market, and
   decides the orders for the next bar.

The ledger phase is a Python loop on purpose. Settlement locks, cash limits and stops depend on the
past state of the account, so they cannot be computed in one vectorized pass.

## 2. Entry points

```python
from vector_trading import backtest, BacktestConfig, RiskConfig

result = backtest(
    data,                               # DataFrame from load_data()
    alpha="sample_momentum",            # registered name, AlphaSpec, or a callable(df) -> Series
    params={"lookback": 25},            # overrides of the alpha's defaults
    profile="vn_stock_hsx",             # id, path, or MarketProfile
    config=BacktestConfig(initial_cash=1_000_000_000),
    risk=RiskConfig(max_asset_weight=0.10),
    instruments=None,                   # optional instruments table
)
print(result.summary())
```

`backtest()` is a thin function over `BacktestEngine(profile, config, risk, instruments).run(data, alpha, params)`.
There is no other way to run a backtest.

## 3. `BacktestConfig`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `initial_cash` | float | `1_000_000_000` | Starting cash in the profile currency |
| `fill_at` | `FillAt` | `NEXT_OPEN` | Orders decided at the close of bar *t* fill at the open of bar *t+1* (`NEXT_OPEN`) or at its close (`NEXT_CLOSE`) |
| `slippage_bps` | float | `5.0` | Buys fill this much above, sells this much below the reference price |
| `max_volume_pct` | float or None | `None` | If set, a fill cannot exceed this fraction of the bar's volume |
| `rebalance_tolerance_pct` | float | `0.0025` | See [Spec 08](08_ACCOUNTS_AND_RECONCILER.md), section 5.4 |
| `cash_buffer_pct` | float | `0.002` | Same |
| `start` | datetime or None | `None` | First bar on which the account may trade. The alpha is still evaluated on all earlier data, so indicators are warm. |
| `end` | datetime or None | `None` | Last bar. Data after `end` is removed **before** the alpha is evaluated. |
| `risk_free_rate` | float | `0.0` | Annual, for Sharpe and Sortino |
| `check` | bool | `True` | Run the prefix pre-check ([Spec 06](06_CAUSALITY_AND_PARITY.md)) |
| `check_samples` | int | `5` | Bars sampled by the pre-check |
| `record_positions` | bool | `True` | Save the positions frame as an artifact |

Validation errors raise `ConfigError` before any computation.

## 4. The loop

### 4.1 Preparation

```
1. panel   = data restricted to datetime <= end
2. check   = prefix pre-check on the alpha (unless check=False)        -> LookaheadBiasError on FAIL
3. raw     = alpha(panel copy, **params)                                -> validated per Spec 03 section 3
4. times   = sorted unique datetimes with start <= datetime <= end
5. account = CashAccount or MarginAccount from profile.account_model, with initial_cash
6. state   = RiskState(), pending = []
```

### 4.2 Per bar time `t`, in this exact order

| Step | Action |
|---|---|
| 1 | **Corporate actions.** For each held symbol whose `adj_factor` changed on this bar, call `account.apply_adjustment` and rescale its stop reference prices. Record an event. |
| 2 | **Open fills.** If `fill_at == NEXT_OPEN`, execute `pending` at this bar's raw open (section 4.3). |
| 3 | **Stops.** For each open position, evaluate stop and target levels against this bar's raw open, high and low ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md), section 4). Execute exits. |
| 4 | **Funding.** If the panel has `funding_rate` and the value on this bar is non-null, apply the cash flow. |
| 5 | **Close fills.** If `fill_at == NEXT_CLOSE`, execute `pending` at this bar's raw close. |
| 6 | **Mark to market** at raw closes. Append one equity row. Update `best_price`, `bars_held`, `peak_equity`. |
| 7 | **Liquidation and breakers.** Margin liquidation check ([Spec 08](08_ACCOUNTS_AND_RECONCILER.md), section 4.5). Circuit breakers ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md), section 5). |
| 8 | **Decide.** If `t` is the last bar time: `pending = []` and stop. Otherwise: take `raw[t]`, run the weight pipeline, call `reconcile(targets, raw closes at t, account, fill_time, ...)`, store the intents in `pending`. `fill_time` is the start of bar `t+1` for `NEXT_OPEN` or its end for `NEXT_CLOSE`. Record positions-frame rows and rejections. |

Symbols without a bar at `t` are valued at their last known raw close in step 6 and are skipped in
steps 2, 3 and 5.

### 4.3 Fill model (`engine/fills.py`)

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
| Price band (daily limit) | See 4.4 | `PRICE_BAND` |
| Volume cap | `qty <= max_volume_pct * volume[t]`, rounded down to the lot size | `VOLUME_CAP` |
| Sellable quantity (cash account) | Re-checked at the actual fill time | `SETTLEMENT_LOCK` |
| Affordability | If the fill price is higher than the decision price, reduce a buy to what cash or margin allows | `NO_CASH` / `MARGIN` |

Then `fee` and `tax` are computed from the profile ([Spec 07](07_MARKET_PROFILES.md), section 2.5),
a `Fill` is created and `account.apply_fill(fill)` is called. Unfilled quantity is not carried
forward: the next bar's reconciliation starts from the real account state.

Fill ids and order ids are sequential counters (`F000001`), not random, so that a run is
reproducible byte for byte.

### 4.4 Price band

Applies when `profile.price_band_pct` is set.

```
ref_close = raw close of the symbol on the previous trading day
ceiling   = ref_close * (1 + band), rounded down to the tick size when the profile has one
floor     = ref_close * (1 - band), rounded up to the tick size when the profile has one
```

| Situation | Result |
|---|---|
| Buy and the reference price `>= ceiling` | Not filled (`PRICE_BAND`). Nobody sells at limit-up. |
| Sell and the reference price `<= floor` | Not filled (`PRICE_BAND`). |
| The day's `adj_factor` changed | Band check is skipped for that symbol on that day, because the exchange uses an adjusted reference price. |
| First bar of a symbol | No reference; no band check. |

## 5. Metrics (`engine/metrics.py`)

Metrics use **daily** equity: the last equity value of each trading date in the profile time zone.
`D` is `profile.trading_days_per_year`, `r` the daily simple returns, `rf_d = risk_free_rate / D`.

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
| `win_rate` | Share of round trips with realized PnL (net of fees and tax) above zero |
| `profit_factor` | Sum of positive round-trip PnL divided by absolute sum of negative; `null` when there are no losses |
| `avg_win_loss_ratio` | Mean winning PnL divided by absolute mean losing PnL |
| `turnover` | `sum(abs(fill value)) / (2 * mean(equity)) * (365.25 / calendar_days)` |
| `avg_gross_exposure`, `avg_net_exposure` | Means over bars |
| `fees_paid`, `tax_paid`, `funding_paid` | Currency totals |
| `fee_rate` | `(fees_paid + tax_paid) / initial_cash` |

Rules:

- A metric that cannot be computed is `null`, never `0` and never `inf`.
- Fewer than 20 daily returns: ratio metrics are `null` and the summary says "too short".
- New metrics are added to the `METRICS` registry in `metrics.py` with a name, a function and a
  one-line description. `pbt metrics list` prints them.

## 6. `BacktestResult` (`engine/result.py`)

| Attribute | Type | Content |
|---|---|---|
| `equity` | `DataFrame` | `datetime, cash, positions_value, equity, drawdown, gross_exposure, net_exposure` (one row per bar time) |
| `trades` | `DataFrame` | `datetime, symbol, side, qty, price, value, fee, tax, pnl, reason` (one row per fill; `pnl` is `null` for opening fills) |
| `positions` | `DataFrame` or None | Positions frame ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 4) |
| `metrics` | `dict[str, float | None]` | Section 5 |
| `diagnostics` | `dict` | See below |
| `events` | `list[dict]` | Stops, deferred stops, breaker triggers, liquidations, corporate actions |
| `config`, `risk`, `profile` | config objects | Exactly what was used |
| `alpha_name`, `params`, `data_fingerprint`, `engine_version` | | For reproducibility |

`diagnostics` keys: `checked` (bool), `check_bars`, `rule_counts` (per `RuleCode`), `rejection_counts`
(per `RejectCode`), `bars`, `symbols`, `interval`, `fill_at`, `uses_adj_factor`, `funding_applied`,
`bankrupt`, `seconds_alpha`, `seconds_ledger`.

Methods: `summary() -> str`, `to_dict() -> dict` (JSON-safe, used by `--json`),
`to_parquet(directory)` (writes `equity.parquet`, `trades.parquet`, `positions.parquet`,
`result.json`).

### 6.1 The summary always states its assumptions

The text summary and the JSON both include a short assumptions block, for example:

```text
Assumptions: fills at next open, slippage 5.0 bps, fees 15.0 bps, sell tax 10.0 bps,
settlement 2 trading days (13:00), lot 100, daily price band 7%.
Prices adjusted with adj_factor (dividends treated as reinvested).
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
- The engine uses no wall-clock time and no random numbers.
- Iteration over symbols is always in sorted order.

## 9. Worked scenario (golden test `tests/golden/backtest_basic/`)

A hand-checked scenario with 3 symbols and 12 daily bars on `vn_stock_hsx`:

- one buy that is rounded to the lot size,
- one sell blocked by the settlement lock and executed two bars later,
- one bar at limit-up where a buy is refused,
- fee and sell tax on each fill.

The expected equity and trade tables are stored as CSV next to a `README.md` that shows the
arithmetic for every row. Any change to engine behaviour must update this file in the same pull
request and explain why.

Further golden scenarios: `backtest_futures/` (margin account, long to short flip, multiplier),
`backtest_stops/` (gap through a stop, re-entry rule), `backtest_adjustment/` (a 2:1 split).

## 10. Acceptance checklist

- [ ] A constant alpha (`1.0` on one symbol) on a rising series produces buy-and-hold equity minus the documented costs.
- [ ] No fill ever uses a price from the decision bar: with `NEXT_OPEN`, every fill timestamp is later than its decision time.
- [ ] Data after `end` does not influence any result (test by appending garbage bars after `end`).
- [ ] `start` later than the first bar: the account does not trade before `start`, and indicators are already warm at `start`.
- [ ] All golden scenarios in section 9 pass.
- [ ] Metrics match hand-computed values on a 30-day fixture, including the `null` cases.
- [ ] `max_drawdown` is negative or zero in every output.
- [ ] Running the same backtest twice gives identical output files.
- [ ] The accounting identity holds on every bar: `equity == cash + positions_value` (cash account) or `cash + unrealized` (margin account).
- [ ] The summary contains the assumptions block.
- [ ] Performance target in [Spec 02](02_ARCHITECTURE.md), section 7 is met.

## 11. Tasks

`ENG-01` to `ENG-15` on the [task board](23_TASK_BOARD.md).
