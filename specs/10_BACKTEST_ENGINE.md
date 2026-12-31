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
alpha host (`vector_trading/host/evaluate.py`) and runs the ledger (section 4.1). The same function
is exposed to Python scripts. There is no other way to run a backtest.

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

**The period of a request.** `range.from` becomes `start`. `range.to` cuts the panel when the dataset is
read (`services/window.py`, `data_read._at`), the same way on every computer: without an offset it is UTC,
and an end that is only a date keeps every bar stamped up to and including 00:00 UTC of the next day. The
time zone of the computer is never read ([docs/cli/01 §11](../docs/cli/01_conventions.md#11-common-input-rules),
rules `DATA-R2` to `DATA-R4` of [Spec 43](43_LOGIC_PROOF.md) section 3.3).

## 4. The loop

### 4.1 Preparation

```
1. panel   = data restricted to datetime <= end (the instant of range.to, section 3)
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
| Affordability | Reduce every increase (a buy, or a short sale; not a reduction) to what `account.max_open_qty` allows at the fill price on the account as it is after the fills before it | `NO_CASH` |

The reconciler sized each purchase with the sales before it filled at the decision price. Orders
are executed in that order (reductions first), so a sale that fills lower (a gap, slippage) leaves
less cash than the reconciler counted on, and a purchase at the decision price or below must be
checked too: on a long-only profile at leverage 1 every purchase is at most the cash the account
holds, so cash never goes negative. In a spot rotation with 10,000 in A at 100 and A opening at 90,
the purchase of B sized at 99.50 is cut to 89.57 (`crates/vt-core/tests/gap_down_cash.rs`).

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
- New metrics are added to the `METRICS` table in `crates/vt-core/src/metrics.rs` with a name, a
  function, a one-line description and the direction it ranks in. `vth metrics list` prints them.

## 6. `BacktestResult` (`crates/vt-core/src/sim/result.rs`)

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
`bars`, `symbols` and `interval` describe the bars from `start` to `end`: a symbol that has a bar only
after `end`, or bars after `end` at another spacing, change none of them (invariant I3).

`BacktestResult` is a Rust struct (exposed read-only to Python) holding the `equity`, `trades`,
`positions`, `weights` and `rejections` tables, `metrics`, `diagnostics`, `events`, the alpha name,
parameters, data fingerprint, engine version and configs. Methods: `summary() -> str`,
`assumptions() -> list[str]` (section 6.1, one sentence per item), `to_dict() -> dict` (JSON-safe,
used by `--json`), `to_parquet(directory)` (writes `equity.parquet`, `trades.parquet`,
`positions.parquet` when the positions frame was recorded, and `result.json` last).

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

**Saved blends** ([Spec 40](40_STRATEGIES.md), [D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md)):
a strategy version is this blend with `normalize=True`, its members loaded from their pinned
sources and its weights fitted by a walk-forward; `backtest --strategy NAME@V` runs it.
`combine_alphas` and `--combine` do not change, and weights given by hand stay a research tool.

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
| Python entry points | `BacktestEngine` and `backtest()` of section 2 (`vector_trading/api.py`) build a request and run it through the `backtest` service of "Entry point today" in a temporary home; nothing is stored. A callable alpha (such as the blend `combine_alphas` returns, `vector_trading/host/combine.py`) runs only with `check=False` in `config`, without the pre-check (`services/callable_run.py`); with `check=True` it is refused. `backtest_book(config)` runs a book of section 13 the same way. |
| Golden scenarios | `tests/golden/backtest_basic/`, `backtest_shorts/` and `backtest_stops/` (section 9), each with the arithmetic in its `README.md`, are read by `crates/vt-core/tests/golden.rs` (a Rust fake alpha) and `tests/python/test_golden_parity.py` (a Python alpha) against the same expected files. |

## 12. Tasks

`ENG-01` to `ENG-15` on the [task board](23_TASK_BOARD.md).

## 13. Books: several profiles in one backtest

> Built: the engine (`_core.check_book`, `_core.simulate_book`, `crates/vt-core/src/book/`), the
> command (`vector_trading/services/book.py`, `backtest --book`, `--book-json` and `--validate`), a
> strategy version as a leg (13.2), the book in the run page of the web UI
> (`web/src/screens/run-detail/BookSection.tsx`) and the Python entry point `backtest_book(config)`
> (`vector_trading/api.py`, which calls `services.book_run.run_book` and stores nothing). Sections 1
> to 12 stay true for a run with one profile. The profile rules are [Spec 07](07_MARKET_PROFILES.md) section 10;
> the risk rules [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 12. The new contracts (`BookConfig`,
> the book result and the `contract` column of 13.4) are a CCR on
> [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) carried by the build card.

### 13.1 What a book is, and version 1

A book is one backtest with one base currency and up to two **legs**. Each leg has its own profile,
dataset, account (cash, positions, P&L, leverage, in its own currency) and either an alpha or a hedge
rule. The book only adds the legs up: book equity is the sum of the legs' equity.

Version 1, the smallest honest book:

| Rule | Version 1 |
|---|---|
| Legs | one or two |
| Currency | every leg's profile currency equals the book currency; nothing is converted ([Q-19](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| Cash between legs | none: each leg keeps the cash it started with and what it earns ([Q-20](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| Leg weights | fixed: `weight` is the leg's share of `initial_cash`; the weights add up to 1.0 |
| Bars | daily (`1d`) only |
| Decisions | once a day, only on the common open days of every leg |
| Profiles | one per leg for the whole run; `at_expiry` decides a futures roll (Spec 07 section 10.2) |
| Results | per leg and for the book, side by side |
| Anything incomplete | refused before any computation, every problem listed (13.7); never guessed |

**A run with one profile is a book with one `spot` leg.** It writes the same files, byte for byte, as
the run of sections 1 to 12; the golden test of section 9 proves it.

### 13.2 The book file and `BookConfig`

`vth backtest --book <file>` reads a YAML file; `--book-json <json>` takes the same mapping inline,
which is what the UI's form sends ([Spec 16](16_WEB_UI.md) section 18.33); the Python entry point
takes it too (`backtest_book(config)`). With `--validate` the command checks the book (13.7) and
computes nothing: `vt.backtest.book_check.v1`, `{"ok": bool, "problems": [{"field", "message"}]}`.

How the command reads and answers (the choices the spec left open):

- `--book FILE` reads a file only on a command a person types on their own terminal; `-` reads
  standard input for every caller. `--book-json` takes the JSON text, `@FILE` (a person's own call) or
  `-`. Both give one mapping: a document whose only key is `book` is read as its content, so the file
  of the example above and the form's JSON (the content alone) are the same book.
- The book's `name` defaults to `book`. `--no-save` and `--rerun` work as for any backtest; a book
  takes no other run option (`--alpha`, `--dataset`, `--profile`, `--from`, risk flags and the rest
  are the book's own fields), and no alpha file, `--combine`, `--strategy` or `--unsafe-imports`:
  a leg's alpha is a registered one.
- The answer of `--validate` keeps its id `vt.backtest.book_check.v1` as `optimize --preview` keeps
  `vt.optimize.preview.v1`; its JSON Schema is `$defs/book_check` of `vt.backtest.v1.json` (the whole
  envelope, no `$ref`), since `backtest` declares `vt.backtest.v1` and a schema file has one command.
  `data.ok` is true exactly when `problems` is empty; with problems the command exits 1.
- The problems are the core's (`_core.check_book`) and the service's: an unknown profile
  (`legs[i].profile`, a path is refused: a profile is picked by id), an unknown dataset, an unknown
  alpha or parameter, a leg field that does not exist, a leg of the wrong type, and the dataset of a
  `future` leg whose sidecar says `scale` other than 1. The core reads a book only when every leg has
  its profile and bars, so its own problems follow once those are fixed. A refused run raises one
  `ConfigError` (`details.problems` lists them all) before any computation and stores no run.

```yaml
book:
  name: vn_hedged
  currency: VND
  initial_cash: 1000000000
  interval: 1d
  start: 2024-01-02
  end: 2025-12-31
  fill_at: NEXT_OPEN
  slippage_bps: 5
  legs:
    - id: stocks
      profile: vn_stock_example
      dataset: vn30_members_1d
      alpha: vn_momentum
      params: {lookback: 20}
      weight: 0.8
      risk: {max_gross_leverage: 1.0, max_asset_weight: 0.1}
    - id: hedge
      profile: vn30_future_roll_example
      dataset: vn30f_front_1d
      hedge: {leg: stocks, ratio: 1.0, symbol: VN30F1M}
      weight: 0.2
      risk: {max_portfolio_dd_pct: 0.3}
  risk:
    max_net_exposure: 0.3
    max_gross_leverage: 2.0
    max_drawdown_pct: 0.25
```

| Field | Type | Required | Rule |
|---|---|---|---|
| `name` | str | no | `^[a-z0-9_]{1,64}$`; a label in listings |
| `currency` | str | yes | equals every leg's profile `currency` |
| `initial_cash` | float | yes | `> 0`, in `currency` |
| `interval` | str | yes | `1d` |
| `start`, `end` | date | yes | `start < end`; every leg's dataset covers both (13.5, trap k) |
| `fill_at`, `slippage_bps`, `max_volume_pct`, `rebalance_tolerance_pct`, `cash_buffer_pct`, `risk_free_rate`, `check`, `check_samples` | as section 3 | no | as section 3, for every leg |
| `legs` | list | yes | one or two; ids unique, `^[a-z0-9_]{1,32}$` |
| `legs[].profile` | str | yes | a profile id (Spec 07 section 10.1, rules 3 and 4) |
| `legs[].dataset` | str | yes | a dataset id whose symbols this leg trades |
| `legs[].alpha`, `legs[].params` | str, map | one of `alpha` and `hedge` | the leg's alpha, evaluated on the leg's dataset only |
| `legs[].hedge` | map | one of `alpha` and `hedge` | `{leg, ratio, symbol}`: hedges the alpha leg `leg` with `ratio > 0` on the one `symbol` of this leg's dataset |
| `legs[].weight` | float | yes | `> 0`; all weights add up to 1.0 (within `1e-9`) |
| `legs[].risk` | map | no | a `RiskConfig` for the leg ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 2) |
| `risk` | map | no | a `BookRisk` ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 12.2) |

**A strategy as a leg** ([Spec 40](40_STRATEGIES.md) section 7): `legs[].strategy: NAME@V`
in place of `alpha` and `params` runs a saved strategy version on the leg, so a leg has one of
`alpha`, `strategy` and `hedge`. The leg's `profile` and `dataset` must be the version's, a `risk` it
gives must be the version's own (without one it takes the version's), and the limits of version 1
hold: one or two legs, daily bars, one currency and fixed leg weights.

### 13.3 The loop

1. **Calendars.** Each leg's days are its dataset's bars on its profile's calendar. The **common open
   days** are the trading dates on which every leg has a bar. The book decides and writes a book row
   only on common open days.
2. **Decision time.** On a common open day `D`, the decision time `T` is the latest bar end (UTC) among
   the legs' bars of `D`. Every input of the decision (each leg's alpha panel, closes, positions,
   equity) is at or before `T`.
3. **Decide.** Each alpha leg evaluates its alpha on its own panel up to its bar of `D` and runs its
   pipeline; each hedge leg sizes its target; the book check of Spec 09 section 12.3 runs.
4. **Hedge sizing.** With `E` the signed exposure (in currency) of the hedged leg's targets,
   `price` this leg's close of `D` and `m` the contract multiplier (1 for `spot` and `stock`), the
   target is `round(-ratio * E / (price * m))` lots, half away from zero. The realized ratio
   `-qty * price * m / E` is recorded for each decision.
5. **Fill.** Each leg fills at its own first session after `T` ([Spec 07](07_MARKET_PROFILES.md)
   section 10.1, rule 8): `NEXT_OPEN` at that session's open, `NEXT_CLOSE` at its close, at the leg's
   own price, with the fill checks of section 4.3 and the kind's checks of 13.4.
6. **Mark.** Each leg marks to market at each of its own closes, on all of its days, and runs its own
   breakers. Futures settle daily (13.4).
7. **Book row.** On each common open day the book row is the sum of the legs' equity at their marks of
   that day; the book breaker of Spec 09 section 12.4 runs on it.

### 13.4 Accounting by kind

| Kind | Cash on a fill | Equity | Extra rule | Reject code |
|---|---|---|---|---|
| `spot` | as section 4 and [Spec 08](08_SIMULATED_ACCOUNT_AND_RECONCILER.md) | cash + positions value | none | as today |
| `stock` | a buy pays from settled cash; a sell's proceeds, after fee and `sell_tax_bps`, are pending for `settlement_days` | settled cash + pending cash + positions value | bought shares can be sold only after `settlement_days`; a sell is reduced to the settled quantity | `UNSETTLED` |
| `future` | only fees move cash | cash (the daily settlement has already put every gain and loss into it) | at each mark, cash moves by `qty * (close - previous mark) * m`; an opening order needs `initial_margin_pct` of its value free in cash; after a mark, equity below `maintenance_margin_pct` of the position value is a **shortfall**: the leg opens nothing until it is cured, and the event is recorded | `NO_MARGIN` |

**Rolls.** A `future` leg's dataset carries a `contract` column (the contract each bar belongs to).
On the first bar of a new contract, a position held from the old contract is closed at the old
contract's last mark and, when `at_expiry` is `roll`, opened again on the new contract at this bar's
fill price, with fees and slippage on both trades (event `ROLL`). When `at_expiry` is `close`, the
position is closed on the old contract's last bar (event `EXPIRY_CLOSE`). The price jump between two
contracts is never booked as a gain or a loss.

Forced liquidation after a shortfall is not modelled in version 1
([Q-21](24_DECISIONS_AND_OPEN_QUESTIONS.md)); the summary says so.

### 13.5 The traps and the rule that stops each

| Trap | Rule |
|---|---|
| a. A mixed calendar fills a closed market forward and invents returns | No forward fill; a leg runs only on its own days; the book writes rows only on common open days (13.3) |
| b. Look-ahead from aligning time stamps across time zones and sessions | Every input of a decision is at or before `T`; every fill is after `T` (13.3) |
| c. One fill price for both legs although their sessions differ | Each leg fills in its own session at its own price (13.3, step 5) |
| d. Settlement ignored | `stock` T+n for cash and shares (13.4) |
| e. Short stock without borrow or its fee | Refused in version 1 (Spec 07 section 10.2) |
| f. Futures P&L booked into cash and counted again in equity | A `future` leg's equity is its cash; its position adds no value (13.4) |
| g. Currency conversion at the wrong date | One currency in version 1 (13.1) |
| h. Fees added up in different currencies | Fees and taxes are paid in the leg's currency; the book adds legs of one currency (13.1) |
| i. Rolls and expiry ignored | The `contract` column and `at_expiry` (13.4) |
| j. A benchmark from one profile only | A book shows no benchmark in version 1 ([Q-25](24_DECISIONS_AND_OPEN_QUESTIONS.md)); each leg's raw and risk-managed comparison stays inside its own profile |
| k. One leg's data starts later and the book shrinks silently | Refused: every leg's dataset must cover `start` to `end` (13.7) |
| l. Adjusted stock prices against unadjusted futures prices | Raw prices only, as D-33: `adj_factor` must be 1.0 in every leg |

### 13.6 The result

A book run is stored like any run (`kind: "backtest"`), with `book` set. `vth runs show <id>` returns
it; `vth runs series <id> --what equity` gives the book's rows and `--leg <leg id>` a leg's rows.

What is stored and shown (additive fields of `vt.backtest.v1`, `vt.runs.show.v1` and
`vt.runs.list.v1`):

- The run's `alpha` is the book's `name` and its `dataset` and `profile` are the legs' datasets and
  profiles joined with ` + `. Its `request` holds the book (`request.book`); its `metrics` are the
  book's. Its `events` are the book's followed by each leg's, the leg named in `detail.leg`; each
  carries `t` and `kind` and also `datetime` and `type`, the keys of a backtest event.
- `backtest` answers the plain fields (`period.bars` is the common open days, `trades_count` the
  legs' fills, `params` is `{}`) and `book`: the result below with the book's `name`.
- `runs show` gives `data.book` (that result, or `null` for a run of one profile) and `run.book`
  (`{"name", "legs"}`, the count of legs, or `null`). `runs list` rows give `book: {"name",
  "legs"}` or `null`.
- The series are `equity` (the book rows) and, for each leg, `equity@<leg id>`,
  `trades@<leg id>` and `positions@<leg id>`; `runs series --leg <id>` reads the leg's.
- The same book on the same data and profiles is reused (`reused: true`) as a backtest is; `--rerun`
  stores a new run with the same result.

```ts
interface BookResult {
  currency: string; common_days: number; days_per_year: number;   // measured common open days per year
  metrics: Record<string, number | null>;                         // section 5, on the book rows
  events: { t: string; kind: string; detail: Record<string, unknown> }[];
  legs: {
    id: string; profile: string; profile_hash: string; kind: "spot" | "stock" | "future";
    currency: string; dataset: string; dataset_fingerprint: string;
    alpha: string | null; params: Record<string, unknown> | null;
    hedge: { leg: string; ratio: number; symbol: string } | null;
    weight: number; days: number; fills: number;
    metrics: Record<string, number | null>;                       // section 5, on the leg's own rows
    rejections: Record<string, number>;                           // UNSETTLED, NO_MARGIN, ...
    events: { t: string; kind: string; detail: Record<string, unknown> }[];  // ROLL, SHORTFALL, ...
    hedge_ratio: { target: number; mean: number; min: number; max: number } | null;
  }[];
  assumptions: string[];
}
```

```json
{"currency": "VND", "common_days": 488, "days_per_year": 244,
 "metrics": {"total_return": 0.084, "cagr": 0.041, "sharpe_ratio": 0.92, "max_drawdown": -0.071},
 "events": [],
 "legs": [
  {"id": "stocks", "profile": "vn_stock_example", "profile_hash": "3f9a1c0d2b7e4a51", "kind": "stock",
   "currency": "VND", "dataset": "vn30_members_1d", "dataset_fingerprint": "7d1e0c9a55b2f310",
   "alpha": "vn_momentum", "params": {"lookback": 20}, "hedge": null, "weight": 0.8, "days": 488, "fills": 1520,
   "metrics": {"total_return": 0.162, "sharpe_ratio": 0.71, "max_drawdown": -0.214},
   "rejections": {"UNSETTLED": 12}, "events": [], "hedge_ratio": null},
  {"id": "hedge", "profile": "vn30_future_roll_example", "profile_hash": "b20e94d1c7a6f083", "kind": "future",
   "currency": "VND", "dataset": "vn30f_front_1d", "dataset_fingerprint": "e4c2a1907f3d5b68",
   "alpha": null, "params": null, "hedge": {"leg": "stocks", "ratio": 1.0, "symbol": "VN30F1M"}, "weight": 0.2,
   "days": 490, "fills": 72,
   "metrics": {"total_return": -0.231, "sharpe_ratio": -0.48, "max_drawdown": -0.302},
   "rejections": {}, "events": [{"t": "2024-01-19T07:45:00Z", "kind": "ROLL", "detail": {"from": "VN30F2401", "to": "VN30F2402", "qty": -6}}],
   "hedge_ratio": {"target": 1.0, "mean": 0.97, "min": 0.88, "max": 1.06}}],
 "assumptions": ["book of 2 legs in VND; decisions on 488 common open days; fills at each leg's next open",
                 "stocks: settlement T+2, sell tax 10.0 bps, long only, raw prices",
                 "hedge: daily settlement, margin 17.0 % to open and 13.6 % to keep, rolled at expiry; no forced liquidation",
                 "no currency conversion, no cash between legs, no benchmark, no funding or financing"]}
```

The text summary prints the book line, then one line per leg, then the assumptions.

### 13.7 Refusals

Every refusal is a `ConfigError` raised before any computation, with every problem in `problems`
(`field` names the book file path):

| `field` | Message |
|---|---|
| `legs` | "A book has one or two legs in this version." |
| `legs[1].profile` | "Unknown profile 'vn30f'." or the profile's own problems (Spec 07 section 10.4) |
| `legs[1].currency` | "Leg 'hedge' trades in USD; this book is in VND. Every leg uses the book currency in this version." |
| `legs` | "Leg weights add up to 0.9; they must add up to 1.0." |
| `legs[1].hedge.leg` | "Leg 'hedge' hedges 'stock', which is not an alpha leg of this book." |
| `legs[1].hedge.symbol` | "Symbol 'VN30F1M' is not in dataset 'vn30f_front_1d'." |
| `interval` | "Books take daily bars (1d) in this version." |
| `legs[0].dataset` | "Dataset 'vn30_members_1d' starts on 2024-03-01, after the book's start 2024-01-02." |
| `legs[1].dataset` | "Dataset 'vn30f_front_1d' has no contract column; a futures leg needs one." |
| `legs[0].dataset` | "Dataset 'vn30_members_1d' has adj_factor values other than 1.0; books use raw prices." |
| `legs[1].dataset` | "Dataset 'vn30f_front_1d' stores prices multiplied by its scale 100000; a futures leg reads prices in points and applies the profile's contract_multiplier. Download it again with scale 1." (the sidecar's `scale`, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10.5) |

### 13.8 Tests

- Golden: a one-leg `spot` book equals the run of section 9, file hash for file hash.
- Unit (`crates/vt-core`): settlement locks (`UNSETTLED`), sell tax, daily futures settlement with
  equity equal to cash, initial margin (`NO_MARGIN`), shortfall, roll and expiry close with no P&L from
  the contract jump, hedge sizing and its realized ratio, the decision time across two time zones (no
  input after `T`, no fill before it), common open days with a holiday on one leg.
- Integration: each refusal of 13.7; the result of 13.6 from two small example datasets
  ([Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8.2).
- Determinism (section 8): a book run twice gives identical files.

### 13.9 Still open

Version 1 leaves these to a later decision, each with a recommendation in
[Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md) part 2: dated currency conversion (Q-19); cash between
legs, more than two legs and changing leg weights (Q-20); margin calls and forced liquidation (Q-21);
short stock with borrow (Q-22); intraday books and auction windows (Q-23); corporate actions on stock
legs (Q-24); a book benchmark, perpetual funding and attribution beyond per-leg results (Q-25).
