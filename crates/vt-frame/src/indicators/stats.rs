//! Rolling statistics (Spec 05, section 4.5 and 5), as Polars expressions.
//!
//! Window statistics use the native Polars rolling kernels (`rolling_sum`, `rolling_var`,
//! `rolling_median`, `rolling_quantile`, `rolling_rank`, `rolling_skew`, `rolling_kurtosis`,
//! `rolling_corr`, `rolling_cov`). The two statistics without a native kernel, the median
//! absolute deviation is a Polars `rolling_map`, and the rolling Spearman correlation is a loop
//! kernel.

use polars::polars_compute::rolling::{RollingQuantileParams, RollingRankMethod};
use polars::prelude::*;

use super::{
    accumulating, bars_since_max, bars_since_min, div_or, eval, eval1, f, max2, min2, null, opts,
    rmax, rmin, rstd, rsum, rvar, shift, sma, sqrt, windowed, wma,
};

/// Splits an evaluated output list into a fixed-size tuple of vectors.
macro_rules! outputs {
    ($out:expr, $($i:ident),+) => {{
        let mut it = $out.into_iter();
        ($({ let $i = it.next().unwrap_or_default(); $i }),+)
    }};
}

/// Rolling sum.
pub fn sum(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| rsum(c[0].clone(), window))
}

/// Rolling variance with `ddof` degrees of freedom.
pub fn var(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    eval1(&[data], |c| rvar(c[0].clone(), window, ddof))
}

/// Rolling standard deviation with `ddof` degrees of freedom.
pub fn std(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    eval1(&[data], |c| rstd(c[0].clone(), window, ddof))
}

/// Rolling minimum.
pub fn min(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| rmin(c[0].clone(), window))
}

/// Rolling maximum.
pub fn max(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| rmax(c[0].clone(), window))
}

/// Rolling median.
pub fn median(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        windowed(c[0].clone().rolling_median(opts(window, window)), window)
    })
}

/// Bars since the window maximum (`0` = the current bar; the newest bar wins a tie).
pub fn argmax(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| bars_since_max(c[0].clone(), window))
}

/// Bars since the window minimum (`0` = the current bar; the newest bar wins a tie).
pub fn argmin(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| bars_since_min(c[0].clone(), window))
}

fn quantile_expr(x: Expr, window: usize, q: f64) -> Expr {
    let options = RollingOptionsFixedWindow {
        fn_params: Some(RollingFnParams::Quantile(RollingQuantileParams {
            prob: q,
            method: QuantileMethod::Linear,
        })),
        ..opts(window, window)
    };
    windowed(
        x.rolling_quantile(QuantileMethod::Linear, q, options),
        window,
    )
}

/// Rolling quantile with linear interpolation.
pub fn quantile(data: &[f64], window: usize, q: f64) -> Vec<f64> {
    eval1(&[data], |c| quantile_expr(c[0].clone(), window, q))
}

/// Percentile rank of the newest value in its window, `(rank - 1) / (count - 1)` in `[0, 1]`
/// with average ranks for ties.
pub fn rank(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let options = RollingOptionsFixedWindow {
            fn_params: Some(RollingFnParams::Rank {
                method: RollingRankMethod::Average,
                seed: None,
            }),
            ..opts(window, window)
        };
        let r = windowed(c[0].clone().rolling_rank(options), window).cast(DataType::Float64);
        if window > 1 {
            (r - f(1.0)) / f(window as f64 - 1.0)
        } else {
            when(c[0].clone().is_null()).then(null()).otherwise(f(0.5))
        }
    })
}

/// Rolling z-score of the newest value; `0` when the window has no dispersion.
pub fn zscore(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let sd = rstd(c[0].clone(), window, ddof);
        when(sd.clone().gt(f(1e-12)))
            .then((c[0].clone() - sma(c[0].clone(), window)) / sd.clone())
            .otherwise(when(sd.is_null()).then(null()).otherwise(f(0.0)))
    })
}

/// Rolling sample skewness (bias-corrected).
pub fn skew(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let options = RollingOptionsFixedWindow {
            fn_params: Some(RollingFnParams::Skew { bias: false }),
            ..opts(window, window)
        };
        accumulating(c[0].clone().rolling_skew(options))
    })
}

/// Rolling sample excess kurtosis (bias-corrected).
pub fn kurtosis(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let options = RollingOptionsFixedWindow {
            fn_params: Some(RollingFnParams::Kurtosis {
                fisher: true,
                bias: false,
            }),
            ..opts(window, window)
        };
        accumulating(c[0].clone().rolling_kurtosis(options))
    })
}

fn cov_opts(window: usize, ddof: usize) -> RollingCovOptions {
    RollingCovOptions {
        window_size: window.max(1) as IdxSize,
        min_periods: window.max(1) as IdxSize,
        ddof: ddof.min(255) as u8,
    }
}

/// Rolling Pearson correlation.
pub fn corr(x: &[f64], y: &[f64], window: usize) -> Vec<f64> {
    eval1(&[x, y], |c| {
        accumulating(rolling_corr(
            c[0].clone(),
            c[1].clone(),
            cov_opts(window, 1),
        ))
    })
}

/// Rolling covariance with `ddof` degrees of freedom.
pub fn cov(x: &[f64], y: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    eval1(&[x, y], |c| {
        accumulating(rolling_cov(
            c[0].clone(),
            c[1].clone(),
            cov_opts(window, ddof),
        ))
    })
}

/// Rolling beta: `cov(x, benchmark) / var(benchmark)` over the window (Spec 05, section 4.5).
/// Pass returns for the usual market beta.
pub fn beta(x: &[f64], benchmark: &[f64], window: usize) -> Vec<f64> {
    eval1(&[x, benchmark], |c| {
        let covariance = accumulating(rolling_cov(c[0].clone(), c[1].clone(), cov_opts(window, 1)));
        div_or(covariance, rvar(c[1].clone(), window, 1), 0.0)
    })
}

/// Linearly decaying weights: the same as the weighted moving average.
pub fn decay_linear(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| wma(c[0].clone(), window))
}

/// The value `period` bars ago.
pub fn delay(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| shift(c[0].clone(), period as i64))
}

/// The change since `period` bars ago.
pub fn delta(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        c[0].clone() - shift(c[0].clone(), period as i64)
    })
}

/// Rolling Spearman rank correlation.
///
/// Polars has no rolling kernel that ranks every bar of a window against a second series, so this
/// is the one statistic that stays a (documented) loop kernel, see
/// [`crate::kernels::stats::spearman`].
pub fn spearman(x: &[f64], y: &[f64], window: usize) -> Vec<f64> {
    crate::kernels::stats::spearman(x, y, window)
}

/// Rolling median absolute deviation: the median of `|x - median(x)|` over the window.
pub fn mad(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let median_of = |values: &Float64Chunked| values.median();
        let callback = PlanCallback::new(move |s: Series| -> PolarsResult<Series> {
            let values = s.f64()?;
            let out = if values.null_count() > 0 {
                None
            } else {
                median_of(values).and_then(|m| {
                    let dev: Float64Chunked = values.apply_values(|v| (v - m).abs());
                    dev.median()
                })
            };
            Ok(Series::new("mad".into(), [out]))
        });
        windowed(
            c[0].clone().rolling_map(callback, opts(window, window)),
            window,
        )
    })
}

/// Rolling standard error of the mean: `std / sqrt(window)`.
pub fn sem(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        rstd(c[0].clone(), window, ddof) / sqrt(f(window as f64))
    })
}

/// Clips the newest value to the rolling `lower` and `upper` quantiles of its window.
pub fn winsorize(data: &[f64], window: usize, lower: f64, upper: f64) -> Vec<f64> {
    eval1(&[data], |c| {
        let lo = quantile_expr(c[0].clone(), window, lower);
        let hi = quantile_expr(c[0].clone(), window, upper);
        max2(lo, min2(hi, c[0].clone()))
    })
}

/// Rolling least-squares line on `x = 0..window-1`: `(slope, intercept, r_squared)`. The weights
/// of the slope are fixed numbers, so the slope is one vectorized weighted sum.
pub fn linear_regression(data: &[f64], window: usize) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    if window < 2 {
        let n = data.len();
        return (vec![f64::NAN; n], vec![f64::NAN; n], vec![f64::NAN; n]);
    }
    outputs!(
        eval(&[data], |c| {
            let (slope, intercept, r2) = regression_exprs(c[0].clone(), window);
            vec![slope, intercept, r2]
        }),
        slope,
        intercept,
        r2
    )
}

fn regression_exprs(y: Expr, window: usize) -> (Expr, Expr, Expr) {
    let n = window as f64;
    let mean_x = (n - 1.0) / 2.0;
    let var_x: f64 = (0..window).map(|i| (i as f64 - mean_x).powi(2)).sum();
    let weights: Vec<f64> = (0..window).map(|i| (i as f64 - mean_x) / var_x).collect();
    let slope = super::wsum(y.clone(), &weights);
    let intercept = sma(y.clone(), window) - slope.clone() * f(mean_x);
    let var_y = rvar(y, window, 1) * f(n - 1.0);
    let r2 = when(var_y.clone().gt(f(1e-14)))
        .then(slope.clone() * slope.clone() * f(var_x) / var_y.clone())
        .otherwise(when(var_y.is_null()).then(null()).otherwise(f(0.0)));
    (slope, intercept, r2)
}

/// Time series forecast: the regression line extended one bar past the window.
pub fn tsf(data: &[f64], window: usize) -> Vec<f64> {
    if window < 2 {
        return vec![f64::NAN; data.len()];
    }
    eval1(&[data], |c| {
        let (slope, intercept, _) = regression_exprs(c[0].clone(), window);
        intercept + slope * f(window as f64)
    })
}

/// Excess return of each bar over the per-period risk-free rate.
fn excess_returns(close: Expr, periods_per_year: f64, rf: f64) -> Expr {
    let prev = shift(close.clone(), 1);
    let ret = when(prev.clone().eq(f(0.0)))
        .then(f(0.0))
        .otherwise((close - prev.clone()) / prev);
    ret - f(rf / periods_per_year)
}

/// Rolling annualized Sharpe ratio: `mean(excess) / std(excess) * sqrt(periods_per_year)`.
pub fn sharpe(close: &[f64], window: usize, periods_per_year: f64, rf: f64) -> Vec<f64> {
    if window < 2 {
        return vec![f64::NAN; close.len()];
    }
    eval1(&[close], |c| {
        let excess = excess_returns(c[0].clone(), periods_per_year, rf);
        let sd = rstd(excess.clone(), window, 1);
        when(sd.clone().gt(f(1e-14)))
            .then(sma(excess, window) / sd.clone() * f(libm::sqrt(periods_per_year)))
            .otherwise(when(sd.is_null()).then(null()).otherwise(f(0.0)))
    })
}

/// Rolling annualized Sortino ratio: `mean(excess) / downside deviation * sqrt(periods_per_year)`.
pub fn sortino(close: &[f64], window: usize, periods_per_year: f64, rf: f64) -> Vec<f64> {
    if window < 2 {
        return vec![f64::NAN; close.len()];
    }
    eval1(&[close], |c| {
        let excess = excess_returns(c[0].clone(), periods_per_year, rf);
        let down = min2(f(0.0), excess.clone());
        let dd = sqrt(sma(down.clone() * down, window));
        when(dd.clone().gt(f(1e-14)))
            .then(sma(excess, window) / dd.clone() * f(libm::sqrt(periods_per_year)))
            .otherwise(when(dd.is_null()).then(null()).otherwise(f(0.0)))
    })
}
