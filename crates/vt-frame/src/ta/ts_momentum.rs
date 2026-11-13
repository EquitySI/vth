//! Momentum indicator operators (Spec 05, sections 4.2 and 5).

use super::{
    finish_slice, map_segments_1, map_segments_2, map_segments_2_out2, map_segments_3,
    map_segments_3_out2, map_segments_4,
};
use crate::kernels::momentum;
use crate::series::Series;
use vt_core::error::VtResult;

/// Relative Strength Index (matches TA-Lib RSI).
pub fn ts_rsi(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "rsi", |s| momentum::rsi(s, period))
}

/// Moving Average Convergence/Divergence: (macd, signal, hist) (matches TA-Lib MACD).
pub fn ts_macd(
    x: &Series,
    fast: usize,
    slow: usize,
    signal: usize,
) -> VtResult<(Series, Series, Series)> {
    let vals = x.f64_values()?;
    let raw: Vec<f64> = vals.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let n = raw.len();
    let mut out_m = Vec::with_capacity(n);
    let mut out_s = Vec::with_capacity(n);
    let mut out_h = Vec::with_capacity(n);

    for range in x.parent().index.segments() {
        let seg = raw.get(range.clone()).unwrap_or(&[]);
        let (m, s, h) = momentum::macd(seg, fast, slow, signal);
        out_m.extend(finish_slice(&m));
        out_s.extend(finish_slice(&s));
        out_h.extend(finish_slice(&h));
    }
    let p = x.parent();
    Ok((
        Series::from_f64(p, "macd", out_m)?,
        Series::from_f64(p, "signal", out_s)?,
        Series::from_f64(p, "hist", out_h)?,
    ))
}

/// Rate of change (percent).
pub fn ts_roc(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "roc", |s| momentum::roc(s, period))
}

/// Momentum (difference).
pub fn ts_mom(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "mom", |s| momentum::mom(s, period))
}

/// Stochastic (%K, %D).
pub fn ts_stoch(
    high: &Series,
    low: &Series,
    close: &Series,
    k_period: usize,
    k_smooth: usize,
    d_smooth: usize,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "k", "d", |h, l, c| {
        momentum::stoch(h, l, c, k_period, k_smooth, d_smooth)
    })
}

/// Williams %R in [-100, 0].
pub fn ts_willr(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "willr", |h, l, c| {
        momentum::willr(h, l, c, period)
    })
}

/// Commodity Channel Index (CCI).
pub fn ts_cci(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "cci", |h, l, c| {
        momentum::cci(h, l, c, period)
    })
}

/// Average Directional Movement Index (ADX) in [0, 100].
pub fn ts_adx(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "adx", |h, l, c| {
        let (_, _, _, _, _, adx_vals) = momentum::adx_suite(h, l, c, period);
        adx_vals
    })
}

/// Plus Directional Indicator (+DI).
pub fn ts_plus_di(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "plus_di", |h, l, c| {
        let (_, _, p_di, _, _, _) = momentum::adx_suite(h, l, c, period);
        p_di
    })
}

/// Minus Directional Indicator (-DI).
pub fn ts_minus_di(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "minus_di", |h, l, c| {
        let (_, _, _, m_di, _, _) = momentum::adx_suite(h, l, c, period);
        m_di
    })
}

/// Directional Movement Index (DX).
pub fn ts_dx(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "dx", |h, l, c| {
        let (_, _, _, _, dx_vals, _) = momentum::adx_suite(h, l, c, period);
        dx_vals
    })
}

/// Average Directional Movement Index Rating (ADXR).
pub fn ts_adxr(high: &Series, low: &Series, close: &Series, period: usize) -> VtResult<Series> {
    map_segments_3(high, low, close, "adxr", |h, l, c| {
        momentum::adxr(h, l, c, period)
    })
}

/// Plus Directional Movement (+DM).
pub fn ts_plus_dm(high: &Series, low: &Series, period: usize) -> VtResult<Series> {
    map_segments_2(high, low, "plus_dm", |h, l| {
        let c_dummy = vec![0.0; h.len()];
        let (p_dm, _, _, _, _, _) = momentum::adx_suite(h, l, &c_dummy, period);
        p_dm
    })
}

/// Minus Directional Movement (-DM).
pub fn ts_minus_dm(high: &Series, low: &Series, period: usize) -> VtResult<Series> {
    map_segments_2(high, low, "minus_dm", |h, l| {
        let c_dummy = vec![0.0; h.len()];
        let (_, m_dm, _, _, _, _) = momentum::adx_suite(h, l, &c_dummy, period);
        m_dm
    })
}

/// Aroon: (aroon_up, aroon_down) in [0, 100].
pub fn ts_aroon(high: &Series, low: &Series, period: usize) -> VtResult<(Series, Series)> {
    map_segments_2_out2(high, low, "aroon_up", "aroon_down", |h, l| {
        momentum::aroon(h, l, period)
    })
}

/// Aroon Oscillator: aroon_up - aroon_down.
pub fn ts_aroon_osc(high: &Series, low: &Series, period: usize) -> VtResult<Series> {
    map_segments_2(high, low, "aroon_osc", |h, l| {
        momentum::aroon_osc(h, l, period)
    })
}

/// Fast Stochastic: (fastk, fastd).
pub fn ts_stoch_fast(
    high: &Series,
    low: &Series,
    close: &Series,
    k_period: usize,
    d_smooth: usize,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "fastk", "fastd", |h, l, c| {
        momentum::stoch_fast(h, l, c, k_period, d_smooth)
    })
}

/// Stochastic RSI: (fastk, fastd).
pub fn ts_stoch_rsi(
    x: &Series,
    period: usize,
    fastk_period: usize,
    fastd_period: usize,
) -> VtResult<(Series, Series)> {
    let vals = x.f64_values()?;
    let raw: Vec<f64> = vals.into_iter().map(|v| v.unwrap_or(f64::NAN)).collect();
    let n = raw.len();
    let mut out_k = Vec::with_capacity(n);
    let mut out_d = Vec::with_capacity(n);

    for range in x.parent().index.segments() {
        let seg = raw.get(range.clone()).unwrap_or(&[]);
        let (k, d) = momentum::stoch_rsi(seg, period, fastk_period, fastd_period);
        out_k.extend(finish_slice(&k));
        out_d.extend(finish_slice(&d));
    }
    let p = x.parent();
    Ok((
        Series::from_f64(p, "fastk", out_k)?,
        Series::from_f64(p, "fastd", out_d)?,
    ))
}

/// Percentage Price Oscillator (PPO).
pub fn ts_ppo(x: &Series, fast: usize, slow: usize) -> VtResult<Series> {
    map_segments_1(x, "ppo", |s| momentum::ppo(s, fast, slow))
}

/// Absolute Price Oscillator (APO).
pub fn ts_apo(x: &Series, fast: usize, slow: usize) -> VtResult<Series> {
    map_segments_1(x, "apo", |s| momentum::apo(s, fast, slow))
}

/// 1-day rate of change of triple EMA (matches TA-Lib TRIX).
pub fn ts_trix(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "trix", |s| momentum::trix(s, period))
}

/// Chande Momentum Oscillator (matches TA-Lib CMO).
pub fn ts_cmo(x: &Series, period: usize) -> VtResult<Series> {
    map_segments_1(x, "cmo", |s| momentum::cmo(s, period))
}

/// True Strength Index (TSI).
pub fn ts_tsi(x: &Series, slow: usize, fast: usize) -> VtResult<Series> {
    map_segments_1(x, "tsi", |s| momentum::tsi(s, slow, fast))
}

/// Ultimate Oscillator (matches TA-Lib ULTOSC).
pub fn ts_ultimate_osc(
    high: &Series,
    low: &Series,
    close: &Series,
    period1: usize,
    period2: usize,
    period3: usize,
) -> VtResult<Series> {
    map_segments_3(high, low, close, "ultosc", |h, l, c| {
        momentum::ultimate_osc(h, l, c, period1, period2, period3)
    })
}

/// Awesome Oscillator.
pub fn ts_awesome_osc(high: &Series, low: &Series, fast: usize, slow: usize) -> VtResult<Series> {
    map_segments_2(high, low, "awesome_osc", |h, l| {
        momentum::awesome_osc(h, l, fast, slow)
    })
}

/// Vortex Indicator: (plus_vi, minus_vi).
pub fn ts_vortex(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "plus_vi", "minus_vi", |h, l, c| {
        momentum::vortex(h, l, c, period)
    })
}

/// Choppiness Index in [0, 100].
pub fn ts_choppiness(
    high: &Series,
    low: &Series,
    close: &Series,
    period: usize,
) -> VtResult<Series> {
    map_segments_3(high, low, close, "chop", |h, l, c| {
        momentum::choppiness(h, l, c, period)
    })
}

/// Elder Ray: (bull_power, bear_power).
pub fn ts_elder_ray(
    high: &Series,
    low: &Series,
    close: &Series,
    span: usize,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(high, low, close, "bull_power", "bear_power", |h, l, c| {
        momentum::elder_ray(h, l, c, span)
    })
}

/// Balance of Power (matches TA-Lib BOP).
pub fn ts_bop(open: &Series, high: &Series, low: &Series, close: &Series) -> VtResult<Series> {
    map_segments_4(open, high, low, close, "bop", momentum::bop)
}

/// Coppock Curve.
pub fn ts_coppock(
    x: &Series,
    wma_period: usize,
    roc1_period: usize,
    roc2_period: usize,
) -> VtResult<Series> {
    map_segments_1(x, "coppock", |s| {
        momentum::coppock(s, wma_period, roc1_period, roc2_period)
    })
}

/// Squeeze Momentum: (squeeze_on, squeeze_momentum).
pub fn ts_squeeze(
    high: &Series,
    low: &Series,
    close: &Series,
    bb_window: usize,
    bb_mult: f64,
    kc_window: usize,
    kc_mult: f64,
) -> VtResult<(Series, Series)> {
    map_segments_3_out2(
        high,
        low,
        close,
        "squeeze_on",
        "squeeze_momentum",
        |h, l, c| momentum::squeeze(h, l, c, bb_window, bb_mult, kc_window, kc_mult),
    )
}
