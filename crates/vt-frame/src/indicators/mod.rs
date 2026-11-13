//! Indicator math on the Polars expression engine (Spec 05, sections 3 and 7).
//!
//! Every non-recursive indicator is **one Polars expression** built from native kernels
//! (`rolling_mean`, `rolling_sum`, `ewm_mean`, `shift`, `diff`, `cum_sum`, ...). There is no
//! element loop in this module: a window statistic is computed by Polars, never by a `for` over
//! bars. Only genuinely recursive indicators (KAMA, Parabolic SAR, SuperTrend, Heikin-Ashi,
//! `ts_latch`) are loops, and they live in [`crate::kernels`] (Spec 05, section 7).
//!
//! The functions here take and return plain slices (`NaN` is "missing" on both sides) for **one
//! symbol segment**; [`crate::ta`] runs them once per segment of the panel. The expression
//! builders ([`sma`], [`ema`], [`wilder`], ...) are public so that operators compose them.
//!
//! Definitions that must be the same everywhere (Spec 05, section 3.2):
//!
//! * EMA: `alpha = 2 / (span + 1)`, `adjust = false`, seeded with the first non-null value,
//!   `null` for the first `span - 1` observations.
//! * Wilder smoothing: EMA with `alpha = 1 / period`.
//! * Sample standard deviation and variance (`ddof = 1`) unless the classic definition says
//!   otherwise (Bollinger uses `ddof = 0`).
//! * True range: `max(high - low, |high - prev_close|, |low - prev_close|)`; `high - low` on the
//!   first bar.

pub mod cdl;
pub mod momentum;
pub mod stats;
pub mod tf;
pub mod trend;
pub mod volatility;
pub mod volume;

use std::ops::Index;

use polars::prelude::*;

/// A fixed set of columns addressed by position without any panicking index: reading past the
/// end returns the `fallback` instead of failing (Spec 25, section 5.2 denies indexing that can
/// panic). The expression builders receive their inputs as `Cols<Expr>`, so `c[0]` is the first
/// input column.
#[derive(Debug, Clone)]
pub struct Cols<T> {
    items: Vec<T>,
    fallback: T,
}

impl<T> Cols<T> {
    /// Wraps `items`; `fallback` is what an out-of-range position reads.
    pub fn new(items: Vec<T>, fallback: T) -> Cols<T> {
        Cols { items, fallback }
    }

    /// Number of columns.
    pub fn len(&self) -> usize {
        self.items.len()
    }

    /// True when there are no columns.
    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }
}

impl<T> Index<usize> for Cols<T> {
    type Output = T;

    fn index(&self, i: usize) -> &T {
        self.items.get(i).unwrap_or(&self.fallback)
    }
}

/// Name of input column `i` in the evaluation frame.
fn col_name(i: usize) -> String {
    format!("c{i}")
}

/// Name of the segment-id column that panel mode adds to the frame.
const SEG: &str = "__seg";

thread_local! {
    /// Lengths of the symbol segments of the panel being evaluated, if any.
    static SEGMENTS: std::cell::RefCell<Option<Vec<usize>>> = const { std::cell::RefCell::new(None) };
}

thread_local! {
    /// True while expression builders run for a panel: `ewm` and cumulative primitives wrap
    /// themselves in `.over(segment)`.
    static PANEL: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
    /// Window primitives registered by the expression builders, in dependency order.
    static STAGES: std::cell::RefCell<Vec<(String, Expr)>> = const { std::cell::RefCell::new(Vec::new()) };
}

/// Registers `e` as a **stage**: [`eval`] computes it once, as a column, before the outputs,
/// and the builder carries on with a cheap reference to that column.
///
/// Every window primitive (shift, rolling, ewm, cumulative) is a stage. An expression is a tree
/// that is copied when it is used twice (`x.clone()`); without stages a primitive used by many
/// terms would be computed many times and Polars would spend its time optimizing the copies.
fn stage(e: Expr) -> Expr {
    STAGES.with(|st| {
        let mut stages = st.borrow_mut();
        let name = format!("__s{}", stages.len());
        stages.push((name.clone(), e));
        col(name)
    })
}

/// Confines a primitive that carries state across rows (`ewm`, cumulative sums) to the symbol
/// segments when building for a panel; the identity otherwise.
fn over_segments(e: Expr) -> Expr {
    if PANEL.with(|p| p.get()) {
        match e.clone().over([col(SEG)]) {
            Ok(windowed) => windowed,
            Err(_) => e,
        }
    } else {
        e
    }
}

/// A fixed-window primitive that **accumulates** (sliding sums and moments: mean, sum, variance,
/// skew, kurtosis, correlation, covariance): evaluated per symbol with `.over(segment)`.
/// Sliding windows carry rounding state from the rows before them, so running them over a
/// column that also holds another symbol would let a large-valued symbol degrade the precision
/// of a small-valued neighbour.
pub fn accumulating(e: Expr) -> Expr {
    stage(over_segments(e))
}

/// A fixed-window primitive computed over the whole column, valid only from the
/// `window`-th row of each symbol. Use it for exact order statistics (minimum, maximum, median,
/// quantile, rank), which do not accumulate rounding state. Rows nearer the start of the symbol would mix in the previous
/// symbol, so they are null (the default `min_periods = window` is null there anyway).
pub fn windowed(e: Expr, window: usize) -> Expr {
    stage(
        when(row_index().gt_eq(lit(window.max(1) as i64 - 1)))
            .then(e)
            .otherwise(lit(NULL).cast(DataType::Float64)),
    )
}

/// Runs `f` in **panel mode**: every [`eval`] inside it treats its input columns as the rows of
/// a whole panel made of consecutive symbol segments of the given `lengths`, and evaluates each
/// output expression once with `.over(segment)`. Window functions then never cross a symbol
/// boundary, and the whole panel costs one Polars call instead of one per symbol.
///
/// The segmentation is scoped to the closure on the calling thread and restored afterwards.
/// Inputs whose length differs from the sum of `lengths` are evaluated as one segment.
pub fn with_segments<R>(lengths: Vec<usize>, f: impl FnOnce() -> R) -> R {
    let previous = SEGMENTS.with(|s| s.replace(Some(lengths)));
    let out = f();
    SEGMENTS.with(|s| *s.borrow_mut() = previous);
    out
}

/// Lengths of the segments of an `n`-row input in the current mode: the panel's symbol segments
/// inside [`with_segments`] (when they add up to `n`), otherwise one segment of `n` rows. Loop
/// kernels use it to run once per symbol (Spec 05, section 7).
pub fn current_segments(n: usize) -> Vec<usize> {
    SEGMENTS
        .with(|s| s.borrow().clone())
        .filter(|lengths| lengths.iter().sum::<usize>() == n)
        .unwrap_or_else(|| vec![n])
}

/// Evaluates expression outputs over one segment of data (or, in panel mode, over a panel).
///
/// `inputs` are the columns (`NaN` or infinity means missing). `build` receives one [`Expr`] per
/// input (named `c0`, `c1`, ...) and returns the output expressions. The result has one
/// `Vec<f64>` per output, `NaN` where the output is null, `NaN` or infinite. If the engine fails
/// (a bug in an expression, never a data problem) every output is all-`NaN`; the unit tests of
/// each indicator catch such a bug.
pub fn eval<F>(inputs: &[&[f64]], build: F) -> Vec<Vec<f64>>
where
    F: FnOnce(&Cols<Expr>) -> Vec<Expr>,
{
    let n = inputs.first().map_or(0, |c| c.len());
    let segments = SEGMENTS
        .with(|s| s.borrow().clone())
        .filter(|lengths| lengths.iter().sum::<usize>() == n);
    PANEL.with(|p| p.set(segments.is_some()));
    STAGES.with(|st| st.borrow_mut().clear());
    let exprs = build(&input_exprs(inputs.len()));
    PANEL.with(|p| p.set(false));
    let stages = STAGES.with(|st| std::mem::take(&mut *st.borrow_mut()));
    let fail = |count: usize| vec![vec![f64::NAN; n]; count];
    if n == 0 {
        return fail(exprs.len());
    }
    let mut columns: Vec<Column> = inputs
        .iter()
        .enumerate()
        .map(|(i, values)| {
            let ca: Float64Chunked = values
                .iter()
                .map(|v| if v.is_finite() { Some(*v) } else { None })
                .collect_ca(col_name(i).into());
            ca.into_column()
        })
        .collect();
    let (rows, groups): (Vec<i64>, Vec<i64>) = match &segments {
        Some(lengths) => lengths
            .iter()
            .enumerate()
            .flat_map(|(g, len)| (0..*len as i64).map(move |r| (r, g as i64)))
            .unzip(),
        None => ((0..n as i64).collect(), vec![0; n]),
    };
    let rows: Int64Chunked = rows.into_iter().collect_ca(ROW.into());
    columns.push(rows.into_column());
    let count = exprs.len();
    let selected: Vec<Expr> = exprs
        .into_iter()
        .enumerate()
        .map(|(k, e)| finish(e, k))
        .collect();
    if segments.is_some() {
        let groups: Int64Chunked = groups.into_iter().collect_ca(SEG.into());
        columns.push(groups.into_column());
    }
    let mut frame = match DataFrame::new(n, columns) {
        Ok(frame) => frame,
        Err(_) => return fail(count),
    };
    for (name, e) in stages {
        frame = match frame.lazy().with_columns([e.alias(name)]).collect() {
            Ok(next) => next,
            Err(_) => return fail(count),
        };
    }
    let out = match frame.lazy().select(selected).collect() {
        Ok(out) => out,
        Err(_) => return fail(count),
    };
    (0..count)
        .map(|k| {
            out.columns()
                .get(k)
                .and_then(|c| c.f64().ok())
                .map(|ca| {
                    ca.iter()
                        .map(|v| v.filter(|x| x.is_finite()).unwrap_or(f64::NAN))
                        .collect()
                })
                .unwrap_or_else(|| vec![f64::NAN; n])
        })
        .collect()
}

/// Name of the row-number column (`0, 1, 2, ...`) that [`eval`] adds to every frame.
const ROW: &str = "__row";

/// The zero-based row number within the segment being evaluated.
pub fn row_index() -> Expr {
    col(ROW)
}

/// One column expression per input.
fn input_exprs(count: usize) -> Cols<Expr> {
    Cols::new((0..count).map(|i| col(col_name(i))).collect(), null())
}

/// Casts to `Float64` and aliases the result `out<k>`; the "finish" step of Spec 04 (NaN and
/// infinity become null) happens when the output is read back.
fn finish(e: Expr, k: usize) -> Expr {
    e.cast(DataType::Float64).alias(format!("out{k}"))
}

/// Evaluates a single output.
pub fn eval1<F>(inputs: &[&[f64]], build: F) -> Vec<f64>
where
    F: FnOnce(&Cols<Expr>) -> Expr,
{
    let n = inputs.first().map_or(0, |c| c.len());
    eval(inputs, |c| vec![build(c)])
        .into_iter()
        .next()
        .unwrap_or_else(|| vec![f64::NAN; n])
}

// ---------------------------------------------------------------------------------------------
// Expression builders. Everything below is a pure `Expr -> Expr` function.
// ---------------------------------------------------------------------------------------------

/// Fixed rolling window options: `window` bars, `min_periods` non-null values required.
pub fn opts(window: usize, min_periods: usize) -> RollingOptionsFixedWindow {
    RollingOptionsFixedWindow {
        window_size: window.max(1),
        min_periods: min_periods.clamp(1, window.max(1)),
        ..Default::default()
    }
}

fn opts_ddof(window: usize, ddof: u8) -> RollingOptionsFixedWindow {
    RollingOptionsFixedWindow {
        fn_params: Some(RollingFnParams::Var(RollingVarParams { ddof })),
        ..opts(window, window)
    }
}

/// Simple moving average over `window` bars; null until the window is full.
pub fn sma(x: Expr, window: usize) -> Expr {
    accumulating(x.rolling_mean(opts(window, window)))
}

/// Rolling sum over `window` bars; null until the window is full.
pub fn rsum(x: Expr, window: usize) -> Expr {
    accumulating(x.rolling_sum(opts(window, window)))
}

/// Rolling minimum over `window` bars.
pub fn rmin(x: Expr, window: usize) -> Expr {
    windowed(x.rolling_min(opts(window, window)), window)
}

/// Rolling maximum over `window` bars.
pub fn rmax(x: Expr, window: usize) -> Expr {
    windowed(x.rolling_max(opts(window, window)), window)
}

/// Rolling variance with `ddof` degrees of freedom.
pub fn rvar(x: Expr, window: usize, ddof: usize) -> Expr {
    accumulating(x.rolling_var(opts_ddof(window, ddof.min(255) as u8)))
}

/// Rolling standard deviation with `ddof` degrees of freedom.
pub fn rstd(x: Expr, window: usize, ddof: usize) -> Expr {
    accumulating(x.rolling_std(opts_ddof(window, ddof.min(255) as u8)))
}

/// Value `periods` bars ago (positive) or ahead (negative); null at the edge.
pub fn shift(x: Expr, periods: i64) -> Expr {
    let k = periods.max(0);
    stage(
        when(row_index().gt_eq(lit(k)))
            .then(x.shift(lit(k)))
            .otherwise(lit(NULL).cast(DataType::Float64)),
    )
}

/// `x[t] - x[t - periods]`.
pub fn diff(x: Expr, periods: usize) -> Expr {
    x.clone() - shift(x, periods as i64)
}

/// Exponential moving average with smoothing factor `alpha`: seeded with the first non-null
/// value, null until `min_periods` observations have been seen, null wherever the input is null
/// (the filter state is unchanged there).
pub fn ewm(x: Expr, alpha: f64, min_periods: usize) -> Expr {
    let smoothed = stage(over_segments(x.clone().ewm_mean(EWMOptions {
        alpha,
        adjust: false,
        bias: false,
        min_periods: min_periods.max(1),
        ignore_nulls: true,
    })));
    when(x.is_null())
        .then(lit(NULL).cast(DataType::Float64))
        .otherwise(smoothed)
}

/// Exponential moving average over `span` bars (`alpha = 2 / (span + 1)`).
pub fn ema(x: Expr, span: usize) -> Expr {
    ewm(x, 2.0 / (span as f64 + 1.0), span)
}

/// Wilder smoothing over `period` bars (`alpha = 1 / period`).
pub fn wilder(x: Expr, period: usize) -> Expr {
    ewm(x, 1.0 / period.max(1) as f64, period)
}

/// Weighted rolling sum: `sum_j weights[j] * x[t - (n - 1 - j)]` for a window of `n = weights.len()`
/// bars, so `weights[n - 1]` multiplies the newest bar. It is a sum of shifted copies of `x`, one
/// vectorized Polars expression; null until the window is full and null if any bar of the window
/// is null. (Polars' own `weights` option panics on inputs that contain nulls, so it is not used.)
pub fn wsum(x: Expr, weights: &[f64]) -> Expr {
    let n = weights.len();
    weights
        .iter()
        .enumerate()
        .map(|(j, w)| lit(*w) * shift(x.clone(), (n - 1 - j) as i64))
        .reduce(|acc, term| acc + term)
        .unwrap_or_else(null)
}

/// Weighted moving average with linear weights `1..=window` (newest bar weighs most).
pub fn wma(x: Expr, window: usize) -> Expr {
    let weights: Vec<f64> = (1..=window.max(1)).map(|w| w as f64).collect();
    let denom: f64 = weights.iter().sum();
    wsum(x, &weights) / lit(denom)
}

/// Absolute value.
pub fn abs(x: Expr) -> Expr {
    x.abs()
}

/// Element-wise maximum of two expressions; null if either is null.
pub fn max2(a: Expr, b: Expr) -> Expr {
    when(a.clone().is_null().or(b.clone().is_null()))
        .then(null())
        .otherwise(when(a.clone().gt_eq(b.clone())).then(a).otherwise(b))
}

/// Element-wise minimum of two expressions; null if either is null.
pub fn min2(a: Expr, b: Expr) -> Expr {
    when(a.clone().is_null().or(b.clone().is_null()))
        .then(null())
        .otherwise(when(a.clone().lt_eq(b.clone())).then(a).otherwise(b))
}

/// True range: `max(h - l, |h - pc|, |l - pc|)`; `h - l` on the first bar.
pub fn true_range(high: Expr, low: Expr, close: Expr) -> Expr {
    let prev_close = shift(close, 1);
    let hl = high.clone() - low.clone();
    let hc = abs(high - prev_close.clone());
    let lc = abs(low - prev_close.clone());
    let wide = max2(hl.clone(), max2(hc, lc));
    when(prev_close.is_null()).then(hl).otherwise(wide)
}

/// Divides, giving null when the denominator is zero.
pub fn safe_div(num: Expr, den: Expr) -> Expr {
    when(den.clone().eq(lit(0.0)))
        .then(lit(NULL).cast(DataType::Float64))
        .otherwise(num / den)
}

/// A float literal.
pub fn f(v: f64) -> Expr {
    lit(v)
}

/// Null `Float64` literal.
pub fn null() -> Expr {
    lit(NULL).cast(DataType::Float64)
}

/// `num / den`, or `default` when the denominator is zero.
pub fn div_or(num: Expr, den: Expr, default: f64) -> Expr {
    when(den.clone().eq(lit(0.0)))
        .then(lit(default))
        .otherwise(num / den)
}

/// Number of bars since the window maximum (0 = the current bar); on a tie the newest bar wins.
///
/// Native Polars only: `rmax(x, j + 1) < rmax(x, window)` is true exactly for the lags `j`
/// before the newest maximum is reached, so their count is the answer.
pub fn bars_since_max(x: Expr, window: usize) -> Expr {
    let top = rmax(x.clone(), window);
    (1..window)
        .map(|j| rmax(x.clone(), j).lt(top.clone()).cast(DataType::Float64))
        .reduce(|a, b| a + b)
        .unwrap_or_else(|| f(0.0))
        + when(top.clone().is_null()).then(null()).otherwise(f(0.0))
}

/// Number of bars since the window minimum (0 = the current bar); on a tie the newest bar wins.
pub fn bars_since_min(x: Expr, window: usize) -> Expr {
    let bottom = rmin(x.clone(), window);
    (1..window)
        .map(|j| {
            rmin(x.clone(), j)
                .gt(bottom.clone())
                .cast(DataType::Float64)
        })
        .reduce(|a, b| a + b)
        .unwrap_or_else(|| f(0.0))
        + when(bottom.clone().is_null())
            .then(null())
            .otherwise(f(0.0))
}

/// Mean absolute deviation of each window around its own mean (the CCI denominator):
/// `sum_k |x[t - k] - mean_t| / window`, as a sum of vectorized shifted terms.
pub fn mean_abs_dev(x: Expr, window: usize) -> Expr {
    let mean = sma(x.clone(), window);
    (0..window)
        .map(|k| abs(shift(x.clone(), k as i64) - mean.clone()))
        .reduce(|a, b| a + b)
        .unwrap_or_else(null)
        / f(window as f64)
}

/// Highest value of the stochastic window mapped to `[0, 100]`: `100 * (x - low) / (high - low)`,
/// `0` when the range is zero.
pub fn stoch_pct(x: Expr, hh: Expr, ll: Expr) -> Expr {
    div_or(f(100.0) * (x - ll.clone()), hh - ll, 0.0)
}

/// Applies `op` to every value (a vectorized element-wise map; nulls stay null). Transcendental
/// functions go through here with the `libm` implementation so that results are identical on
/// every platform (Spec 25, section 5.2).
pub fn map_f64(x: Expr, op: fn(f64) -> f64) -> Expr {
    x.map(
        move |c: Column| {
            let series = c.as_materialized_series();
            let values = series.f64()?;
            Ok(values.apply_values(op).into_column())
        },
        |_schema: &Schema, field: &Field| Ok(Field::new(field.name().clone(), DataType::Float64)),
    )
}

/// Natural logarithm (`libm`).
pub fn ln(x: Expr) -> Expr {
    map_f64(x, libm::log)
}

/// Square root (`libm`).
pub fn sqrt(x: Expr) -> Expr {
    map_f64(x, libm::sqrt)
}

/// Base-10 logarithm (`libm`).
pub fn log10(x: Expr) -> Expr {
    map_f64(x, libm::log10)
}

/// `1.0` where `cond` is true, `0.0` where false, null where null.
pub fn indicator(cond: Expr) -> Expr {
    cond.cast(DataType::Float64)
}

/// Cumulative sum that restarts whenever `reset` (a `0/1` float column) is `1`: the running
/// total minus the running total at the last reset (carried forward), so it needs no nested
/// window and works in panel mode.
pub fn cum_sum_reset(x: Expr, reset: Expr) -> Expr {
    let running = cum_sum(x.clone());
    let base = stage(over_segments(
        when(reset.eq(lit(1.0)))
            .then(running.clone() - x)
            .otherwise(null())
            .fill_null_with_strategy(FillNullStrategy::Forward(None)),
    ))
    .fill_null(lit(0.0));
    running - base
}

/// Running sum within each symbol; nulls stay null and do not reset the sum.
pub fn cum_sum(x: Expr) -> Expr {
    stage(over_segments(x.cum_sum(false)))
}

/// Running minimum within each symbol.
pub fn cum_min(x: Expr) -> Expr {
    stage(over_segments(x.cum_min(false)))
}

/// Running maximum within each symbol.
pub fn cum_max(x: Expr) -> Expr {
    stage(over_segments(x.cum_max(false)))
}
