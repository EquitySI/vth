"""The catalog behind the editor and the forms: operators, the Series API, dataset columns."""

from __future__ import annotations

from typing import Any

from vector_trading import _core, ta
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings

#: Curated one-line documentation of the alpha-facing API (Spec 04). The Rust classes carry no
#: docstrings, so the editor reads them from here.
SERIES_DOCS: dict[str, tuple[str, str]] = {
    "shift": (
        "shift(periods=1)",
        "Value `periods` bars ago, per symbol; null at the start of each symbol.",
    ),
    "diff": ("diff(periods=1)", "`x - x.shift(periods)`, per symbol."),
    "pct_change": (
        "pct_change(periods=1)",
        "`x / x.shift(periods) - 1`, per symbol; null when the earlier value is 0.",
    ),
    "rolling": (
        "rolling(window, min_periods=None)",
        "A rolling window of `window` bars per symbol: `.mean() .sum() .std() .min() .max() .median() .quantile(q) .skew() .kurt() .rank() .zscore() .count()`.",
    ),
    "ewm": (
        "ewm(span=None, halflife=None, alpha=None, adjust=False, min_periods=None)",
        "An exponentially weighted window per symbol: `.mean() .var() .std()`.",
    ),
    "ffill": ("ffill(limit=None)", "Forward fill within each symbol."),
    "bfill": ("bfill()", "Backward fill. Uses future bars: only inside `target_context()`."),
    "cumsum": (
        "cumsum()",
        "Running sum per symbol. Depends on the first bar; use inside a difference or ratio.",
    ),
    "cumprod": ("cumprod()", "Running product per symbol."),
    "cummax": ("cummax()", "Running maximum per symbol."),
    "cummin": ("cummin()", "Running minimum per symbol."),
    "abs": ("abs()", "Absolute value."),
    "sign": ("sign()", "-1, 0 or 1."),
    "sqrt": ("sqrt()", "Square root; null for negative values."),
    "exp": ("exp()", "Exponential."),
    "log": ("log()", "Natural logarithm; null for values <= 0."),
    "log1p": ("log1p()", "`log(1 + x)`."),
    "round": ("round(decimals=0)", "Round half to even."),
    "clip": ("clip(lower=None, upper=None)", "Limit values to `[lower, upper]`."),
    "where": (
        "where(cond, other=None)",
        "Keep values where `cond` is true; otherwise `other` (null by default).",
    ),
    "mask": ("mask(cond, other=None)", "The opposite of `where`."),
    "fillna": ("fillna(value)", "Replace nulls with `value`."),
    "isna": ("isna()", "True where null."),
    "notna": ("notna()", "True where not null."),
    "isin": ("isin(values)", "True where the value is in `values`."),
    "astype": ("astype(dtype)", "Convert to `float`, `int`, `bool` or `str`."),
    "to_list": ("to_list()", "The values as a Python list (not available while an alpha runs)."),
    "head": ("head(n=5)", "The first rows with their keys (not available while an alpha runs)."),
    "tail": ("tail(n=5)", "The last rows with their keys (not available while an alpha runs)."),
    "last_n_bars": ("last_n_bars(n)", "The last `n` bars of every symbol as a new DataFrame."),
    "slice_time": ("slice_time(start=None, end=None)", "Rows between two times."),
    "columns": ("columns", "Column names."),
    "symbols": ("symbols", "Sorted symbol names."),
    "interval": ("interval", "The bar interval, for example `60m`."),
}


def operators() -> list[dict[str, Any]]:
    """Every operator with its metadata, parameters and documentation."""
    return ta.list_operators()


def series_api() -> dict[str, Any]:
    """The alpha-facing methods of the Rust classes, the blocked ones and their advice."""
    out: dict[str, Any] = {}
    for cls in ("Series", "Rolling", "Ewm", "DataFrame"):
        names = [n for n in dir(getattr(_core, cls)) if not n.startswith("_")]
        out[cls] = [
            {
                "name": n,
                "signature": SERIES_DOCS.get(n, (n + "()", ""))[0],
                "doc": SERIES_DOCS.get(n, ("", ""))[1],
            }
            for n in names
        ]
    out["blocked"] = [
        {"name": name, "advice": advice}
        for name, advice in sorted(_core.ta.blocked_methods().items())
    ]
    return out


def columns(settings: Settings, dataset_id: str) -> list[dict[str, str]]:
    """Column names and dtypes of a dataset."""
    frame = data_service.read_frame(settings, dataset_id).head(1)
    return [{"name": n, "dtype": str(frame[n].dtype)} for n in frame.columns]
