//! Single-bar price transforms (Spec 05, sections 4.7 and 5), as Polars expressions. The
//! recursive Heikin-Ashi transform is a loop kernel in [`crate::kernels::tf`].

use polars::prelude::*;

use super::{cum_max, cum_min, eval1, f, ln, null, shift};

/// Simple return over `period` bars: `(x - x[t - period]) / x[t - period]`.
pub fn returns(x: &[f64], period: usize) -> Vec<f64> {
    eval1(&[x], |c| {
        let prev = shift(c[0].clone(), period as i64);
        (c[0].clone() - prev.clone()) / prev
    })
}

/// Log return over `period` bars: `ln(x / x[t - period])`, null unless both are positive.
pub fn log_returns(x: &[f64], period: usize) -> Vec<f64> {
    eval1(&[x], |c| {
        let prev = shift(c[0].clone(), period as i64);
        when(c[0].clone().gt(f(0.0)).and(prev.clone().gt(f(0.0))))
            .then(ln(c[0].clone() / prev))
            .otherwise(null())
    })
}

/// Typical price: `(high + low + close) / 3`.
pub fn typical_price(high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        (c[0].clone() + c[1].clone() + c[2].clone()) / f(3.0)
    })
}

/// Median price: `(high + low) / 2`.
pub fn median_price(high: &[f64], low: &[f64]) -> Vec<f64> {
    eval1(&[high, low], |c| (c[0].clone() + c[1].clone()) / f(2.0))
}

/// Weighted close: `(high + low + 2 * close) / 4`.
pub fn weighted_close(high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        (c[0].clone() + c[1].clone() + f(2.0) * c[2].clone()) / f(4.0)
    })
}

/// Average price: `(open + high + low + close) / 4`.
pub fn average_price(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    eval1(&[open, high, low, close], |c| {
        (c[0].clone() + c[1].clone() + c[2].clone() + c[3].clone()) / f(4.0)
    })
}

/// Natural logarithm, null for values that are not positive.
pub fn log(x: &[f64]) -> Vec<f64> {
    eval1(&[x], |c| {
        when(c[0].clone().gt(f(0.0)))
            .then(ln(c[0].clone()))
            .otherwise(null())
    })
}

/// Percent change over `period` bars.
pub fn pct_change(x: &[f64], period: usize) -> Vec<f64> {
    eval1(&[x], |c| {
        let prev = shift(c[0].clone(), period as i64);
        f(100.0) * (c[0].clone() - prev.clone()) / prev
    })
}

/// Difference over `period` bars.
pub fn diff(x: &[f64], period: usize) -> Vec<f64> {
    eval1(&[x], |c| c[0].clone() - shift(c[0].clone(), period as i64))
}

/// Clips values to `[lower, upper]`.
pub fn clip(x: &[f64], lower: f64, upper: f64) -> Vec<f64> {
    eval1(&[x], |c| {
        super::max2(f(lower), super::min2(f(upper), c[0].clone()))
    })
}

/// Scales to `[min_val, max_val]` with the **expanding** minimum and maximum seen so far. A
/// whole-column minimum and maximum would use future bars (Spec 06, section 5), so the scale
/// at bar *t* depends only on bars up to *t*.
pub fn scale(x: &[f64], min_val: f64, max_val: f64) -> Vec<f64> {
    eval1(&[x], |c| {
        let lo = cum_min(c[0].clone());
        let hi = cum_max(c[0].clone());
        let range = hi - lo.clone();
        when(range.clone().gt(f(0.0)))
            .then(f(min_val) + (c[0].clone() - lo) / range * f(max_val - min_val))
            .otherwise(null())
    })
}
