//! Candlestick patterns (Spec 05, section 5), as vectorized Polars conditions.
//!
//! A pattern is a boolean expression over shifted copies of the open, high, low and close,
//! compared with shifted rolling averages of the candle body and range (the TA-Lib "candle
//! settings"). The result is `+100` (bullish), `-100` (bearish) or `0`; it is `0`, never null,
//! while the lookback is still filling.

use polars::prelude::*;

use super::{abs, eval1, f, max2, min2, row_index, shift, sma, Cols};

/// One candle series as expressions; `at(k)` is the candle `k` bars ago.
#[derive(Clone)]
struct Candles {
    o: Expr,
    h: Expr,
    l: Expr,
    c: Expr,
}

impl Candles {
    fn new(c: &Cols<Expr>) -> Candles {
        Candles {
            o: c[0].clone(),
            h: c[1].clone(),
            l: c[2].clone(),
            c: c[3].clone(),
        }
    }

    fn at(&self, k: i64) -> Candles {
        Candles {
            o: shift(self.o.clone(), k),
            h: shift(self.h.clone(), k),
            l: shift(self.l.clone(), k),
            c: shift(self.c.clone(), k),
        }
    }

    fn body(&self) -> Expr {
        abs(self.c.clone() - self.o.clone())
    }

    fn range(&self) -> Expr {
        self.h.clone() - self.l.clone()
    }

    fn top(&self) -> Expr {
        max2(self.o.clone(), self.c.clone())
    }

    fn bottom(&self) -> Expr {
        min2(self.o.clone(), self.c.clone())
    }

    fn upper_shadow(&self) -> Expr {
        self.h.clone() - self.top()
    }

    fn lower_shadow(&self) -> Expr {
        self.bottom() - self.l.clone()
    }

    fn bullish(&self) -> Expr {
        self.c.clone().gt_eq(self.o.clone())
    }

    fn bearish(&self) -> Expr {
        self.c.clone().lt(self.o.clone())
    }
}

/// Average of `x` over the `n` bars that end `lag` bars before the current one.
fn avg(x: Expr, n: usize, lag: i64) -> Expr {
    shift(sma(x, n), lag)
}

/// The conjunction of all conditions.
fn all(conditions: Vec<Expr>) -> Expr {
    conditions
        .into_iter()
        .reduce(|a, b| a.and(b))
        .unwrap_or_else(|| lit(true))
}

/// `value` where `cond` holds and the lookback is full, else `0`.
fn signal(cond: Expr, value: f64, lookback: i64) -> Expr {
    when(cond.and(warm(lookback)))
        .then(f(value))
        .otherwise(f(0.0))
}

/// True once `lookback` rows have been seen.
fn warm(lookback: i64) -> Expr {
    row_index().gt_eq(lit(lookback))
}

fn run(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
    build: impl FnOnce(&Candles) -> Expr,
) -> Vec<f64> {
    eval1(&[open, high, low, close], |c| build(&Candles::new(c)))
}

/// Doji: a body at most a tenth of the recent average range.
pub fn cdl_doji(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let thr = f(0.1) * avg(k.range(), 10, 1);
        signal(k.body().lt_eq(thr), 100.0, 10)
    })
}

/// Hammer (bullish): small body, long lower shadow, tiny upper shadow, near the previous low.
pub fn cdl_hammer(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            k.body().lt(avg(k.body(), 10, 1)),
            k.lower_shadow().gt(k.body()),
            k.upper_shadow().lt(f(0.1) * avg(k.range(), 10, 1)),
            k.bottom()
                .lt_eq(p.l.clone() + f(0.2) * avg(k.range(), 5, 2)),
        ]);
        signal(cond, 100.0, 11)
    })
}

/// Hanging man (bearish): the hammer shape near the previous high.
pub fn cdl_hangingman(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            k.body().lt(avg(k.body(), 10, 1)),
            k.lower_shadow().gt(k.body()),
            k.upper_shadow().lt(f(0.1) * avg(k.range(), 10, 1)),
            k.bottom()
                .gt_eq(p.h.clone() - f(0.2) * avg(k.range(), 5, 2)),
        ]);
        signal(cond, -100.0, 11)
    })
}

/// Shooting star (bearish): small body, long upper shadow, gapping up.
pub fn cdl_shootingstar(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            k.body().lt(avg(k.body(), 10, 1)),
            k.upper_shadow().gt(k.body()),
            k.lower_shadow().lt(f(0.1) * avg(k.range(), 10, 1)),
            k.bottom().gt(p.top()),
        ]);
        signal(cond, -100.0, 11)
    })
}

/// Inverted hammer (bullish): small body, long upper shadow, gapping down.
pub fn cdl_invertedhammer(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            k.body().lt(avg(k.body(), 10, 1)),
            k.upper_shadow().gt(k.body()),
            k.lower_shadow().lt(f(0.1) * avg(k.range(), 10, 1)),
            k.top().lt(p.bottom()),
        ]);
        signal(cond, 100.0, 11)
    })
}

/// Engulfing: `+100` bullish, `-100` bearish.
pub fn cdl_engulfing(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let bull = all(vec![
            p.c.clone().lt(p.o.clone()),
            k.c.clone().gt_eq(p.o.clone()),
            k.o.clone().lt_eq(p.c.clone()),
        ]);
        let bear = all(vec![
            p.c.clone().gt_eq(p.o.clone()),
            k.c.clone().lt(k.o.clone()),
            k.o.clone().gt_eq(p.c.clone()),
            k.c.clone().lt_eq(p.o.clone()),
        ]);
        signal(bull.clone(), 100.0, 1) + signal(bull.not().and(bear), -100.0, 1)
    })
}

/// Harami: a small candle inside a long one; the sign opposes the long candle.
pub fn cdl_harami(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            p.body().gt(avg(k.body(), 10, 2)),
            k.body().lt_eq(avg(k.body(), 10, 1)),
            k.top().lt(p.top()),
            k.bottom().gt(p.bottom()),
        ]);
        let value = when(p.bullish()).then(f(-100.0)).otherwise(f(100.0));
        when(cond.and(warm(11))).then(value).otherwise(f(0.0))
    })
}

/// Morning star (bullish three-candle reversal).
pub fn cdl_morningstar(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let (a, b) = (k.at(2), k.at(1));
        let cond = all(vec![
            a.bearish(),
            a.body().gt(avg(k.body(), 10, 3)),
            b.body().lt_eq(avg(k.body(), 10, 2)),
            b.top().lt(a.bottom()),
            k.bullish(),
            k.body().gt(avg(k.body(), 10, 1)),
            k.c.clone().gt(a.c.clone() + a.body() * f(0.3)),
        ]);
        signal(cond, 100.0, 12)
    })
}

/// Evening star (bearish three-candle reversal).
pub fn cdl_eveningstar(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let (a, b) = (k.at(2), k.at(1));
        let cond = all(vec![
            a.bullish(),
            a.body().gt(avg(k.body(), 10, 3)),
            b.body().lt_eq(avg(k.body(), 10, 2)),
            b.bottom().gt(a.top()),
            k.bearish(),
            k.body().gt(avg(k.body(), 10, 1)),
            k.c.clone().lt(a.c.clone() - a.body() * f(0.3)),
        ]);
        signal(cond, -100.0, 12)
    })
}

/// Piercing line (bullish).
pub fn cdl_piercing(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            p.bearish(),
            p.body().gt(avg(k.body(), 10, 2)),
            k.bullish(),
            k.body().gt(avg(k.body(), 10, 1)),
            k.o.clone().lt(p.l.clone()),
            k.c.clone().lt(p.o.clone()),
            k.c.clone().gt(p.c.clone() + p.body() * f(0.5)),
        ]);
        signal(cond, 100.0, 11)
    })
}

/// Dark cloud cover (bearish).
pub fn cdl_darkcloudcover(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let p = k.at(1);
        let cond = all(vec![
            p.bullish(),
            p.body().gt(avg(k.body(), 10, 2)),
            k.bearish(),
            k.o.clone().gt(p.h.clone()),
            k.c.clone().gt(p.o.clone()),
            k.c.clone().lt(p.c.clone() - p.body() * f(0.5)),
        ]);
        signal(cond, -100.0, 11)
    })
}

/// Marubozu: a long body with almost no shadows; `+100` white, `-100` black.
pub fn cdl_marubozu(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let shadow = f(0.1) * avg(k.range(), 10, 1);
        let cond = all(vec![
            k.body().gt(avg(k.body(), 10, 1)),
            k.upper_shadow().lt(shadow.clone()),
            k.lower_shadow().lt(shadow),
        ]);
        signal(cond.clone().and(k.bullish()), 100.0, 10)
            + signal(cond.and(k.bullish().not()), -100.0, 10)
    })
}

/// Three advancing white soldiers (bullish).
pub fn cdl_3whitesoldiers(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let (a, b) = (k.at(2), k.at(1));
        let very_short = |lag: i64| f(0.1) * avg(k.range(), 10, lag);
        let near = |lag: i64| f(0.2) * avg(k.range(), 5, lag);
        let far = |lag: i64| f(0.6) * avg(k.range(), 5, lag);
        let body = |x: &Candles| x.c.clone() - x.o.clone();
        let cond = all(vec![
            a.bullish().and(a.c.clone().gt(a.o.clone())),
            b.c.clone().gt(b.o.clone()),
            k.c.clone().gt(k.o.clone()),
            b.c.clone().gt(a.c.clone()),
            k.c.clone().gt(b.c.clone()),
            (a.h.clone() - a.c.clone()).lt(very_short(3)),
            (b.h.clone() - b.c.clone()).lt(very_short(2)),
            (k.h.clone() - k.c.clone()).lt(very_short(1)),
            b.o.clone().gt(a.o.clone()),
            b.o.clone().lt_eq(a.c.clone() + near(3)),
            k.o.clone().gt(b.o.clone()),
            k.o.clone().lt_eq(b.c.clone() + near(2)),
            body(&b).gt(body(&a) - far(3)),
            body(k).gt(body(&b) - far(2)),
            body(k).gt(avg(k.body(), 10, 1)),
        ]);
        signal(cond, 100.0, 12)
    })
}

/// Three black crows (bearish).
pub fn cdl_3blackcrows(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    run(open, high, low, close, |k| {
        let (p3, a, b) = (k.at(3), k.at(2), k.at(1));
        let very_short = |lag: i64| f(0.1) * avg(k.range(), 10, lag);
        let cond = all(vec![
            a.c.clone().lt(a.o.clone()),
            b.c.clone().lt(b.o.clone()),
            k.c.clone().lt(k.o.clone()),
            b.c.clone().lt(a.c.clone()),
            k.c.clone().lt(b.c.clone()),
            a.o.clone().lt_eq(p3.top()),
            b.o.clone().lt_eq(a.o.clone()),
            b.o.clone().gt_eq(a.c.clone()),
            k.o.clone().lt_eq(b.o.clone()),
            k.o.clone().gt_eq(b.c.clone()),
            (a.c.clone() - a.l.clone()).lt(very_short(3)),
            (b.c.clone() - b.l.clone()).lt(very_short(2)),
            (k.c.clone() - k.l.clone()).lt(very_short(1)),
        ]);
        signal(cond, -100.0, 13)
    })
}
