//! Trend and moving average kernels (Spec 05, sections 4.1 and 5).

use super::{at, set_at};

/// Simple Moving Average.
pub fn sma(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let mut sum = 0.0;
    for i in 0..window {
        sum += at(data, i);
    }
    set_at(&mut out, window - 1, sum / (window as f64));
    for i in window..n {
        sum += at(data, i) - at(data, i - window);
        set_at(&mut out, i, sum / (window as f64));
    }
    out
}

/// Exponential Moving Average (matches TA-Lib EMA).
pub fn ema(data: &[f64], span: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < span || span == 0 {
        return out;
    }
    let alpha = 2.0 / ((span as f64) + 1.0);
    let mut s = 0.0;
    for i in 0..span {
        s += at(data, i);
    }
    s /= span as f64;
    set_at(&mut out, span - 1, s);
    for i in span..n {
        s = alpha * at(data, i) + (1.0 - alpha) * s;
        set_at(&mut out, i, s);
    }
    out
}

/// Weighted Moving Average.
pub fn wma(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let denom = (window * (window + 1)) as f64 / 2.0;
    for i in (window - 1)..n {
        let mut dot = 0.0;
        for j in 0..window {
            dot += at(data, i + 1 + j - window) * ((j + 1) as f64);
        }
        set_at(&mut out, i, dot / denom);
    }
    out
}

/// Double Exponential Moving Average (matches TA-Lib DEMA).
pub fn dema(data: &[f64], span: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if span == 0 {
        return out;
    }
    let k1 = span - 1;
    let lookback = 2 * k1;
    if n <= lookback {
        return out;
    }
    let ema1 = ema(data, span);
    let sub1: Vec<f64> = ema1
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub1.len() < span {
        return out;
    }
    let ema2_sub = ema(&sub1, span);
    for (i, &val2) in ema2_sub.iter().enumerate() {
        if val2.is_finite() {
            let orig_idx = k1 + i;
            let val1 = at(&ema1, orig_idx);
            if orig_idx < n && val1.is_finite() {
                set_at(&mut out, orig_idx, 2.0 * val1 - val2);
            }
        }
    }
    out
}

/// Triple Exponential Moving Average (matches TA-Lib TEMA).
pub fn tema(data: &[f64], span: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if span == 0 {
        return out;
    }
    let k1 = span - 1;
    let lookback = 3 * k1;
    if n <= lookback {
        return out;
    }
    let ema1 = ema(data, span);
    let sub1: Vec<f64> = ema1
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub1.len() < span {
        return out;
    }
    let ema2_sub = ema(&sub1, span);
    let sub2: Vec<f64> = ema2_sub
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub2.len() < span {
        return out;
    }
    let ema3_sub = ema(&sub2, span);
    for (i, &val3) in ema3_sub.iter().enumerate() {
        if val3.is_finite() {
            let orig_idx = 2 * k1 + i;
            let val1 = at(&ema1, orig_idx);
            let val2 = at(&ema2_sub, k1 + i);
            if orig_idx < n && val1.is_finite() && val2.is_finite() {
                set_at(&mut out, orig_idx, 3.0 * val1 - 3.0 * val2 + val3);
            }
        }
    }
    out
}

/// Triangular Moving Average (matches TA-Lib TRIMA).
pub fn trima(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let (w1, w2) = if window % 2 == 0 {
        (window / 2, window / 2 + 1)
    } else {
        (window.div_ceil(2), window.div_ceil(2))
    };
    let s1 = sma(data, w1);
    let valid_start = w1 - 1;
    if n < valid_start + w2 {
        return out;
    }
    let sub_data: Vec<f64> = s1
        .iter()
        .skip(valid_start)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    let s2 = sma(&sub_data, w2);
    for (i, &val) in s2.iter().enumerate() {
        if val.is_finite() {
            set_at(&mut out, valid_start + i, val);
        }
    }
    out
}

/// Hull Moving Average.
pub fn hma(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window < 2 {
        return out;
    }
    let half_w = window / 2;
    let sqrt_w = libm::sqrt(window as f64) as usize;
    let sqrt_w = if sqrt_w < 1 { 1 } else { sqrt_w };

    let wma_full = wma(data, window);
    let wma_half = wma(data, half_w);

    let mut diff = vec![f64::NAN; n];
    for i in 0..n {
        let hf = at(&wma_half, i);
        let fl = at(&wma_full, i);
        if hf.is_finite() && fl.is_finite() {
            set_at(&mut diff, i, 2.0 * hf - fl);
        }
    }
    let valid_start = window - 1;
    if n < valid_start + sqrt_w {
        return out;
    }
    let sub_diff: Vec<f64> = diff
        .iter()
        .skip(valid_start)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    let hma_sub = wma(&sub_diff, sqrt_w);
    for (i, &val) in hma_sub.iter().enumerate() {
        if val.is_finite() {
            set_at(&mut out, valid_start + i, val);
        }
    }
    out
}

/// Zero-Lag Exponential Moving Average.
pub fn zlema(data: &[f64], span: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < span || span == 0 {
        return out;
    }
    let lag = (span - 1) / 2;
    let mut adjusted = vec![f64::NAN; n];
    for i in lag..n {
        let cur = at(data, i);
        let past = at(data, i - lag);
        if cur.is_finite() && past.is_finite() {
            set_at(&mut adjusted, i, 2.0 * cur - past);
        }
    }
    let sub: Vec<f64> = adjusted
        .iter()
        .skip(lag)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    let sub_ema = ema(&sub, span);
    for (i, &val) in sub_ema.iter().enumerate() {
        if val.is_finite() {
            set_at(&mut out, lag + i, val);
        }
    }
    out
}

/// Tillson T3 Moving Average (matches TA-Lib T3).
pub fn t3(data: &[f64], span: usize, vfactor: f64) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if span == 0 {
        return out;
    }
    let k1 = span - 1;
    let lookback = 6 * k1;
    if n <= lookback {
        return out;
    }

    let e1 = ema(data, span);
    let sub1: Vec<f64> = e1
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub1.len() < span {
        return out;
    }

    let e2 = ema(&sub1, span);
    let sub2: Vec<f64> = e2
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub2.len() < span {
        return out;
    }

    let e3 = ema(&sub2, span);
    let sub3: Vec<f64> = e3
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub3.len() < span {
        return out;
    }

    let e4 = ema(&sub3, span);
    let sub4: Vec<f64> = e4
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub4.len() < span {
        return out;
    }

    let e5 = ema(&sub4, span);
    let sub5: Vec<f64> = e5
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub5.len() < span {
        return out;
    }

    let e6 = ema(&sub5, span);

    let v2 = vfactor * vfactor;
    let v3 = v2 * vfactor;
    let c1 = -v3;
    let c2 = 3.0 * v2 + 3.0 * v3;
    let c3 = -6.0 * v2 - 3.0 * vfactor - 3.0 * v3;
    let c4 = 1.0 + 3.0 * vfactor + v3 + 3.0 * v2;

    for (i, &val6) in e6.iter().enumerate() {
        if val6.is_finite() {
            let orig_idx = 5 * k1 + i;
            let val5 = at(&e5, k1 + i);
            let val4 = at(&e4, 2 * k1 + i);
            let val3 = at(&e3, 3 * k1 + i);
            if orig_idx < n && val5.is_finite() && val4.is_finite() && val3.is_finite() {
                set_at(
                    &mut out,
                    orig_idx,
                    c1 * val6 + c2 * val5 + c3 * val4 + c4 * val3,
                );
            }
        }
    }
    out
}

/// Arnaud Legoux Moving Average (ALMA).
pub fn alma(data: &[f64], window: usize, offset: f64, sigma: f64) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let m = offset * ((window - 1) as f64);
    let s = (window as f64) / sigma;
    let mut weights = Vec::with_capacity(window);
    let mut w_sum = 0.0;
    for i in 0..window {
        let diff = (i as f64) - m;
        let w = libm::exp(-(diff * diff) / (2.0 * s * s));
        weights.push(w);
        w_sum += w;
    }

    for i in (window - 1)..n {
        let mut sum = 0.0;
        for j in 0..window {
            let w = at(&weights, j);
            sum += at(data, i + 1 + j - window) * w;
        }
        set_at(&mut out, i, sum / w_sum);
    }
    out
}

/// Kaufman Adaptive Moving Average (matches TA-Lib KAMA).
pub fn kama(data: &[f64], period: usize, fast_span: usize, slow_span: usize) -> Vec<f64> {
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

/// Bollinger Bands (matches TA-Lib BBANDS).
#[allow(clippy::type_complexity)]
pub fn bollinger(
    data: &[f64],
    window: usize,
    k: f64,
    ddof: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = data.len();
    let mut upper = vec![f64::NAN; n];
    let mut mid = vec![f64::NAN; n];
    let mut lower = vec![f64::NAN; n];
    let mut pct_b = vec![f64::NAN; n];
    let mut bandwidth = vec![f64::NAN; n];

    if n < window || window == 0 {
        return (upper, mid, lower, pct_b, bandwidth);
    }
    let mid_vals = sma(data, window);
    let denom_var = if window > ddof {
        (window - ddof) as f64
    } else {
        1.0
    };

    for i in (window - 1)..n {
        let m = at(&mid_vals, i);
        if m.is_finite() {
            let mut sum_sq = 0.0;
            for j in 0..window {
                let d = at(data, i + 1 + j - window) - m;
                sum_sq += d * d;
            }
            let std_dev = libm::sqrt(sum_sq / denom_var);
            let u = m + k * std_dev;
            let l = m - k * std_dev;
            set_at(&mut mid, i, m);
            set_at(&mut upper, i, u);
            set_at(&mut lower, i, l);
            let bw = if m != 0.0 { (u - l) / m } else { 0.0 };
            set_at(&mut bandwidth, i, bw);
            let pb = if (u - l) != 0.0 {
                (at(data, i) - l) / (u - l)
            } else {
                0.5
            };
            set_at(&mut pct_b, i, pb);
        }
    }
    (upper, mid, lower, pct_b, bandwidth)
}

/// Donchian Channels.
pub fn donchian(high: &[f64], low: &[f64], window: usize) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = high.len();
    let mut upper = vec![f64::NAN; n];
    let mut mid = vec![f64::NAN; n];
    let mut lower = vec![f64::NAN; n];
    if n < window || window == 0 {
        return (upper, mid, lower);
    }
    for i in (window - 1)..n {
        let mut hh = at(high, i);
        let mut ll = at(low, i);
        for j in 1..window {
            let h = at(high, i - j);
            let l = at(low, i - j);
            if h > hh {
                hh = h;
            }
            if l < ll {
                ll = l;
            }
        }
        set_at(&mut upper, i, hh);
        set_at(&mut lower, i, ll);
        set_at(&mut mid, i, (hh + ll) / 2.0);
    }
    (upper, mid, lower)
}

/// Keltner Channels.
pub fn keltner(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    window: usize,
    mult: f64,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut upper = vec![f64::NAN; n];
    let mut mid = vec![f64::NAN; n];
    let mut lower = vec![f64::NAN; n];

    let ema_close = ema(close, window);
    let mut tr = vec![f64::NAN; n];
    if n > 0 {
        set_at(&mut tr, 0, at(high, 0) - at(low, 0));
        for i in 1..n {
            let h = at(high, i);
            let l = at(low, i);
            let prev_c = at(close, i - 1);
            let tr_val = libm::fmax(
                h - l,
                libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
            );
            set_at(&mut tr, i, tr_val);
        }
    }
    let atr_vals = sma(&tr, window);

    for i in (window - 1)..n {
        let m = at(&ema_close, i);
        let a = at(&atr_vals, i);
        if m.is_finite() && a.is_finite() {
            set_at(&mut mid, i, m);
            set_at(&mut upper, i, m + mult * a);
            set_at(&mut lower, i, m - mult * a);
        }
    }
    (upper, mid, lower)
}

/// Supertrend indicator.
pub fn supertrend(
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

/// Parabolic SAR (matches TA-Lib SAR).
pub fn psar(high: &[f64], low: &[f64], af_step: f64, af_max: f64) -> Vec<f64> {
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

/// Ichimoku Kinko Hyo.
#[allow(clippy::type_complexity)]
pub fn ichimoku(
    high: &[f64],
    low: &[f64],
    tenkan: usize,
    kijun: usize,
    senkou_b: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = high.len();
    let mut t_line = vec![f64::NAN; n];
    let mut k_line = vec![f64::NAN; n];
    let mut span_a = vec![f64::NAN; n];
    let mut span_b = vec![f64::NAN; n];

    let calc_mid = |h_s: &[f64], l_s: &[f64], p: usize| -> Vec<f64> {
        let mut res = vec![f64::NAN; n];
        if n >= p && p > 0 {
            for i in (p - 1)..n {
                let mut hh = at(h_s, i);
                let mut ll = at(l_s, i);
                for j in 1..p {
                    let h = at(h_s, i - j);
                    let l = at(l_s, i - j);
                    if h > hh {
                        hh = h;
                    }
                    if l < ll {
                        ll = l;
                    }
                }
                set_at(&mut res, i, (hh + ll) / 2.0);
            }
        }
        res
    };

    t_line = calc_mid(high, low, tenkan);
    k_line = calc_mid(high, low, kijun);
    span_b = calc_mid(high, low, senkou_b);

    for i in 0..n {
        let t = at(&t_line, i);
        let k = at(&k_line, i);
        if t.is_finite() && k.is_finite() {
            set_at(&mut span_a, i, (t + k) / 2.0);
        }
    }

    (t_line, k_line, span_a, span_b)
}

/// ATR Bands.
pub fn atr_bands(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
    mult: f64,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut upper = vec![f64::NAN; n];
    let mut mid = vec![f64::NAN; n];
    let mut lower = vec![f64::NAN; n];

    let sma_close = sma(close, period);
    let mut tr = vec![0.0; n];
    if n > 0 {
        set_at(&mut tr, 0, at(high, 0) - at(low, 0));
        for i in 1..n {
            let h = at(high, i);
            let l = at(low, i);
            let prev_c = at(close, i - 1);
            let tr_val = libm::fmax(
                h - l,
                libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
            );
            set_at(&mut tr, i, tr_val);
        }
    }
    let atr_vals = sma(&tr, period);

    for i in (period - 1)..n {
        let m = at(&sma_close, i);
        let a = at(&atr_vals, i);
        if m.is_finite() && a.is_finite() {
            set_at(&mut mid, i, m);
            set_at(&mut upper, i, m + mult * a);
            set_at(&mut lower, i, m - mult * a);
        }
    }
    (upper, mid, lower)
}

/// Chande Kroll Stop.
pub fn chande_kroll_stop(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
    mult: f64,
    stop_period: usize,
) -> (Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut long_stop = vec![f64::NAN; n];
    let mut short_stop = vec![f64::NAN; n];

    let mut tr = vec![0.0; n];
    if n > 0 {
        set_at(&mut tr, 0, at(high, 0) - at(low, 0));
        for i in 1..n {
            let h = at(high, i);
            let l = at(low, i);
            let prev_c = at(close, i - 1);
            let tr_val = libm::fmax(
                h - l,
                libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
            );
            set_at(&mut tr, i, tr_val);
        }
    }
    let mut atr = vec![f64::NAN; n];
    if n >= period && period > 0 {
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
    }

    let mut raw_high_stop = vec![f64::NAN; n];
    let mut raw_low_stop = vec![f64::NAN; n];

    for i in (period - 1)..n {
        let a = at(&atr, i);
        let mut hh = at(high, i);
        let mut ll = at(low, i);
        for j in 1..period {
            let h = at(high, i - j);
            let l = at(low, i - j);
            if h > hh {
                hh = h;
            }
            if l < ll {
                ll = l;
            }
        }
        if a.is_finite() {
            set_at(&mut raw_high_stop, i, hh - mult * a);
            set_at(&mut raw_low_stop, i, ll + mult * a);
        }
    }

    let start = period - 1 + stop_period - 1;
    if n > start {
        for i in start..n {
            let mut max_l = at(&raw_high_stop, i);
            let mut min_s = at(&raw_low_stop, i);
            for j in 1..stop_period {
                let l_val = at(&raw_high_stop, i - j);
                let s_val = at(&raw_low_stop, i - j);
                if l_val > max_l {
                    max_l = l_val;
                }
                if s_val < min_s {
                    min_s = s_val;
                }
            }
            set_at(&mut long_stop, i, max_l);
            set_at(&mut short_stop, i, min_s);
        }
    }

    (long_stop, short_stop)
}
