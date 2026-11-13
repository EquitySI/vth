//! Volume indicator kernels (Spec 05, sections 4.4 and 5).

use super::trend::{ema, sma};
use super::{at, set_at};

/// On Balance Volume (matches TA-Lib OBV).
pub fn obv(close: &[f64], volume: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n == 0 {
        return out;
    }
    let mut cur_obv = at(volume, 0);
    set_at(&mut out, 0, cur_obv);
    for i in 1..n {
        let c_cur = at(close, i);
        let c_prev = at(close, i - 1);
        let v = at(volume, i);
        if c_cur > c_prev {
            cur_obv += v;
        } else if c_cur < c_prev {
            cur_obv -= v;
        }
        set_at(&mut out, i, cur_obv);
    }
    out
}

/// Volume Weighted Moving Average.
pub fn vwma(close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < window || window == 0 {
        return out;
    }
    for i in (window - 1)..n {
        let mut pv_sum = 0.0;
        let mut v_sum = 0.0;
        for j in 0..window {
            let idx = i - j;
            let c = at(close, idx);
            let v = at(volume, idx);
            pv_sum += c * v;
            v_sum += v;
        }
        if v_sum > 0.0 {
            set_at(&mut out, i, pv_sum / v_sum);
        }
    }
    out
}

/// Money Flow Index (matches TA-Lib MFI).
pub fn mfi(high: &[f64], low: &[f64], close: &[f64], volume: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n <= period || period == 0 {
        return out;
    }

    let mut tp = Vec::with_capacity(n);
    for i in 0..n {
        tp.push((at(high, i) + at(low, i) + at(close, i)) / 3.0);
    }

    let mut pos_mf = vec![0.0; n];
    let mut neg_mf = vec![0.0; n];

    for i in 1..n {
        let cur_tp = at(&tp, i);
        let prev_tp = at(&tp, i - 1);
        let v = at(volume, i);
        let raw_mf = cur_tp * v;
        if cur_tp > prev_tp {
            set_at(&mut pos_mf, i, raw_mf);
        } else if cur_tp < prev_tp {
            set_at(&mut neg_mf, i, raw_mf);
        }
    }

    for i in period..n {
        let mut pos_sum = 0.0;
        let mut neg_sum = 0.0;
        for j in 0..period {
            pos_sum += at(&pos_mf, i - j);
            neg_sum += at(&neg_mf, i - j);
        }
        if neg_sum == 0.0 {
            set_at(&mut out, i, 100.0);
        } else {
            let mr = pos_sum / neg_sum;
            set_at(&mut out, i, 100.0 - (100.0 / (1.0 + mr)));
        }
    }
    out
}

/// Chaikin Money Flow.
pub fn cmf(high: &[f64], low: &[f64], close: &[f64], volume: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n < period || period == 0 {
        return out;
    }
    let mut mfv = Vec::with_capacity(n);
    for i in 0..n {
        let h = at(high, i);
        let l = at(low, i);
        let c = at(close, i);
        let v = at(volume, i);
        let denom = h - l;
        let mfm = if denom > 0.0 {
            ((c - l) - (h - c)) / denom
        } else {
            0.0
        };
        mfv.push(mfm * v);
    }

    for i in (period - 1)..n {
        let mut sum_mfv = 0.0;
        let mut sum_v = 0.0;
        for j in 0..period {
            sum_mfv += at(&mfv, i - j);
            sum_v += at(volume, i - j);
        }
        if sum_v > 0.0 {
            set_at(&mut out, i, sum_mfv / sum_v);
        } else {
            set_at(&mut out, i, 0.0);
        }
    }
    out
}

/// Average Daily Dollar Volume.
pub fn addv(close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    let n = close.len();
    let mut dv = Vec::with_capacity(n);
    for i in 0..n {
        dv.push(at(close, i) * at(volume, i));
    }
    sma(&dv, window)
}

/// Amihud illiquidity measure: 1e6 * mean(|return| / dollar_volume).
pub fn amihud(close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    let n = close.len();
    let mut ratio = vec![f64::NAN; n];
    for i in 1..n {
        let c_cur = at(close, i);
        let c_prev = at(close, i - 1);
        let v = at(volume, i);
        let dv = c_cur * v;
        if c_prev > 0.0 && dv > 0.0 {
            let ret = libm::fabs((c_cur - c_prev) / c_prev);
            set_at(&mut ratio, i, (ret / dv) * 1_000_000.0);
        }
    }
    sma(&ratio, window)
}

/// Chaikin Accumulation/Distribution Line (matches TA-Lib AD).
pub fn ad(high: &[f64], low: &[f64], close: &[f64], volume: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n == 0 {
        return out;
    }
    let mut cur_ad = 0.0;
    for i in 0..n {
        let h = at(high, i);
        let l = at(low, i);
        let c = at(close, i);
        let v = at(volume, i);
        let denom = h - l;
        let mfm = if denom > 0.0 {
            ((c - l) - (h - c)) / denom
        } else {
            0.0
        };
        cur_ad += mfm * v;
        set_at(&mut out, i, cur_ad);
    }
    out
}

/// Chaikin A/D Oscillator (matches TA-Lib ADOSC).
pub fn adosc(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    volume: &[f64],
    fast: usize,
    slow: usize,
) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    let lookback = if fast > slow { fast } else { slow };
    if n < lookback || fast == 0 || slow == 0 {
        return out;
    }
    let lookback = lookback - 1;
    let k_fast = 2.0 / ((fast as f64) + 1.0);
    let k_slow = 2.0 / ((slow as f64) + 1.0);

    let mut ad = 0.0;
    let mut fast_avg = 0.0;
    let mut slow_avg = 0.0;

    for i in 0..n {
        let h = at(high, i);
        let l = at(low, i);
        let c = at(close, i);
        let v = at(volume, i);
        let hl = h - l;
        let clv = if hl > 0.0 {
            ((c - l) - (h - c)) / hl
        } else {
            0.0
        };
        ad += clv * v;

        if i == 0 {
            fast_avg = ad;
            slow_avg = ad;
        } else {
            fast_avg += k_fast * (ad - fast_avg);
            slow_avg += k_slow * (ad - slow_avg);
        }

        if i >= lookback {
            set_at(&mut out, i, fast_avg - slow_avg);
        }
    }
    out
}

/// Price Volume Trend.
pub fn pvt(close: &[f64], volume: &[f64]) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    if n == 0 {
        return out;
    }
    let mut cur_pvt = 0.0;
    set_at(&mut out, 0, cur_pvt);
    for i in 1..n {
        let c_cur = at(close, i);
        let c_prev = at(close, i - 1);
        let v = at(volume, i);
        if c_prev > 0.0 {
            cur_pvt += ((c_cur - c_prev) / c_prev) * v;
        }
        set_at(&mut out, i, cur_pvt);
    }
    out
}

/// Force Index.
pub fn force_index(close: &[f64], volume: &[f64], period: usize) -> Vec<f64> {
    let n = close.len();
    let mut raw_fi = vec![f64::NAN; n];
    for i in 1..n {
        set_at(
            &mut raw_fi,
            i,
            (at(close, i) - at(close, i - 1)) * at(volume, i),
        );
    }
    ema(&raw_fi, period)
}

/// Volume Oscillator (percentage).
pub fn volume_osc(volume: &[f64], fast: usize, slow: usize) -> Vec<f64> {
    let f = sma(volume, fast);
    let s = sma(volume, slow);
    let n = volume.len();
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

/// Ease of Movement.
pub fn eom(high: &[f64], low: &[f64], volume: &[f64], window: usize, divisor: f64) -> Vec<f64> {
    let n = high.len();
    let mut box_ratio = vec![f64::NAN; n];
    for i in 1..n {
        let dm = ((at(high, i) + at(low, i)) / 2.0) - ((at(high, i - 1) + at(low, i - 1)) / 2.0);
        let hl = at(high, i) - at(low, i);
        let v = at(volume, i);
        let br = if hl > 0.0 { (v / divisor) / hl } else { 0.0 };
        let emv = if br > 0.0 { dm / br } else { 0.0 };
        set_at(&mut box_ratio, i, emv);
    }
    sma(&box_ratio, window)
}

/// Rolling Volume-Weighted Average Price.
pub fn vwap(high: &[f64], low: &[f64], close: &[f64], volume: &[f64], window: usize) -> Vec<f64> {
    let n = close.len();
    let mut tp = Vec::with_capacity(n);
    for i in 0..n {
        tp.push((at(high, i) + at(low, i) + at(close, i)) / 3.0);
    }
    vwma(&tp, volume, window)
}

/// Anchored Volume-Weighted Average Price.
pub fn anchored_vwap(
    high: &[f64],
    low: &[f64],
    close: &[f64],
    volume: &[f64],
    anchor: &[bool],
) -> Vec<f64> {
    let n = close.len();
    let mut out = vec![f64::NAN; n];
    let mut cum_pv = 0.0;
    let mut cum_v = 0.0;
    for i in 0..n {
        let is_anc = anchor.get(i).copied().unwrap_or(false);
        if is_anc {
            cum_pv = 0.0;
            cum_v = 0.0;
        }
        let tp = (at(high, i) + at(low, i) + at(close, i)) / 3.0;
        let v = at(volume, i);
        cum_pv += tp * v;
        cum_v += v;
        if cum_v > 0.0 {
            set_at(&mut out, i, cum_pv / cum_v);
        }
    }
    out
}
