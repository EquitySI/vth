//! Price transform kernels (Spec 05, sections 4.7 and 5).

use super::{at, set_at};

/// Simple returns: (x[t] - x[t - period]) / x[t - period].
pub fn returns(x: &[f64], period: usize) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    if period < n && period > 0 {
        for i in period..n {
            let prev = at(x, i - period);
            let cur = at(x, i);
            if prev != 0.0 && prev.is_finite() && cur.is_finite() {
                set_at(&mut out, i, (cur - prev) / prev);
            }
        }
    }
    out
}

/// Log returns: ln(x[t] / x[t - period]).
pub fn log_returns(x: &[f64], period: usize) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    if period < n && period > 0 {
        for i in period..n {
            let prev = at(x, i - period);
            let cur = at(x, i);
            if prev > 0.0 && cur > 0.0 {
                set_at(&mut out, i, libm::log(cur / prev));
            }
        }
    }
    out
}

/// Typical price: (high + low + close) / 3.
pub fn typical_price(high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        set_at(&mut out, i, (at(high, i) + at(low, i) + at(close, i)) / 3.0);
    }
    out
}

/// Median price: (high + low) / 2.
pub fn median_price(high: &[f64], low: &[f64]) -> Vec<f64> {
    let n = high.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        set_at(&mut out, i, (at(high, i) + at(low, i)) / 2.0);
    }
    out
}

/// Weighted close: (high + low + 2 * close) / 4.
pub fn weighted_close(high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        set_at(
            &mut out,
            i,
            (at(high, i) + at(low, i) + 2.0 * at(close, i)) / 4.0,
        );
    }
    out
}

/// Average price: (open + high + low + close) / 4.
pub fn average_price(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        set_at(
            &mut out,
            i,
            (at(open, i) + at(high, i) + at(low, i) + at(close, i)) / 4.0,
        );
    }
    out
}

/// Natural logarithm.
pub fn log(x: &[f64]) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let val = at(x, i);
        if val > 0.0 {
            set_at(&mut out, i, libm::log(val));
        }
    }
    out
}

/// Percent change: (x[t] - x[t - period]) / x[t - period] * 100.
pub fn pct_change(x: &[f64], period: usize) -> Vec<f64> {
    let r = returns(x, period);
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let val = at(&r, i);
        if val.is_finite() {
            set_at(&mut out, i, val * 100.0);
        }
    }
    out
}

/// Difference: x[t] - x[t - period].
pub fn diff(x: &[f64], period: usize) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    if period < n && period > 0 {
        for i in period..n {
            let prev = at(x, i - period);
            let cur = at(x, i);
            if prev.is_finite() && cur.is_finite() {
                set_at(&mut out, i, cur - prev);
            }
        }
    }
    out
}

/// Clip values to [lower, upper].
pub fn clip(x: &[f64], lower: f64, upper: f64) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let val = at(x, i);
        if val.is_finite() {
            set_at(&mut out, i, libm::fmax(lower, libm::fmin(upper, val)));
        }
    }
    out
}

/// Scale values to [min_val, max_val].
pub fn scale(x: &[f64], min_val: f64, max_val: f64) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    let mut cur_min = f64::INFINITY;
    let mut cur_max = f64::NEG_INFINITY;
    for i in 0..n {
        let v = at(x, i);
        if v.is_finite() {
            if v < cur_min {
                cur_min = v;
            }
            if v > cur_max {
                cur_max = v;
            }
        }
    }
    let rng = cur_max - cur_min;
    if rng > 0.0 {
        let target_rng = max_val - min_val;
        for i in 0..n {
            let v = at(x, i);
            if v.is_finite() {
                set_at(&mut out, i, min_val + ((v - cur_min) / rng) * target_rng);
            }
        }
    }
    out
}

/// Recursive Heikin-Ashi calculation.
pub fn heikin_ashi(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut ha_open = vec![f64::NAN; n];
    let mut ha_high = vec![f64::NAN; n];
    let mut ha_low = vec![f64::NAN; n];
    let mut ha_close = vec![f64::NAN; n];

    if n == 0 {
        return (ha_open, ha_high, ha_low, ha_close);
    }

    let c0 = (at(open, 0) + at(high, 0) + at(low, 0) + at(close, 0)) / 4.0;
    let o0 = (at(open, 0) + at(close, 0)) / 2.0;
    let h0 = libm::fmax(at(high, 0), libm::fmax(o0, c0));
    let l0 = libm::fmin(at(low, 0), libm::fmin(o0, c0));

    set_at(&mut ha_open, 0, o0);
    set_at(&mut ha_high, 0, h0);
    set_at(&mut ha_low, 0, l0);
    set_at(&mut ha_close, 0, c0);

    let mut prev_o = o0;
    let mut prev_c = c0;

    for i in 1..n {
        let c = (at(open, i) + at(high, i) + at(low, i) + at(close, i)) / 4.0;
        let o = (prev_o + prev_c) / 2.0;
        let h = libm::fmax(at(high, i), libm::fmax(o, c));
        let l = libm::fmin(at(low, i), libm::fmin(o, c));

        set_at(&mut ha_open, i, o);
        set_at(&mut ha_high, i, h);
        set_at(&mut ha_low, i, l);
        set_at(&mut ha_close, i, c);

        prev_o = o;
        prev_c = c;
    }

    (ha_open, ha_high, ha_low, ha_close)
}
