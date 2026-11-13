//! Volume indicators (Spec 05, sections 4.4 and 5), as Polars expressions. The cumulative
//! indicators (OBV, A/D, PVT, anchored VWAP) are `cum_sum` expressions, not loops.

use polars::prelude::*;

use super::{
    cum_sum, cum_sum_reset, div_or, ema, eval1, f, null, rsum, safe_div, shift, sma, Cols,
};

fn typical(h: Expr, l: Expr, c: Expr) -> Expr {
    (h + l + c) / f(3.0)
}

/// Close-location value times volume: the money-flow volume of the Chaikin indicators.
fn money_flow_volume(h: Expr, l: Expr, c: Expr, v: Expr) -> Expr {
    let range = h.clone() - l.clone();
    div_or((c.clone() - l) - (h - c), range.clone(), 0.0) * v
}

/// Money-flow volume that is `0` on a zero range (TA-Lib convention).
fn mfv(c: &Cols<Expr>) -> Expr {
    let range = c[0].clone() - c[1].clone();
    when(range.clone().gt(f(0.0)))
        .then(money_flow_volume(
            c[0].clone(),
            c[1].clone(),
            c[2].clone(),
            c[3].clone(),
        ))
        .otherwise(f(0.0))
}

/// On-balance volume: the cumulative signed volume, starting at the first bar's volume.
pub fn obv(close: &[f64], volume: &[f64]) -> Vec<f64> {
    eval1(&[close, volume], |c| {
        let d = c[0].clone() - shift(c[0].clone(), 1);
        let signed = when(d.clone().gt(f(0.0)))
            .then(c[1].clone())
            .when(d.clone().lt(f(0.0)))
            .then(-c[1].clone())
            .otherwise(f(0.0));
        cum_sum(when(d.is_null()).then(c[1].clone()).otherwise(signed))
    })
}

/// Volume-weighted moving average: `sum(close * volume) / sum(volume)` over the window.
pub fn vwma(close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    eval1(&[close, volume], |c| {
        vwma_expr(c[0].clone(), c[1].clone(), window)
    })
}

fn vwma_expr(price: Expr, volume: Expr, window: usize) -> Expr {
    let vol = rsum(volume.clone(), window);
    when(vol.clone().gt(f(0.0)))
        .then(rsum(price * volume, window) / vol)
        .otherwise(null())
}

/// Money flow index in `[0, 100]`.
pub fn mfi(high: &[f64], low: &[f64], close: &[f64], volume: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close, volume], |c| {
        let tp = typical(c[0].clone(), c[1].clone(), c[2].clone());
        let d = tp.clone() - shift(tp.clone(), 1);
        let raw = tp * c[3].clone();
        let pos = when(d.clone().gt(f(0.0)))
            .then(raw.clone())
            .otherwise(f(0.0));
        let neg = when(d.clone().lt(f(0.0))).then(raw).otherwise(f(0.0));
        let pos = when(d.clone().is_null()).then(null()).otherwise(pos);
        let neg = when(d.is_null()).then(null()).otherwise(neg);
        let (ps, ns) = (rsum(pos, period), rsum(neg, period));
        when(ns.clone().eq(f(0.0)))
            .then(f(100.0))
            .otherwise(f(100.0) - f(100.0) / (f(1.0) + ps / ns))
    })
}

/// Chaikin money flow.
pub fn cmf(high: &[f64], low: &[f64], close: &[f64], volume: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close, volume], |c| {
        let vol = rsum(c[3].clone(), period);
        div_or(rsum(mfv(c), period), vol, 0.0)
    })
}

/// Average dollar volume: the SMA of `close * volume`.
pub fn addv(close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    eval1(&[close, volume], |c| {
        sma(c[0].clone() * c[1].clone(), window)
    })
}

/// Amihud illiquidity: `1e6 * mean(|return| / dollar volume)`.
pub fn amihud(close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    eval1(&[close, volume], |c| {
        let prev = shift(c[0].clone(), 1);
        let dollar = c[0].clone() * c[1].clone();
        let ret = ((c[0].clone() - prev.clone()) / prev.clone()).abs();
        let ratio = when(prev.gt(f(0.0)).and(dollar.clone().gt(f(0.0))))
            .then(ret / dollar * f(1_000_000.0))
            .otherwise(null());
        sma(ratio, window)
    })
}

/// Chaikin accumulation/distribution line.
pub fn ad(high: &[f64], low: &[f64], close: &[f64], volume: &[f64]) -> Vec<f64> {
    eval1(&[high, low, close, volume], |c| cum_sum(mfv(c)))
}

/// Chaikin A/D oscillator: the difference of two EMAs of the A/D line.
pub fn adosc(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    volume: &[f64],
    fast: usize,
    slow: usize,
) -> Vec<f64> {
    eval1(&[high, low, close, volume], |c| {
        let line = cum_sum(mfv(c));
        ema(line.clone(), fast) - ema(line, slow)
    })
}

/// Price-volume trend: the cumulative `return * volume`.
pub fn pvt(close: &[f64], volume: &[f64]) -> Vec<f64> {
    eval1(&[close, volume], |c| {
        let prev = shift(c[0].clone(), 1);
        let step = when(prev.clone().gt(f(0.0)))
            .then((c[0].clone() - prev.clone()) / prev * c[1].clone())
            .otherwise(f(0.0));
        cum_sum(
            when(shift(c[0].clone(), 1).is_null())
                .then(f(0.0))
                .otherwise(step),
        )
    })
}

/// Force index: the EMA of `(close - previous close) * volume`.
pub fn force_index(close: &[f64], volume: &[f64], period: usize) -> Vec<f64> {
    eval1(&[close, volume], |c| {
        ema(
            (c[0].clone() - shift(c[0].clone(), 1)) * c[1].clone(),
            period,
        )
    })
}

/// Volume oscillator in percent: `100 * (sma_fast - sma_slow) / sma_slow`.
pub fn volume_osc(volume: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    eval1(&[volume], |c| {
        let s = sma(c[0].clone(), slow);
        safe_div(f(100.0) * (sma(c[0].clone(), fast) - s.clone()), s)
    })
}

/// Ease of movement: the SMA of `distance moved / box ratio`.
pub fn eom(high: &[f64], low: &[f64], volume: &[f64], window: usize, divisor: f64) -> Vec<f64> {
    eval1(&[high, low, volume], |c| {
        let mid = (c[0].clone() + c[1].clone()) / f(2.0);
        let moved = mid.clone() - shift(mid, 1);
        let range = c[0].clone() - c[1].clone();
        let box_ratio = when(range.clone().gt(f(0.0)))
            .then(c[2].clone() / f(divisor) / range)
            .otherwise(f(0.0));
        let emv = when(box_ratio.clone().gt(f(0.0)))
            .then(moved.clone() / box_ratio)
            .otherwise(f(0.0));
        sma(when(moved.is_null()).then(null()).otherwise(emv), window)
    })
}

/// Rolling VWAP of the typical price over `window` bars.
pub fn vwap(high: &[f64], low: &[f64], close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    eval1(&[high, low, close, volume], |c| {
        vwma_expr(
            typical(c[0].clone(), c[1].clone(), c[2].clone()),
            c[3].clone(),
            window,
        )
    })
}

/// VWAP of the typical price that restarts on every bar where `anchor` is true.
pub fn anchored_vwap(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    volume: &[f64],
    anchor: &[bool],
) -> Vec<f64> {
    let reset: Vec<f64> = anchor.iter().map(|a| if *a { 1.0 } else { 0.0 }).collect();
    eval1(&[high, low, close, volume, &reset], |c| {
        let tp = typical(c[0].clone(), c[1].clone(), c[2].clone());
        let pv = cum_sum_reset(tp * c[3].clone(), c[4].clone());
        let v = cum_sum_reset(c[3].clone(), c[4].clone());
        when(v.clone().gt(f(0.0))).then(pv / v).otherwise(null())
    })
}
