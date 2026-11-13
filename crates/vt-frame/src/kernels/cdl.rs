//! Candlestick pattern recognition kernels matching TA-Lib (Spec 05, section 5).

use super::{at, set_at};

/// Doji pattern recognition.
pub fn cdl_doji(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    if n <= 10 {
        return out;
    }
    let mut range_sum = 0.0;
    for i in 0..10 {
        range_sum += at(high, i) - at(low, i);
    }
    for i in 10..n {
        let body = libm::fabs(at(close, i) - at(open, i));
        let threshold = 0.1 * (range_sum / 10.0);
        if body <= threshold {
            set_at(&mut out, i, 100.0);
        }
        range_sum += (at(high, i) - at(low, i)) - (at(high, i - 10) - at(low, i - 10));
    }
    out
}

/// Hammer pattern recognition.
pub fn cdl_hammer(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_sum = 0.0;
    for i in (lookback - 10)..lookback {
        body_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut shadow_vs_sum = 0.0;
    for i in (lookback - 10)..lookback {
        shadow_vs_sum += at(high, i) - at(low, i);
    }
    let mut near_sum = 0.0;
    for i in (lookback - 1 - 5)..(lookback - 1) {
        near_sum += at(high, i) - at(low, i);
    }
    for i in lookback..n {
        let o_i = at(open, i);
        let h_i = at(high, i);
        let l_i = at(low, i);
        let c_i = at(close, i);
        let body = libm::fabs(c_i - o_i);
        let upper = h_i - libm::fmax(o_i, c_i);
        let lower = libm::fmin(o_i, c_i) - l_i;

        let body_th = body_sum / 10.0;
        let shadow_th = 0.1 * (shadow_vs_sum / 10.0);
        let near_th = 0.2 * (near_sum / 5.0);

        if body < body_th
            && lower > body
            && upper < shadow_th
            && libm::fmin(o_i, c_i) <= at(low, i - 1) + near_th
        {
            set_at(&mut out, i, 100.0);
        }

        body_sum += body - libm::fabs(at(close, i - 10) - at(open, i - 10));
        shadow_vs_sum += (h_i - l_i) - (at(high, i - 10) - at(low, i - 10));
        near_sum += (at(high, i - 1) - at(low, i - 1)) - (at(high, i - 6) - at(low, i - 6));
    }
    out
}

/// Hanging Man pattern recognition.
pub fn cdl_hangingman(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_sum = 0.0;
    for i in 1..11 {
        body_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut shadow_sum = 0.0;
    for i in 1..11 {
        shadow_sum += at(high, i) - at(low, i);
    }
    let mut near_sum = 0.0;
    for i in 5..10 {
        near_sum += at(high, i) - at(low, i);
    }
    for i in lookback..n {
        let o_i = at(open, i);
        let h_i = at(high, i);
        let l_i = at(low, i);
        let c_i = at(close, i);
        let body = libm::fabs(c_i - o_i);
        let upper = h_i - libm::fmax(o_i, c_i);
        let lower = libm::fmin(o_i, c_i) - l_i;

        let body_th = body_sum / 10.0;
        let shadow_th = 0.1 * (shadow_sum / 10.0);
        let near_th = 0.2 * (near_sum / 5.0);

        if body < body_th
            && lower > body
            && upper < shadow_th
            && libm::fmin(o_i, c_i) >= at(high, i - 1) - near_th
        {
            set_at(&mut out, i, -100.0);
        }

        body_sum += body - libm::fabs(at(close, i - 10) - at(open, i - 10));
        shadow_sum += (h_i - l_i) - (at(high, i - 10) - at(low, i - 10));
        near_sum += (at(high, i - 1) - at(low, i - 1)) - (at(high, i - 6) - at(low, i - 6));
    }
    out
}

/// Shooting Star pattern recognition.
pub fn cdl_shootingstar(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_sum = 0.0;
    for i in 1..11 {
        body_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut shadow_sum = 0.0;
    for i in 1..11 {
        shadow_sum += at(high, i) - at(low, i);
    }
    for i in lookback..n {
        let o_i = at(open, i);
        let h_i = at(high, i);
        let l_i = at(low, i);
        let c_i = at(close, i);
        let body = libm::fabs(c_i - o_i);
        let upper = h_i - libm::fmax(o_i, c_i);
        let lower = libm::fmin(o_i, c_i) - l_i;

        let body_th = body_sum / 10.0;
        let shadow_th = 0.1 * (shadow_sum / 10.0);

        let prev_o = at(open, i - 1);
        let prev_c = at(close, i - 1);

        if body < body_th
            && upper > body
            && lower < shadow_th
            && libm::fmin(o_i, c_i) > libm::fmax(prev_o, prev_c)
        {
            set_at(&mut out, i, -100.0);
        }

        body_sum += body - libm::fabs(at(close, i - 10) - at(open, i - 10));
        shadow_sum += (h_i - l_i) - (at(high, i - 10) - at(low, i - 10));
    }
    out
}

/// Inverted Hammer pattern recognition.
pub fn cdl_invertedhammer(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_sum = 0.0;
    for i in 1..11 {
        body_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut shadow_sum = 0.0;
    for i in 1..11 {
        shadow_sum += at(high, i) - at(low, i);
    }
    for i in lookback..n {
        let o_i = at(open, i);
        let h_i = at(high, i);
        let l_i = at(low, i);
        let c_i = at(close, i);
        let body = libm::fabs(c_i - o_i);
        let upper = h_i - libm::fmax(o_i, c_i);
        let lower = libm::fmin(o_i, c_i) - l_i;

        let body_th = body_sum / 10.0;
        let shadow_th = 0.1 * (shadow_sum / 10.0);

        let prev_o = at(open, i - 1);
        let prev_c = at(close, i - 1);

        if body < body_th
            && upper > body
            && lower < shadow_th
            && libm::fmax(o_i, c_i) < libm::fmin(prev_o, prev_c)
        {
            set_at(&mut out, i, 100.0);
        }

        body_sum += body - libm::fabs(at(close, i - 10) - at(open, i - 10));
        shadow_sum += (h_i - l_i) - (at(high, i - 10) - at(low, i - 10));
    }
    out
}

/// Engulfing pattern (+100 Bullish, -100 Bearish).
pub fn cdl_engulfing(open: &[f64], _high: &[f64], _low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    if n < 2 {
        return out;
    }
    for i in 1..n {
        let o1 = at(open, i - 1);
        let c1 = at(close, i - 1);
        let o2 = at(open, i);
        let c2 = at(close, i);
        let bullish = (c1 < o1) && (c2 >= o1) && (o2 <= c1);
        let bearish = (c1 >= o1) && (c2 < o2) && (o2 >= c1) && (c2 <= o1);
        if bullish {
            set_at(&mut out, i, 100.0);
        } else if bearish {
            set_at(&mut out, i, -100.0);
        }
    }
    out
}

/// Harami pattern (+100 Bullish, -100 Bearish).
pub fn cdl_harami(open: &[f64], _high: &[f64], _low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_long_sum = 0.0;
    for i in 0..10 {
        body_long_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut body_short_sum = 0.0;
    for i in 1..11 {
        body_short_sum += libm::fabs(at(close, i) - at(open, i));
    }
    for i in lookback..n {
        let o_i = at(open, i);
        let c_i = at(close, i);
        let prev_o = at(open, i - 1);
        let prev_c = at(close, i - 1);

        let long_th = body_long_sum / 10.0;
        let short_th = body_short_sum / 10.0;

        let prev_body = libm::fabs(prev_c - prev_o);
        let cur_body = libm::fabs(c_i - o_i);
        let prev_color = if prev_c >= prev_o { 1.0 } else { -1.0 };

        if prev_body > long_th
            && cur_body <= short_th
            && libm::fmax(o_i, c_i) < libm::fmax(prev_o, prev_c)
            && libm::fmin(o_i, c_i) > libm::fmin(prev_o, prev_c)
        {
            set_at(&mut out, i, -prev_color * 100.0);
        }

        body_long_sum +=
            libm::fabs(prev_c - prev_o) - libm::fabs(at(close, i - 11) - at(open, i - 11));
        body_short_sum += cur_body - libm::fabs(at(close, i - 10) - at(open, i - 10));
    }
    out
}

/// Morning Star pattern (+100).
pub fn cdl_morningstar(open: &[f64], _high: &[f64], _low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 12;
    if n <= lookback {
        return out;
    }
    let mut body_long_sum = 0.0;
    for i in 0..10 {
        body_long_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut body_short_sum = 0.0;
    for i in 1..11 {
        body_short_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut body_short2_sum = 0.0;
    for i in 2..12 {
        body_short2_sum += libm::fabs(at(close, i) - at(open, i));
    }
    for i in lookback..n {
        let o_a = at(open, i - 2);
        let c_a = at(close, i - 2);
        let o_b = at(open, i - 1);
        let c_b = at(close, i - 1);
        let o_c = at(open, i);
        let c_c = at(close, i);

        let long_th = body_long_sum / 10.0;
        let short_th = body_short_sum / 10.0;
        let short2_th = body_short2_sum / 10.0;

        let body_a = libm::fabs(c_a - o_a);
        let body_b = libm::fabs(c_b - o_b);
        let body_c = libm::fabs(c_c - o_c);

        if (c_a < o_a)
            && body_a > long_th
            && body_b <= short_th
            && libm::fmax(o_b, c_b) < libm::fmin(o_a, c_a)
            && (c_c >= o_c)
            && body_c > short2_th
            && c_c > c_a + body_a * 0.3
        {
            set_at(&mut out, i, 100.0);
        }

        body_long_sum += body_a - libm::fabs(at(close, i - 12) - at(open, i - 12));
        body_short_sum += body_b - libm::fabs(at(close, i - 11) - at(open, i - 11));
        body_short2_sum += body_c - libm::fabs(at(close, i - 10) - at(open, i - 10));
    }
    out
}

/// Evening Star pattern (-100).
pub fn cdl_eveningstar(open: &[f64], _high: &[f64], _low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 12;
    if n <= lookback {
        return out;
    }
    let mut body_long_sum = 0.0;
    for i in 0..10 {
        body_long_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut body_short_sum = 0.0;
    for i in 1..11 {
        body_short_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut body_short2_sum = 0.0;
    for i in 2..12 {
        body_short2_sum += libm::fabs(at(close, i) - at(open, i));
    }
    for i in lookback..n {
        let o_a = at(open, i - 2);
        let c_a = at(close, i - 2);
        let o_b = at(open, i - 1);
        let c_b = at(close, i - 1);
        let o_c = at(open, i);
        let c_c = at(close, i);

        let long_th = body_long_sum / 10.0;
        let short_th = body_short_sum / 10.0;
        let short2_th = body_short2_sum / 10.0;

        let body_a = libm::fabs(c_a - o_a);
        let body_b = libm::fabs(c_b - o_b);
        let body_c = libm::fabs(c_c - o_c);

        if (c_a >= o_a)
            && body_a > long_th
            && body_b <= short_th
            && libm::fmin(o_b, c_b) > libm::fmax(o_a, c_a)
            && (c_c < o_c)
            && body_c > short2_th
            && c_c < c_a - body_a * 0.3
        {
            set_at(&mut out, i, -100.0);
        }

        body_long_sum += body_a - libm::fabs(at(close, i - 12) - at(open, i - 12));
        body_short_sum += body_b - libm::fabs(at(close, i - 11) - at(open, i - 11));
        body_short2_sum += body_c - libm::fabs(at(close, i - 10) - at(open, i - 10));
    }
    out
}

/// Piercing pattern (+100).
pub fn cdl_piercing(open: &[f64], _high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_prev_sum = 0.0;
    for i in 0..10 {
        body_prev_sum += libm::fabs(at(close, i) - at(open, i));
    }
    let mut body_cur_sum = 0.0;
    for i in 1..11 {
        body_cur_sum += libm::fabs(at(close, i) - at(open, i));
    }
    for i in lookback..n {
        let o_prev = at(open, i - 1);
        let c_prev = at(close, i - 1);
        let l_prev = at(low, i - 1);
        let o_cur = at(open, i);
        let c_cur = at(close, i);

        let long_prev_th = body_prev_sum / 10.0;
        let long_cur_th = body_cur_sum / 10.0;

        let body_prev = libm::fabs(c_prev - o_prev);
        let body_cur = libm::fabs(c_cur - o_cur);

        if (c_prev < o_prev)
            && body_prev > long_prev_th
            && (c_cur >= o_cur)
            && body_cur > long_cur_th
            && o_cur < l_prev
            && c_cur < o_prev
            && c_cur > c_prev + body_prev * 0.5
        {
            set_at(&mut out, i, 100.0);
        }

        body_prev_sum += body_prev - libm::fabs(at(close, i - 11) - at(open, i - 11));
        body_cur_sum += body_cur - libm::fabs(at(close, i - 10) - at(open, i - 10));
    }
    out
}

/// Dark Cloud Cover pattern (-100).
pub fn cdl_darkcloudcover(open: &[f64], high: &[f64], _low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 11;
    if n <= lookback {
        return out;
    }
    let mut body_long_sum = 0.0;
    for i in 0..10 {
        body_long_sum += libm::fabs(at(close, i) - at(open, i));
    }
    for i in lookback..n {
        let o_prev = at(open, i - 1);
        let c_prev = at(close, i - 1);
        let h_prev = at(high, i - 1);
        let o_cur = at(open, i);
        let c_cur = at(close, i);

        let long_th = body_long_sum / 10.0;
        let body_prev = libm::fabs(c_prev - o_prev);

        if (c_prev >= o_prev)
            && body_prev > long_th
            && (c_cur < o_cur)
            && o_cur > h_prev
            && c_cur > o_prev
            && c_cur < c_prev - body_prev * 0.5
        {
            set_at(&mut out, i, -100.0);
        }

        body_long_sum += body_prev - libm::fabs(at(close, i - 11) - at(open, i - 11));
    }
    out
}

/// Marubozu pattern (+100 or -100).
pub fn cdl_marubozu(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    if n <= 10 {
        return out;
    }
    let mut body_sum = 0.0;
    let mut range_sum = 0.0;
    for i in 0..10 {
        body_sum += libm::fabs(at(close, i) - at(open, i));
        range_sum += at(high, i) - at(low, i);
    }
    for i in 10..n {
        let o_i = at(open, i);
        let h_i = at(high, i);
        let l_i = at(low, i);
        let c_i = at(close, i);
        let body = libm::fabs(c_i - o_i);
        let hl = h_i - l_i;
        let upper = h_i - libm::fmax(o_i, c_i);
        let lower = libm::fmin(o_i, c_i) - l_i;

        let body_th = body_sum / 10.0;
        let shadow_th = 0.1 * (range_sum / 10.0);

        if body > body_th && upper < shadow_th && lower < shadow_th {
            set_at(&mut out, i, if c_i >= o_i { 100.0 } else { -100.0 });
        }

        body_sum += body - libm::fabs(at(close, i - 10) - at(open, i - 10));
        range_sum += hl - (at(high, i - 10) - at(low, i - 10));
    }
    out
}

/// Three Advancing White Soldiers (+100).
pub fn cdl_3whitesoldiers(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 12;
    if n <= lookback {
        return out;
    }
    let mut shadow_sum = [0.0; 3];
    for i in 0..10 {
        shadow_sum[0] += at(high, i) - at(low, i);
        shadow_sum[1] += at(high, i + 1) - at(low, i + 1);
        shadow_sum[2] += at(high, i + 2) - at(low, i + 2);
    }
    let mut near_sum = [0.0; 2];
    for i in 0..5 {
        near_sum[0] += at(high, i + 5) - at(low, i + 5);
        near_sum[1] += at(high, i + 6) - at(low, i + 6);
    }
    let mut far_sum = near_sum;
    let mut body_short_sum = 0.0;
    for i in 2..12 {
        body_short_sum += libm::fabs(at(close, i) - at(open, i));
    }
    for i in lookback..n {
        let o_a = at(open, i - 2);
        let h_a = at(high, i - 2);
        let l_a = at(low, i - 2);
        let c_a = at(close, i - 2);

        let o_b = at(open, i - 1);
        let h_b = at(high, i - 1);
        let l_b = at(low, i - 1);
        let c_b = at(close, i - 1);

        let o_c = at(open, i);
        let h_c = at(high, i);
        let l_c = at(low, i);
        let c_c = at(close, i);

        let shadow0 = 0.1 * (shadow_sum[0] / 10.0);
        let shadow1 = 0.1 * (shadow_sum[1] / 10.0);
        let shadow2 = 0.1 * (shadow_sum[2] / 10.0);

        let near1 = 0.2 * (near_sum[0] / 5.0);
        let near2 = 0.2 * (near_sum[1] / 5.0);

        let far1 = 0.6 * (far_sum[0] / 5.0);
        let far2 = 0.6 * (far_sum[1] / 5.0);

        let body_short = body_short_sum / 10.0;

        let body_a = c_a - o_a;
        let body_b = c_b - o_b;
        let body_c = c_c - o_c;

        let upper_a = h_a - c_a;
        let upper_b = h_b - c_b;
        let upper_c = h_c - c_c;

        if c_a > o_a
            && c_b > o_b
            && c_c > o_c
            && c_b > c_a
            && c_c > c_b
            && upper_a < shadow0
            && upper_b < shadow1
            && upper_c < shadow2
            && o_b > o_a
            && o_b <= c_a + near1
            && o_c > o_b
            && o_c <= c_b + near2
            && body_b > body_a - far1
            && body_c > body_b - far2
            && body_c > body_short
        {
            set_at(&mut out, i, 100.0);
        }

        shadow_sum[0] += (h_a - l_a) - (at(high, i - 12) - at(low, i - 12));
        shadow_sum[1] += (h_b - l_b) - (at(high, i - 11) - at(low, i - 11));
        shadow_sum[2] += (h_c - l_c) - (at(high, i - 10) - at(low, i - 10));

        near_sum[0] += (h_b - l_b) - (at(high, i - 6) - at(low, i - 6));
        near_sum[1] += (h_c - l_c) - (at(high, i - 5) - at(low, i - 5));

        far_sum[0] += (h_b - l_b) - (at(high, i - 6) - at(low, i - 6));
        far_sum[1] += (h_c - l_c) - (at(high, i - 5) - at(low, i - 5));

        body_short_sum += libm::fabs(c_c - o_c) - libm::fabs(at(close, i - 10) - at(open, i - 10));
    }
    out
}

/// Three Black Crows (-100).
pub fn cdl_3blackcrows(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![0.0; n];
    let lookback = 13;
    if n <= lookback {
        return out;
    }
    let mut shadow_sum = [0.0; 3];
    for i in 0..10 {
        shadow_sum[0] += at(high, i) - at(low, i);
        shadow_sum[1] += at(high, i + 1) - at(low, i + 1);
        shadow_sum[2] += at(high, i + 2) - at(low, i + 2);
    }
    for i in lookback..n {
        let o_p3 = at(open, i - 3);
        let c_p3 = at(close, i - 3);

        let o_a = at(open, i - 2);
        let h_a = at(high, i - 2);
        let l_a = at(low, i - 2);
        let c_a = at(close, i - 2);

        let o_b = at(open, i - 1);
        let h_b = at(high, i - 1);
        let l_b = at(low, i - 1);
        let c_b = at(close, i - 1);

        let o_c = at(open, i);
        let h_c = at(high, i);
        let l_c = at(low, i);
        let c_c = at(close, i);

        let shadow0 = 0.1 * (shadow_sum[0] / 10.0);
        let shadow1 = 0.1 * (shadow_sum[1] / 10.0);
        let shadow2 = 0.1 * (shadow_sum[2] / 10.0);

        let lower_a = c_a - l_a;
        let lower_b = c_b - l_b;
        let lower_c = c_c - l_c;

        if c_a < o_a
            && c_b < o_b
            && c_c < o_c
            && c_b < c_a
            && c_c < c_b
            && o_a <= libm::fmax(o_p3, c_p3)
            && o_b <= o_a
            && o_b >= c_a
            && o_c <= o_b
            && o_c >= c_b
            && lower_a < shadow0
            && lower_b < shadow1
            && lower_c < shadow2
        {
            set_at(&mut out, i, -100.0);
        }

        shadow_sum[0] += (h_a - l_a) - (at(high, i - 12) - at(low, i - 12));
        shadow_sum[1] += (h_b - l_b) - (at(high, i - 11) - at(low, i - 11));
        shadow_sum[2] += (h_c - l_c) - (at(high, i - 10) - at(low, i - 10));
    }
    out
}
