//! Momentum indicator kernels (Spec 05, sections 4.2 and 5).

use super::trend::{ema, sma, wma};
use super::{at, set_at};

/// Relative Strength Index (matches TA-Lib RSI).
pub fn rsi(data: &[f64], period: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return out;
    }

    let mut sum_gain = 0.0;
    let mut sum_loss = 0.0;

    for i in 1..=period {
        let diff = at(data, i) - at(data, i - 1);
        if diff > 0.0 {
            sum_gain += diff;
        } else {
            sum_loss -= diff;
        }
    }

    let mut avg_gain = sum_gain / (period as f64);
    let mut avg_loss = sum_loss / (period as f64);

    if avg_loss == 0.0 {
        set_at(&mut out, period, 100.0);
    } else {
        let rs = avg_gain / avg_loss;
        set_at(&mut out, period, 100.0 - (100.0 / (1.0 + rs)));
    }

    let p_f = period as f64;
    for i in (period + 1)..n {
        let diff = at(data, i) - at(data, i - 1);
        let gain = if diff > 0.0 { diff } else { 0.0 };
        let loss = if diff < 0.0 { -diff } else { 0.0 };
        avg_gain = (avg_gain * (p_f - 1.0) + gain) / p_f;
        avg_loss = (avg_loss * (p_f - 1.0) + loss) / p_f;
        if avg_loss == 0.0 {
            set_at(&mut out, i, if avg_gain > 0.0 { 100.0 } else { 0.0 });
        } else {
            let rs = avg_gain / avg_loss;
            set_at(&mut out, i, 100.0 - (100.0 / (1.0 + rs)));
        }
    }
    out
}

/// MACD: (macd_line, signal_line, histogram) (matches TA-Lib MACD).
pub fn macd(
    data: &[f64],
    mut fast: usize,
    mut slow: usize,
    signal: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = data.len();
    let mut macd_line = vec![f64::NAN; n];
    let mut signal_line = vec![f64::NAN; n];
    let mut hist = vec![f64::NAN; n];

    if fast > slow {
        std::mem::swap(&mut fast, &mut slow);
    }
    if fast == 0 || slow == 0 || signal == 0 {
        return (macd_line, signal_line, hist);
    }

    let lookback_slow = slow - 1;
    let lookback_signal = signal - 1;
    let lookback_total = lookback_slow + lookback_signal;

    if n <= lookback_total {
        return (macd_line, signal_line, hist);
    }

    let k_slow = 2.0 / ((slow as f64) + 1.0);
    let mut s_slow = 0.0;
    for i in 0..slow {
        s_slow += at(data, i);
    }
    s_slow /= slow as f64;
    let mut slow_ema_vals = Vec::with_capacity(n - slow + 1);
    slow_ema_vals.push(s_slow);
    for i in slow..n {
        s_slow = k_slow * (at(data, i) - s_slow) + s_slow;
        slow_ema_vals.push(s_slow);
    }

    let k_fast = 2.0 / ((fast as f64) + 1.0);
    let fast_start = slow - fast;
    let mut s_fast = 0.0;
    for i in fast_start..(fast_start + fast) {
        s_fast += at(data, i);
    }
    s_fast /= fast as f64;
    let mut fast_ema_vals = Vec::with_capacity(n - slow + 1);
    fast_ema_vals.push(s_fast);
    for i in (fast_start + fast)..n {
        s_fast = k_fast * (at(data, i) - s_fast) + s_fast;
        fast_ema_vals.push(s_fast);
    }

    let macd_len = slow_ema_vals.len();
    let mut macd_vals = Vec::with_capacity(macd_len);
    for i in 0..macd_len {
        macd_vals.push(at(&fast_ema_vals, i) - at(&slow_ema_vals, i));
    }

    let k_sig = 2.0 / ((signal as f64) + 1.0);
    let mut s_sig = 0.0;
    for i in 0..signal {
        s_sig += at(&macd_vals, i);
    }
    s_sig /= signal as f64;
    let mut sig_vals = Vec::with_capacity(macd_len - signal + 1);
    sig_vals.push(s_sig);
    for i in signal..macd_len {
        s_sig = k_sig * (at(&macd_vals, i) - s_sig) + s_sig;
        sig_vals.push(s_sig);
    }

    for (i, &sig_val) in sig_vals.iter().enumerate() {
        let orig_idx = lookback_total + i;
        let macd_val = at(&macd_vals, lookback_signal + i);
        set_at(&mut macd_line, orig_idx, macd_val);
        set_at(&mut signal_line, orig_idx, sig_val);
        set_at(&mut hist, orig_idx, macd_val - sig_val);
    }

    (macd_line, signal_line, hist)
}

/// Rate of Change (percent).
pub fn roc(data: &[f64], period: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return out;
    }
    for i in period..n {
        let prev = at(data, i - period);
        if prev != 0.0 && prev.is_finite() {
            set_at(&mut out, i, ((at(data, i) - prev) / prev) * 100.0);
        }
    }
    out
}

/// Momentum (difference).
pub fn mom(data: &[f64], period: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return out;
    }
    for i in period..n {
        let prev = at(data, i - period);
        let cur = at(data, i);
        if prev.is_finite() && cur.is_finite() {
            set_at(&mut out, i, cur - prev);
        }
    }
    out
}

fn rolling_sma_with_start(data: &[f64], start: usize, window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if window == 0 || start + window > n {
        return out;
    }
    let first_valid = start + window - 1;
    let mut sum = 0.0;
    for j in 0..window {
        sum += at(data, start + j);
    }
    set_at(&mut out, first_valid, sum / (window as f64));
    for i in (first_valid + 1)..n {
        sum += at(data, i) - at(data, i - window);
        set_at(&mut out, i, sum / (window as f64));
    }
    out
}

/// Slow Stochastic (%K, %D).
pub fn stoch(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    k_period: usize,
    k_smooth: usize,
    d_smooth: usize,
) -> (Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut fastk = vec![f64::NAN; n];
    if n < k_period || k_period == 0 {
        return (vec![f64::NAN; n], vec![f64::NAN; n]);
    }

    for i in (k_period - 1)..n {
        let mut hh = at(high, i);
        let mut ll = at(low, i);
        for j in 1..k_period {
            let h = at(high, i - j);
            let l = at(low, i - j);
            if h > hh {
                hh = h;
            }
            if l < ll {
                ll = l;
            }
        }
        let rng = hh - ll;
        let c = at(close, i);
        let val = if rng != 0.0 {
            ((c - ll) / rng) * 100.0
        } else {
            0.0
        };
        set_at(&mut fastk, i, val);
    }

    let slowk = rolling_sma_with_start(&fastk, k_period - 1, k_smooth);
    let start_slowk = (k_period - 1) + (k_smooth - 1);
    let slowd = rolling_sma_with_start(&slowk, start_slowk, d_smooth);
    (slowk, slowd)
}

/// Williams %R in [-100, 0].
pub fn willr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < period || period == 0 {
        return out;
    }
    for i in (period - 1)..n {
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
        let rng = hh - ll;
        let c = at(close, i);
        let val = if rng != 0.0 {
            ((hh - c) / rng) * -100.0
        } else {
            0.0
        };
        set_at(&mut out, i, val);
    }
    out
}

/// Commodity Channel Index (CCI).
pub fn cci(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < period || period == 0 {
        return out;
    }
    let mut tp = Vec::with_capacity(n);
    for i in 0..n {
        tp.push((at(high, i) + at(low, i) + at(close, i)) / 3.0);
    }
    let tp_sma = sma(&tp, period);
    for i in (period - 1)..n {
        let m = at(&tp_sma, i);
        if m.is_finite() {
            let mut mean_dev = 0.0;
            for j in 0..period {
                mean_dev += libm::fabs(at(&tp, i - j) - m);
            }
            mean_dev /= period as f64;
            let val = if mean_dev != 0.0 {
                (at(&tp, i) - m) / (0.015 * mean_dev)
            } else {
                0.0
            };
            set_at(&mut out, i, val);
        }
    }
    out
}

/// Directional movement suite: (p_dm, m_dm, p_di, m_di, dx, adx).
#[allow(clippy::type_complexity)]
pub fn adx_suite(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    period: usize,
) -> (Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut p_dm = vec![f64::NAN; n];
    let mut m_dm = vec![f64::NAN; n];
    let mut p_di = vec![f64::NAN; n];
    let mut m_di = vec![f64::NAN; n];
    let mut dx_out = vec![f64::NAN; n];
    let mut adx_out = vec![f64::NAN; n];

    if n <= period || period == 0 {
        return (p_dm, m_dm, p_di, m_di, dx_out, adx_out);
    }

    let p_f = period as f64;
    let mut prev_h = at(high, 0);
    let mut prev_l = at(low, 0);
    let mut prev_c = at(close, 0);
    let mut prev_pdm = 0.0;
    let mut prev_mdm = 0.0;
    let mut prev_tr = 0.0;

    for i in 1..period {
        let cur_h = at(high, i);
        let cur_l = at(low, i);
        let diff_p = cur_h - prev_h;
        let diff_m = prev_l - cur_l;
        prev_h = cur_h;
        prev_l = cur_l;
        let pdm1 = if diff_p > 0.0 && diff_p > diff_m {
            diff_p
        } else {
            0.0
        };
        let mdm1 = if diff_m > 0.0 && diff_m > diff_p {
            diff_m
        } else {
            0.0
        };
        prev_pdm += pdm1;
        prev_mdm += mdm1;
        let tr = libm::fmax(
            cur_h - cur_l,
            libm::fmax(libm::fabs(cur_h - prev_c), libm::fabs(cur_l - prev_c)),
        );
        prev_tr += tr;
        prev_c = at(close, i);
    }

    set_at(&mut p_dm, period - 1, prev_pdm);
    set_at(&mut m_dm, period - 1, prev_mdm);

    let end_initial_dx = if 2 * period <= n { 2 * period } else { n };
    let mut sum_dx = 0.0;

    for i in period..end_initial_dx {
        let cur_h = at(high, i);
        let cur_l = at(low, i);
        let diff_p = cur_h - prev_h;
        let diff_m = prev_l - cur_l;
        prev_h = cur_h;
        prev_l = cur_l;
        let pdm1 = if diff_p > 0.0 && diff_p > diff_m {
            diff_p
        } else {
            0.0
        };
        let mdm1 = if diff_m > 0.0 && diff_m > diff_p {
            diff_m
        } else {
            0.0
        };
        prev_pdm = prev_pdm - (prev_pdm / p_f) + pdm1;
        prev_mdm = prev_mdm - (prev_mdm / p_f) + mdm1;
        let tr = libm::fmax(
            cur_h - cur_l,
            libm::fmax(libm::fabs(cur_h - prev_c), libm::fabs(cur_l - prev_c)),
        );
        prev_tr = prev_tr - (prev_tr / p_f) + tr;
        prev_c = at(close, i);

        set_at(&mut p_dm, i, prev_pdm);
        set_at(&mut m_dm, i, prev_mdm);
        let pdi = if prev_tr > 0.0 {
            100.0 * (prev_pdm / prev_tr)
        } else {
            0.0
        };
        let mdi = if prev_tr > 0.0 {
            100.0 * (prev_mdm / prev_tr)
        } else {
            0.0
        };
        set_at(&mut p_di, i, pdi);
        set_at(&mut m_di, i, mdi);
        let di_sum = pdi + mdi;
        let dx = if di_sum > 0.0 {
            100.0 * (libm::fabs(pdi - mdi) / di_sum)
        } else {
            0.0
        };
        set_at(&mut dx_out, i, dx);
        sum_dx += dx;
    }

    if n < 2 * period {
        return (p_dm, m_dm, p_di, m_di, dx_out, adx_out);
    }

    let mut prev_adx = sum_dx / p_f;
    set_at(&mut adx_out, 2 * period - 1, prev_adx);

    for i in (2 * period)..n {
        let cur_h = at(high, i);
        let cur_l = at(low, i);
        let diff_p = cur_h - prev_h;
        let diff_m = prev_l - cur_l;
        prev_h = cur_h;
        prev_l = cur_l;
        let pdm1 = if diff_p > 0.0 && diff_p > diff_m {
            diff_p
        } else {
            0.0
        };
        let mdm1 = if diff_m > 0.0 && diff_m > diff_p {
            diff_m
        } else {
            0.0
        };
        prev_pdm = prev_pdm - (prev_pdm / p_f) + pdm1;
        prev_mdm = prev_mdm - (prev_mdm / p_f) + mdm1;
        let tr = libm::fmax(
            cur_h - cur_l,
            libm::fmax(libm::fabs(cur_h - prev_c), libm::fabs(cur_l - prev_c)),
        );
        prev_tr = prev_tr - (prev_tr / p_f) + tr;
        prev_c = at(close, i);

        set_at(&mut p_dm, i, prev_pdm);
        set_at(&mut m_dm, i, prev_mdm);
        let pdi = if prev_tr > 0.0 {
            100.0 * (prev_pdm / prev_tr)
        } else {
            0.0
        };
        let mdi = if prev_tr > 0.0 {
            100.0 * (prev_mdm / prev_tr)
        } else {
            0.0
        };
        set_at(&mut p_di, i, pdi);
        set_at(&mut m_di, i, mdi);
        let di_sum = pdi + mdi;
        let dx = if di_sum > 0.0 {
            100.0 * (libm::fabs(pdi - mdi) / di_sum)
        } else {
            0.0
        };
        set_at(&mut dx_out, i, dx);
        prev_adx = (prev_adx * (p_f - 1.0) + dx) / p_f;
        set_at(&mut adx_out, i, prev_adx);
    }

    (p_dm, m_dm, p_di, m_di, dx_out, adx_out)
}

/// Average Directional Movement Index Rating (ADXR).
pub fn adxr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    let (_, _, _, _, _, adx_vals) = adx_suite(high, low, close, period);
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    let start = 2 * period - 1 + period - 1;
    for i in start..n {
        let cur = at(&adx_vals, i);
        let prev = at(&adx_vals, i + 1 - period);
        if cur.is_finite() && prev.is_finite() {
            set_at(&mut out, i, (cur + prev) / 2.0);
        }
    }
    out
}

/// Aroon: (aroon_up, aroon_down) in [0, 100].
pub fn aroon(high: &[f64], low: &[f64], period: usize) -> (Vec<f64>, Vec<f64>) {
    let n = high.len();
    let mut aroon_up = vec![f64::NAN; n];
    let mut aroon_down = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return (aroon_up, aroon_down);
    }
    let p_f = period as f64;
    for i in period..n {
        let mut max_idx = 0;
        let mut min_idx = 0;
        let mut max_val = at(high, i - period);
        let mut min_val = at(low, i - period);
        for j in 1..=period {
            let h = at(high, i - period + j);
            let l = at(low, i - period + j);
            if h >= max_val {
                max_val = h;
                max_idx = j;
            }
            if l <= min_val {
                min_val = l;
                min_idx = j;
            }
        }
        set_at(&mut aroon_up, i, ((max_idx as f64) / p_f) * 100.0);
        set_at(&mut aroon_down, i, ((min_idx as f64) / p_f) * 100.0);
    }
    (aroon_up, aroon_down)
}

/// Aroon Oscillator: aroon_up - aroon_down.
pub fn aroon_osc(high: &[f64], low: &[f64], period: usize) -> Vec<f64> {
    let (up, down) = aroon(high, low, period);
    let n = high.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let u = at(&up, i);
        let d = at(&down, i);
        if u.is_finite() && d.is_finite() {
            set_at(&mut out, i, u - d);
        }
    }
    out
}

/// Fast Stochastic: (fastk, fastd).
pub fn stoch_fast(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    k_period: usize,
    d_smooth: usize,
) -> (Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut fastk = vec![f64::NAN; n];
    if n < k_period || k_period == 0 {
        return (fastk, vec![f64::NAN; n]);
    }
    for i in (k_period - 1)..n {
        let mut hh = at(high, i);
        let mut ll = at(low, i);
        for j in 1..k_period {
            let h = at(high, i - j);
            let l = at(low, i - j);
            if h > hh {
                hh = h;
            }
            if l < ll {
                ll = l;
            }
        }
        let rng = hh - ll;
        let c = at(close, i);
        let val = if rng != 0.0 {
            ((c - ll) / rng) * 100.0
        } else {
            0.0
        };
        set_at(&mut fastk, i, val);
    }
    let fastd = rolling_sma_with_start(&fastk, k_period - 1, d_smooth);
    (fastk, fastd)
}

/// Stochastic RSI.
pub fn stoch_rsi(
    data: &[f64],
    period: usize,
    fastk_period: usize,
    fastd_period: usize,
) -> (Vec<f64>, Vec<f64>) {
    let n = data.len();
    let rsi_vals = rsi(data, period);
    let mut fastk = vec![f64::NAN; n];
    if period + fastk_period > n || fastk_period == 0 {
        return (fastk, vec![f64::NAN; n]);
    }
    let start_k = period + fastk_period - 1;
    for i in start_k..n {
        let mut hh = at(&rsi_vals, i);
        let mut ll = at(&rsi_vals, i);
        for j in 1..fastk_period {
            let v = at(&rsi_vals, i - j);
            if v > hh {
                hh = v;
            }
            if v < ll {
                ll = v;
            }
        }
        let rng = hh - ll;
        let c = at(&rsi_vals, i);
        let val = if rng != 0.0 {
            ((c - ll) / rng) * 100.0
        } else {
            0.0
        };
        set_at(&mut fastk, i, val);
    }
    let fastd = rolling_sma_with_start(&fastk, start_k, fastd_period);
    (fastk, fastd)
}

/// Percentage Price Oscillator.
pub fn ppo(data: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    let f = ema(data, fast);
    let s = ema(data, slow);
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let f_val = at(&f, i);
        let s_val = at(&s, i);
        if f_val.is_finite() && s_val.is_finite() && s_val != 0.0 {
            set_at(&mut out, i, ((f_val - s_val) / s_val) * 100.0);
        }
    }
    out
}

/// Absolute Price Oscillator.
pub fn apo(data: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    let f = ema(data, fast);
    let s = ema(data, slow);
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let f_val = at(&f, i);
        let s_val = at(&s, i);
        if f_val.is_finite() && s_val.is_finite() {
            set_at(&mut out, i, f_val - s_val);
        }
    }
    out
}

/// 1-day rate of change of triple EMA (matches TA-Lib TRIX).
pub fn trix(data: &[f64], period: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if period == 0 {
        return out;
    }
    let k1 = period - 1;
    let lookback = 3 * k1 + 1;
    if n <= lookback {
        return out;
    }

    let e1 = ema(data, period);
    let sub1: Vec<f64> = e1
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub1.len() < period {
        return out;
    }
    let e2 = ema(&sub1, period);
    let sub2: Vec<f64> = e2
        .iter()
        .skip(k1)
        .copied()
        .filter(|x| x.is_finite())
        .collect();
    if sub2.len() < period {
        return out;
    }
    let e3 = ema(&sub2, period);

    for i in 1..e3.len() {
        let cur = at(&e3, i);
        let prev = at(&e3, i - 1);
        if cur.is_finite() && prev.is_finite() && prev != 0.0 {
            let orig_idx = 2 * k1 + i;
            if orig_idx < n {
                set_at(&mut out, orig_idx, ((cur - prev) / prev) * 100.0);
            }
        }
    }
    out
}

/// Chande Momentum Oscillator (matches TA-Lib CMO).
pub fn cmo(data: &[f64], period: usize) -> Vec<f64> {
    let rsi_vals = rsi(data, period);
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let r = at(&rsi_vals, i);
        if r.is_finite() {
            set_at(&mut out, i, 2.0 * r - 100.0);
        }
    }
    out
}

/// True Strength Index.
pub fn tsi(data: &[f64], slow: usize, fast: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < 2 {
        return out;
    }
    let mut diff = vec![f64::NAN; n];
    let mut abs_diff = vec![f64::NAN; n];
    set_at(&mut diff, 0, 0.0);
    set_at(&mut abs_diff, 0, 0.0);
    for i in 1..n {
        let d = at(data, i) - at(data, i - 1);
        set_at(&mut diff, i, d);
        set_at(&mut abs_diff, i, libm::fabs(d));
    }
    let d_ema1 = ema(&diff, slow);
    let a_ema1 = ema(&abs_diff, slow);
    let d_ema2 = ema(&d_ema1, fast);
    let a_ema2 = ema(&a_ema1, fast);
    for i in 0..n {
        let num = at(&d_ema2, i);
        let den = at(&a_ema2, i);
        if num.is_finite() && den.is_finite() && den != 0.0 {
            set_at(&mut out, i, (num / den) * 100.0);
        }
    }
    out
}

/// Ultimate Oscillator (matches TA-Lib ULTOSC).
pub fn ultimate_osc(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    p1: usize,
    p2: usize,
    p3: usize,
) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= p3 || p1 == 0 || p2 == 0 || p3 == 0 {
        return out;
    }
    let mut bp = vec![0.0; n];
    let mut tr = vec![0.0; n];
    for i in 1..n {
        let h = at(high, i);
        let l = at(low, i);
        let c = at(close, i);
        let prev_c = at(close, i - 1);
        let tl = libm::fmin(l, prev_c);
        let th = libm::fmax(h, prev_c);
        set_at(&mut bp, i, c - tl);
        set_at(&mut tr, i, th - tl);
    }
    let bp_s1 = rolling_sma_with_start(&bp, 1, p1);
    let tr_s1 = rolling_sma_with_start(&tr, 1, p1);
    let bp_s2 = rolling_sma_with_start(&bp, 1, p2);
    let tr_s2 = rolling_sma_with_start(&tr, 1, p2);
    let bp_s3 = rolling_sma_with_start(&bp, 1, p3);
    let tr_s3 = rolling_sma_with_start(&tr, 1, p3);

    for i in p3..n {
        let tr1 = at(&tr_s1, i);
        let tr2 = at(&tr_s2, i);
        let tr3 = at(&tr_s3, i);
        let r1 = if tr1 != 0.0 { at(&bp_s1, i) / tr1 } else { 0.0 };
        let r2 = if tr2 != 0.0 { at(&bp_s2, i) / tr2 } else { 0.0 };
        let r3 = if tr3 != 0.0 { at(&bp_s3, i) / tr3 } else { 0.0 };
        set_at(&mut out, i, (4.0 * r1 + 2.0 * r2 + r3) / 7.0 * 100.0);
    }
    out
}

/// Awesome Oscillator.
pub fn awesome_osc(high: &[f64], low: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    let n = high.len();
    let mut mp = Vec::with_capacity(n);
    for i in 0..n {
        mp.push((at(high, i) + at(low, i)) / 2.0);
    }
    let s_fast = sma(&mp, fast);
    let s_slow = sma(&mp, slow);
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let f = at(&s_fast, i);
        let s = at(&s_slow, i);
        if f.is_finite() && s.is_finite() {
            set_at(&mut out, i, f - s);
        }
    }
    out
}

/// Vortex Indicator: (plus_vi, minus_vi).
pub fn vortex(high: &[f64], low: &[f64], close: &[f64], period: usize) -> (Vec<f64>, Vec<f64>) {
    let n = close.len();
    let mut plus_vi = vec![f64::NAN; n];
    let mut minus_vi = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return (plus_vi, minus_vi);
    }
    let mut tr = vec![0.0; n];
    let mut vm_plus = vec![0.0; n];
    let mut vm_minus = vec![0.0; n];
    for i in 1..n {
        let h = at(high, i);
        let l = at(low, i);
        let prev_c = at(close, i - 1);
        let prev_h = at(high, i - 1);
        let prev_l = at(low, i - 1);
        let t_val = libm::fmax(
            h - l,
            libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
        );
        set_at(&mut tr, i, t_val);
        set_at(&mut vm_plus, i, libm::fabs(h - prev_l));
        set_at(&mut vm_minus, i, libm::fabs(l - prev_h));
    }
    for i in period..n {
        let mut sum_tr = 0.0;
        let mut sum_vp = 0.0;
        let mut sum_vm = 0.0;
        for j in 0..period {
            sum_tr += at(&tr, i - j);
            sum_vp += at(&vm_plus, i - j);
            sum_vm += at(&vm_minus, i - j);
        }
        if sum_tr != 0.0 {
            set_at(&mut plus_vi, i, sum_vp / sum_tr);
            set_at(&mut minus_vi, i, sum_vm / sum_tr);
        }
    }
    (plus_vi, minus_vi)
}

/// Choppiness Index in [0, 100].
pub fn choppiness(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < period || period == 0 {
        return out;
    }
    let mut tr = vec![0.0; n];
    if n > 0 {
        set_at(&mut tr, 0, at(high, 0) - at(low, 0));
        for i in 1..n {
            let h = at(high, i);
            let l = at(low, i);
            let prev_c = at(close, i - 1);
            let t = libm::fmax(
                h - l,
                libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
            );
            set_at(&mut tr, i, t);
        }
    }
    let log10_n = libm::log10(period as f64);
    for i in (period - 1)..n {
        let mut sum_tr = 0.0;
        let mut max_h = at(high, i);
        let mut min_l = at(low, i);
        for j in 0..period {
            sum_tr += at(&tr, i - j);
            let h = at(high, i - j);
            let l = at(low, i - j);
            if h > max_h {
                max_h = h;
            }
            if l < min_l {
                min_l = l;
            }
        }
        let rng = max_h - min_l;
        if rng > 0.0 && sum_tr > 0.0 {
            let chop = 100.0 * (libm::log10(sum_tr / rng) / log10_n);
            set_at(&mut out, i, chop);
        }
    }
    out
}

/// Elder Ray: (bull_power, bear_power).
pub fn elder_ray(high: &[f64], low: &[f64], close: &[f64], span: usize) -> (Vec<f64>, Vec<f64>) {
    let n = close.len();
    let ema_close = ema(close, span);
    let mut bull = vec![f64::NAN; n];
    let mut bear = vec![f64::NAN; n];
    for i in 0..n {
        let e = at(&ema_close, i);
        if e.is_finite() {
            set_at(&mut bull, i, at(high, i) - e);
            set_at(&mut bear, i, at(low, i) - e);
        }
    }
    (bull, bear)
}

/// Balance of Power (matches TA-Lib BOP).
pub fn bop(open: &[f64], high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let rng = at(high, i) - at(low, i);
        if rng > 0.0 {
            set_at(&mut out, i, (at(close, i) - at(open, i)) / rng);
        } else {
            set_at(&mut out, i, 0.0);
        }
    }
    out
}

/// Coppock Curve.
pub fn coppock(data: &[f64], wma_period: usize, roc1: usize, roc2: usize) -> Vec<f64> {
    let r1 = roc(data, roc1);
    let r2 = roc(data, roc2);
    let n = data.len();
    let mut combined = vec![f64::NAN; n];
    for i in 0..n {
        let v1 = at(&r1, i);
        let v2 = at(&r2, i);
        if v1.is_finite() && v2.is_finite() {
            set_at(&mut combined, i, v1 + v2);
        }
    }
    wma(&combined, wma_period)
}

/// Squeeze Momentum: (squeeze_on, squeeze_momentum).
pub fn squeeze(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    bb_w: usize,
    bb_k: f64,
    kc_w: usize,
    kc_m: f64,
) -> (Vec<f64>, Vec<f64>) {
    let (bb_u, _, bb_l, _, _) = super::trend::bollinger(close, bb_w, bb_k, 0);
    let (kc_u, _, kc_l) = super::trend::keltner(high, low, close, kc_w, kc_m);
    let n = close.len();
    let mut sqz_on = vec![f64::NAN; n];
    let mut sqz_mom = vec![f64::NAN; n];

    let w = if bb_w > kc_w { bb_w } else { kc_w };
    let sma_close = sma(close, w);

    for i in 0..n {
        let bu = at(&bb_u, i);
        let bl = at(&bb_l, i);
        let ku = at(&kc_u, i);
        let kl = at(&kc_l, i);
        if bu.is_finite() && ku.is_finite() {
            let is_on = bl > kl && bu < ku;
            set_at(&mut sqz_on, i, if is_on { 1.0 } else { 0.0 });
        }
    }

    if n >= w && w > 0 {
        let mut x_vals = Vec::with_capacity(w);
        let mut x_sum = 0.0;
        for i in 0..w {
            x_vals.push(i as f64);
            x_sum += i as f64;
        }
        let x_mean = x_sum / (w as f64);

        for i in (w - 1)..n {
            let mut hh = at(high, i);
            let mut ll = at(low, i);
            for j in 1..w {
                let h = at(high, i - j);
                let l = at(low, i - j);
                if h > hh {
                    hh = h;
                }
                if l < ll {
                    ll = l;
                }
            }
            let sc = at(&sma_close, i);
            let baseline = ((hh + ll) / 2.0 + sc) / 2.0;

            let mut cov = 0.0;
            let mut var_x = 0.0;
            let mut y_sum = 0.0;
            for j in 0..w {
                let y = at(close, i + 1 + j - w) - baseline;
                y_sum += y;
            }
            let y_mean = y_sum / (w as f64);
            for j in 0..w {
                let x = at(&x_vals, j) - x_mean;
                let y = (at(close, i + 1 + j - w) - baseline) - y_mean;
                cov += x * y;
                var_x += x * x;
            }
            let slope = if var_x != 0.0 { cov / var_x } else { 0.0 };
            let intercept = y_mean - slope * x_mean;
            set_at(&mut sqz_mom, i, intercept + slope * ((w - 1) as f64));
        }
    }

    (sqz_on, sqz_mom)
}
