//! Time-series statistics operators.

use crate::kernels::stats;
use crate::series::Series;
use vt_core::error::VtResult;

use super::{map_segments_1, map_segments_1_out3, map_segments_2};

pub fn ts_sum(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_sum", |s| stats::sum(s, window))
}

pub fn ts_std(x: &Series, window: usize, ddof: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_std", |s| stats::std(s, window, ddof))
}

pub fn ts_var(x: &Series, window: usize, ddof: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_var", |s| stats::var(s, window, ddof))
}

pub fn ts_min(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_min", |s| stats::min(s, window))
}

pub fn ts_max(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_max", |s| stats::max(s, window))
}

pub fn ts_median(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_median", |s| stats::median(s, window))
}

pub fn ts_argmax(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_argmax", |s| stats::argmax(s, window))
}

pub fn ts_argmin(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_argmin", |s| stats::argmin(s, window))
}

pub fn ts_quantile(x: &Series, window: usize, q: f64) -> VtResult<Series> {
    map_segments_1(x, "ts_quantile", |s| stats::quantile(s, window, q))
}

pub fn ts_rank(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_rank", |s| stats::rank(s, window))
}

pub fn ts_zscore(x: &Series, window: usize, ddof: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_zscore", |s| stats::zscore(s, window, ddof))
}

pub fn ts_skew(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_skew", |s| stats::skew(s, window))
}

pub fn ts_kurtosis(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_kurtosis", |s| stats::kurtosis(s, window))
}

pub fn ts_corr(x: &Series, y: &Series, window: usize) -> VtResult<Series> {
    map_segments_2(x, y, "ts_corr", |s1, s2| stats::corr(s1, s2, window))
}

pub fn ts_cov(x: &Series, y: &Series, window: usize, ddof: usize) -> VtResult<Series> {
    map_segments_2(x, y, "ts_cov", |s1, s2| stats::cov(s1, s2, window, ddof))
}

pub fn ts_beta(x: &Series, benchmark: &Series, window: usize) -> VtResult<Series> {
    map_segments_2(x, benchmark, "ts_beta", |s1, s2| {
        stats::beta(s1, s2, window)
    })
}

pub fn ts_decay_linear(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_decay_linear", |s| stats::decay_linear(s, window))
}

pub fn ts_delay(x: &Series, periods: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_delay", |s| stats::delay(s, periods))
}

pub fn ts_delta(x: &Series, periods: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_delta", |s| stats::delta(s, periods))
}

pub fn ts_spearman(x: &Series, y: &Series, window: usize) -> VtResult<Series> {
    map_segments_2(x, y, "ts_spearman", |s1, s2| {
        stats::spearman(s1, s2, window)
    })
}

pub fn ts_mad(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_mad", |s| stats::mad(s, window))
}

pub fn ts_sem(x: &Series, window: usize, ddof: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_sem", |s| stats::sem(s, window, ddof))
}

pub fn ts_winsorize(x: &Series, window: usize, lower: f64, upper: f64) -> VtResult<Series> {
    map_segments_1(x, "ts_winsorize", |s| {
        stats::winsorize(s, window, lower, upper)
    })
}

pub fn ts_linear_regression(x: &Series, window: usize) -> VtResult<(Series, Series, Series)> {
    map_segments_1_out3(x, "slope", "intercept", "r_squared", |s| {
        stats::linear_regression(s, window)
    })
}

pub fn ts_tsf(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ts_tsf", |s| stats::tsf(s, window))
}

pub fn ts_sharpe(x: &Series, window: usize, periods_per_year: f64, rf: f64) -> VtResult<Series> {
    map_segments_1(x, "ts_sharpe", |s| {
        stats::sharpe(s, window, periods_per_year, rf)
    })
}

pub fn ts_sortino(x: &Series, window: usize, periods_per_year: f64, rf: f64) -> VtResult<Series> {
    map_segments_1(x, "ts_sortino", |s| {
        stats::sortino(s, window, periods_per_year, rf)
    })
}
