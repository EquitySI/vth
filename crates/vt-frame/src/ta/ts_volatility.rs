//! Volatility indicator operators (Spec 05, sections 4.3 and 5).

use super::{map_segments_1, map_segments_2, map_segments_3, map_segments_4};
use crate::kernels::volatility;
use crate::series::Series;
use vt_core::error::VtResult;

/// True Range (matches TA-Lib TRANGE).
pub fn ts_trange(high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_3(high, low, close, "trange", volatility::trange)
}

/// Average True Range (matches TA-Lib ATR).
pub fn ts_atr(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "atr", |h, l, c| {
        volatility::atr(h, l, c, period)
    })
}

/// Normalized Average True Range (matches TA-Lib NATR).
pub fn ts_natr(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "natr", |h, l, c| {
        volatility::natr(h, l, c, period)
    })
}

/// Realized Volatility: annualized standard deviation of log returns.
pub fn ts_realized_vol(x: &Series, window: usize, periods_per_year: f64) -> VtResult<Series> {
    map_segments_1(x, "realized_vol", |s| {
        volatility::realized_vol(s, window, periods_per_year)
    })
}

/// Parkinson volatility.
pub fn ts_parkinson(
    high: &Series,
    low: &Series,
    window: usize,
    periods_per_year: f64,
) -> VtResult<Series> {
    map_segments_2(high, low, "parkinson", |h, l| {
        volatility::parkinson(h, l, window, periods_per_year)
    })
}

/// Garman-Klass volatility.
pub fn ts_garman_klass(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
    window: usize,
    periods_per_year: f64,
) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "garman_klass", |o, h, l, c| {
        volatility::garman_klass(o, h, l, c, window, periods_per_year)
    })
}

/// Rogers-Satchell volatility.
pub fn ts_rogers_satchell(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
    window: usize,
    periods_per_year: f64,
) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "rogers_satchell", |o, h, l, c| {
        volatility::rogers_satchell(o, h, l, c, window, periods_per_year)
    })
}

/// Yang-Zhang volatility.
pub fn ts_yang_zhang(
    open: &Series,
    high: &Series,
    low: &Series,
    close: &Series,
    window: usize,
    periods_per_year: f64,
) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "yang_zhang", |o, h, l, c| {
        volatility::yang_zhang(o, h, l, c, window, periods_per_year)
    })
}

/// Chaikin Volatility.
pub fn ts_chaikin_vol(
    high: &Series,
    low: &Series,
    window: usize,
    change_window: usize,
) -> VtResult<Series> {
    map_segments_2(high, low, "chaikin_vol", |h, l| {
        volatility::chaikin_vol(h, l, window, change_window)
    })
}

/// Ulcer Index.
pub fn ts_ulcer_index(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "ulcer_index", |s| volatility::ulcer_index(s, window))
}

/// Mass Index.
pub fn ts_mass_index(high: &Series, low: &Series, fast: usize, slow: usize) -> VtResult<Series> {
    map_segments_2(high, low, "mass_index", |h, l| {
        volatility::mass_index(h, l, fast, slow)
    })
}
