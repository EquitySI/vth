//! Trend and moving average operators (Spec 05, sections 4.1 and 5).

use super::{
    finish_slice, map_segments_1, map_segments_2, map_segments_3_out2, map_segments_3_out3,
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
    let vals = x.f64_values()?;
    let raw: Vec<f64> = vals.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let n = raw.len();
    let mut out_u = Vec::with_capacity(n);
    let mut out_m = Vec::with_capacity(n);
    let mut out_l = Vec::with_capacity(n);
    let mut out_pb = Vec::with_capacity(n);
    let mut out_bw = Vec::with_capacity(n);

    for range in x.parent().index.segments() {
        let seg = raw.get(range.clone()).unwrap_or(&[]);
        let (u, m, l, pb, bw) = trend::bollinger(seg, window, k, ddof);
        out_u.extend(finish_slice(&u));
        out_m.extend(finish_slice(&m));
        out_l.extend(finish_slice(&l));
        out_pb.extend(finish_slice(&pb));
        out_bw.extend(finish_slice(&bw));
    }
    let p = x.parent();
    Ok((
        Series::from_f64(p, "upper", out_u)?,
        Series::from_f64(p, "mid", out_m)?,
        Series::from_f64(p, "lower", out_l)?,
        Series::from_f64(p, "pct_b", out_pb)?,
        Series::from_f64(p, "bandwidth", out_bw)?,
    ))
}

/// Donchian Channels: (upper, mid, lower).
pub fn ts_donchian(
    high: &Series,
    low: &Series,
    window: usize,
) -> VtResult<(Series, Series, Series)> {
    high.check_parent(low)?;
    let vals_h = high.f64_values()?;
    let vals_l = low.f64_values()?;
    let raw_h: Vec<f64> = vals_h.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let raw_l: Vec<f64> = vals_l.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let n = raw_h.len();
    let mut out_u = Vec::with_capacity(n);
    let mut out_m = Vec::with_capacity(n);
    let mut out_l = Vec::with_capacity(n);

    for range in high.parent().index.segments() {
        let seg_h = raw_h.get(range.clone()).unwrap_or(&[]);
        let seg_l = raw_l.get(range.clone()).unwrap_or(&[]);
        let (u, m, l) = trend::donchian(seg_h, seg_l, window);
        out_u.extend(finish_slice(&u));
        out_m.extend(finish_slice(&m));
        out_l.extend(finish_slice(&l));
    }
    let p = high.parent();
    Ok((
        Series::from_f64(p, "upper", out_u)?,
        Series::from_f64(p, "mid", out_m)?,
        Series::from_f64(p, "lower", out_l)?,
    ))
}

/// Keltner Channels: (upper, mid, lower).
pub fn ts_keltner(
    high: &Series,
    low: &Series,
    close: &Series,
    window: usize,
    mult: f64,
) -> VtResult<(Series, Series, Series)> {
    map_segments_3_out3(high, low, close, "upper", "mid", "lower", |h, l, c| {
        trend::keltner(h, l, c, window, mult)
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
    high.check_parent(low)?;
    let vals_h = high.f64_values()?;
    let vals_l = low.f64_values()?;
    let raw_h: Vec<f64> = vals_h.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let raw_l: Vec<f64> = vals_l.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let n = raw_h.len();
    let mut out_t = Vec::with_capacity(n);
    let mut out_k = Vec::with_capacity(n);
    let mut out_a = Vec::with_capacity(n);
    let mut out_b = Vec::with_capacity(n);

    for range in high.parent().index.segments() {
        let seg_h = raw_h.get(range.clone()).unwrap_or(&[]);
        let seg_l = raw_l.get(range.clone()).unwrap_or(&[]);
        let (t, k, a, b) = trend::ichimoku(seg_h, seg_l, tenkan, kijun, senkou_b);
        out_t.extend(finish_slice(&t));
        out_k.extend(finish_slice(&k));
        out_a.extend(finish_slice(&a));
        out_b.extend(finish_slice(&b));
    }
    let p = high.parent();
    Ok((
        Series::from_f64(p, "tenkan", out_t)?,
        Series::from_f64(p, "kijun", out_k)?,
        Series::from_f64(p, "senkou_span_a", out_a)?,
        Series::from_f64(p, "senkou_span_b", out_b)?,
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
