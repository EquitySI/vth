//! Transform operators.

use crate::kernels::tf;
use crate::series::Series;
use vt_core::error::VtResult;

use super::{map_segments_1, map_segments_2, map_segments_3, map_segments_4, map_segments_4_out4};

pub fn tf_returns(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "tf_returns", |s| tf::returns(s, period))
}

pub fn tf_log_returns(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "tf_log_returns", |s| tf::log_returns(s, period))
}

pub fn tf_typical_price(high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_3(high, low, close, "typical_price", tf::typical_price)
}

pub fn tf_median_price(high: &Series, low: &Series) -> VtResult<Series> {
    map_segments_2(high, low, "median_price", tf::median_price)
}

pub fn tf_weighted_close(high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_3(high, low, close, "weighted_close", tf::weighted_close)
}

pub fn tf_average_price(
    open_s: &Series,
    high_s: &Series,
    low_s: &Series,
    close_s: &Series,
) -> VtResult<Series> {
    map_segments_4(
        open_s,
        high_s,
        low_s,
        close_s,
        "average_price",
        tf::average_price,
    )
}

pub fn tf_log(s: &Series) -> VtResult<Series> {
    map_segments_1(s, "tf_log", tf::log)
}

pub fn tf_pct_change(s: &Series, periods: usize) -> VtResult<Series> {
    map_segments_1(s, "tf_pct_change", |x| tf::pct_change(x, periods))
}

pub fn tf_diff(s: &Series, periods: usize) -> VtResult<Series> {
    map_segments_1(s, "tf_diff", |x| tf::diff(x, periods))
}

pub fn tf_clip(s: &Series, lower: Option<f64>, upper: Option<f64>) -> VtResult<Series> {
    let l = lower.unwrap_or(f64::NEG_INFINITY);
    let u = upper.unwrap_or(f64::INFINITY);
    map_segments_1(s, "tf_clip", |x| tf::clip(x, l, u))
}

pub fn tf_scale(s: &Series, min_val: f64, max_val: f64) -> VtResult<Series> {
    map_segments_1(s, "tf_scale", |x| tf::scale(x, min_val, max_val))
}

pub fn tf_heikin_ashi(
    open_s: &Series,
    high_s: &Series,
    low_s: &Series,
    close_s: &Series,
) -> VtResult<(Series, Series, Series, Series)> {
    map_segments_4_out4(
        open_s,
        high_s,
        low_s,
        close_s,
        "ha_open",
        "ha_high",
        "ha_low",
        "ha_close",
        tf::heikin_ashi,
    )
}
