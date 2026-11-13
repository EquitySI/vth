//! Momentum indicators (Spec 05, sections 4.2 and 5), as Polars expressions.

use polars::prelude::*;

use super::{
    abs, bars_since_max, bars_since_min, div_or, ema, eval, eval1, f, max2, mean_abs_dev, min2,
    null, rmax, rmin, rstd, shift, sma, stoch_pct, true_range, wilder, wma, wsum, Cols,
};

/// Splits an evaluated output list into a fixed-size tuple of vectors.
macro_rules! outputs {
    ($out:expr, $($i:ident),+) => {{
        let mut it = $out.into_iter();
        ($({ let $i = it.next().unwrap_or_default(); $i }),+)
    }};
}

/// Relative strength index in `[0, 100]`: Wilder-smoothed gains over Wilder-smoothed losses.
pub fn rsi(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| rsi_expr(c[0].clone(), period))
}

/// RSI as an expression (shared by `stoch_rsi` and `cmo`).
pub fn rsi_expr(x: Expr, period: usize) -> Expr {
    let d = x.clone() - shift(x, 1);
    let gain = when(d.clone().gt(f(0.0))).then(d.clone()).otherwise(f(0.0));
    let loss = when(d.clone().lt(f(0.0)))
        .then(-d.clone())
        .otherwise(f(0.0));
    let ag = wilder(
        when(d.clone().is_null()).then(null()).otherwise(gain),
        period,
    );
    let al = wilder(when(d.is_null()).then(null()).otherwise(loss), period);
    when(al.clone().eq(f(0.0)))
        .then(when(ag.clone().gt(f(0.0))).then(f(100.0)).otherwise(f(0.0)))
        .otherwise(f(100.0) - f(100.0) / (f(1.0) + ag / al))
}

/// MACD `(macd, signal, histogram)`; `fast` and `slow` are swapped when given in the wrong order.
pub fn macd(
    data: &[f64],
    fast: usize,
    slow: usize,
    signal: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let (fast, slow) = if fast > slow {
        (slow, fast)
    } else {
        (fast, slow)
    };
    outputs!(
        eval(&[data], |c| {
            let line = ema(c[0].clone(), fast) - ema(c[0].clone(), slow);
            let sig = ema(line.clone(), signal);
            vec![line.clone(), sig.clone(), line - sig]
        }),
        a,
        b,
        d
    )
}

/// Rate of change in percent: `100 * (x - x[t - period]) / x[t - period]`.
pub fn roc(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| roc_expr(c[0].clone(), period))
}

fn roc_expr(x: Expr, period: usize) -> Expr {
    let prev = shift(x.clone(), period as i64);
    f(100.0) * (x - prev.clone()) / prev
}

/// Momentum: `x - x[t - period]`.
pub fn mom(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        c[0].clone() - shift(c[0].clone(), period as i64)
    })
}

/// Slow stochastic `(%K, %D)`.
pub fn stoch(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    k_period: usize,
    k_smooth: usize,
    d_smooth: usize,
) -> (Vec<f64>, Vec<f64>) {
    outputs!(
        eval(&[high, low, close], |c| {
            let k = stoch_pct(
                c[2].clone(),
                rmax(c[0].clone(), k_period),
                rmin(c[1].clone(), k_period),
            );
            let slow_k = sma(k, k_smooth);
            vec![slow_k.clone(), sma(slow_k, d_smooth)]
        }),
        k,
        d
    )
}

/// Fast stochastic `(%K, %D)`.
pub fn stoch_fast(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    k_period: usize,
    d_smooth: usize,
) -> (Vec<f64>, Vec<f64>) {
    outputs!(
        eval(&[high, low, close], |c| {
            let k = stoch_pct(
                c[2].clone(),
                rmax(c[0].clone(), k_period),
                rmin(c[1].clone(), k_period),
            );
            vec![k.clone(), sma(k, d_smooth)]
        }),
        k,
        d
    )
}

/// Stochastic RSI `(%K, %D)`.
pub fn stoch_rsi(
    data: &[f64],
    period: usize,
    fastk_period: usize,
    fastd_period: usize,
) -> (Vec<f64>, Vec<f64>) {
    outputs!(
        eval(&[data], |c| {
            let r = rsi_expr(c[0].clone(), period);
            let k = stoch_pct(
                r.clone(),
                rmax(r.clone(), fastk_period),
                rmin(r, fastk_period),
            );
            vec![k.clone(), sma(k, fastd_period)]
        }),
        k,
        d
    )
}

/// Williams %R in `[-100, 0]`.
pub fn willr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        let hh = rmax(c[0].clone(), period);
        let ll = rmin(c[1].clone(), period);
        div_or(f(-100.0) * (hh.clone() - c[2].clone()), hh - ll, 0.0)
    })
}

/// Commodity channel index.
pub fn cci(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        let tp = (c[0].clone() + c[1].clone() + c[2].clone()) / f(3.0);
        let mean = sma(tp.clone(), period);
        let dev = mean_abs_dev(tp.clone(), period);
        div_or(tp - mean, f(0.015) * dev, 0.0)
    })
}

/// Directional-movement building blocks: `(+DM, -DM, true range)` for one bar, all null on the
/// first bar so that every smoother starts on the same bar.
fn directional(high: Expr, low: Expr, close: Expr) -> (Expr, Expr, Expr) {
    let up = high.clone() - shift(high.clone(), 1);
    let down = shift(low.clone(), 1) - low.clone();
    let plus = when(up.clone().gt(f(0.0)).and(up.clone().gt(down.clone())))
        .then(up.clone())
        .otherwise(f(0.0));
    let minus = when(down.clone().gt(f(0.0)).and(down.clone().gt(up.clone())))
        .then(down.clone())
        .otherwise(f(0.0));
    let first = shift(close.clone(), 1).is_null();
    let tr = true_range(high, low, close);
    let keep = |e: Expr| {
        when(first.clone().or(up.clone().is_null()))
            .then(null())
            .otherwise(e)
    };
    (keep(plus), keep(minus), keep(tr))
}

fn di_pair(high: Expr, low: Expr, close: Expr, period: usize) -> (Expr, Expr, Expr, Expr) {
    let (pdm, mdm, tr) = directional(high, low, close);
    let (spdm, smdm, str_) = (wilder(pdm, period), wilder(mdm, period), wilder(tr, period));
    let pdi = div_or(f(100.0) * spdm.clone(), str_.clone(), 0.0);
    let mdi = div_or(f(100.0) * smdm.clone(), str_, 0.0);
    (spdm, smdm, pdi, mdi)
}

fn dx_expr(pdi: Expr, mdi: Expr) -> Expr {
    div_or(f(100.0) * abs(pdi.clone() - mdi.clone()), pdi + mdi, 0.0)
}

/// Directional movement suite `(+DM, -DM, +DI, -DI, DX, ADX)`; the DM outputs are Wilder sums
/// (`period` times the Wilder average).
#[allow(clippy::type_complexity)]
pub fn adx_suite(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    outputs!(
        eval(&[high, low, close], |c| {
            let (spdm, smdm, pdi, mdi) = di_pair(c[0].clone(), c[1].clone(), c[2].clone(), period);
            let dx = dx_expr(pdi.clone(), mdi.clone());
            let adx = wilder(dx.clone(), period);
            let p = f(period as f64);
            vec![spdm * p.clone(), smdm * p, pdi, mdi, dx, adx]
        }),
        a,
        b,
        c,
        d,
        e,
        g
    )
}

/// ADX rating: the mean of the ADX now and `period - 1` bars ago.
pub fn adxr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        let (_, _, pdi, mdi) = di_pair(c[0].clone(), c[1].clone(), c[2].clone(), period);
        let adx = wilder(dx_expr(pdi, mdi), period);
        (adx.clone() + shift(adx, period as i64 - 1)) / f(2.0)
    })
}

/// Aroon `(up, down)` in `[0, 100]` over a window of `period + 1` bars.
pub fn aroon(high: &[f64], low: &[f64], period: usize) -> (Vec<f64>, Vec<f64>) {
    outputs!(eval(&[high, low], |c| aroon_exprs(c, period)), up, down)
}

fn aroon_exprs(c: &Cols<Expr>, period: usize) -> Vec<Expr> {
    let p = f(period as f64);
    let up = f(100.0) * (p.clone() - bars_since_max(c[0].clone(), period + 1)) / p.clone();
    let down = f(100.0) * (p - bars_since_min(c[1].clone(), period + 1)) / f(period as f64);
    vec![up, down]
}

/// Aroon oscillator: up minus down.
pub fn aroon_osc(high: &[f64], low: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low], |c| {
        let mut e = aroon_exprs(c, period).into_iter();
        let up = e.next().unwrap_or_else(null);
        let down = e.next().unwrap_or_else(null);
        up - down
    })
}

/// Percentage price oscillator: `100 * (ema_fast - ema_slow) / ema_slow`.
pub fn ppo(data: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let s = ema(c[0].clone(), slow);
        f(100.0) * (ema(c[0].clone(), fast) - s.clone()) / s
    })
}

/// Absolute price oscillator: `ema_fast - ema_slow`.
pub fn apo(data: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        ema(c[0].clone(), fast) - ema(c[0].clone(), slow)
    })
}

/// TRIX: one-bar percentage change of a triple EMA.
pub fn trix(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let t = ema(ema(ema(c[0].clone(), period), period), period);
        f(100.0) * (t.clone() - shift(t.clone(), 1)) / shift(t, 1)
    })
}

/// Chande momentum oscillator: `2 * rsi - 100`.
pub fn cmo(data: &[f64], period: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        f(2.0) * rsi_expr(c[0].clone(), period) - f(100.0)
    })
}

/// True strength index: double-smoothed momentum over double-smoothed absolute momentum.
pub fn tsi(data: &[f64], slow: usize, fast: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        let d = c[0].clone() - shift(c[0].clone(), 1);
        let num = ema(ema(d.clone(), slow), fast);
        let den = ema(ema(abs(d), slow), fast);
        f(100.0) * num / den
    })
}

/// Ultimate oscillator (three weighted averages of buying pressure over true range).
pub fn ultimate_osc(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    p1: usize,
    p2: usize,
    p3: usize,
) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        let prev = shift(c[2].clone(), 1);
        let tl = min2(c[1].clone(), prev.clone());
        let th = max2(c[0].clone(), prev);
        let bp = c[2].clone() - tl.clone();
        let tr = th - tl;
        let ratio = |p: usize| div_or(super::rsum(bp.clone(), p), super::rsum(tr.clone(), p), 0.0);
        (f(4.0) * ratio(p1) + f(2.0) * ratio(p2) + ratio(p3)) / f(7.0) * f(100.0)
    })
}

/// Awesome oscillator: fast minus slow SMA of the median price.
pub fn awesome_osc(high: &[f64], low: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    eval1(&[high, low], |c| {
        let mp = (c[0].clone() + c[1].clone()) / f(2.0);
        sma(mp.clone(), fast) - sma(mp, slow)
    })
}

/// Vortex indicator `(+VI, -VI)`.
pub fn vortex(high: &[f64], low: &[f64], close: &[f64], period: usize) -> (Vec<f64>, Vec<f64>) {
    outputs!(
        eval(&[high, low, close], |c| {
            let (_, _, tr) = directional(c[0].clone(), c[1].clone(), c[2].clone());
            let vp = abs(c[0].clone() - shift(c[1].clone(), 1));
            let vm = abs(c[1].clone() - shift(c[0].clone(), 1));
            let str_ = super::rsum(tr, period);
            vec![
                div_or(super::rsum(vp, period), str_.clone(), f64::NAN),
                div_or(super::rsum(vm, period), str_, f64::NAN),
            ]
        }),
        plus,
        minus
    )
}

/// Choppiness index in `[0, 100]`.
pub fn choppiness(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    eval1(&[high, low, close], |c| {
        let tr = true_range(c[0].clone(), c[1].clone(), c[2].clone());
        let range = rmax(c[0].clone(), period) - rmin(c[1].clone(), period);
        let ratio = super::rsum(tr, period) / range.clone();
        let log10 = |e: Expr| e.log(f(10.0));
        when(range.gt(f(0.0)))
            .then(f(100.0) * log10(ratio) / f(libm::log10(period as f64)))
            .otherwise(null())
    })
}

/// Elder ray `(bull power, bear power)`: high and low minus the EMA of the close.
pub fn elder_ray(high: &[f64], low: &[f64], close: &[f64], span: usize) -> (Vec<f64>, Vec<f64>) {
    outputs!(
        eval(&[high, low, close], |c| {
            let e = ema(c[2].clone(), span);
            vec![c[0].clone() - e.clone(), c[1].clone() - e]
        }),
        bull,
        bear
    )
}

/// Balance of power: `(close - open) / (high - low)`, `0` on a zero range.
pub fn bop(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    eval1(&[open, high, low, close], |c| {
        let range = c[1].clone() - c[2].clone();
        when(range.clone().gt(f(0.0)))
            .then((c[3].clone() - c[0].clone()) / range)
            .otherwise(f(0.0))
    })
}

/// Coppock curve: a WMA of the sum of two rates of change.
pub fn coppock(data: &[f64], wma_period: usize, roc1: usize, roc2: usize) -> Vec<f64> {
    eval1(&[data], |c| {
        wma(
            roc_expr(c[0].clone(), roc1) + roc_expr(c[0].clone(), roc2),
            wma_period,
        )
    })
}

/// Squeeze momentum `(squeeze_on, momentum)`: `squeeze_on` is `1` when the Bollinger Bands sit
/// inside the Keltner channel; the momentum is the end-point of a linear regression of the close
/// minus the mid of the highest-high / lowest-low and the SMA (a baseline taken at the newest bar).
pub fn squeeze(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    bb_w: usize,
    bb_k: f64,
    kc_w: usize,
    kc_m: f64,
) -> (Vec<f64>, Vec<f64>) {
    let w = bb_w.max(kc_w).max(2);
    outputs!(
        eval(&[high, low, close], |c| {
            let mid = sma(c[2].clone(), bb_w);
            let sd = rstd(c[2].clone(), bb_w, 0);
            let (bb_u, bb_l) = (mid.clone() + f(bb_k) * sd.clone(), mid - f(bb_k) * sd);
            let atr = sma(true_range(c[0].clone(), c[1].clone(), c[2].clone()), kc_w);
            let kmid = ema(c[2].clone(), kc_w);
            let (kc_u, kc_l) = (kmid.clone() + f(kc_m) * atr.clone(), kmid - f(kc_m) * atr);
            let on = when(bb_u.clone().is_null().or(kc_u.clone().is_null()))
                .then(null())
                .otherwise(
                    when(bb_l.gt(kc_l).and(bb_u.lt(kc_u)))
                        .then(f(1.0))
                        .otherwise(f(0.0)),
                );
            let baseline = ((rmax(c[0].clone(), w) + rmin(c[1].clone(), w)) / f(2.0)
                + sma(c[2].clone(), w))
                / f(2.0);
            vec![on, linreg_end(c[2].clone(), w) - baseline]
        }),
        on,
        momentum
    )
}

/// End-point of the least-squares line through the last `window` values (`x = 0..window-1`).
pub fn linreg_end(y: Expr, window: usize) -> Expr {
    let n = window as f64;
    let mean_x = (n - 1.0) / 2.0;
    let var_x: f64 = (0..window).map(|i| (i as f64 - mean_x).powi(2)).sum();
    let weights: Vec<f64> = (0..window).map(|i| (i as f64 - mean_x) / var_x).collect();
    let slope = wsum(y.clone(), &weights);
    sma(y, window) + slope * f(mean_x)
}
