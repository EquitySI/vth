"""Utility Operators for strategy composition (ta.util).

Includes cross-asset reference (ref), conditional branching (if_else), stateful
position latching (ts_latch), and session start detection (session_start).
"""

from typing import Any

import polars as pl

from vector_trading.core.series import Series
from vector_trading.ta.registry import _apply_ts_kernel, _ensure_series, ta_op

try:
    from vector_trading import _core

    _rust_ta = getattr(_core, "ta", None)
except ImportError:
    _rust_ta = None


@ta_op(kind="util", memory="finite", tier=1, outputs=("ref",))
def ref(x: Series | str, symbol: str) -> Series:
    """Read a series for a specific symbol aligned to each datetime.

    For every row, retrieves the value of x for the given symbol at the same
    datetime. Returns null when that symbol has no bar at that datetime.
    """
    s = _ensure_series(x)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns and "symbol" in parent.columns:
        # Extract the target symbol's values per datetime
        sub_df = (
            parent._df.filter(pl.col("symbol") == symbol)
            .select(["datetime", col_name])
            .unique(subset=["datetime"])
            .rename({col_name: f"__ref_{symbol}_{col_name}__"})
        )
        joined = parent._df.select(["datetime"]).join(sub_df, on="datetime", how="left")
        res = joined[f"__ref_{symbol}_{col_name}__"]
        return Series(res, name=f"{col_name}_{symbol}", parent=parent)

    # Standalone series without panel
    return s


@ta_op(kind="util", memory="finite", tier=1, outputs=("if_else",))
def if_else(cond: Any, a: Any, b: Any) -> Series:
    """Conditional multiplexer: a where cond is True, b where cond is False.

    Returns null where cond is null.

    Parameters:
        cond: Boolean Series or expression
        a: Value or Series when cond is True
        b: Value or Series when cond is False
    """
    cond_s = _ensure_series(cond)
    a_s = a._s if isinstance(a, Series) else a
    b_s = b._s if isinstance(b, Series) else b

    expr = pl.when(cond_s._s.is_null()).then(None).when(cond_s._s).then(a_s).otherwise(b_s)
    res = pl.select(expr.alias(cond_s.name or "if_else"))[cond_s.name or "if_else"]
    parent = (
        cond_s.parent
        or (a.parent if isinstance(a, Series) else None)
        or (b.parent if isinstance(b, Series) else None)
    )
    return Series(res, name=cond_s.name or "if_else", parent=parent)


@ta_op(kind="util", memory="decaying", tier=1, outputs=("latch",))
def ts_latch(entry: Any, exit: Any, initial: bool = False) -> Series:
    """Stateful latching per symbol: True on entry, False on exit (exit wins on collision).

    Keeps previous state otherwise. Null in entry or exit counts as False.
    """

    def kernel(en_s: Any, ex_s: Any) -> list[bool]:
        if _rust_ta is not None and hasattr(_rust_ta, "ts_latch"):
            return _rust_ta.ts_latch(en_s, ex_s, bool(initial))
        en_list = en_s if isinstance(en_s, list) else en_s.to_list()
        ex_list = ex_s if isinstance(ex_s, list) else ex_s.to_list()
        n = len(en_list)
        state = bool(initial)
        out = [False] * n

        for i in range(n):
            e = bool(en_list[i]) if en_list[i] is not None else False
            x = bool(ex_list[i]) if ex_list[i] is not None else False
            if x:
                state = False
            elif e:
                state = True
            out[i] = state

        return out

    en = _ensure_series(entry)
    ex = _ensure_series(exit)
    return _apply_ts_kernel(kernel, en, ex, output_names=("latch",))


@ta_op(kind="util", memory="finite", tier=2, outputs=("session_start",))
def session_start(df_or_dt: Any) -> Series:
    """Detects session start (first bar of each trading day).

    Returns a boolean Series that is True on the first bar of each day.
    """
    if hasattr(df_or_dt, "columns") and "datetime" in df_or_dt.columns:
        dt = df_or_dt["datetime"]
    else:
        dt = _ensure_series(df_or_dt)

    def kernel(dt_s: list[Any]) -> list[bool]:
        n = len(dt_s)
        if n == 0:
            return []
        out = [True] * n
        for i in range(1, n):
            d_prev = dt_s[i - 1].date() if hasattr(dt_s[i - 1], "date") else dt_s[i - 1]
            d_cur = dt_s[i].date() if hasattr(dt_s[i], "date") else dt_s[i]
            out[i] = d_cur != d_prev
        return out

    dt_s = _ensure_series(dt)
    return _apply_ts_kernel(kernel, dt_s, output_names=("session_start",))


__all__ = [
    "if_else",
    "ref",
    "session_start",
    "ts_latch",
]
