//! Volume indicator operators (Spec 05, sections 4.4 and 5).

use super::{map_panel, map_segments_1, map_segments_2, map_segments_3, map_segments_4, take};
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

    let flags: Vec<bool> = anchor
        .bool_values()?
        .into_iter()
        .map(|v| v.unwrap_or(false))
        .collect();
    let mut out = map_panel(&[high, low, close, volume], &["anchored_vwap"], |r| {
        vec![volume::anchored_vwap(&r[0], &r[1], &r[2], &r[3], &flags)]
    })?
    .into_iter();
    take(&mut out)
}
