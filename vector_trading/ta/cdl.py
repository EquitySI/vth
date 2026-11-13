"""Candlestick Pattern Recognition Classifiers (ta.cdl_*).

All patterns conform to the classic TA-Lib CandleAverage recognition rules.
Returns integer-like Series (+100 for bullish, -100 for bearish, 0 for no pattern).
Evaluates per symbol across multi-symbol panels.
"""

import polars as pl

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("doji",))
def cdl_doji(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Doji pattern detector (body <= 0.1 * 10-bar average range).

    Returns +100 where Doji occurs, 0 otherwise.
    """

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_doji"):
            return pl.Series("cdl_doji", _rust_ta.cdl_doji(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        if n <= 10:
            return pl.Series("cdl_doji", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        range_sum = sum(h_v[i] - l_v[i] for i in range(10))

        for i in range(10, n):
            body = abs(c_v[i] - o_v[i])
            threshold = 0.1 * (range_sum / 10.0)
            if body <= threshold:
                out[i] = 100
            range_sum += (h_v[i] - l_v[i]) - (h_v[i - 10] - l_v[i - 10])

        return pl.Series("cdl_doji", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_doji",))


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("hammer",))
def cdl_hammer(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Hammer pattern (small body, long lower shadow, very short upper shadow).

    Returns +100 when Hammer occurs, 0 otherwise.
    """

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_hammer"):
            return pl.Series("cdl_hammer", _rust_ta.cdl_hammer(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_hammer", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        body_sum = sum(abs(c_v[i] - o_v[i]) for i in range(lookback - 10, lookback))
        shadow_vs_sum = sum(h_v[i] - l_v[i] for i in range(lookback - 10, lookback))
        near_sum = sum(h_v[i] - l_v[i] for i in range(lookback - 1 - 5, lookback - 1))

        for i in range(lookback, n):
            o_i, h_i, l_i, c_i = o_v[i], h_v[i], l_v[i], c_v[i]
            body = abs(c_i - o_i)
            upper = h_i - max(o_i, c_i)
            lower = min(o_i, c_i) - l_i

            body_th = body_sum / 10.0
            shadow_th = 0.1 * (shadow_vs_sum / 10.0)
            near_th = 0.2 * (near_sum / 5.0)

            if (
                body < body_th
                and lower > body
                and upper < shadow_th
                and min(o_i, c_i) <= l_v[i - 1] + near_th
            ):
                out[i] = 100

            body_sum += body - abs(c_v[i - 10] - o_v[i - 10])
            shadow_vs_sum += (h_i - l_i) - (h_v[i - 10] - l_v[i - 10])
            near_sum += (h_v[i - 1] - l_v[i - 1]) - (h_v[i - 6] - l_v[i - 6])

        return pl.Series("cdl_hammer", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_hammer",))


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("hangingman",))
def cdl_hangingman(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Hanging Man pattern (small body near top of range after an uptrend).

    Returns -100 when Hanging Man occurs, 0 otherwise.
    """

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_hangingman"):
            return pl.Series("cdl_hangingman", _rust_ta.cdl_hangingman(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_hangingman", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        body_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))
        shadow_sum = sum(h_v[i] - l_v[i] for i in range(1, 11))
        near_sum = sum(h_v[i] - l_v[i] for i in range(5, 10))

        for i in range(lookback, n):
            o_i, h_i, l_i, c_i = o_v[i], h_v[i], l_v[i], c_v[i]
            body = abs(c_i - o_i)
            upper = h_i - max(o_i, c_i)
            lower = min(o_i, c_i) - l_i

            body_th = body_sum / 10.0
            shadow_th = 0.1 * (shadow_sum / 10.0)
            near_th = 0.2 * (near_sum / 5.0)

            if (
                body < body_th
                and lower > body
                and upper < shadow_th
                and min(o_i, c_i) >= h_v[i - 1] - near_th
            ):
                out[i] = -100

            body_sum += body - abs(c_v[i - 10] - o_v[i - 10])
            shadow_sum += (h_i - l_i) - (h_v[i - 10] - l_v[i - 10])
            near_sum += (h_v[i - 1] - l_v[i - 1]) - (h_v[i - 6] - l_v[i - 6])

        return pl.Series("cdl_hangingman", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_hangingman",))


cdl_hanging_man = cdl_hangingman


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("shootingstar",))
def cdl_shootingstar(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Shooting Star pattern (small body, long upper shadow, gap above prior body).

    Returns -100 when Shooting Star occurs, 0 otherwise.
    """

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_shootingstar"):
            return pl.Series(
                "cdl_shootingstar", _rust_ta.cdl_shootingstar(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_shootingstar", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        body_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))
        shadow_sum = sum(h_v[i] - l_v[i] for i in range(1, 11))

        for i in range(lookback, n):
            o_i, h_i, l_i, c_i = o_v[i], h_v[i], l_v[i], c_v[i]
            body = abs(c_i - o_i)
            upper = h_i - max(o_i, c_i)
            lower = min(o_i, c_i) - l_i

            body_th = body_sum / 10.0
            shadow_th = 0.1 * (shadow_sum / 10.0)

            prev_o, prev_c = o_v[i - 1], c_v[i - 1]
            if (
                body < body_th
                and upper > body
                and lower < shadow_th
                and min(o_i, c_i) > max(prev_o, prev_c)
            ):
                out[i] = -100

            body_sum += body - abs(c_v[i - 10] - o_v[i - 10])
            shadow_sum += (h_i - l_i) - (h_v[i - 10] - l_v[i - 10])

        return pl.Series("cdl_shootingstar", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_shootingstar",))


cdl_shooting_star = cdl_shootingstar


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("invertedhammer",))
def cdl_invertedhammer(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Inverted Hammer pattern (small body, long upper shadow, gap below prior body).

    Returns +100 when Inverted Hammer occurs, 0 otherwise.
    """

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_invertedhammer"):
            return pl.Series(
                "cdl_invertedhammer", _rust_ta.cdl_invertedhammer(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_invertedhammer", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        body_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))
        shadow_sum = sum(h_v[i] - l_v[i] for i in range(1, 11))

        for i in range(lookback, n):
            o_i, h_i, l_i, c_i = o_v[i], h_v[i], l_v[i], c_v[i]
            body = abs(c_i - o_i)
            upper = h_i - max(o_i, c_i)
            lower = min(o_i, c_i) - l_i

            body_th = body_sum / 10.0
            shadow_th = 0.1 * (shadow_sum / 10.0)

            prev_o, prev_c = o_v[i - 1], c_v[i - 1]
            if (
                body < body_th
                and upper > body
                and lower < shadow_th
                and max(o_i, c_i) < min(prev_o, prev_c)
            ):
                out[i] = 100

            body_sum += body - abs(c_v[i - 10] - o_v[i - 10])
            shadow_sum += (h_i - l_i) - (h_v[i - 10] - l_v[i - 10])

        return pl.Series("cdl_invertedhammer", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_invertedhammer",))


cdl_inverted_hammer = cdl_invertedhammer


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("engulfing",))
def cdl_engulfing(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Engulfing pattern (+100 Bullish Engulfing, -100 Bearish Engulfing, 0 otherwise)."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_engulfing"):
            return pl.Series("cdl_engulfing", _rust_ta.cdl_engulfing(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        if n < 2:
            return pl.Series("cdl_engulfing", out, dtype=pl.Int32)

        o_v, c_v = o, c
        for i in range(1, n):
            o1, c1 = o_v[i - 1], c_v[i - 1]
            o2, c2 = o_v[i], c_v[i]
            bullish = (c1 < o1) and (c2 >= o1) and (o2 <= c1)
            bearish = (c1 >= o1) and (c2 < o2) and (o2 >= c1) and (c2 <= o1)
            if bullish:
                out[i] = 100
            elif bearish:
                out[i] = -100

        return pl.Series("cdl_engulfing", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_engulfing",))


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("harami",))
def cdl_harami(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Harami pattern (+100 Bullish Harami, -100 Bearish Harami, 0 otherwise)."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_harami"):
            return pl.Series("cdl_harami", _rust_ta.cdl_harami(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_harami", out, dtype=pl.Int32)

        o_v, c_v = o, c
        body_long_sum = sum(abs(c_v[i] - o_v[i]) for i in range(10))
        body_short_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))

        for i in range(lookback, n):
            o_i, c_i = o_v[i], c_v[i]
            prev_o, prev_c = o_v[i - 1], c_v[i - 1]

            long_th = body_long_sum / 10.0
            short_th = body_short_sum / 10.0

            prev_body = abs(prev_c - prev_o)
            cur_body = abs(c_i - o_i)
            prev_color = 1 if prev_c >= prev_o else -1

            if (
                prev_body > long_th
                and cur_body <= short_th
                and max(o_i, c_i) < max(prev_o, prev_c)
                and min(o_i, c_i) > min(prev_o, prev_c)
            ):
                out[i] = -prev_color * 100

            body_long_sum += abs(prev_c - prev_o) - abs(c_v[i - 11] - o_v[i - 11])
            body_short_sum += cur_body - abs(c_v[i - 10] - o_v[i - 10])

        return pl.Series("cdl_harami", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_harami",))


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("morningstar",))
def cdl_morningstar(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Morning Star pattern (3-candle bullish reversal). Returns +100 or 0."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_morningstar"):
            return pl.Series(
                "cdl_morningstar", _rust_ta.cdl_morningstar(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 12
        if n <= lookback:
            return pl.Series("cdl_morningstar", out, dtype=pl.Int32)

        o_v, c_v = o, c
        body_long_sum = sum(abs(c_v[i] - o_v[i]) for i in range(10))
        body_short_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))
        body_short2_sum = sum(abs(c_v[i] - o_v[i]) for i in range(2, 12))

        for i in range(lookback, n):
            o_a, c_a = o_v[i - 2], c_v[i - 2]
            o_b, c_b = o_v[i - 1], c_v[i - 1]
            o_c, c_c = o_v[i], c_v[i]

            long_th = body_long_sum / 10.0
            short_th = body_short_sum / 10.0
            short2_th = body_short2_sum / 10.0

            body_a = abs(c_a - o_a)
            body_b = abs(c_b - o_b)
            body_c = abs(c_c - o_c)

            if (
                (c_a < o_a)
                and body_a > long_th
                and body_b <= short_th
                and max(o_b, c_b) < min(o_a, c_a)
                and (c_c >= o_c)
                and body_c > short2_th
                and c_c > c_a + body_a * 0.3
            ):
                out[i] = 100

            body_long_sum += body_a - abs(c_v[i - 12] - o_v[i - 12])
            body_short_sum += body_b - abs(c_v[i - 11] - o_v[i - 11])
            body_short2_sum += body_c - abs(c_v[i - 10] - o_v[i - 10])

        return pl.Series("cdl_morningstar", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_morningstar",))


cdl_morning_star = cdl_morningstar


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("eveningstar",))
def cdl_eveningstar(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Evening Star pattern (3-candle bearish reversal). Returns -100 or 0."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_eveningstar"):
            return pl.Series(
                "cdl_eveningstar", _rust_ta.cdl_eveningstar(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 12
        if n <= lookback:
            return pl.Series("cdl_eveningstar", out, dtype=pl.Int32)

        o_v, c_v = o, c
        body_long_sum = sum(abs(c_v[i] - o_v[i]) for i in range(10))
        body_short_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))
        body_short2_sum = sum(abs(c_v[i] - o_v[i]) for i in range(2, 12))

        for i in range(lookback, n):
            o_a, c_a = o_v[i - 2], c_v[i - 2]
            o_b, c_b = o_v[i - 1], c_v[i - 1]
            o_c, c_c = o_v[i], c_v[i]

            long_th = body_long_sum / 10.0
            short_th = body_short_sum / 10.0
            short2_th = body_short2_sum / 10.0

            body_a = abs(c_a - o_a)
            body_b = abs(c_b - o_b)
            body_c = abs(c_c - o_c)

            if (
                (c_a >= o_a)
                and body_a > long_th
                and body_b <= short_th
                and min(o_b, c_b) > max(o_a, c_a)
                and (c_c < o_c)
                and body_c > short2_th
                and c_c < c_a - body_a * 0.3
            ):
                out[i] = -100

            body_long_sum += body_a - abs(c_v[i - 12] - o_v[i - 12])
            body_short_sum += body_b - abs(c_v[i - 11] - o_v[i - 11])
            body_short2_sum += body_c - abs(c_v[i - 10] - o_v[i - 10])

        return pl.Series("cdl_eveningstar", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_eveningstar",))


cdl_evening_star = cdl_eveningstar


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("piercing",))
def cdl_piercing(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Piercing pattern (bullish reversal into prior long black body). Returns +100 or 0."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_piercing"):
            return pl.Series("cdl_piercing", _rust_ta.cdl_piercing(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_piercing", out, dtype=pl.Int32)

        o_v, l_v, c_v = o, lo, c
        body_prev_sum = sum(abs(c_v[i] - o_v[i]) for i in range(10))
        body_cur_sum = sum(abs(c_v[i] - o_v[i]) for i in range(1, 11))

        for i in range(lookback, n):
            o_prev, c_prev, l_prev = o_v[i - 1], c_v[i - 1], l_v[i - 1]
            o_cur, c_cur = o_v[i], c_v[i]

            long_prev_th = body_prev_sum / 10.0
            long_cur_th = body_cur_sum / 10.0

            body_prev = abs(c_prev - o_prev)
            body_cur = abs(c_cur - o_cur)

            if (
                (c_prev < o_prev)
                and body_prev > long_prev_th
                and (c_cur >= o_cur)
                and body_cur > long_cur_th
                and o_cur < l_prev
                and c_cur < o_prev
                and c_cur > c_prev + body_prev * 0.5
            ):
                out[i] = 100

            body_prev_sum += body_prev - abs(c_v[i - 11] - o_v[i - 11])
            body_cur_sum += body_cur - abs(c_v[i - 10] - o_v[i - 10])

        return pl.Series("cdl_piercing", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_piercing",))


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("darkcloudcover",))
def cdl_darkcloudcover(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Dark Cloud Cover pattern (bearish reversal into prior long white body). Returns -100 or 0."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_darkcloudcover"):
            return pl.Series(
                "cdl_darkcloudcover", _rust_ta.cdl_darkcloudcover(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 11
        if n <= lookback:
            return pl.Series("cdl_darkcloudcover", out, dtype=pl.Int32)

        o_v, h_v, c_v = o, h, c
        body_long_sum = sum(abs(c_v[i] - o_v[i]) for i in range(10))

        for i in range(lookback, n):
            o_prev, c_prev, h_prev = o_v[i - 1], c_v[i - 1], h_v[i - 1]
            o_cur, c_cur = o_v[i], c_v[i]

            long_th = body_long_sum / 10.0
            body_prev = abs(c_prev - o_prev)

            if (
                (c_prev >= o_prev)
                and body_prev > long_th
                and (c_cur < o_cur)
                and o_cur > h_prev
                and c_cur > o_prev
                and c_cur < c_prev - body_prev * 0.5
            ):
                out[i] = -100

            body_long_sum += body_prev - abs(c_v[i - 11] - o_v[i - 11])

        return pl.Series("cdl_darkcloudcover", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_darkcloudcover",))


cdl_dark_cloud_cover = cdl_darkcloudcover


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("marubozu",))
def cdl_marubozu(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Marubozu pattern (long body with very short shadows). Returns +100 or -100."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_marubozu"):
            return pl.Series("cdl_marubozu", _rust_ta.cdl_marubozu(o, h, lo, c), dtype=pl.Int32)
        n = len(o)
        out = [0] * n
        if n <= 10:
            return pl.Series("cdl_marubozu", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        body_sum = sum(abs(c_v[i] - o_v[i]) for i in range(10))
        range_sum = sum(h_v[i] - l_v[i] for i in range(10))

        for i in range(10, n):
            o_i, h_i, l_i, c_i = o_v[i], h_v[i], l_v[i], c_v[i]
            body = abs(c_i - o_i)
            hl = h_i - l_i
            upper = h_i - max(o_i, c_i)
            lower = min(o_i, c_i) - l_i

            body_th = body_sum / 10.0
            shadow_th = 0.1 * (range_sum / 10.0)

            if body > body_th and upper < shadow_th and lower < shadow_th:
                out[i] = 100 if c_i >= o_i else -100

            body_sum += body - abs(c_v[i - 10] - o_v[i - 10])
            range_sum += hl - (h_v[i - 10] - l_v[i - 10])

        return pl.Series("cdl_marubozu", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_marubozu",))


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("3whitesoldiers",))
def cdl_3whitesoldiers(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Three Advancing White Soldiers pattern (+100 or 0)."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_3whitesoldiers"):
            return pl.Series(
                "cdl_3whitesoldiers", _rust_ta.cdl_3whitesoldiers(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 12
        if n <= lookback:
            return pl.Series("cdl_3whitesoldiers", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        shadow_sum = [
            sum(h_v[i] - l_v[i] for i in range(10)),
            sum(h_v[i] - l_v[i] for i in range(1, 11)),
            sum(h_v[i] - l_v[i] for i in range(2, 12)),
        ]
        near_sum = [
            sum(h_v[i] - l_v[i] for i in range(5, 10)),
            sum(h_v[i] - l_v[i] for i in range(6, 11)),
        ]
        far_sum = [
            sum(h_v[i] - l_v[i] for i in range(5, 10)),
            sum(h_v[i] - l_v[i] for i in range(6, 11)),
        ]
        body_short_sum = sum(abs(c_v[i] - o_v[i]) for i in range(2, 12))

        for i in range(lookback, n):
            o_a, h_a, l_a, c_a = o_v[i - 2], h_v[i - 2], l_v[i - 2], c_v[i - 2]
            o_b, h_b, l_b, c_b = o_v[i - 1], h_v[i - 1], l_v[i - 1], c_v[i - 1]
            o_c, h_c, l_c, c_c = o_v[i], h_v[i], l_v[i], c_v[i]

            shadow0 = 0.1 * (shadow_sum[0] / 10.0)
            shadow1 = 0.1 * (shadow_sum[1] / 10.0)
            shadow2 = 0.1 * (shadow_sum[2] / 10.0)

            near1 = 0.2 * (near_sum[0] / 5.0)
            near2 = 0.2 * (near_sum[1] / 5.0)

            far1 = 0.6 * (far_sum[0] / 5.0)
            far2 = 0.6 * (far_sum[1] / 5.0)

            body_short = body_short_sum / 10.0

            body_a = c_a - o_a
            body_b = c_b - o_b
            body_c = c_c - o_c

            upper_a = h_a - c_a
            upper_b = h_b - c_b
            upper_c = h_c - c_c

            if (
                c_a > o_a
                and c_b > o_b
                and c_c > o_c
                and c_b > c_a
                and c_c > c_b
                and upper_a < shadow0
                and upper_b < shadow1
                and upper_c < shadow2
                and o_b > o_a
                and o_b <= c_a + near1
                and o_c > o_b
                and o_c <= c_b + near2
                and body_b > body_a - far1
                and body_c > body_b - far2
                and body_c > body_short
            ):
                out[i] = 100

            shadow_sum[0] += (h_a - l_a) - (h_v[i - 12] - l_v[i - 12])
            shadow_sum[1] += (h_b - l_b) - (h_v[i - 11] - l_v[i - 11])
            shadow_sum[2] += (h_c - l_c) - (h_v[i - 10] - l_v[i - 10])

            near_sum[0] += (h_b - l_b) - (h_v[i - 6] - l_v[i - 6])
            near_sum[1] += (h_c - l_c) - (h_v[i - 5] - l_v[i - 5])

            far_sum[0] += (h_b - l_b) - (h_v[i - 6] - l_v[i - 6])
            far_sum[1] += (h_c - l_c) - (h_v[i - 5] - l_v[i - 5])

            body_short_sum += abs(c_c - o_c) - abs(c_v[i - 10] - o_v[i - 10])

        return pl.Series("cdl_3whitesoldiers", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_3whitesoldiers",))


cdl_three_white_soldiers = cdl_3whitesoldiers


@ta_op(kind="cdl", memory="finite", tier=2, outputs=("3blackcrows",))
def cdl_3blackcrows(
    open: Series | str = "open",
    high: Series | str = "high",
    low: Series | str = "low",
    close: Series | str = "close",
) -> Series:
    """Three Black Crows pattern (-100 or 0)."""

    def kernel(o: pl.Series, h: pl.Series, lo: pl.Series, c: pl.Series) -> pl.Series:
        if _rust_ta is not None and hasattr(_rust_ta, "cdl_3blackcrows"):
            return pl.Series(
                "cdl_3blackcrows", _rust_ta.cdl_3blackcrows(o, h, lo, c), dtype=pl.Int32
            )
        n = len(o)
        out = [0] * n
        lookback = 13
        if n <= lookback:
            return pl.Series("cdl_3blackcrows", out, dtype=pl.Int32)

        o_v, h_v, l_v, c_v = o, h, lo, c
        shadow_sum = [
            sum(h_v[i] - l_v[i] for i in range(10)),
            sum(h_v[i] - l_v[i] for i in range(1, 11)),
            sum(h_v[i] - l_v[i] for i in range(2, 12)),
        ]

        for i in range(lookback, n):
            o_p3, c_p3 = o_v[i - 3], c_v[i - 3]
            o_a, h_a, l_a, c_a = o_v[i - 2], h_v[i - 2], l_v[i - 2], c_v[i - 2]
            o_b, h_b, l_b, c_b = o_v[i - 1], h_v[i - 1], l_v[i - 1], c_v[i - 1]
            o_c, h_c, l_c, c_c = o_v[i], h_v[i], l_v[i], c_v[i]

            shadow0 = 0.1 * (shadow_sum[0] / 10.0)
            shadow1 = 0.1 * (shadow_sum[1] / 10.0)
            shadow2 = 0.1 * (shadow_sum[2] / 10.0)

            lower_a = c_a - l_a
            lower_b = c_b - l_b
            lower_c = c_c - l_c

            if (
                c_a < o_a
                and c_b < o_b
                and c_c < o_c
                and c_b < c_a
                and c_c < c_b
                and o_a <= max(o_p3, c_p3)
                and o_b <= o_a
                and o_b >= c_a
                and o_c <= o_b
                and o_c >= c_b
                and lower_a < shadow0
                and lower_b < shadow1
                and lower_c < shadow2
            ):
                out[i] = -100

            shadow_sum[0] += (h_a - l_a) - (h_v[i - 12] - l_v[i - 12])
            shadow_sum[1] += (h_b - l_b) - (h_v[i - 11] - l_v[i - 11])
            shadow_sum[2] += (h_c - l_c) - (h_v[i - 10] - l_v[i - 10])

        return pl.Series("cdl_3blackcrows", out, dtype=pl.Int32)

    o = _ensure_series(open)
    h = _ensure_series(high)
    lo = _ensure_series(low)
    c = _ensure_series(close)
    return _apply_ts_kernel(kernel, o, h, lo, c, output_names=("cdl_3blackcrows",))


cdl_three_black_crows = cdl_3blackcrows
