//! Volume indicator operators (Spec 05, sections 4.4 and 5).

use super::{map_segments_1, map_segments_2, map_segments_3, map_segments_4};
use crate::kernels::volume;
use crate::series::Series;
use vt_core::error::VtResult;

/// On Balance Volume (matches TA-Lib OBV).
pub fn ts_obv(close: &Series, volume: &Series) -> VtResult<Series> {
    map_segments_2(close, volume, "obv", volume::obv)
}

/// Volume Weighted Moving Average.
pub fn ts_vwma(close: &Series, volume: &Series, window: usize) -> VtResult<Series> {
    map_segments_2(close, volume, "vwma", |c, v| volume::vwma(c, v, window))
}

/// Money Flow Index (matches TA-Lib MFI).
pub fn ts_mfi(
    high: &Series,
    low: &Series,
    close: &Series,
    volume: &Series,
    period: usize,
) -> VtResult<Series> {
    map_segments_4(high, low, close, volume, "mfi", |h, l, c, v| {
        volume::mfi(h, l, c, v, period)
    })
}

/// Chaikin Money Flow.
pub fn ts_cmf(
    high: &Series,
    low: &Series,
    close: &Series,
    volume: &Series,
    period: usize,
) -> VtResult<Series> {
    map_segments_4(high, low, close, volume, "cmf", |h, l, c, v| {
        volume::cmf(h, l, c, v, period)
    })
}

/// Average Daily Dollar Volume.
pub fn ts_addv(close: &Series, volume: &Series, window: usize) -> VtResult<Series> {
    map_segments_2(close, volume, "addv", |c, v| volume::addv(c, v, window))
}

/// Amihud illiquidity measure.
pub fn ts_amihud(close: &Series, volume: &Series, window: usize) -> VtResult<Series> {
    map_segments_2(close, volume, "amihud", |c, v| volume::amihud(c, v, window))
}

/// Chaikin Accumulation/Distribution Line (matches TA-Lib AD).
pub fn ts_ad(high: &Series, low: &Series, close: &Series, volume: &Series) -> VtResult<Series> {
    map_segments_4(high, low, close, volume, "ad", volume::ad)
}

/// Chaikin A/D Oscillator (matches TA-Lib ADOSC).
pub fn ts_adosc(
    high: &Series,
    low: &Series,
    close: &Series,
    volume: &Series,
    fast: usize,
    slow: usize,
) -> VtResult<Series> {
    map_segments_4(high, low, close, volume, "adosc", |h, l, c, v| {
        volume::adosc(h, l, c, v, fast, slow)
    })
}

/// Price Volume Trend.
pub fn ts_pvt(close: &Series, volume: &Series) -> VtResult<Series> {
    map_segments_2(close, volume, "pvt", volume::pvt)
}

/// Force Index.
pub fn ts_force_index(close: &Series, volume: &Series, period: usize) -> VtResult<Series> {
    map_segments_2(close, volume, "force_index", |c, v| {
        volume::force_index(c, v, period)
    })
}

/// Volume Oscillator.
pub fn ts_volume_osc(volume: &Series, fast: usize, slow: usize) -> VtResult<Series> {
    map_segments_1(volume, "volume_osc", |v| volume::volume_osc(v, fast, slow))
}

/// Ease of Movement.
pub fn ts_eom(
    high: &Series,
    low: &Series,
    volume: &Series,
    window: usize,
    divisor: f64,
) -> VtResult<Series> {
    map_segments_3(high, low, volume, "eom", |h, l, v| {
        volume::eom(h, l, v, window, divisor)
    })
}

/// Rolling Volume-Weighted Average Price.
pub fn ts_vwap(
    high: &Series,
    low: &Series,
    close: &Series,
    volume: &Series,
    window: usize,
) -> VtResult<Series> {
    map_segments_4(high, low, close, volume, "vwap", |h, l, c, v| {
        volume::vwap(h, l, c, v, window)
    })
}

/// Anchored Volume-Weighted Average Price.
pub fn ts_anchored_vwap(
    high: &Series,
    low: &Series,
    close: &Series,
    volume: &Series,
    anchor: &Series,
) -> VtResult<Series> {
    high.check_parent(low)?;
    high.check_parent(close)?;
    high.check_parent(volume)?;
    high.check_parent(anchor)?;

    let vals_h = high.f64_values()?;
    let vals_l = low.f64_values()?;
    let vals_c = close.f64_values()?;
    let vals_v = volume.f64_values()?;
    let vals_a = anchor.bool_values()?;

    let raw_h: Vec<f64> = vals_h.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let raw_l: Vec<f64> = vals_l.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let raw_c: Vec<f64> = vals_c.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let raw_v: Vec<f64> = vals_v.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let raw_a: Vec<bool> = vals_a.into_iter().map(|v| v.unwrap_or(false)).collect();

    let n = raw_h.len();
    let mut out: Vec<Option<f64>> = Vec::with_capacity(n);

    for range in high.parent().index.segments() {
        let seg_h = raw_h.get(range.clone()).unwrap_or(&[]);
        let seg_l = raw_l.get(range.clone()).unwrap_or(&[]);
        let seg_c = raw_c.get(range.clone()).unwrap_or(&[]);
        let seg_v = raw_v.get(range.clone()).unwrap_or(&[]);
        let seg_a = raw_a.get(range.clone()).unwrap_or(&[]);
        let res = volume::anchored_vwap(seg_h, seg_l, seg_c, seg_v, seg_a);
        for v in res {
            out.push(if v.is_finite() { Some(v) } else { None });
        }
    }
    Series::from_f64(high.parent(), "anchored_vwap", out)
}
