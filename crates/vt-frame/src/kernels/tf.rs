//! Price transform kernels (Spec 05, sections 4.7 and 5).
//!
//! The single-bar transforms are Polars expressions in [`crate::indicators::tf`], re-exported
//! here. Only the recursive Heikin-Ashi open is a loop kernel (Spec 05, section 7).

use super::{at, set_at};

pub use crate::indicators::tf::{
    average_price, clip, diff, log, log_returns, median_price, pct_change, returns, scale,
    typical_price, weighted_close,
};

/// Recursive Heikin-Ashi calculation.
fn heikin_ashi_segment(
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

/// Heikin-Ashi `(open, high, low, close)` (a loop kernel, run once per symbol segment).
pub fn heikin_ashi(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let mut out = super::segmented(&[open, high, low, close], 4, |s| {
        let (o, h, l, c) = heikin_ashi_segment(s[0], s[1], s[2], s[3]);
        vec![o, h, l, c]
    })
    .into_iter();
    (
        out.next().unwrap_or_default(),
        out.next().unwrap_or_default(),
        out.next().unwrap_or_default(),
        out.next().unwrap_or_default(),
    )
}
