//! Rolling statistics kernels (Spec 05, sections 4.5 and 5).
//!
//! Every statistic with a native Polars rolling kernel is an expression in
//! [`crate::indicators::stats`] and is re-exported here. The rolling Spearman correlation ranks
//! every bar of the window against a second series, which Polars cannot do natively, so it stays
//! a loop kernel.

use super::{at, set_at};

pub use crate::indicators::stats::{
    argmax, argmin, beta, corr, cov, decay_linear, delay, delta, kurtosis, linear_regression, mad,
    max, median, min, quantile, rank, sem, sharpe, skew, sortino, std, sum, tsf, var, winsorize,
    zscore,
};

/// Rolling Spearman rank correlation.
fn spearman_segment(x: &[f64], y: &[f64], window: usize) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window < 2 {
        return out;
    }
    let mut x_buf = Vec::with_capacity(window);
    let mut y_buf = Vec::with_capacity(window);

    for i in (window - 1)..n {
        x_buf.clear();
        y_buf.clear();
        for j in 0..window {
            x_buf.push(at(x, i - j));
            y_buf.push(at(y, i - j));
        }
        let rank_vector = |arr: &[f64]| -> Vec<f64> {
            let mut indexed: Vec<(usize, f64)> = arr.iter().copied().enumerate().collect();
            indexed.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
            let mut ranks = vec![0.0; arr.len()];
            let mut k = 0;
            while k < indexed.len() {
                let mut m = k + 1;
                while m < indexed.len()
                    && (indexed.get(m).map(|x| x.1).unwrap_or(0.0)
                        - indexed.get(k).map(|x| x.1).unwrap_or(0.0))
                    .abs()
                        < 1e-12
                {
                    m += 1;
                }
                let avg_r = ((k + 1 + m) as f64) / 2.0;
                for item in indexed.iter().take(m).skip(k) {
                    if let Some(slot) = ranks.get_mut(item.0) {
                        *slot = avg_r;
                    }
                }
                k = m;
            }
            ranks
        };
        let rx = rank_vector(&x_buf);
        let ry = rank_vector(&y_buf);
        let mut d_sq = 0.0;
        for j in 0..window {
            let d = at(&rx, j) - at(&ry, j);
            d_sq += d * d;
        }
        let w_f = window as f64;
        let rho = 1.0 - (6.0 * d_sq) / (w_f * (w_f * w_f - 1.0));
        set_at(&mut out, i, libm::fmax(-1.0, libm::fmin(1.0, rho)));
    }
    out
}

/// Rolling Spearman rank correlation (a loop kernel, run once per symbol segment).
pub fn spearman(x: &[f64], y: &[f64], window: usize) -> Vec<f64> {
    super::first(super::segmented(&[x, y], 1, |s| {
        vec![spearman_segment(s[0], s[1], window)]
    }))
}
