//! Trend and moving-average indicators (Spec 05, sections 4.1 and 5), as Polars expressions.
//!
//! Recursive indicators (KAMA, SuperTrend, Parabolic SAR) are loops in [`crate::kernels::trend`].

use super::{
    ema, eval, eval1, f, rmax, rmin, rstd, safe_div, shift, sma, true_range, wilder, wma, wsum,
};

/// Simple moving average.
pub fn sma_k(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| sma(c[0].clone(), window))
}

/// Exponential moving average.
pub fn ema_k(data: &[f64], span: usize) -> Vec<f64> {
    eval1(&[data], |c| ema(c[0].clone(), span))
}

/// Weighted moving average (linear weights `1..=window`).
pub fn wma_k(data: &[f64], window: usize) -> Vec<f64> {
    eval1(&[data], |c| wma(c[0].clone(), window))
}

/// Double exponential moving average: `2 * ema(x) - ema(ema(x))`.
pub fn dema(data: &[f64], span: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let e1 = ema(c[0].clone(), span);
        let e2 = ema(e1.clone(), span);
        f(2.0) * e1 - e2
    })
}

/// Triple exponential moving average: `3 e1 - 3 e2 + e3`.
pub fn tema(data: &[f64], span: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let e1 = ema(c[0].clone(), span);
        let e2 = ema(e1.clone(), span);
        let e3 = ema(e2.clone(), span);
        f(3.0) * e1 - f(3.0) * e2 + e3
    })
}

/// Triangular moving average: an SMA of an SMA with window lengths `(w/2, w/2 + 1)` for an even
/// window and `((w + 1) / 2, (w + 1) / 2)` for an odd one.
pub fn trima(data: &[f64], window: usize) -> Vec<f64> {
    let (w1, w2) = if window.is_multiple_of(2) {
        (window / 2, window / 2 + 1)
    } else {
        (window.div_ceil(2), window.div_ceil(2))
    };
    eval1(&[data], |c| sma(sma(c[0].clone(), w1.max(1)), w2.max(1)))
}

/// Hull moving average: `wma(2 wma(x, w/2) - wma(x, w), floor(sqrt(w)))`.
pub fn hma(data: &[f64], window: usize) -> Vec<f64> {
    if window < 2 {
        return vec![f64::NAN; data.len()];
    }
    let root = (libm::sqrt(window as f64) as usize).max(1);
    eval1(&[data], |c| {
        let half = wma(c[0].clone(), window / 2);
        let full = wma(c[0].clone(), window);
        wma(f(2.0) * half - full, root)
    })
}

/// Zero-lag exponential moving average: `ema(2 x - x[t - lag])` with `lag = (span - 1) / 2`.
pub fn zlema(data: &[f64], span: usize) -> Vec<f64> {
    let lag = (span.saturating_sub(1) / 2) as i64;
    eval1(&[data], |c| {
        let adjusted = f(2.0) * c[0].clone() - shift(c[0].clone(), lag);
        ema(adjusted, span)
    })
}

/// Tillson T3: six chained EMAs combined with volume factor `vfactor`.
pub fn t3(data: &[f64], span: usize, vfactor: f64) -> Vec<f64> {
    let v2 = vfactor * vfactor;
    let v3 = v2 * vfactor;
    let c1 = -v3;
    let c2 = 3.0 * v2 + 3.0 * v3;
    let c3 = -6.0 * v2 - 3.0 * vfactor - 3.0 * v3;
    let c4 = 1.0 + 3.0 * vfactor + v3 + 3.0 * v2;
    eval1(&[data], |c| {
        let e1 = ema(c[0].clone(), span);
        let e2 = ema(e1, span);
        let e3 = ema(e2, span);
        let e4 = ema(e3.clone(), span);
        let e5 = ema(e4.clone(), span);
        let e6 = ema(e5.clone(), span);
        f(c1) * e6 + f(c2) * e5 + f(c3) * e4 + f(c4) * e3
    })
}

/// Arnaud Legoux moving average: a Gaussian-weighted rolling mean.
pub fn alma(data: &[f64], window: usize, offset: f64, sigma: f64) -> Vec<f64> {
    if window == 0 {
        return vec![f64::NAN; data.len()];
    }
    let m = offset * (window as f64 - 1.0);
    let s = window as f64 / sigma;
    let weights: Vec<f64> = (0..window)
        .map(|i| {
            let d = i as f64 - m;
            libm::exp(-(d * d) / (2.0 * s * s))
        })
        .collect();
    let total: f64 = weights.iter().sum();
    eval1(&[data], |c| wsum(c[0].clone(), &weights) / f(total))
}

/// Bollinger Bands `(upper, mid, lower, percent_b, bandwidth)`; `ddof = 0` is the classic
/// population standard deviation.
#[allow(clippy::type_complexity)]
pub fn bollinger(
    data: &[f64],
    window: usize,
    k: f64,
    ddof: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let mut out = eval(&[data], |c| {
        let mid = sma(c[0].clone(), window);
        let sd = rstd(c[0].clone(), window, ddof);
        let upper = mid.clone() + f(k) * sd.clone();
        let lower = mid.clone() - f(k) * sd;
        let pct_b = safe_div(c[0].clone() - lower.clone(), upper.clone() - lower.clone());
        let bandwidth = safe_div(upper.clone() - lower.clone(), mid.clone());
        vec![upper, mid, lower, pct_b, bandwidth]
    })
    .into_iter();
    let mut next = || out.next().unwrap_or_default();
    (next(), next(), next(), next(), next())
}

/// Donchian channels `(upper, mid, lower)`.
pub fn donchian(high: &[f64], low: &[f64], window: usize) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let mut out = eval(&[high, low], |c| {
        let upper = rmax(c[0].clone(), window);
        let lower = rmin(c[1].clone(), window);
        let mid = (upper.clone() + lower.clone()) / f(2.0);
        vec![upper, mid, lower]
    })
    .into_iter();
    let mut next = || out.next().unwrap_or_default();
    (next(), next(), next())
}

/// Keltner channels `(upper, mid, lower)`: an EMA of the close (`span`) plus or minus `mult`
/// times the Wilder ATR (`atr_period`).
pub fn keltner(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    span: usize,
    atr_period: usize,
    mult: f64,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let mut out = eval(&[high, low, close], |c| {
        let mid = ema(c[2].clone(), span);
        let atr = wilder(
            true_range(c[0].clone(), c[1].clone(), c[2].clone()),
            atr_period,
        );
        let upper = mid.clone() + f(mult) * atr.clone();
        let lower = mid.clone() - f(mult) * atr;
        vec![upper, mid, lower]
    })
    .into_iter();
    let mut next = || out.next().unwrap_or_default();
    (next(), next(), next())
}

/// Ichimoku `(tenkan, kijun, senkou_a, senkou_b)`; the chikou span is deliberately absent
/// (Spec 05, section 5) and the spans are not shifted forward.
pub fn ichimoku(
    high: &[f64],
    low: &[f64],
    tenkan: usize,
    kijun: usize,
    senkou_b: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let mut out = eval(&[high, low], |c| {
        let mid = |p: usize| (rmax(c[0].clone(), p) + rmin(c[1].clone(), p)) / f(2.0);
        let t = mid(tenkan);
        let k = mid(kijun);
        let span_a = (t.clone() + k.clone()) / f(2.0);
        vec![t, k, span_a, mid(senkou_b)]
    })
    .into_iter();
    let mut next = || out.next().unwrap_or_default();
    (next(), next(), next(), next())
}

/// ATR bands `(upper, mid, lower)`: an SMA of the close plus or minus `mult` times the SMA of
/// the true range.
pub fn atr_bands(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
    mult: f64,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let mut out = eval(&[high, low, close], |c| {
        let mid = sma(c[2].clone(), period);
        let atr = sma(true_range(c[0].clone(), c[1].clone(), c[2].clone()), period);
        let upper = mid.clone() + f(mult) * atr.clone();
        let lower = mid.clone() - f(mult) * atr;
        vec![upper, mid, lower]
    })
    .into_iter();
    let mut next = || out.next().unwrap_or_default();
    (next(), next(), next())
}

/// Chande Kroll stop `(long_stop, short_stop)`.
pub fn chande_kroll_stop(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
    mult: f64,
    stop_period: usize,
) -> (Vec<f64>, Vec<f64>) {
    let mut out = eval(&[high, low, close], |c| {
        let atr = wilder(true_range(c[0].clone(), c[1].clone(), c[2].clone()), period);
        let raw_high = rmax(c[0].clone(), period) - f(mult) * atr.clone();
        let raw_low = rmin(c[1].clone(), period) + f(mult) * atr;
        vec![rmax(raw_high, stop_period), rmin(raw_low, stop_period)]
    })
    .into_iter();
    let mut next = || out.next().unwrap_or_default();
    (next(), next())
}
