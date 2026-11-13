//! Rolling statistics kernels (Spec 05, sections 4.5 and 5).

use super::{at, set_at};

/// Rolling sum.
pub fn sum(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let mut s = 0.0;
    for i in 0..window {
        s += at(data, i);
    }
    set_at(&mut out, window - 1, s);
    for i in window..n {
        s += at(data, i) - at(data, i - window);
        set_at(&mut out, i, s);
    }
    out
}

/// Rolling variance.
pub fn var(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window <= ddof {
        return out;
    }
    let denom = (window - ddof) as f64;
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut s = 0.0;
        for j in 0..window {
            s += at(data, i - j);
        }
        let mean = s / w_f;
        let mut sum_sq = 0.0;
        for j in 0..window {
            let d = at(data, i - j) - mean;
            sum_sq += d * d;
        }
        set_at(&mut out, i, sum_sq / denom);
    }
    out
}

/// Rolling standard deviation.
pub fn std(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    let v = var(data, window, ddof);
    let mut out = vec![f64::NAN; data.len()];
    for (i, &val) in v.iter().enumerate() {
        if val.is_finite() {
            set_at(&mut out, i, libm::sqrt(libm::fmax(0.0, val)));
        }
    }
    out
}

/// Rolling minimum.
pub fn min(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    for i in (window - 1)..n {
        let mut m = at(data, i);
        for j in 1..window {
            let v = at(data, i - j);
            if v < m {
                m = v;
            }
        }
        set_at(&mut out, i, m);
    }
    out
}

/// Rolling maximum.
pub fn max(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    for i in (window - 1)..n {
        let mut m = at(data, i);
        for j in 1..window {
            let v = at(data, i - j);
            if v > m {
                m = v;
            }
        }
        set_at(&mut out, i, m);
    }
    out
}

/// Rolling median.
pub fn median(data: &[f64], window: usize) -> Vec<f64> {
    quantile(data, window, 0.5)
}

/// Rolling argmax (bars since max, in [0, window - 1]).
pub fn argmax(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    for i in (window - 1)..n {
        let mut max_val = at(data, i);
        let mut max_offset = 0;
        for j in 1..window {
            let v = at(data, i - j);
            if v > max_val {
                max_val = v;
                max_offset = j;
            }
        }
        set_at(&mut out, i, max_offset as f64);
    }
    out
}

/// Rolling argmin (bars since min, in [0, window - 1]).
pub fn argmin(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    for i in (window - 1)..n {
        let mut min_val = at(data, i);
        let mut min_offset = 0;
        for j in 1..window {
            let v = at(data, i - j);
            if v < min_val {
                min_val = v;
                min_offset = j;
            }
        }
        set_at(&mut out, i, min_offset as f64);
    }
    out
}

/// Rolling quantile with linear interpolation.
pub fn quantile(data: &[f64], window: usize, q: f64) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let idx_f = q * ((window - 1) as f64);
    let low_idx = idx_f.floor() as usize;
    let high_idx = idx_f.ceil() as usize;
    let frac = idx_f - (low_idx as f64);

    let mut buf = Vec::with_capacity(window);
    for i in (window - 1)..n {
        buf.clear();
        for j in 0..window {
            buf.push(at(data, i - j));
        }
        buf.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let v_low = at(&buf, low_idx);
        let v_high = at(&buf, high_idx);
        let val = v_low + frac * (v_high - v_low);
        set_at(&mut out, i, val);
    }
    out
}

/// Rolling percentile rank of the newest value in [0, 1].
pub fn rank(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let denom = (window - 1) as f64;
    for i in (window - 1)..n {
        let cur = at(data, i);
        let mut count_less = 0.0;
        let mut count_equal = 0.0;
        for j in 0..window {
            let v = at(data, i - j);
            if v < cur {
                count_less += 1.0;
            } else if (v - cur).abs() < 1e-12 {
                count_equal += 1.0;
            }
        }
        let avg_rank = count_less + (count_equal - 1.0) / 2.0;
        let pct = if denom > 0.0 { avg_rank / denom } else { 0.5 };
        set_at(&mut out, i, pct);
    }
    out
}

/// Rolling z-score.
pub fn zscore(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window <= ddof {
        return out;
    }
    let denom = (window - ddof) as f64;
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut s = 0.0;
        for j in 0..window {
            s += at(data, i - j);
        }
        let mean = s / w_f;
        let mut sum_sq = 0.0;
        for j in 0..window {
            let d = at(data, i - j) - mean;
            sum_sq += d * d;
        }
        let std_dev = libm::sqrt(sum_sq / denom);
        let cur = at(data, i);
        let val = if std_dev > 1e-12 {
            (cur - mean) / std_dev
        } else {
            0.0
        };
        set_at(&mut out, i, val);
    }
    out
}

/// Rolling sample skewness.
pub fn skew(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window < 3 {
        return out;
    }
    let w_f = window as f64;
    let factor = w_f / ((w_f - 1.0) * (w_f - 2.0));
    for i in (window - 1)..n {
        let mut s = 0.0;
        for j in 0..window {
            s += at(data, i - j);
        }
        let mean = s / w_f;
        let mut m2 = 0.0;
        let mut m3 = 0.0;
        for j in 0..window {
            let d = at(data, i - j) - mean;
            m2 += d * d;
            m3 += d * d * d;
        }
        let var_val = m2 / (w_f - 1.0);
        let std_val = libm::sqrt(var_val);
        if std_val > 1e-12 {
            let val = factor * m3 / (std_val * std_val * std_val);
            set_at(&mut out, i, val);
        } else {
            set_at(&mut out, i, 0.0);
        }
    }
    out
}

/// Rolling sample excess kurtosis.
pub fn kurtosis(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window < 4 {
        return out;
    }
    let w_f = window as f64;
    let factor1 = (w_f * (w_f + 1.0)) / ((w_f - 1.0) * (w_f - 2.0) * (w_f - 3.0));
    let factor2 = (3.0 * (w_f - 1.0) * (w_f - 1.0)) / ((w_f - 2.0) * (w_f - 3.0));

    for i in (window - 1)..n {
        let mut s = 0.0;
        for j in 0..window {
            s += at(data, i - j);
        }
        let mean = s / w_f;
        let mut m2 = 0.0;
        let mut m4 = 0.0;
        for j in 0..window {
            let d = at(data, i - j) - mean;
            let d2 = d * d;
            m2 += d2;
            m4 += d2 * d2;
        }
        let var_val = m2 / (w_f - 1.0);
        if var_val > 1e-14 {
            let val = factor1 * (m4 / (var_val * var_val)) - factor2;
            set_at(&mut out, i, val);
        } else {
            set_at(&mut out, i, 0.0);
        }
    }
    out
}

/// Rolling correlation.
pub fn corr(x: &[f64], y: &[f64], window: usize) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window < 2 {
        return out;
    }
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut sx = 0.0;
        let mut sy = 0.0;
        for j in 0..window {
            sx += at(x, i - j);
            sy += at(y, i - j);
        }
        let mx = sx / w_f;
        let my = sy / w_f;
        let mut cov = 0.0;
        let mut vx = 0.0;
        let mut vy = 0.0;
        for j in 0..window {
            let dx = at(x, i - j) - mx;
            let dy = at(y, i - j) - my;
            cov += dx * dy;
            vx += dx * dx;
            vy += dy * dy;
        }
        let denom = libm::sqrt(vx * vy);
        let val = if denom > 1e-12 { cov / denom } else { 0.0 };
        set_at(&mut out, i, libm::fmax(-1.0, libm::fmin(1.0, val)));
    }
    out
}

/// Rolling covariance.
pub fn cov(x: &[f64], y: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    let n = x.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window <= ddof {
        return out;
    }
    let denom = (window - ddof) as f64;
    let w_f = window as f64;
    for i in (window - 1)..n {
        let mut sx = 0.0;
        let mut sy = 0.0;
        for j in 0..window {
            sx += at(x, i - j);
            sy += at(y, i - j);
        }
        let mx = sx / w_f;
        let my = sy / w_f;
        let mut cov_val = 0.0;
        for j in 0..window {
            let dx = at(x, i - j) - mx;
            let dy = at(y, i - j) - my;
            cov_val += dx * dy;
        }
        set_at(&mut out, i, cov_val / denom);
    }
    out
}

/// Rolling beta of asset relative to benchmark matching TA-Lib BETA.
pub fn beta(asset: &[f64], benchmark: &[f64], window: usize) -> Vec<f64> {
    let n = libm::fmin(asset.len() as f64, benchmark.len() as f64) as usize;
    let mut out = vec![f64::NAN; n];
    if n <= window || window <= 1 {
        return out;
    }

    let mut r_asset = Vec::with_capacity(n);
    let mut r_bench = Vec::with_capacity(n);
    for i in 1..n {
        let a_prev = at(asset, i - 1);
        let a_cur = at(asset, i);
        let b_prev = at(benchmark, i - 1);
        let b_cur = at(benchmark, i);
        let ra = if a_prev != 0.0 {
            (a_cur - a_prev) / a_prev
        } else {
            0.0
        };
        let rb = if b_prev != 0.0 {
            (b_cur - b_prev) / b_prev
        } else {
            0.0
        };
        r_asset.push(ra);
        r_bench.push(rb);
    }

    let p = window as f64;
    for i in (window - 1)..r_asset.len() {
        let mut sx = 0.0;
        let mut sy = 0.0;
        let mut sxx = 0.0;
        let mut sxy = 0.0;
        for j in 0..window {
            let idx = i - j;
            let x = at(&r_bench, idx);
            let y = at(&r_asset, idx);
            sx += x;
            sy += y;
            sxx += x * x;
            sxy += x * y;
        }
        let denom = p * sxx - sx * sx;
        let val = if denom != 0.0 {
            (p * sxy - sx * sy) / denom
        } else {
            0.0
        };
        set_at(&mut out, i + 1, val);
    }
    out
}

/// Linear decay weighting.
pub fn decay_linear(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let denom = (window * (window + 1)) as f64 / 2.0;
    for i in (window - 1)..n {
        let mut s = 0.0;
        for j in 0..window {
            let w = (window - j) as f64;
            s += at(data, i - j) * w;
        }
        set_at(&mut out, i, s / denom);
    }
    out
}

/// Delay by period bars.
pub fn delay(data: &[f64], period: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if period < n {
        for i in period..n {
            set_at(&mut out, i, at(data, i - period));
        }
    }
    out
}

/// Difference from period bars ago.
pub fn delta(data: &[f64], period: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if period < n {
        for i in period..n {
            set_at(&mut out, i, at(data, i) - at(data, i - period));
        }
    }
    out
}

/// Rolling Spearman rank correlation.
pub fn spearman(x: &[f64], y: &[f64], window: usize) -> Vec<f64> {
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

/// Rolling Median Absolute Deviation (MAD).
pub fn mad(data: &[f64], window: usize) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let mut buf = Vec::with_capacity(window);
    let mut dev_buf = Vec::with_capacity(window);
    let mid_idx = window / 2;

    for i in (window - 1)..n {
        buf.clear();
        for j in 0..window {
            buf.push(at(data, i - j));
        }
        buf.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let med = if window % 2 == 1 {
            at(&buf, mid_idx)
        } else {
            (at(&buf, mid_idx - 1) + at(&buf, mid_idx)) / 2.0
        };

        dev_buf.clear();
        for j in 0..window {
            dev_buf.push(libm::fabs(at(data, i - j) - med));
        }
        dev_buf.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let mad_val = if window % 2 == 1 {
            at(&dev_buf, mid_idx)
        } else {
            (at(&dev_buf, mid_idx - 1) + at(&dev_buf, mid_idx)) / 2.0
        };
        set_at(&mut out, i, mad_val);
    }
    out
}

/// Rolling Standard Error of the Mean (SEM).
pub fn sem(data: &[f64], window: usize, ddof: usize) -> Vec<f64> {
    let s = std(data, window, ddof);
    let factor = libm::sqrt(window as f64);
    let mut out = vec![f64::NAN; data.len()];
    for (i, &val) in s.iter().enumerate() {
        if val.is_finite() && factor > 0.0 {
            set_at(&mut out, i, val / factor);
        }
    }
    out
}

/// Rolling winsorize.
pub fn winsorize(data: &[f64], window: usize, lower: f64, upper: f64) -> Vec<f64> {
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    let lower_q = quantile(data, window, lower);
    let upper_q = quantile(data, window, upper);
    for i in (window - 1)..n {
        let cur = at(data, i);
        let l = at(&lower_q, i);
        let u = at(&upper_q, i);
        if l.is_finite() && u.is_finite() {
            set_at(&mut out, i, libm::fmax(l, libm::fmin(u, cur)));
        }
    }
    out
}

/// Rolling linear regression: (slope, intercept, r_squared).
pub fn linear_regression(data: &[f64], window: usize) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = data.len();
    let mut slope = vec![f64::NAN; n];
    let mut intercept = vec![f64::NAN; n];
    let mut r_squared = vec![f64::NAN; n];
    if n < window || window < 2 {
        return (slope, intercept, r_squared);
    }
    let w_f = window as f64;
    let mut x_sum = 0.0;
    for i in 0..window {
        x_sum += i as f64;
    }
    let x_mean = x_sum / w_f;

    let mut var_x = 0.0;
    for i in 0..window {
        let dx = (i as f64) - x_mean;
        var_x += dx * dx;
    }

    for i in (window - 1)..n {
        let mut y_sum = 0.0;
        for j in 0..window {
            y_sum += at(data, i + 1 + j - window);
        }
        let y_mean = y_sum / w_f;

        let mut cov_xy = 0.0;
        let mut var_y = 0.0;
        for j in 0..window {
            let dx = (j as f64) - x_mean;
            let dy = at(data, i + 1 + j - window) - y_mean;
            cov_xy += dx * dy;
            var_y += dy * dy;
        }
        let m = if var_x > 1e-14 { cov_xy / var_x } else { 0.0 };
        let b = y_mean - m * x_mean;
        let r2 = if var_x > 1e-14 && var_y > 1e-14 {
            let r = cov_xy / libm::sqrt(var_x * var_y);
            r * r
        } else {
            0.0
        };
        set_at(&mut slope, i, m);
        set_at(&mut intercept, i, b);
        set_at(&mut r_squared, i, r2);
    }
    (slope, intercept, r_squared)
}

/// Time Series Forecast (TSF).
pub fn tsf(data: &[f64], window: usize) -> Vec<f64> {
    let (slope, intercept, _) = linear_regression(data, window);
    let n = data.len();
    let mut out = vec![f64::NAN; n];
    let w_f = window as f64;
    for i in 0..n {
        let m = at(&slope, i);
        let b = at(&intercept, i);
        if m.is_finite() && b.is_finite() {
            set_at(&mut out, i, b + m * w_f);
        }
    }
    out
}

/// Rolling Sharpe Ratio (annualized).
pub fn sharpe(close: &[f64], window: usize, periods_per_year: f64, rf: f64) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= window || window < 2 {
        return out;
    }
    let mut ret = vec![0.0; n];
    for i in 1..n {
        let prev = at(close, i - 1);
        if prev != 0.0 {
            set_at(&mut ret, i, (at(close, i) - prev) / prev);
        }
    }
    let scale = libm::sqrt(periods_per_year);
    let rf_per_period = rf / periods_per_year;
    let w_f = window as f64;
    for i in window..n {
        let mut sum_excess = 0.0;
        for j in 0..window {
            let r = at(&ret, i - j);
            sum_excess += r - rf_per_period;
        }
        let m = sum_excess / w_f;
        let mut sum_var = 0.0;
        for j in 0..window {
            let r = at(&ret, i - j);
            let excess = r - rf_per_period;
            let d = excess - m;
            sum_var += d * d;
        }
        let var_val = sum_var / (w_f - 1.0);
        let s = libm::sqrt(libm::fmax(0.0, var_val));
        if s > 1e-14 {
            set_at(&mut out, i, (m / s) * scale);
        } else {
            set_at(&mut out, i, 0.0);
        }
    }
    out
}

/// Rolling Sortino Ratio (annualized).
pub fn sortino(close: &[f64], window: usize, periods_per_year: f64, rf: f64) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= window || window < 2 {
        return out;
    }
    let mut ret = vec![0.0; n];
    for i in 1..n {
        let prev = at(close, i - 1);
        if prev != 0.0 {
            set_at(&mut ret, i, (at(close, i) - prev) / prev);
        }
    }
    let scale = libm::sqrt(periods_per_year);
    let rf_per_period = rf / periods_per_year;
    let w_f = window as f64;
    for i in window..n {
        let mut sum_excess = 0.0;
        for j in 0..window {
            let r = at(&ret, i - j);
            sum_excess += r - rf_per_period;
        }
        let m = sum_excess / w_f;
        let mut sum_down_sq = 0.0;
        for j in 0..window {
            let r = at(&ret, i - j);
            let excess = r - rf_per_period;
            let down = libm::fmin(0.0, excess);
            sum_down_sq += down * down;
        }
        let downside_dev = libm::sqrt(sum_down_sq / w_f);
        if downside_dev > 1e-14 {
            set_at(&mut out, i, (m / downside_dev) * scale);
        } else {
            set_at(&mut out, i, 0.0);
        }
    }
    out
}
