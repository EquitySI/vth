//! Trend and moving average operators (Spec 05, sections 4.1 and 5).

use super::{
    map_panel, map_segments_1, map_segments_2, map_segments_3_out2, map_segments_3_out3, take,
};
use crate::kernels::trend;
use crate::series::Series;
use vt_core::error::VtResult;

/// Simple Moving Average.
pub fn ts_sma(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "sma", |s| trend::sma(s, window))
}

/// Exponential Moving Average (matches TA-Lib EMA).
pub fn ts_ema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "ema", |s| trend::ema(s, span))
}

/// Weighted Moving Average.
pub fn ts_wma(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "wma", |s| trend::wma(s, window))
}

/// Double Exponential Moving Average (matches TA-Lib DEMA).
pub fn ts_dema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "dema", |s| trend::dema(s, span))
}

/// Triple Exponential Moving Average (matches TA-Lib TEMA).
pub fn ts_tema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "tema", |s| trend::tema(s, span))
}

/// Triangular Moving Average (matches TA-Lib TRIMA).
pub fn ts_trima(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "trima", |s| trend::trima(s, window))
}

/// Hull Moving Average.
pub fn ts_hma(x: &Series, window: usize) -> VtResult<Series> {
    map_segments_1(x, "hma", |s| trend::hma(s, window))
}

/// Zero-Lag Exponential Moving Average.
pub fn ts_zlema(x: &Series, span: usize) -> VtResult<Series> {
    map_segments_1(x, "zlema", |s| trend::zlema(s, span))
}

/// Tillson T3 Moving Average (matches TA-Lib T3).
pub fn ts_t3(x: &Series, span: usize, vfactor: f64) -> VtResult<Series> {
    map_segments_1(x, "t3", |s| trend::t3(s, span, vfactor))
}

/// Arnaud Legoux Moving Average (ALMA).
pub fn ts_alma(x: &Series, window: usize, offset: f64, sigma: f64) -> VtResult<Series> {
    map_segments_1(x, "alma", |s| trend::alma(s, window, offset, sigma))
}

/// Kaufman Adaptive Moving Average (matches TA-Lib KAMA).
pub fn ts_kama(x: &Series, period: usize, fast_span: usize, slow_span: usize) -> VtResult<Series> {
    map_segments_1(x, "kama", |s| trend::kama(s, period, fast_span, slow_span))
}

/// Bollinger Bands: (upper, mid, lower, pct_b, bandwidth).
pub fn ts_bollinger(
    x: &Series,
    window: usize,
    k: f64,
    ddof: usize,
) -> VtResult<(Series, Series, Series, Series, Series)> {
    let mut out = map_panel(
        &[x],
        &["upper", "mid", "lower", "pct_b", "bandwidth"],
        |r| {
            let (u, m, l, pb, bw) = trend::bollinger(&r[0], window, k, ddof);
            vec![u, m, l, pb, bw]
        },
    )?
    .into_iter();
    Ok((
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
    ))
}

/// Donchian Channels: (upper, mid, lower).
pub fn ts_donchian(
    high: &Series,
    low: &Series,
    window: usize,
) -> VtResult<(Series, Series, Series)> {
    let mut out = map_panel(&[high, low], &["upper", "mid", "lower"], |r| {
        let (u, m, l) = trend::donchian(&r[0], &r[1], window);
        vec![u, m, l]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?, take(&mut out)?))
}

/// Keltner Channels: (upper, mid, lower). An EMA of the close over `span` bars plus or minus
/// `mult` times the Wilder ATR over `atr_period` bars.
pub fn ts_keltner(
    high: &Series,
    low: &Series,
    close: &Series,
    span: usize,
    atr_period: usize,
    mult: f64,
) -> VtResult<(Series, Series, Series)> {
    map_segments_3_out3(high, low, close, "upper", "mid", "lower", |h, l, c| {
        trend::keltner(h, l, c, span, atr_period, mult)
    })
}

/// Supertrend: (supertrend, direction).
pub fn ts_supertrend(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
    multiplier: f64,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "supertrend", "direction", |h, l, c| {
        trend::supertrend(h, l, c, period, multiplier)
    })
}

/// Parabolic SAR (matches TA-Lib SAR).
pub fn ts_psar(high: &Series, low: &Series, af_step: f64, af_max: f64) -> VtResult<Series> {
    map_segments_2(high, low, "psar", |h, l| trend::psar(h, l, af_step, af_max))
}

/// Ichimoku Kinko Hyo: (tenkan, kijun, senkou_span_a, senkou_span_b).
pub fn ts_ichimoku(
    high: &Series,
    low: &Series,
    tenkan: usize,
    kijun: usize,
    senkou_b: usize,
) -> VtResult<(Series, Series, Series, Series)> {
    let mut out = map_panel(
        &[high, low],
        &["tenkan", "kijun", "senkou_span_a", "senkou_span_b"],
        |r| {
            let (t, k, a, b) = trend::ichimoku(&r[0], &r[1], tenkan, kijun, senkou_b);
            vec![t, k, a, b]
        },
    )?
    .into_iter();
    Ok((
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
        take(&mut out)?,
    ))
}

/// ATR Bands: (upper, mid, lower).
pub fn ts_atr_bands(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
    mult: f64,
) -> VtResult<(Series, Series, Series)> {
    map_segments_3_out3(high, low, close, "upper", "mid", "lower", |h, l, c| {
        trend::atr_bands(h, l, c, period, mult)
    })
}

/// Chande Kroll Stop: (long_stop, short_stop).
pub fn ts_chande_kroll_stop(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
    mult: f64,
    stop_period: usize,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "long_stop", "short_stop", |h, l, c| {
        trend::chande_kroll_stop(h, l, c, period, mult, stop_period)
    })
}
