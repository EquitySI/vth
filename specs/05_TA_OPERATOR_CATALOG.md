# Spec 05: TA Operator Catalog (`vector_trading.ta`)

| | |
|---|---|
| **Status** | Ready for tier 1 and tier 2. Tier 3 is a backlog. |
| **Milestone** | Tier 1 in M1, tier 2 in M2, tier 3 in M6 |
| **Owner lane** | TA (one sub-lane per module file) |
| **Code** | `crates/vt-frame/src/ta/*.rs`, `crates/vt-frame/src/indicators/*.rs` and `crates/vt-frame/src/kernels/*.rs` (Rust); `vector_trading/ta/__init__.py` builds the Python functions from the Rust tables; custom user operators are Python (`@register_ta`) |
| **Depends on** | [04 Series API](04_SERIES_AND_DATAFRAME_API.md) |

---

## 1. Usage

```python
from vector_trading import ta

ema50          = ta.ts_ema(df['close'], span=50)
rsi            = ta.ts_rsi(df['close'], period=14)
macd, sig, hist = ta.ts_macd(df['close'], fast=12, slow=26, signal=9)
rank           = ta.cs_rank(df['close'].pct_change(20))
```

Operators are plain functions. Inputs are `Series` (same parent). Outputs are `Series` or a tuple of
`Series`. They are not methods on `DataFrame` or `Series`.

## 2. Naming

| Prefix | Meaning | Grouping |
|---|---|---|
| `ts_` | Time-series operator over a lookback | per symbol |
| `cs_` | Cross-sectional operator | per datetime |
| `tf_` | Single-bar transform of price columns | none |
| `cdl_` | Candlestick pattern, returns `+100`, `-100` or `0` | per symbol |
| (none) | Utilities: `ref`, `if_else` | see section 9 |

Parameter naming is fixed:

| Concept | Name |
|---|---|
| Length of a simple rolling window | `window` |
| Length of an exponential average | `span` |
| Length in a classic indicator definition (RSI, ATR, ADX, ...) | `period` |
| Multiplier | `mult` |

The first parameter after the input series may be passed by position, the rest by keyword:
`ta.ts_rsi(close, 14)` and `ta.ts_rsi(close, period=14)` are both valid.

## 3. Operator metadata

Every built-in operator is declared once in Rust, in two tables of `crates/vt-frame/src/ta/`:

- `registry.rs`, `OPERATORS`: one `OperatorInfo` row per operator with its metadata (the fields
  below). A test ties the table to the names of this spec.
- `dispatch.rs`, `SPECS`: one `OperatorSpec` row per operator with how to call it: its input
  Series, its parameters (name, type, default or required) in order, its documentation and the
  function that runs it.

`_core.ta.list_operators()` joins the two, and `vector_trading/ta/__init__.py` builds each Python
function's signature, defaults and docstring from it at import time. The notation below states the
contract (Python spelling):

```python
# metadata: kind="ts", memory="decaying", tier=1, outputs=("ema",)
def ts_ema(x: Series, span: int = 20) -> Series: ...
```

```rust
op("ts_ema", Kind::Ts, Memory::Decaying, Tier::Tier1, &["ema"], false)   // registry.rs
```

| Field | Values | Meaning |
|---|---|---|
| `kind` | `ts`, `cs`, `tf`, `cdl`, `util` | Grouping class |
| `memory` | `finite`, `decaying`, `cumulative` | How far back the output depends on input. See 3.1. |
| `tier` | `1`, `2`, `3` | Delivery tier |
| `outputs` | tuple of names | Names of the returned Series, in order |
| `forward` | `False` (default) or `True` | `True` only for label helpers; blocked outside `target_context()` |

`vth ta list --json` prints this metadata. The causality checker uses `memory` to explain its
findings.

### 3.1 Memory classes

| Class | Definition | Examples | Lookback needed |
|---|---|---|---|
| `finite` | Output at *t* depends on exactly the last *N* bars | SMA, rolling std, Donchian, Williams %R | *N* |
| `decaying` | Output depends on all history, with weights that shrink geometrically | EMA, RSI, ATR, MACD, ADX | About 10 x the longest span for a 1e-6 match |
| `cumulative` | Output depends on the first bar of the data and never converges | OBV, A/D line, PVT, session-less VWAP, `cumsum` | Unbounded. Use only inside a difference, ratio or rolling operator. |

### 3.2 Definitions that must be the same everywhere

| Item | Definition |
|---|---|
| EMA | `alpha = 2 / (span + 1)`, `adjust=False`, seeded with the first non-null value, output is `null` for the first `span - 1` bars |
| Wilder smoothing (RSI, ATR, ADX, DI) | EMA with `alpha = 1 / period` |
| Standard deviation and variance | Sample (`ddof=1`) unless the indicator's classic definition uses population (Bollinger uses population, `ddof=0`) |
| True range | `max(high - low, abs(high - prev_close), abs(low - prev_close))`; on the first bar `high - low` |
| Rank ties | Average rank |
| Percentile rank | `(rank - 1) / (count - 1)`, in `[0, 1]`; a group of one gives `0.5` |
| Annualization | Never hard-coded. Operators that annualize take `periods_per_year` as a required keyword. |
| Output range | Oscillators documented as `[0, 100]` return that scale, not `[0, 1]` |

## 4. Tier 1 (milestone M1): the working set

Tier 1 is what the example alphas, the tests and most real strategies need. Abbreviations for
inputs: O, H, L, C, V are the price and volume Series.

### 4.1 `ts_trend.rs`

| Function | Inputs | Parameters (defaults) | Returns | Memory |
|---|---|---|---|---|
| `ts_sma` | x | `window=20` | Series | finite |
| `ts_ema` | x | `span=20` | Series | decaying |
| `ts_wma` | x | `window=20` | Series (linear weights 1..w) | finite |
| `ts_dema` | x | `span=20` | Series | decaying |
| `ts_tema` | x | `span=20` | Series | decaying |
| `ts_bollinger` | x | `window=20, k=2.0` | `(upper, mid, lower, percent_b, bandwidth)` | finite |
| `ts_donchian` | H, L | `window=20` | `(upper, mid, lower)` | finite |
| `ts_keltner` | H, L, C | `span=20, atr_period=10, mult=2.0` | `(upper, mid, lower)` | decaying |

### 4.2 `ts_momentum.rs`

| Function | Inputs | Parameters (defaults) | Returns | Memory |
|---|---|---|---|---|
| `ts_rsi` | x | `period=14` | Series in [0, 100] | decaying |
| `ts_macd` | x | `fast=12, slow=26, signal=9` | `(macd, signal, hist)` | decaying |
| `ts_roc` | x | `period=10` | Series, percent | finite |
| `ts_mom` | x | `period=10` | Series | finite |
| `ts_stoch` | H, L, C | `k_period=14, k_smooth=3, d_smooth=3` | `(k, d)` | finite |
| `ts_willr` | H, L, C | `period=14` | Series in [-100, 0] | finite |
| `ts_cci` | H, L, C | `period=20` | Series | finite |
| `ts_adx` | H, L, C | `period=14` | Series in [0, 100] | decaying |
| `ts_plus_di`, `ts_minus_di` | H, L, C | `period=14` | Series | decaying |
| `ts_aroon` | H, L | `period=25` | `(up, down)` | finite |

### 4.3 `ts_volatility.rs`

| Function | Inputs | Parameters (defaults) | Returns | Memory |
|---|---|---|---|---|
| `ts_trange` | H, L, C | - | Series | finite |
| `ts_atr` | H, L, C | `period=14` | Series | decaying |
| `ts_natr` | H, L, C | `period=14` | Series, percent of close | decaying |
| `ts_realized_vol` | x | `window=20, periods_per_year` (required) | Series | finite |
| `ts_parkinson` | H, L | `window=20, periods_per_year` (required) | Series | finite |

### 4.4 `ts_volume.rs`

| Function | Inputs | Parameters (defaults) | Returns | Memory |
|---|---|---|---|---|
| `ts_obv` | C, V | - | Series | cumulative |
| `ts_vwma` | C, V | `window=20` | Series | finite |
| `ts_mfi` | H, L, C, V | `period=14` | Series in [0, 100] | finite |
| `ts_cmf` | H, L, C, V | `period=20` | Series | finite |
| `ts_addv` | C, V | `window=20` | Average traded value | finite |
| `ts_amihud` | C, V | `window=20` | Illiquidity ratio | finite |

### 4.5 `ts_stats.rs`

| Function | Inputs | Parameters (defaults) | Returns | Memory |
|---|---|---|---|---|
| `ts_sum`, `ts_std`, `ts_var`, `ts_min`, `ts_max`, `ts_median` | x | `window=20` (`ddof=1` for std, var) | Series | finite |
| `ts_argmax`, `ts_argmin` | x | `window=20` | Bars since the extreme (0 = current bar) | finite |
| `ts_quantile` | x | `window=20, q=0.5` | Series | finite |
| `ts_rank` | x | `window=20` | Percentile rank of the newest value in [0, 1] | finite |
| `ts_zscore` | x | `window=20` | Series | finite |
| `ts_skew`, `ts_kurtosis` | x | `window=30` | Series | finite |
| `ts_corr`, `ts_cov` | x, y | `window=20` | Series | finite |
| `ts_beta` | x, benchmark | `window=60` | `cov(x, b) / var(b)` | finite |
| `ts_decay_linear` | x | `window=10` | Same as `ts_wma`; kept as an alias for factor-style code | finite |
| `ts_delay` | x | `periods=1` | Same as `x.shift(periods)` | finite |
| `ts_delta` | x | `periods=1` | Same as `x.diff(periods)` | finite |

### 4.6 `cs.rs`

Null rule for every `cs_` function: a `null` input is ignored when the statistic is computed and
stays `null` in the output (for selection functions it is never selected). A symbol with no row at
a datetime does not take part.

| Function | Parameters (defaults) | Returns |
|---|---|---|
| `cs_rank(x, pct=True)` | | Rank across symbols at each datetime. `pct=True` gives [0, 1]. |
| `cs_zscore(x)` | | `(x - mean) / std` across symbols. Std of zero gives `null`. |
| `cs_demean(x)` | | `x - mean` |
| `cs_scale(x, target_gross=1.0)` | | Scales so that the sum of absolute values equals `target_gross`. All-zero stays zero. |
| `cs_sum(x)`, `cs_mean(x)`, `cs_std(x)`, `cs_count(x)`, `cs_min(x)`, `cs_max(x)` | | The statistic of the cross-section, repeated on every row of that datetime |
| `cs_quantile(x, buckets=5)` | | Bucket number `1..buckets` |
| `cs_top_bottom(x, top_pct=0.10, bottom_pct=0.10)` | | `+1` top, `-1` bottom, `0` otherwise. At least one symbol per side when the percentage rounds to zero. |
| `cs_top_n(x, n)` | | `True` for the `n` largest values. Ties are broken by symbol name so the result is deterministic. |
| `cs_weight_cap(x, max_weight=0.10)` | | Clips absolute value to `max_weight` |
| `cs_winsorize(x, lower=0.05, upper=0.95)` | | Clips to cross-sectional quantiles |

### 4.7 `tf.rs`

| Function | Inputs | Returns |
|---|---|---|
| `tf_returns(x, period=1)` | x | Simple return (fraction) |
| `tf_log_returns(x, period=1)` | x | Log return |
| `tf_typical_price` | H, L, C | `(H + L + C) / 3` |
| `tf_median_price` | H, L | `(H + L) / 2` |
| `tf_weighted_close` | H, L, C | `(H + L + 2C) / 4` |
| `tf_average_price` | O, H, L, C | `(O + H + L + C) / 4` |

### 4.8 `util.rs`

| Function | Meaning |
|---|---|
| `ref(x, symbol)` | For every row, the value of `x` for `symbol` at the same datetime. `null` when that symbol has no bar there. This is how an alpha reads another instrument (benchmark, pair leg). |
| `if_else(cond, a, b)` | `a` where `cond` is true, `b` where false, `null` where `cond` is null. `a` and `b` may be Series or scalars. |
| `ts_latch(entry, exit, initial=False)` | Per symbol: becomes `True` on a bar where `entry` is true, becomes `False` where `exit` is true (exit wins if both), otherwise keeps the previous state. A `null` in `entry` or `exit` counts as false. This is the only way to express "hold until exit" in a stateless alpha. |

`ts_latch` is `decaying` in practice (state depends on the last entry or exit) but can be
`cumulative` if neither ever fires. The checker reports it.

## 5. Tier 2 (milestone M2)

Same conventions. One row per function; full parameter lists follow the classic definitions and
must be written in the function docstring.

| Module | Functions |
|---|---|
| `ts_trend.rs` | `ts_trima`, `ts_hma`, `ts_zlema`, `ts_t3`, `ts_alma`, `ts_kama`\*, `ts_supertrend`\*, `ts_psar`\*, `ts_ichimoku` (returns `tenkan, kijun, senkou_a, senkou_b` only), `ts_atr_bands`, `ts_chande_kroll_stop` |
| `ts_momentum.rs` | `ts_stoch_fast`, `ts_stoch_rsi`, `ts_ppo`, `ts_apo`, `ts_trix`, `ts_cmo`, `ts_tsi`, `ts_ultimate_osc`, `ts_awesome_osc`, `ts_dx`, `ts_adxr`, `ts_plus_dm`, `ts_minus_dm`, `ts_aroon_osc`, `ts_vortex`, `ts_choppiness`, `ts_elder_ray`, `ts_bop`, `ts_coppock`, `ts_squeeze` |
| `ts_volatility.rs` | `ts_garman_klass`, `ts_rogers_satchell`, `ts_yang_zhang`, `ts_chaikin_vol`, `ts_ulcer_index`, `ts_mass_index` |
| `ts_volume.rs` | `ts_ad` (cumulative), `ts_adosc`, `ts_pvt` (cumulative), `ts_force_index`, `ts_volume_osc`, `ts_eom`, `ts_vwap` (see note), `ts_anchored_vwap` |
| `ts_stats.rs` | `ts_spearman`, `ts_mad`, `ts_sem`, `ts_winsorize`, `ts_linear_regression` (returns `slope, intercept, r_squared`), `ts_tsf`, `ts_sharpe`, `ts_sortino` (both take `periods_per_year`) |
| `cs.rs` | `cs_neutralize(x, group)` (demean inside each group; `group` is a Series such as `df['sector']`) |
| `tf.rs` | `tf_heikin_ashi`\* |
| `cdl.rs` | `cdl_doji`, `cdl_hammer`, `cdl_hangingman`, `cdl_shootingstar`, `cdl_invertedhammer`, `cdl_engulfing`, `cdl_harami`, `cdl_morningstar`, `cdl_eveningstar`, `cdl_piercing`, `cdl_darkcloudcover`, `cdl_marubozu`, `cdl_3whitesoldiers`, `cdl_3blackcrows` |

\* Recursive: implemented with a loop kernel (section 7).

Notes:

- `ts_vwap(H, L, C, V, window)` with `window >= 1` is a rolling VWAP (`finite`).
  Session VWAP (reset every trading day) is `ts_anchored_vwap(H, L, C, V, reset)` where `reset` is a
  boolean Series, for example `ta.session_start(df)`. `session_start` belongs to tier 2 and reads
  the profile attached to the `DataFrame`.
- `ts_ichimoku` does **not** return the chikou span, because it is the close shifted into the past
  position of future bars and is a look-ahead when used as a signal.
- Williams fractals and any indicator that needs bars after the pivot are not offered in tier 1 or 2.

## 6. Tier 3 (backlog, M6 or later)

Build only on request. Each needs a reference implementation to test against.

| Group | Functions |
|---|---|
| Adaptive averages and filters | `ts_mcginley`, `ts_vidya`, `ts_supersmoother`, `tf_roofing_filter`, `tf_fisher` |
| Cycle analysis | `tf_ht_dcperiod`, `tf_ht_dcphase`, `tf_ht_phasor`, `tf_ht_sine`, `tf_ht_trendmode` |
| Other oscillators | `ts_connors_rsi`, `ts_smi`, `ts_schaff_trend`, `ts_accelerator_osc`, `ts_macd_ext`, `ts_bollinger_enhanced`, `ts_acceleration_bands` |
| Volume | `ts_nvi`, `ts_pvi`, `ts_vzo`, `ts_twiggs_mf`, `ts_roll_spread` |
| Risk statistics | `ts_omega_ratio`, `ts_pain_index`, `ts_recovery_factor`, `ts_profit_factor`, `ts_var_historic` |
| Remaining candlestick patterns | The other classic patterns, added one at a time |

## 7. Recursive indicators and loop kernels

Some indicators cannot be written as one vectorized expression because each output depends on the
previous output through a branch (KAMA, Parabolic SAR, Supertrend, Heikin-Ashi open).

- They are implemented in Rust in `crates/vt-frame/src/kernels/` as plain functions over `&[f64]`
  slices: `kernel(slices..., params) -> Vec<f64>` (several outputs where needed).
- The public operator in `ta/*.rs` runs the kernel once per symbol segment of the panel, in sorted
  order, and returns a column aligned with the panel as a `Series`.
- NumPy is not used anywhere ([D-08](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- A kernel must be deterministic (transcendental functions from `libm`) and must read only indices
  `<= i` when producing output `i`.
- Each kernel has a slow, obviously-correct reference implementation in the Rust tests and is
  compared against it on random data (`proptest`); every operator also passes the six test rules of
  section 9.

### 7.1 Implementation: the Polars expression engine

Everything that is not recursive is **one Polars expression**, never a loop over bars
(`crates/vt-frame/src/indicators/`, one module per family of this spec):

| Need | Polars kernel used |
|---|---|
| Rolling sum, mean, min, max, variance, standard deviation, median, quantile, rank, skew, kurtosis, correlation, covariance | `rolling_*`, `rolling_corr`, `rolling_cov` |
| EMA, Wilder smoothing, EW variance | `ewm_mean`, `ewm_var`, `ewm_std` with `adjust = false`, `ignore_nulls = true` |
| Lags, differences, returns | `shift`, `diff` arithmetic |
| Cumulative indicators (OBV, A/D, PVT, anchored VWAP) | `cum_sum` (the anchored one restarts with a carried-forward base) |
| Weighted averages (WMA, HMA, ALMA, regression slope) | a sum of shifted copies with fixed weights (`wsum`); Polars' own `weights` option panics on inputs with nulls |
| Bars since the window extreme (`ts_argmax`, `ts_argmin`, Aroon) | `rolling_max`/`rolling_min` over growing windows, compared with the full-window extreme |
| Candlestick patterns | boolean conditions over shifted candles and shifted rolling averages of body and range |
| Cross-sectional operators | `.over(datetime)` windows (`rank`, `mean`, `std`, `quantile`, ...) |

Rules of the engine:

- **Panel mode.** The `ta` layer evaluates a whole panel with a single Polars call and `.over(symbol)`,
  so no window crosses from one symbol into the next and a panel of 500 symbols costs one plan, not 500
  (`indicators::with_segments`, `Series::pl_over`, `Series::pl_over_groups`).
- **Only these are loops**, because each output depends on the previous output through a branch, or
  because Polars has no rolling kernel for them: `ts_kama`, `ts_supertrend`, `ts_psar`,
  `tf_heikin_ashi`, `ts_latch` and `ts_spearman`. They run once per symbol segment in `kernels/` with a
  slow reference test, as section 7 requires.
- **Transcendental functions** (`ln`, `sqrt`, `log10`, `exp`) are applied through `libm`
  (`indicators::map_f64`), not through the Polars/`std` versions.
- **Sliding sums are not bit-identical to a fresh sum.** Polars adds the new bar and subtracts the old one, so
  `ts_sum`/`ts_mean`/`ts_std` can differ from a recomputation by floating-point rounding (about `1e-15`
  relative). Runs are still deterministic and the prefix property holds exactly; tests compare with a
  relative tolerance of `1e-12`.
- **EMA family seed.** Section 3.2 is implemented literally: seeded with the first non-null value, null for
  the first `span - 1` observations. It differs from TA-Lib (SMA seed) only inside the warm-up window;
  rule 5 of section 9 skips `10 x span` bars for that reason.

Deviations of the earlier loop kernels that this implementation corrected:

| Operator | Earlier behaviour | Now |
|---|---|---|
| `ts_keltner` | Ignored `atr_period`; used an SMA of the true range with `span` | EMA(`span`) of the close plus or minus `mult` x Wilder ATR(`atr_period`), as section 4.1 says |
| `ts_beta` | Beta of the *returns* of both inputs (TA-Lib) | `cov(x, b) / var(b)` of the inputs, as section 4.5 says; pass returns for a market beta |
| `ts_macd` | MACD line withheld until the signal line was valid | MACD line valid from bar `slow - 1`; signal and histogram unchanged |
| `ts_tsi`, `ts_mass_index`, `ts_amihud`, `ts_eom`, `ts_force_index` | All-null output (a leading `NaN` poisoned a running-sum SMA) | Correct values |
| `tf_scale` | Whole-column minimum and maximum (look-ahead, Spec 06 section 5) | Expanding minimum and maximum |
| `cdl_3whitesoldiers` | `near`/`far` averages updated inconsistently | Consistent windows |

## 8. Custom operators: `@register_ta`

```python
from vector_trading import Series, register_ta, ta

@register_ta("ts_iqr")
def ts_iqr(x: Series, window: int = 30) -> Series:
    return x.rolling(window).quantile(0.75) - x.rolling(window).quantile(0.25)

iqr = ta.ts_iqr(df['close'], window=30)
```

| Rule | Detail |
|---|---|
| Name | Must start with `ts_`, `cs_`, `tf_` or `cdl_`. |
| Collision | Registering a name that already exists (built-in or custom) raises `ConfigError`. Built-ins cannot be replaced. |
| Body | Uses only `Series` methods and other `ta` functions. It therefore inherits correct grouping. |
| Scope | Registered for the process. Test fixtures clear custom registrations between tests. |

## 9. Testing rules for operators

Every operator needs all of these (details in [Spec 20](20_TESTING_AND_QUALITY.md)):

1. **Hand-computed case**: a short input where the expected output is written in the test.
2. **Panel isolation**: on a two-symbol panel, the result for symbol A equals the result when A is
   computed alone.
3. **Prefix property**: output at row *t* is unchanged when rows after *t* are removed.
4. **Null handling**: a `null` in the input produces the documented result and never an exception.
5. **Reference comparison** (where a reference exists): match TA-Lib on a 3,000-bar fixture after
   skipping `10 x longest span` bars, with relative tolerance `1e-6`. Spans count bars of an
   exponential average: a Wilder period `p` is the span `2p - 1`, and for a chain of averages
   (DEMA, TEMA, T3, TRIX, the MACD signal, ADX) the longest span is the sum of the spans of its
   stages. Where the TA-Lib value is at zero, within `1e-12` times the largest absolute value of
   that output on the fixture, the operator must be within that same absolute bound instead;
   every other value keeps the relative tolerance. TA-Lib is a development dependency only. The
   reference values are stored in `tests/golden/ta/`, so CI does not need TA-Lib installed.
6. **Metadata check**: the declared `memory` class matches behaviour (a `finite` operator with
   window *N* gives identical output on the last *N* bars as on full history).

## 10. Acceptance checklist

- [ ] All tier-1 functions exist with the signatures in section 4 and pass the six test rules.
- [ ] `ta.__all__` is built automatically from the Rust operator tables (section 3); no hand-maintained list.
- [ ] `vth ta list --json` returns name, kind, memory, tier, parameters and outputs for every operator.
- [ ] `@register_ta` rejects a duplicate name and a name without a valid prefix.
- [ ] No operator hard-codes 252 or any other annualization factor.
- [ ] Nothing imports NumPy; every recursive kernel is a Rust function with a reference-implementation test.

## 11. Tasks

`TA-01` to `TA-16` on the [task board](23_TASK_BOARD.md). Each module file is a separate task so
several developers can work on indicators at the same time.
