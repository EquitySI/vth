//! Volatility indicator kernels (Spec 05, sections 4.3 and 5).

use super::trend::ema;
use super::{at, set_at};

/// True Range (matches TA-Lib TRANGE).
pub fn trange(high: &[f64], low: &[f64], close: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n == 0 {
        return out;
    }
    set_at(&mut out, 0, at(high, 0) - at(low, 0));
    for i in 1..n {
        let h = at(high, i);
        let l = at(low, i);
        let prev_c = at(close, i - 1);
        let val = libm::fmax(
            h - l,
            libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
        );
        set_at(&mut out, i, val);
    }
    out
}

/// Average True Range (matches TA-Lib ATR).
pub fn atr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return out;
    }
    let p_f = period as f64;
    let mut tr_sum = 0.0;
    for i in 1..=period {
        let h = at(high, i);
        let l = at(low, i);
        let prev_c = at(close, i - 1);
        let tr = libm::fmax(
            h - l,
            libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
        );
        tr_sum += tr;
    }
    let mut cur_atr = tr_sum / p_f;
    set_at(&mut out, period, cur_atr);
    for i in (period + 1)..n {
        let h = at(high, i);
        let l = at(low, i);
        let prev_c = at(close, i - 1);
        let tr = libm::fmax(
            h - l,
            libm::fmax(libm::fabs(h - prev_c), libm::fabs(l - prev_c)),
        );
        cur_atr = (cur_atr * (p_f - 1.0) + tr) / p_f;
        set_at(&mut out, i, cur_atr);
    }
    out
}

/// Normalized Average True Range (matches TA-Lib NATR).
pub fn natr(high: &[f64], low: &[f64], close: &[f64], period: usize) -> Vec<f64> {
    let atr_vals = atr(high, low, close, period);
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    for i in 0..n {
        let a = at(&atr_vals, i);
        let c = at(close, i);
        if a.is_finite() && c.is_finite() && c != 0.0 {
            set_at(&mut out, i, (a / c) * 100.0);
        }
    }
    out
}

/// Realized Volatility: rolling std of log returns annualized.
pub fn realized_vol(close: &[f64], window: usize, periods_per_year: f64) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= window || window < 2 {
        return out;
    }
    let mut log_ret = vec![f64::NAN; n];
    for i in 1..n {
        let c_cur = at(close, i);
        let c_prev = at(close, i - 1);
        if c_cur > 0.0 && c_prev > 0.0 {
            set_at(&mut log_ret, i, libm::log(c_cur / c_prev));
        }
    }
    let factor = libm::sqrt(periods_per_year);
    let denom = (window - 1) as f64;
    for i in window..n {
        let mut sum = 0.0;
        for j in 0..window {
            sum += at(&log_ret, i - j);
        }
        let mean = sum / (window as f64);
        let mut sum_sq = 0.0;
        for j in 0..window {
            let d = at(&log_ret, i - j) - mean;
            sum_sq += d * d;
        }
        let std_dev = libm::sqrt(sum_sq / denom);
        set_at(&mut out, i, std_dev * factor);
    }
    out
}

/// Parkinson volatility.
pub fn parkinson(high: &[f64], low: &[f64], window: usize, periods_per_year: f64) -> Vec<f64> {
    let n = high.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let factor = libm::sqrt(periods_per_year / (4.0 * libm::log(2.0)));
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut sum_sq = 0.0;
        for j in 0..window {
            let h = at(high, i - j);
            let l = at(low, i - j);
            if h > 0.0 && l > 0.0 {
                let term = libm::log(h / l);
                sum_sq += term * term;
            }
        }
        set_at(&mut out, i, libm::sqrt(sum_sq / w_f) * factor);
    }
    out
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
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let factor = libm::sqrt(periods_per_year);
    let w_f = window as f64;
    let log2_term = 2.0 * libm::log(2.0) - 1.0;
    for i in (window - 1)..n {
        let mut sum = 0.0;
        for j in 0..window {
            let o = at(open, i - j);
            let h = at(high, i - j);
            let l = at(low, i - j);
            let c = at(close, i - j);
            if o > 0.0 && h > 0.0 && l > 0.0 && c > 0.0 {
                let log_hl = libm::log(h / l);
                let log_co = libm::log(c / o);
                let term = 0.5 * (log_hl * log_hl) - log2_term * (log_co * log_co);
                sum += term;
            }
        }
        set_at(&mut out, i, libm::sqrt(libm::fmax(0.0, sum / w_f)) * factor);
    }
    out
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
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let factor = libm::sqrt(periods_per_year);
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut sum = 0.0;
        for j in 0..window {
            let o = at(open, i - j);
            let h = at(high, i - j);
            let l = at(low, i - j);
            let c = at(close, i - j);
            if o > 0.0 && h > 0.0 && l > 0.0 && c > 0.0 {
                let term =
                    libm::log(h / c) * libm::log(h / o) + libm::log(l / c) * libm::log(l / o);
                sum += term;
            }
        }
        set_at(&mut out, i, libm::sqrt(libm::fmax(0.0, sum / w_f)) * factor);
    }
    out
}

/// Yang-Zhang volatility.
pub fn yang_zhang(
    open: &[f64],
    high: &[f64],
    low: &[f64],
    close: &[f64],
    window: usize,
    periods_per_year: f64,
) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= window || window < 2 {
        return out;
    }
    let k = 0.34 / (1.34 + ((window + 1) as f64) / ((window - 1) as f64));
    let factor = libm::sqrt(periods_per_year);
    let denom = (window - 1) as f64;
    let w_f = window as f64;

    for i in window..n {
        let mut sum_o = 0.0;
        let mut sum_c = 0.0;
        let mut o_ret = Vec::with_capacity(window);
        let mut c_ret = Vec::with_capacity(window);
        for j in 0..window {
            let idx = i - j;
            let o = at(open, idx);
            let prev_c = at(close, idx - 1);
            let c = at(close, idx);
            let r_o = if o > 0.0 && prev_c > 0.0 {
                libm::log(o / prev_c)
            } else {
                0.0
            };
            let r_c = if c > 0.0 && o > 0.0 {
                libm::log(c / o)
            } else {
                0.0
            };
            sum_o += r_o;
            sum_c += r_c;
            o_ret.push(r_o);
            c_ret.push(r_c);
        }
        let mean_o = sum_o / w_f;
        let mean_c = sum_c / w_f;
        let mut var_o = 0.0;
        let mut var_c = 0.0;
        for j in 0..window {
            let do_ = at(&o_ret, j) - mean_o;
            let dc_ = at(&c_ret, j) - mean_c;
            var_o += do_ * do_;
            var_c += dc_ * dc_;
        }
        var_o /= denom;
        var_c /= denom;

        let mut sum_rs = 0.0;
        for j in 0..window {
            let idx = i - j;
            let o = at(open, idx);
            let h = at(high, idx);
            let l = at(low, idx);
            let c = at(close, idx);
            if o > 0.0 && h > 0.0 && l > 0.0 && c > 0.0 {
                sum_rs += libm::log(h / c) * libm::log(h / o) + libm::log(l / c) * libm::log(l / o);
            }
        }
        let var_rs = sum_rs / denom;
        let total_var = var_o + k * var_c + (1.0 - k) * var_rs;
        set_at(&mut out, i, libm::sqrt(libm::fmax(0.0, total_var)) * factor);
    }
    out
}

/// Chaikin Volatility.
pub fn chaikin_vol(high: &[f64], low: &[f64], window: usize, change_window: usize) -> Vec<f64> {
    let n = high.len();
    let mut hl_diff = Vec::with_capacity(n);
    for i in 0..n {
        hl_diff.push(at(high, i) - at(low, i));
    }
    let hl_ema = ema(&hl_diff, window);
    let mut out = vec![f64::NAN; n];
    for i in change_window..n {
        let cur = at(&hl_ema, i);
        let past = at(&hl_ema, i - change_window);
        if cur.is_finite() && past.is_finite() && past != 0.0 {
            set_at(&mut out, i, ((cur - past) / past) * 100.0);
        }
    }
    out
}

/// Ulcer Index.
pub fn ulcer_index(close: &[f64], window: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut max_c = at(close, i);
        for j in 1..window {
            let c = at(close, i - j);
            if c > max_c {
                max_c = c;
            }
        }
        let mut sum_sq = 0.0;
        for j in 0..window {
            let c = at(close, i - j);
            if max_c > 0.0 {
                let r = 100.0 * (c - max_c) / max_c;
                sum_sq += r * r;
            }
        }
        set_at(&mut out, i, libm::sqrt(sum_sq / w_f));
    }
    out
}

/// Mass Index.
pub fn mass_index(high: &[f64], low: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    let n = high.len();
    let mut diff = Vec::with_capacity(n);
    for i in 0..n {
        diff.push(at(high, i) - at(low, i));
    }
    let ema1 = ema(&diff, fast);
    let ema2 = ema(&ema1, fast);
    let mut ratio = vec![f64::NAN; n];
    for i in 0..n {
        let e1 = at(&ema1, i);
        let e2 = at(&ema2, i);
        if e1.is_finite() && e2.is_finite() && e2 != 0.0 {
            set_at(&mut ratio, i, e1 / e2);
        }
    }
    let mut out = vec![f64::NAN; n];
    if n >= slow && slow > 0 {
        for i in (slow - 1)..n {
            let mut sum = 0.0;
            let mut all_valid = true;
            for j in 0..slow {
                let r = at(&ratio, i - j);
                if r.is_finite() {
                    sum += r;
                } else {
                    all_valid = false;
                    break;
                }
            }
            if all_valid {
                set_at(&mut out, i, sum);
            }
        }
    }
    out
}
