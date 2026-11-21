//! Volatility indicators (Spec 05, sections 4.3 and 5), as Polars expressions. Annualization is
//! never hard-coded: every operator that annualizes takes `periods_per_year`.

use polars::prelude::*;

use super::{
    ema, eval1, f, ln, null, rmax, rstd, rsum, rvar, safe_div, shift, sqrt, true_range, wilder,
    Cols,
};

/// True range.
pub fn trange(high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        true_range(c[0].clone(), c[1].clone(), c[2].clone())
    })
}

/// Average true range: Wilder smoothing of the true range, starting on the second bar.
pub fn atr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close], |c| atr_expr(c, period))
}

fn atr_expr(c: &Cols<Expr>, period: usize) -> Expr {
    let tr = true_range(c[0].clone(), c[1].clone(), c[2].clone());
    let started = when(shift(c[2].clone(), 1).is_null())
        .then(null())
        .otherwise(tr);
    wilder(started, period)
}

/// Normalized ATR in percent of the close.
pub fn natr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        safe_div(f(100.0) * atr_expr(c, period), c[2].clone())
    })
}

/// Realized volatility: the standard deviation of log returns over `window` bars times
/// `sqrt(periods_per_year)`.
pub fn realized_vol(close: &[f64], window: usize, periods_per_year: f64) -> Vec<f64> {
    if window < 2 {
        return vec![f64::NAN; close.len()];
    }
    eval1(&[close], |c| {
        let r = log_ratio(c[0].clone(), shift(c[0].clone(), 1));
        rstd(r, window, 1) * f(libm::sqrt(periods_per_year))
    })
}

/// `ln(a / b)`, null unless both are positive.
fn log_ratio(a: Expr, b: Expr) -> Expr {
    when(a.clone().gt(f(0.0)).and(b.clone().gt(f(0.0))))
        .then(ln(a / b))
        .otherwise(null())
}

/// Parkinson volatility from the high-low range.
pub fn parkinson(high: &[f64], low: &[f64], window: usize, periods_per_year: f64) -> Vec<f64> {
    let factor = libm::sqrt(periods_per_year / (4.0 * libm::log(2.0)));
    eval1(&[high, low], |c| {
        let hl = log_ratio(c[0].clone(), c[1].clone());
        sqrt(rsum(hl.clone() * hl, window) / f(window as f64)) * f(factor)
    })
}

fn rs_term(o: Expr, h: Expr, l: Expr, c: Expr) -> Expr {
    log_ratio(h.clone(), c.clone()) * log_ratio(h, o.clone())
        + log_ratio(l.clone(), c) * log_ratio(l, o)
}

/// Garman-Klass volatility.
pub fn garman_klass(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
    window: usize,
    periods_per_year: f64,
) -> Vec<f64> {
    let k = 2.0 * libm::log(2.0) - 1.0;
    eval1(&[open, high, low, close], |c| {
        let hl = log_ratio(c[1].clone(), c[2].clone());
        let co = log_ratio(c[3].clone(), c[0].clone());
        let term = f(0.5) * hl.clone() * hl - f(k) * co.clone() * co;
        let mean = rsum(term, window) / f(window as f64);
        sqrt(super::max2(mean, f(0.0))) * f(libm::sqrt(periods_per_year))
    })
}

/// Rogers-Satchell volatility.
pub fn rogers_satchell(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
    window: usize,
    periods_per_year: f64,
) -> Vec<f64> {
    eval1(&[open, high, low, close], |c| {
        let term = rs_term(c[0].clone(), c[1].clone(), c[2].clone(), c[3].clone());
        let mean = rsum(term, window) / f(window as f64);
        sqrt(super::max2(mean, f(0.0))) * f(libm::sqrt(periods_per_year))
    })
}

/// Yang-Zhang volatility: overnight, open-to-close and Rogers-Satchell variances combined.
pub fn yang_zhang(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
    window: usize,
    periods_per_year: f64,
) -> Vec<f64> {
    if window < 2 {
        return vec![f64::NAN; close.len()];
    }
    let k = 0.34 / (1.34 + (window as f64 + 1.0) / (window as f64 - 1.0));
    eval1(&[open, high, low, close], |c| {
        let overnight = log_ratio(c[0].clone(), shift(c[3].clone(), 1));
        let open_close = log_ratio(c[3].clone(), c[0].clone());
        let rs = rs_term(c[0].clone(), c[1].clone(), c[2].clone(), c[3].clone());
        let var_rs = rsum(rs, window) / f(window as f64 - 1.0);
        let total =
            rvar(overnight, window, 1) + f(k) * rvar(open_close, window, 1) + f(1.0 - k) * var_rs;
        sqrt(super::max2(total, f(0.0))) * f(libm::sqrt(periods_per_year))
    })
}

/// Chaikin volatility: percentage change over `change_window` bars of the EMA of the high-low range.
pub fn chaikin_vol(high: &[f64], low: &[f64], window: usize, change_window: usize) -> Vec<f64> {
    eval1(&[high, low], |c| {
        let e = ema(c[0].clone() - c[1].clone(), window);
        let past = shift(e.clone(), change_window as i64);
        safe_div(f(100.0) * (e - past.clone()), past)
    })
}

/// Ulcer index: the root mean square of the percentage drawdown from the window high.
pub fn ulcer_index(close: &[f64], window: usize) -> Vec<f64> {
    eval1(&[close], |c| {
        let top = rmax(c[0].clone(), window);
        let squares = (0..window)
            .map(|k| {
                let r = f(100.0) * (shift(c[0].clone(), k as i64) - top.clone()) / top.clone();
                r.clone() * r
            })
            .reduce(|a, b| a + b)
            .unwrap_or_else(null);
        sqrt(squares / f(window as f64))
    })
}

/// Mass index: the sum over `slow` bars of `ema(range) / ema(ema(range))`.
pub fn mass_index(high: &[f64], low: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    eval1(&[high, low], |c| {
        let e1 = ema(c[0].clone() - c[1].clone(), fast);
        let e2 = ema(e1.clone(), fast);
        rsum(safe_div(e1, e2), slow)
    })
}
