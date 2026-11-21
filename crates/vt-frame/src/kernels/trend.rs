//! Trend kernels (Spec 05, sections 4.1 and 5).
//!
//! The non-recursive moving averages and bands are Polars expressions in
//! [`crate::indicators::trend`] and are re-exported here under their classic names. Only the
//! recursive indicators (KAMA, SuperTrend, Parabolic SAR) are loop kernels, as Spec 05, section 7
//! requires: each output depends on the previous output through a branch.

use super::{at, set_at};

pub use crate::indicators::trend::{
    alma, atr_bands, bollinger, chande_kroll_stop, dema, donchian, hma, ichimoku, keltner, t3,
    tema, trima, zlema,
};
pub use crate::indicators::trend::{ema_k as ema, sma_k as sma, wma_k as wma};

/// Kaufman Adaptive Moving Average (matches TA-Lib KAMA).
fn kama_segment(data: &[f64], period: usize, fast_span: usize, slow_span: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return out;
    }
    let fastest = 2.0 / ((fast_span as f64) + 1.0);
    let slowest = 2.0 / ((slow_span as f64) + 1.0);
    let fast_minus_slow = fastest - slowest;

    let mut volatility = 0.0;
    for i in 1..period {
        volatility += libm::fabs(at(data, i) - at(data, i - 1));
    }

    let mut prev_kama = f64::NAN;
    for t in period..n {
        let change = libm::fabs(at(data, t) - at(data, t - 1));
        if t > period {
            let evicted = libm::fabs(at(data, t - period) - at(data, t - period - 1));
            volatility = volatility - evicted + change;
        } else {
            volatility += change;
        }

        let direction = libm::fabs(at(data, t) - at(data, t - period));
        let efficiency = if volatility <= direction || volatility < 1e-14 {
            1.0
        } else {
            direction / volatility
        };
        let smoothing = efficiency * fast_minus_slow + slowest;
        let sc = smoothing * smoothing;

        let previous = if prev_kama.is_finite() {
            prev_kama
        } else {
            at(data, t - 1)
        };
        let cur_kama = previous + sc * (at(data, t) - previous);
        prev_kama = cur_kama;
        set_at(&mut out, t, cur_kama);
    }
    out
}

/// Kaufman adaptive moving average (a loop kernel, run once per symbol segment).
pub fn kama(data: &[f64], period: usize, fast_span: usize, slow_span: usize) -> Vec<f64> {
    super::first(super::segmented(&[data], 1, |s| {
        vec![kama_segment(s[0], period, fast_span, slow_span)]
    }))
}

/// Supertrend indicator.
fn supertrend_segment(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
    multiplier: f64,
) -> (Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut st = vec![f64::NAN; n];
    let mut dir = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return (st, dir);
    }

    let mut tr = vec![0.0; n];
    set_at(&mut tr, 0, at(high, 0) - at(low, 0));
    for i in 1..n {
        let h = at(high, i);
        let l = at(low, i);
        let prev_c = at(close, i - 1);
        let val = libm::fmax(
            h - l,
            libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
        );
        set_at(&mut tr, i, val);
    }

    let mut atr = vec![f64::NAN; n];
    let mut sum_tr = 0.0;
    for i in 0..period {
        sum_tr += at(&tr, i);
    }
    let mut cur_atr = sum_tr / (period as f64);
    set_at(&mut atr, period - 1, cur_atr);
    let p_f = period as f64;
    for i in period..n {
        cur_atr = (cur_atr * (p_f - 1.0) + at(&tr, i)) / p_f;
        set_at(&mut atr, i, cur_atr);
    }

    let mut prev_upper = 0.0;
    let mut prev_lower = 0.0;
    let mut trend = 1.0;

    for i in (period - 1)..n {
        let a = at(&atr, i);
        let h = at(high, i);
        let l = at(low, i);
        let c = at(close, i);
        let hl2 = (h + l) / 2.0;
        let basic_upper = hl2 + multiplier * a;
        let basic_lower = hl2 - multiplier * a;

        let final_upper = if i > period - 1 {
            let prev_c = at(close, i - 1);
            if basic_upper < prev_upper || prev_c > prev_upper {
                basic_upper
            } else {
                prev_upper
            }
        } else {
            basic_upper
        };

        let final_lower = if i > period - 1 {
            let prev_c = at(close, i - 1);
            if basic_lower > prev_lower || prev_c < prev_lower {
                basic_lower
            } else {
                prev_lower
            }
        } else {
            basic_lower
        };

        if i > period - 1 {
            let prev_st = at(&st, i - 1);
            if prev_st == prev_upper && c > final_upper {
                trend = 1.0;
            } else if prev_st == prev_lower && c < final_lower {
                trend = -1.0;
            }
        }

        let cur_st = if trend == 1.0 {
            final_lower
        } else {
            final_upper
        };
        set_at(&mut st, i, cur_st);
        set_at(&mut dir, i, trend);
        prev_upper = final_upper;
        prev_lower = final_lower;
    }
    (st, dir)
}

/// SuperTrend `(line, direction)` (a loop kernel, run once per symbol segment).
pub fn supertrend(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
    multiplier: f64,
) -> (Vec<f64>, Vec<f64>) {
    let mut out = super::segmented(&[high, low, close], 2, |s| {
        let (line, direction) = supertrend_segment(s[0], s[1], s[2], period, multiplier);
        vec![line, direction]
    })
    .into_iter();
    (
        out.next().unwrap_or_default(),
        out.next().unwrap_or_default(),
    )
}

/// Parabolic SAR (matches TA-Lib SAR).
fn psar_segment(high: &[f64], low: &[f64], af_step: f64, af_max: f64) -> Vec<f64> {
    let n = high.len();
    let mut out = vec![f64::NAN; n];
    if n < 2 {
        return out;
    }

    let first_h = at(high, 0);
    let first_lo = at(low, 0);
    let mut h = at(high, 1);
    let mut lo = at(low, 1);
    let minus_move = first_lo - lo;
    let plus_move = h - first_h;
    let mut is_long = !(minus_move > 0.0 && minus_move > plus_move);

    let mut extreme = if is_long { h } else { lo };
    let mut sar = if is_long { first_lo } else { first_h };
    let mut factor = af_step;
    let mut prev_h = h;
    let mut prev_l = lo;

    if is_long {
        if lo <= sar {
            is_long = false;
            sar = libm::fmax(extreme, libm::fmax(prev_h, h));
            set_at(&mut out, 1, sar);
            factor = af_step;
            extreme = lo;
            sar += factor * (extreme - sar);
            sar = libm::fmax(sar, libm::fmax(prev_h, h));
        } else {
            set_at(&mut out, 1, sar);
            if h > extreme {
                extreme = h;
                factor = libm::fmin(factor + af_step, af_max);
            }
            sar += factor * (extreme - sar);
            sar = libm::fmin(sar, libm::fmin(prev_l, lo));
        }
    } else if h >= sar {
        is_long = true;
        sar = libm::fmin(extreme, libm::fmin(prev_l, lo));
        set_at(&mut out, 1, sar);
        factor = af_step;
        extreme = h;
        sar += factor * (extreme - sar);
        sar = libm::fmin(sar, libm::fmin(prev_l, lo));
    } else {
        set_at(&mut out, 1, sar);
        if lo < extreme {
            extreme = lo;
            factor = libm::fmin(factor + af_step, af_max);
        }
        sar += factor * (extreme - sar);
        sar = libm::fmax(sar, libm::fmax(prev_h, h));
    }

    for i in 2..n {
        h = at(high, i);
        lo = at(low, i);
        let cur_prev_h = prev_h;
        let cur_prev_l = prev_l;
        prev_h = h;
        prev_l = lo;

        if is_long {
            if lo <= sar {
                is_long = false;
                sar = libm::fmax(extreme, libm::fmax(cur_prev_h, h));
                set_at(&mut out, i, sar);
                factor = af_step;
                extreme = lo;
                sar += factor * (extreme - sar);
                sar = libm::fmax(sar, libm::fmax(cur_prev_h, h));
            } else {
                set_at(&mut out, i, sar);
                if h > extreme {
                    extreme = h;
                    factor = libm::fmin(factor + af_step, af_max);
                }
                sar += factor * (extreme - sar);
                sar = libm::fmin(sar, libm::fmin(cur_prev_l, lo));
            }
        } else if h >= sar {
            is_long = true;
            sar = libm::fmin(extreme, libm::fmin(cur_prev_l, lo));
            set_at(&mut out, i, sar);
            factor = af_step;
            extreme = h;
            sar += factor * (extreme - sar);
            sar = libm::fmin(sar, libm::fmin(cur_prev_l, lo));
        } else {
            set_at(&mut out, i, sar);
            if lo < extreme {
                extreme = lo;
                factor = libm::fmin(factor + af_step, af_max);
            }
            sar += factor * (extreme - sar);
            sar = libm::fmax(sar, libm::fmax(cur_prev_h, h));
        }
    }
    out
}

/// Parabolic SAR (a loop kernel, run once per symbol segment).
pub fn psar(high: &[f64], low: &[f64], af_step: f64, af_max: f64) -> Vec<f64> {
    super::first(super::segmented(&[high, low], 1, |s| {
        vec![psar_segment(s[0], s[1], af_step, af_max)]
    }))
}
