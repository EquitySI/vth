//! Momentum indicator operators (Spec 05, sections 4.2 and 5).

use super::ts_trend::{finite_inputs, segment_ranges, Ewm};
use super::{
    map_panel, map_segments_1, map_segments_2, map_segments_2_out2, map_segments_3,
    map_segments_3_out2, map_segments_4, take,
};
use crate::kernels::momentum;
use crate::series::Series;
use vt_core::error::VtResult;

/// Relative Strength Index (matches TA-Lib RSI).
///
/// The same values as `momentum::rsi`, computed per symbol segment: the change `d` from the
/// previous bar (null on a segment's first bar), gains `max(d, 0)` and losses `max(-d, 0)`
/// Wilder-smoothed by [`Ewm`] with `alpha = 1 / period`, then `100 - 100 / (1 + gain / loss)`;
/// a zero loss gives 100 when the gain is above zero (`NaN` counts as above, as Polars orders
/// it) and 0 otherwise.
pub fn ts_rsi(x: &Series, period: usize) -> VtResult<Series> {
    let inputs = finite_inputs(x)?;
    let alpha = 1.0 / period.max(1) as f64;
    let mut out: Vec<Option<f64>> = vec![None; inputs.len()];
    for range in segment_ranges(x, inputs.len()) {
        let mut gains = Ewm::new(alpha, period);
        let mut losses = Ewm::new(alpha, period);
        let mut previous: Option<f64> = None;
        for i in range {
            let current = inputs.get(i).copied().flatten();
            let d = current.zip(previous).map(|(c, p)| c - p);
            previous = current;
            let gain = gains.update(d.map(|d| if d > 0.0 { d } else { 0.0 }));
            let loss = losses.update(d.map(|d| if d < 0.0 { -d } else { 0.0 }));
            let rsi = loss.and_then(|l| {
                if l == 0.0 {
                    Some(match gain {
                        Some(g) if g.is_nan() || g > 0.0 => 100.0,
                        _ => 0.0,
                    })
                } else {
                    gain.map(|g| 100.0 - 100.0 / (1.0 + g / l))
                }
            });
            if let Some(slot) = out.get_mut(i) {
                *slot = rsi.filter(|r| r.is_finite());
            }
        }
    }
    Series::from_f64(x.parent(), "rsi", out)
}

/// Moving Average Convergence/Divergence: (macd, signal, hist) (matches TA-Lib MACD).
pub fn ts_macd(
    x: &Series,
    fast: usize,
    slow: usize,
    signal: usize,
) -> VtResult<(Series, Series, Series)> {
    let mut out = map_panel(&[x], &["macd", "signal", "hist"], |r| {
        let (m, s, h) = momentum::macd(&r[0], fast, slow, signal);
        vec![m, s, h]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?, take(&mut out)?))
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
    let mut out = map_panel(&[x], &["fastk", "fastd"], |r| {
        let (k, d) = momentum::stoch_rsi(&r[0], period, fastk_period, fastd_period);
        vec![k, d]
    })?
    .into_iter();
    Ok((take(&mut out)?, take(&mut out)?))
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

#[cfg(test)]
mod tests {
    // reason: test code; a panic on a broken fixture is the intended failure.
    #![allow(clippy::unwrap_used)]

    use super::*;
    use crate::ta::ts_trend::tests::{bits, check_cases, fuzz_panels, panel, run_ts, CASES};

    #[test]
    fn rsi_gives_main_s_bits() {
        assert_eq!(check_cases(CASES, "rsi", run_ts), 11);
    }

    #[test]
    fn rsi_matches_main_s_expression_kernel_on_random_panels() {
        for (k, x) in fuzz_panels(150, 4741).iter().enumerate() {
            for n in [0usize, 1, 2, 3, 14, 50] {
                let main = map_segments_1(x, "rsi", |s| momentum::rsi(s, n)).unwrap();
                let head = ts_rsi(x, n).unwrap();
                assert_eq!(bits(&head), bits(&main), "panel {k} period {n}");
                assert_eq!((head.name(), main.name()), ("rsi", "rsi"));
            }
        }
    }

    #[test]
    fn rsi_refuses_text_as_main_does() {
        let symbol = panel(&[("A", 1), ("A", 2)], &[Some(0), Some(0)])
            .column("symbol")
            .unwrap();
        let main = map_segments_1(&symbol, "rsi", |s| momentum::rsi(s, 2)).unwrap_err();
        assert_eq!(
            ts_rsi(&symbol, 2).unwrap_err().to_string(),
            main.to_string()
        );
    }
}
