"""Time-Series Momentum Operators (ta.ts_*)."""

from __future__ import annotations

import math

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op
from vector_trading.ta.ts_trend import _k_ema, _k_sma, _k_wma

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None

# =============================================================================
# Pure 1D Numerical Kernels
# =============================================================================


def _k_rsi(data: list[float], period: int = 14) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.rsi(data, period)
    n = len(data)
    out: list[float | None] = [None] * n
    if n <= period or period <= 0:
        return out

    gain_sum = 0.0
    loss_sum = 0.0
    for i in range(1, period + 1):
        diff = data[i] - data[i - 1]
        if diff > 0:
            gain_sum += diff
        else:
            loss_sum -= diff

    avg_gain = gain_sum / float(period)
    avg_loss = loss_sum / float(period)

    if avg_loss == 0.0:
        out[period] = 100.0 if avg_gain > 0 else 0.0
    else:
        rs = avg_gain / avg_loss
        out[period] = 100.0 - (100.0 / (1.0 + rs))

    for i in range(period + 1, n):
        diff = data[i] - data[i - 1]
        gain = diff if diff > 0 else 0.0
        loss = -diff if diff < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / float(period)
        avg_loss = (avg_loss * (period - 1) + loss) / float(period)
        if avg_loss == 0.0:
            out[i] = 100.0 if avg_gain > 0 else 0.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100.0 - (100.0 / (1.0 + rs))

    return out


def _k_macd(
    data: list[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.macd(data, fast, slow, signal)
    n = len(data)
    macd_line: list[float | None] = [None] * n
    signal_line: list[float | None] = [None] * n
    hist: list[float | None] = [None] * n

    if fast > slow:
        fast, slow = slow, fast

    lookback_slow = slow - 1
    lookback_signal = signal - 1
    lookback_total = lookback_slow + lookback_signal

    if n <= lookback_total:
        return macd_line, signal_line, hist

    k_slow = 2.0 / (slow + 1.0)
    s_slow = sum(data[:slow]) / float(slow)
    slow_ema_vals = [s_slow]
    for x in data[slow:]:
        s_slow = k_slow * (x - s_slow) + s_slow
        slow_ema_vals.append(s_slow)

    k_fast = 2.0 / (fast + 1.0)
    fast_start = slow - fast
    s_fast = sum(data[fast_start : fast_start + fast]) / float(fast)
    fast_ema_vals = [s_fast]
    for x in data[fast_start + fast :]:
        s_fast = k_fast * (x - s_fast) + s_fast
        fast_ema_vals.append(s_fast)

    macd_vals = [f - s for f, s in zip(fast_ema_vals, slow_ema_vals, strict=False)]

    k_sig = 2.0 / (signal + 1.0)
    s_sig = sum(macd_vals[:signal]) / float(signal)
    sig_vals = [s_sig]
    for x in macd_vals[signal:]:
        s_sig = k_sig * (x - s_sig) + s_sig
        sig_vals.append(s_sig)

    for i in range(len(sig_vals)):
        orig_idx = lookback_total + i
        macd_val = macd_vals[lookback_signal + i]
        sig_val = sig_vals[i]
        macd_line[orig_idx] = macd_val
        signal_line[orig_idx] = sig_val
        hist[orig_idx] = macd_val - sig_val

    return macd_line, signal_line, hist


def _k_roc(data: list[float], period: int = 10) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.roc(data, period)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(period, n):
        prev = data[i - period]
        if prev != 0.0:
            out[i] = ((data[i] - prev) / prev) * 100.0
    return out


def _k_mom(data: list[float], period: int = 10) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.mom(data, period)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(period, n):
        out[i] = data[i] - data[i - period]
    return out


def _k_stoch(
    high: list[float],
    low: list[float],
    close: list[float],
    k_period: int = 14,
    k_smooth: int = 3,
    d_smooth: int = 3,
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.stoch(high, low, close, k_period, k_smooth, d_smooth)
    n = len(close)
    fastk: list[float | None] = [None] * n
    slowk: list[float | None] = [None] * n
    slowd: list[float | None] = [None] * n

    for i in range(k_period - 1, n):
        h_win = high[i - k_period + 1 : i + 1]
        l_win = low[i - k_period + 1 : i + 1]
        hh = max(h_win)
        ll = min(l_win)
        rng = hh - ll
        fastk[i] = ((close[i] - ll) / rng * 100.0) if rng != 0.0 else 0.0

    valid_k_idx = [i for i, v in enumerate(fastk) if v is not None]
    if len(valid_k_idx) >= k_smooth:
        sub_k = [fastk[i] for i in valid_k_idx]  # type: ignore
        sma_k = _k_sma(sub_k, k_smooth)
        for sub_i, orig_i in enumerate(valid_k_idx):
            slowk[orig_i] = sma_k[sub_i]

    valid_d_idx = [i for i, v in enumerate(slowk) if v is not None]
    if len(valid_d_idx) >= d_smooth:
        sub_d = [slowk[i] for i in valid_d_idx]  # type: ignore
        sma_d = _k_sma(sub_d, d_smooth)
        for sub_i, orig_i in enumerate(valid_d_idx):
            slowd[orig_i] = sma_d[sub_i]

    return slowk, slowd


def _k_stoch_fast(
    high: list[float], low: list[float], close: list[float], k_period: int = 14, d_smooth: int = 3
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.stoch_fast(high, low, close, k_period, d_smooth)
    n = len(close)
    fastk: list[float | None] = [None] * n
    fastd: list[float | None] = [None] * n

    for i in range(k_period - 1, n):
        h_win = high[i - k_period + 1 : i + 1]
        l_win = low[i - k_period + 1 : i + 1]
        hh = max(h_win)
        ll = min(l_win)
        rng = hh - ll
        fastk[i] = ((close[i] - ll) / rng * 100.0) if rng != 0.0 else 0.0

    valid_d_idx = [i for i, v in enumerate(fastk) if v is not None]
    if len(valid_d_idx) >= d_smooth:
        sub_d = [fastk[i] for i in valid_d_idx]  # type: ignore
        sma_d = _k_sma(sub_d, d_smooth)
        for sub_i, orig_i in enumerate(valid_d_idx):
            fastd[orig_i] = sma_d[sub_i]

    return fastk, fastd


def _k_willr(
    high: list[float], low: list[float], close: list[float], period: int = 14
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.willr(high, low, close, period)
    n = len(close)
    out: list[float | None] = [None] * n
    for i in range(period - 1, n):
        hh = max(high[i - period + 1 : i + 1])
        ll = min(low[i - period + 1 : i + 1])
        rng = hh - ll
        out[i] = ((hh - close[i]) / rng * -100.0) if rng != 0.0 else 0.0
    return out


def _k_cci(
    high: list[float], low: list[float], close: list[float], period: int = 20
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.cci(high, low, close, period)
    n = len(close)
    out: list[float | None] = [None] * n
    tp = [(high[i] + low[i] + close[i]) / 3.0 for i in range(n)]

    for i in range(period - 1, n):
        win = tp[i - period + 1 : i + 1]
        sma = sum(win) / float(period)
        mean_dev = sum(abs(x - sma) for x in win) / float(period)
        out[i] = (tp[i] - sma) / (0.015 * mean_dev) if mean_dev != 0.0 else 0.0

    return out


def _k_directional_suite(
    high: list[float], low: list[float], close: list[float], period: int = 14
) -> tuple[
    list[float | None],
    list[float | None],
    list[float | None],
    list[float | None],
    list[float | None],
    list[float | None],
]:
    """Computes plus_dm, minus_dm, plus_di, minus_di, dx, adx identically to TA-Lib."""
    if _rust_ta is not None:
        return _rust_ta.adx_suite(high, low, close, period)
    n = len(close)
    p_dm: list[float | None] = [None] * n
    m_dm: list[float | None] = [None] * n
    p_di: list[float | None] = [None] * n
    m_di: list[float | None] = [None] * n
    dx_out: list[float | None] = [None] * n
    adx_out: list[float | None] = [None] * n

    if n <= period or period <= 0:
        return p_dm, m_dm, p_di, m_di, dx_out, adx_out

    # Step 1: Compute raw plus_dm and minus_dm series
    sum_pdm_dm = 0.0
    sum_mdm_dm = 0.0
    for seen_dm, i in enumerate(range(1, n), start=1):
        up = high[i] - high[i - 1]
        down = low[i - 1] - low[i]
        p_raw = up if (up > down and up > 0.0) else 0.0
        m_raw = down if (down > up and down > 0.0) else 0.0
        if seen_dm < period - 1:
            sum_pdm_dm += p_raw
            sum_mdm_dm += m_raw
        elif seen_dm == period - 1:
            sum_pdm_dm += p_raw
            sum_mdm_dm += m_raw
            p_dm[i] = sum_pdm_dm
            m_dm[i] = sum_mdm_dm
        else:
            sum_pdm_dm = sum_pdm_dm - (sum_pdm_dm / float(period)) + p_raw
            sum_mdm_dm = sum_mdm_dm - (sum_mdm_dm / float(period)) + m_raw
            p_dm[i] = sum_pdm_dm
            m_dm[i] = sum_mdm_dm

    # Step 2: Compute directional movement suite for plus_di, minus_di, dx, adx
    tr_sum = 0.0
    pdm_sum = 0.0
    mdm_sum = 0.0

    for i in range(1, period):
        h = high[i]
        lo = low[i]
        prev_c = close[i - 1]
        prev_h = high[i - 1]
        prev_l = low[i - 1]
        tr = max(h - lo, abs(h - prev_c), abs(lo - prev_c))
        up = h - prev_h
        down = prev_l - lo
        pdm = up if (up > down and up > 0.0) else 0.0
        mdm = down if (down > up and down > 0.0) else 0.0
        tr_sum += tr
        pdm_sum += pdm
        mdm_sum += mdm

    dx_sum = 0.0
    dx_count = 0
    cur_adx: float | None = None

    for i in range(period, n):
        h = high[i]
        lo = low[i]
        prev_c = close[i - 1]
        prev_h = high[i - 1]
        prev_l = low[i - 1]
        tr = max(h - lo, abs(h - prev_c), abs(lo - prev_c))
        up = h - prev_h
        down = prev_l - lo
        pdm = up if (up > down and up > 0.0) else 0.0
        mdm = down if (down > up and down > 0.0) else 0.0

        tr_sum = tr_sum - (tr_sum / float(period)) + tr
        pdm_sum = pdm_sum - (pdm_sum / float(period)) + pdm
        mdm_sum = mdm_sum - (mdm_sum / float(period)) + mdm

        pdi = 100.0 * pdm_sum / tr_sum if tr_sum > 0 else 0.0
        mdi = 100.0 * mdm_sum / tr_sum if tr_sum > 0 else 0.0
        p_di[i] = pdi
        m_di[i] = mdi

        di_sum = pdi + mdi
        dx = 100.0 * abs(pdi - mdi) / di_sum if di_sum > 0 else 0.0
        dx_out[i] = dx

        if dx_count < period:
            dx_sum += dx
            dx_count += 1
            if dx_count == period:
                cur_adx = dx_sum / float(period)
                adx_out[i] = cur_adx
        else:
            if cur_adx is not None:
                cur_adx = (cur_adx * (period - 1) + dx) / float(period)
                adx_out[i] = cur_adx

    return p_dm, m_dm, p_di, m_di, dx_out, adx_out


def _k_aroon(
    high: list[float], low: list[float], period: int = 25
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.aroon(high, low, period)
    n = len(high)
    aroon_up: list[float | None] = [None] * n
    aroon_down: list[float | None] = [None] * n

    for i in range(period, n):
        h_win = high[i - period : i + 1]
        l_win = low[i - period : i + 1]
        max_idx = 0
        min_idx = 0
        max_val = h_win[0]
        min_val = l_win[0]
        for j in range(1, period + 1):
            if h_win[j] >= max_val:
                max_val = h_win[j]
                max_idx = j
            if l_win[j] <= min_val:
                min_val = l_win[j]
                min_idx = j
        aroon_up[i] = (max_idx / float(period)) * 100.0
        aroon_down[i] = (min_idx / float(period)) * 100.0

    return aroon_up, aroon_down


def _k_aroon_osc(high: list[float], low: list[float], period: int = 25) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.aroon_osc(high, low, period)
    up, down = _k_aroon(high, low, period)
    n = len(high)
    out: list[float | None] = [None] * n
    for i in range(n):
        u = up[i]
        d = down[i]
        if u is not None and d is not None:
            out[i] = u - d
    return out


def _k_ppo(data: list[float], fast: int = 12, slow: int = 26) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.ppo(data, fast, slow)
    f = _k_ema(data, fast)
    s = _k_ema(data, slow)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(n):
        f_val = f[i]
        s_val = s[i]
        if f_val is not None and s_val is not None and s_val != 0.0:
            out[i] = ((f_val - s_val) / s_val) * 100.0
    return out


def _k_apo(data: list[float], fast: int = 12, slow: int = 26) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.apo(data, fast, slow)
    f = _k_ema(data, fast)
    s = _k_ema(data, slow)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(n):
        f_val = f[i]
        s_val = s[i]
        if f_val is not None and s_val is not None:
            out[i] = f_val - s_val
    return out


def _k_trix(data: list[float], period: int = 30) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.trix(data, period)
    n = len(data)
    out: list[float | None] = [None] * n
    if period <= 0:
        return out
    k1 = period - 1
    lookback = 3 * k1 + 1
    if n <= lookback:
        return out

    e1 = _k_ema(data, period)
    sub1 = [x for x in e1[k1:] if x is not None]
    if len(sub1) < period:
        return out

    e2 = _k_ema(sub1, period)
    sub2 = [x for x in e2[k1:] if x is not None]
    if len(sub2) < period:
        return out

    e3 = _k_ema(sub2, period)
    for i in range(1, len(e3)):
        cur = e3[i]
        prev = e3[i - 1]
        if cur is not None and prev is not None and prev != 0.0:
            orig_idx = 2 * k1 + i
            if orig_idx < n:
                out[orig_idx] = ((cur - prev) / prev) * 100.0
    return out


def _k_cmo(data: list[float], period: int = 14) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.cmo(data, period)
    # In TA-Lib: CMO = 2 * RSI - 100
    rsi = _k_rsi(data, period)
    n = len(data)
    out: list[float | None] = [None] * n
    for i in range(n):
        r = rsi[i]
        if r is not None:
            out[i] = 2.0 * r - 100.0
    return out


def _k_tsi(data: list[float], slow: int = 25, fast: int = 13) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.tsi(data, slow, fast)
    n = len(data)
    out: list[float | None] = [None] * n
    if n <= slow + fast:
        return out
    diff = [0.0] + [data[i] - data[i - 1] for i in range(1, n)]
    abs_diff = [abs(x) for x in diff]

    m1 = _k_ema(diff, slow)
    clean_m1 = [v if v is not None else 0.0 for v in m1]
    m2 = _k_ema(clean_m1, fast)

    a1 = _k_ema(abs_diff, slow)
    clean_a1 = [v if v is not None else 0.0 for v in a1]
    a2 = _k_ema(clean_a1, fast)

    for i in range(n):
        num = m2[i]
        den = a2[i]
        if num is not None and den is not None and den != 0.0:
            out[i] = 100.0 * (num / den)

    return out


def _k_ultimate_osc(
    high: list[float], low: list[float], close: list[float], p1: int = 7, p2: int = 14, p3: int = 28
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.ultimate_osc(high, low, close, p1, p2, p3)
    n = len(close)
    out: list[float | None] = [None] * n
    if n <= p3:
        return out
    bp = [0.0] * n
    tr = [0.0] * n
    for i in range(1, n):
        min_lp = min(low[i], close[i - 1])
        max_hp = max(high[i], close[i - 1])
        bp[i] = close[i] - min_lp
        tr[i] = max_hp - min_lp

    for i in range(p3, n):
        s_bp1 = sum(bp[i - p1 + 1 : i + 1])
        s_tr1 = sum(tr[i - p1 + 1 : i + 1])
        s_bp2 = sum(bp[i - p2 + 1 : i + 1])
        s_tr2 = sum(tr[i - p2 + 1 : i + 1])
        s_bp3 = sum(bp[i - p3 + 1 : i + 1])
        s_tr3 = sum(tr[i - p3 + 1 : i + 1])

        a1 = s_bp1 / s_tr1 if s_tr1 > 0 else 0.0
        a2 = s_bp2 / s_tr2 if s_tr2 > 0 else 0.0
        a3 = s_bp3 / s_tr3 if s_tr3 > 0 else 0.0
        out[i] = 100.0 * (4.0 * a1 + 2.0 * a2 + a3) / 7.0

    return out


def _k_awesome_osc(
    high: list[float], low: list[float], fast: int = 5, slow: int = 34
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.awesome_osc(high, low, fast, slow)
    hl2 = [(h + lo) / 2.0 for h, lo in zip(high, low, strict=False)]
    f = _k_sma(hl2, fast)
    s = _k_sma(hl2, slow)
    n = len(high)
    out: list[float | None] = [None] * n
    for i in range(n):
        f_val = f[i]
        s_val = s[i]
        if f_val is not None and s_val is not None:
            out[i] = f_val - s_val
    return out


def _k_vortex(
    high: list[float], low: list[float], close: list[float], period: int = 14
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.vortex(high, low, close, period)
    n = len(close)
    vp: list[float | None] = [None] * n
    vn: list[float | None] = [None] * n
    if n <= period:
        return vp, vn

    tr = [0.0] * n
    vmp = [0.0] * n
    vmm = [0.0] * n

    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        vmp[i] = abs(high[i] - low[i - 1])
        vmm[i] = abs(low[i] - high[i - 1])

    for i in range(period, n):
        sum_tr = sum(tr[i - period + 1 : i + 1])
        sum_vmp = sum(vmp[i - period + 1 : i + 1])
        sum_vmm = sum(vmm[i - period + 1 : i + 1])
        if sum_tr > 0.0:
            vp[i] = sum_vmp / sum_tr
            vn[i] = sum_vmm / sum_tr

    return vp, vn


def _k_choppiness(
    high: list[float], low: list[float], close: list[float], period: int = 14
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.choppiness(high, low, close, period)
    n = len(close)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))

    log10_n = math.log10(period)
    for i in range(period, n):
        sum_tr = sum(tr[i - period + 1 : i + 1])
        hh = max(high[i - period + 1 : i + 1])
        ll = min(low[i - period + 1 : i + 1])
        diff = hh - ll
        if diff > 0.0 and sum_tr > 0.0:
            out[i] = 100.0 * math.log10(sum_tr / diff) / log10_n

    return out


def _k_elder_ray(
    high: list[float], low: list[float], close: list[float], span: int = 13
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.elder_ray(high, low, close, span)
    n = len(close)
    bull: list[float | None] = [None] * n
    bear: list[float | None] = [None] * n
    ema = _k_ema(close, span)
    for i in range(n):
        e = ema[i]
        if e is not None:
            bull[i] = high[i] - e
            bear[i] = low[i] - e
    return bull, bear


def _k_bop(
    open_p: list[float], high: list[float], low: list[float], close: list[float]
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.bop(open_p, high, low, close)
    n = len(close)
    out: list[float | None] = [None] * n
    for i in range(n):
        hl = high[i] - low[i]
        out[i] = (close[i] - open_p[i]) / hl if hl > 0.0 else 0.0
    return out


def _k_coppock(
    data: list[float], wma_period: int = 10, fast_roc: int = 11, slow_roc: int = 14
) -> list[float | None]:
    if _rust_ta is not None:
        return _rust_ta.coppock(data, wma_period, fast_roc, slow_roc)
    roc_f = _k_roc(data, fast_roc)
    roc_s = _k_roc(data, slow_roc)
    n = len(data)
    combined: list[float] = [0.0] * n
    for i in range(n):
        rf = roc_f[i]
        rs = roc_s[i]
        if rf is not None and rs is not None:
            combined[i] = rf + rs
    start = max(fast_roc, slow_roc)
    valid_combined = combined[start:]
    wma = _k_wma(valid_combined, wma_period)
    out: list[float | None] = [None] * n
    for i, val in enumerate(wma):
        out[start + i] = val
    return out


def _k_squeeze(
    high: list[float],
    low: list[float],
    close: list[float],
    bb_window: int = 20,
    bb_mult: float = 2.0,
    kc_span: int = 20,
    kc_mult: float = 1.5,
) -> tuple[list[float | None], list[float | None]]:
    if _rust_ta is not None:
        return _rust_ta.squeeze(high, low, close, bb_window, bb_mult, kc_span, kc_mult)
    n = len(close)
    sqz_on: list[float | None] = [None] * n
    mom: list[float | None] = [None] * n

    # BB & KC
    from vector_trading.ta.ts_trend import _k_bollinger, _k_keltner

    bb_u, _, bb_l, _, _ = _k_bollinger(close, window=bb_window, k=bb_mult)
    kc_u, _, kc_l = _k_keltner(high, low, close, span=kc_span, mult=kc_mult)

    # Momentum
    sma_c = _k_sma(close, bb_window)
    val_diff = [0.0] * n
    for i in range(bb_window - 1, n):
        hh = max(high[i - bb_window + 1 : i + 1])
        ll = min(low[i - bb_window + 1 : i + 1])
        hl_mid = (hh + ll) / 2.0
        sm = sma_c[i]
        if sm is not None:
            avg_mid = (hl_mid + sm) / 2.0
            val_diff[i] = close[i] - avg_mid

    # Linear regression slope over bb_window
    x = list(range(bb_window))
    x_mean = (bb_window - 1.0) / 2.0
    x_dev = [xi - x_mean for xi in x]
    sum_x_dev2 = sum(xi**2 for xi in x_dev)

    for i in range(bb_window - 1, n):
        bu = bb_u[i]
        bl = bb_l[i]
        ku = kc_u[i]
        kl = kc_l[i]
        if bu is not None and bl is not None and ku is not None and kl is not None:
            # Squeeze is on when BB is inside KC
            sqz_on[i] = 1.0 if (bl > kl and bu < ku) else 0.0

        win_y = val_diff[i - bb_window + 1 : i + 1]
        y_mean = sum(win_y) / float(bb_window)
        cov = sum(xd * (y - y_mean) for xd, y in zip(x_dev, win_y, strict=False))
        mom[i] = cov / sum_x_dev2 if sum_x_dev2 > 0 else 0.0

    return sqz_on, mom


# =============================================================================
# Public TA Operators
# =============================================================================


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("rsi",))
def ts_rsi(x: Series, period: int = 14) -> Series:
    """Relative Strength Index in [0, 100] (matches TA-Lib RSI)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_rsi, s, period=period, output_names=("rsi",))


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("macd", "signal", "hist"))
def ts_macd(
    x: Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[Series, Series, Series]:
    """Moving Average Convergence Divergence: returns (macd, signal, hist)."""
    s = _ensure_series(x)
    res = _apply_ts_kernel(
        _k_macd, s, fast=fast, slow=slow, signal=signal, output_names=("macd", "signal", "hist")
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("roc",))
def ts_roc(x: Series, period: int = 10) -> Series:
    """Rate of Change percentage price change (matches TA-Lib ROC)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_roc, s, period=period, output_names=("roc",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("mom",))
def ts_mom(x: Series, period: int = 10) -> Series:
    """Momentum: x - shift(x, period) (matches TA-Lib MOM)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_mom, s, period=period, output_names=("mom",))


@ta_op(kind="ts", memory="finite", tier=1, outputs=("k", "d"))
def ts_stoch(
    high: Series,
    low: Series,
    close: Series,
    k_period: int = 14,
    k_smooth: int = 3,
    d_smooth: int = 3,
) -> tuple[Series, Series]:
    """Stochastic Oscillator (%K, %D) (matches TA-Lib STOCH)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_stoch,
        h,
        lo,
        c,
        k_period=k_period,
        k_smooth=k_smooth,
        d_smooth=d_smooth,
        output_names=("k", "d"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("willr",))
def ts_willr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Williams %R in [-100, 0] (matches TA-Lib WILLR)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_willr, h, lo, c, period=period, output_names=("willr",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("cci",))
def ts_cci(high: Series, low: Series, close: Series, period: int = 20) -> Series:
    """Commodity Channel Index (matches TA-Lib CCI)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_cci, h, lo, c, period=period, output_names=("cci",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("adx",))
def ts_adx(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average Directional Movement Index in [0, 100] (matches TA-Lib ADX)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)

    def _adx_only(hi, lo, cl, p):
        return _k_directional_suite(hi, lo, cl, p)[5]

    return _apply_ts_kernel(_adx_only, h, lo, c, p=period, output_names=("adx",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("plus_di",))
def ts_plus_di(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Plus Directional Indicator (+DI) (matches TA-Lib PLUS_DI)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)

    def _pdi_only(hi, lo, cl, p):
        return _k_directional_suite(hi, lo, cl, p)[2]

    return _apply_ts_kernel(_pdi_only, h, lo, c, p=period, output_names=("plus_di",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=1, outputs=("minus_di",))
def ts_minus_di(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Minus Directional Indicator (-DI) (matches TA-Lib MINUS_DI)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)

    def _mdi_only(hi, lo, cl, p):
        return _k_directional_suite(hi, lo, cl, p)[3]

    return _apply_ts_kernel(_mdi_only, h, lo, c, p=period, output_names=("minus_di",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=1, outputs=("aroon_up", "aroon_down"))
def ts_aroon(high: Series, low: Series, period: int = 25) -> tuple[Series, Series]:
    """Aroon indicators: returns (aroon_up, aroon_down) (matches TA-Lib AROON)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    res = _apply_ts_kernel(_k_aroon, h, lo, period=period, output_names=("aroon_up", "aroon_down"))
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("fastk", "fastd"))
def ts_stoch_fast(
    high: Series, low: Series, close: Series, k_period: int = 14, d_smooth: int = 3
) -> tuple[Series, Series]:
    """Fast Stochastic (%K, %D) (matches TA-Lib STOCHF)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_stoch_fast,
        h,
        lo,
        c,
        k_period=k_period,
        d_smooth=d_smooth,
        output_names=("fastk", "fastd"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("fastk", "fastd"))
def ts_stoch_rsi(
    x: Series, period: int = 14, fastk_period: int = 5, fastd_period: int = 3
) -> tuple[Series, Series]:
    """Stochastic RSI (matches TA-Lib STOCHRSI)."""
    s = _ensure_series(x)

    def _stoch_rsi_kernel(data, p, fk_p, fd_p):
        rsi = _k_rsi(data, p)
        valid_idx = [i for i, v in enumerate(rsi) if v is not None]
        n = len(data)
        out_k = [None] * n
        out_d = [None] * n
        if len(valid_idx) >= fk_p:
            sub_rsi = [rsi[i] for i in valid_idx]  # type: ignore
            fk, fd = _k_stoch_fast(sub_rsi, sub_rsi, sub_rsi, k_period=fk_p, d_smooth=fd_p)
            for sub_i, orig_i in enumerate(valid_idx):
                out_k[orig_i] = fk[sub_i]
                out_d[orig_i] = fd[sub_i]
        return out_k, out_d

    res = _apply_ts_kernel(
        _stoch_rsi_kernel,
        s,
        p=period,
        fk_p=fastk_period,
        fd_p=fastd_period,
        output_names=("fastk", "fastd"),
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("ppo",))
def ts_ppo(x: Series, fast: int = 12, slow: int = 26) -> Series:
    """Percentage Price Oscillator (matches TA-Lib PPO)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_ppo, s, fast=fast, slow=slow, output_names=("ppo",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("apo",))
def ts_apo(x: Series, fast: int = 12, slow: int = 26) -> Series:
    """Absolute Price Oscillator (matches TA-Lib APO)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_apo, s, fast=fast, slow=slow, output_names=("apo",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("trix",))
def ts_trix(x: Series, period: int = 30) -> Series:
    """1-day rate-of-change of a triple smoothed EMA (matches TA-Lib TRIX)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_trix, s, period=period, output_names=("trix",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("cmo",))
def ts_cmo(x: Series, period: int = 14) -> Series:
    """Chande Momentum Oscillator (matches TA-Lib CMO)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_cmo, s, period=period, output_names=("cmo",))


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("tsi",))
def ts_tsi(x: Series, slow: int = 25, fast: int = 13) -> Series:
    """True Strength Index (TSI)."""
    s = _ensure_series(x)
    return _apply_ts_kernel(_k_tsi, s, slow=slow, fast=fast, output_names=("tsi",))


@ta_op(kind="ts", memory="finite", tier=2, outputs=("ultosc",))
def ts_ultimate_osc(
    high: Series, low: Series, close: Series, period1: int = 7, period2: int = 14, period3: int = 28
) -> Series:
    """Ultimate Oscillator (matches TA-Lib ULTOSC)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(
        _k_ultimate_osc, h, lo, c, p1=period1, p2=period2, p3=period3, output_names=("ultosc",)
    )  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("ao",))
def ts_awesome_osc(high: Series, low: Series, fast: int = 5, slow: int = 34) -> Series:
    """Awesome Oscillator (AO)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(_k_awesome_osc, h, lo, fast=fast, slow=slow, output_names=("ao",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("dx",))
def ts_dx(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Directional Movement Index (matches TA-Lib DX)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)

    def _dx_only(hi, lo, cl, p):
        return _k_directional_suite(hi, lo, cl, p)[4]

    return _apply_ts_kernel(_dx_only, h, lo, c, p=period, output_names=("dx",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("adxr",))
def ts_adxr(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Average Directional Movement Index Rating (matches TA-Lib ADXR)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)

    def _adxr_kernel(hi, lo, cl, p):
        adx = _k_directional_suite(hi, lo, cl, p)[5]
        n = len(cl)
        out = [None] * n
        lookback = 2 * p - 1 + (p - 1)
        for i in range(lookback, n):
            cur = adx[i]
            prev = adx[i - (p - 1)]
            if cur is not None and prev is not None:
                out[i] = (cur + prev) / 2.0
        return out

    return _apply_ts_kernel(_adxr_kernel, h, lo, c, p=period, output_names=("adxr",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("plus_dm",))
def ts_plus_dm(high: Series, low: Series, period: int = 14) -> Series:
    """Plus Directional Movement (+DM) (matches TA-Lib PLUS_DM)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)

    def _pdm_only(hi, lo, p):
        # close dummy list
        cl = lo
        return _k_directional_suite(hi, lo, cl, p)[0]

    return _apply_ts_kernel(_pdm_only, h, lo, p=period, output_names=("plus_dm",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("minus_dm",))
def ts_minus_dm(high: Series, low: Series, period: int = 14) -> Series:
    """Minus Directional Movement (-DM) (matches TA-Lib MINUS_DM)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)

    def _mdm_only(hi, lo, p):
        cl = lo
        return _k_directional_suite(hi, lo, cl, p)[1]

    return _apply_ts_kernel(_mdm_only, h, lo, p=period, output_names=("minus_dm",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("aroon_osc",))
def ts_aroon_osc(high: Series, low: Series, period: int = 25) -> Series:
    """Aroon Oscillator (matches TA-Lib AROONOSC)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    return _apply_ts_kernel(_k_aroon_osc, h, lo, period=period, output_names=("aroon_osc",))  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("plus_vi", "minus_vi"))
def ts_vortex(high: Series, low: Series, close: Series, period: int = 14) -> tuple[Series, Series]:
    """Vortex Indicator: returns (plus_vi, minus_vi)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(_k_vortex, h, lo, c, period=period, output_names=("plus_vi", "minus_vi"))
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("chop",))
def ts_choppiness(high: Series, low: Series, close: Series, period: int = 14) -> Series:
    """Choppiness Index (CHOP)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_choppiness, h, lo, c, period=period, output_names=("chop",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("bull_power", "bear_power"))
def ts_elder_ray(high: Series, low: Series, close: Series, span: int = 13) -> tuple[Series, Series]:
    """Elder Ray: returns (bull_power, bear_power)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_elder_ray, h, lo, c, span=span, output_names=("bull_power", "bear_power")
    )
    return res  # type: ignore


@ta_op(kind="ts", memory="finite", tier=2, outputs=("bop",))
def ts_bop(open: Series, high: Series, low: Series, close: Series) -> Series:
    """Balance of Power (matches TA-Lib BOP)."""
    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(_k_bop, o, h, lo, c, output_names=("bop",))  # type: ignore


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("coppock",))
def ts_coppock(x: Series, wma_period: int = 10, fast_roc: int = 11, slow_roc: int = 14) -> Series:
    """Coppock Curve."""
    s = _ensure_series(x)
    return _apply_ts_kernel(
        _k_coppock,
        s,
        wma_period=wma_period,
        fast_roc=fast_roc,
        slow_roc=slow_roc,
        output_names=("coppock",),
    )


@ta_op(kind="ts", memory="decaying", tier=2, outputs=("squeeze_on", "momentum"))
def ts_squeeze(
    high: Series,
    low: Series,
    close: Series,
    bb_window: int = 20,
    bb_mult: float = 2.0,
    kc_span: int = 20,
    kc_mult: float = 1.5,
) -> tuple[Series, Series]:
    """TTM Squeeze: returns (squeeze_on, momentum)."""
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    res = _apply_ts_kernel(
        _k_squeeze,
        h,
        lo,
        c,
        bb_window=bb_window,
        bb_mult=bb_mult,
        kc_span=kc_span,
        kc_mult=kc_mult,
        output_names=("squeeze_on", "momentum"),
    )
    return res  # type: ignore


__all__ = [
    "ts_adx",
    "ts_adxr",
    "ts_apo",
    "ts_aroon",
    "ts_aroon_osc",
    "ts_awesome_osc",
    "ts_bop",
    "ts_cci",
    "ts_choppiness",
    "ts_cmo",
    "ts_coppock",
    "ts_dx",
    "ts_elder_ray",
    "ts_macd",
    "ts_minus_di",
    "ts_minus_dm",
    "ts_mom",
    "ts_plus_di",
    "ts_plus_dm",
    "ts_ppo",
    "ts_roc",
    "ts_rsi",
    "ts_squeeze",
    "ts_stoch",
    "ts_stoch_fast",
    "ts_stoch_rsi",
    "ts_trix",
    "ts_tsi",
    "ts_ultimate_osc",
    "ts_vortex",
    "ts_willr",
]
