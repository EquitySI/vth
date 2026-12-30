"""The orders of ``runs list --sort`` (Spec 28 section 4.2): a sort key to its fixed SQL text.

A key is looked up here and only the text found goes into the SQL, so nothing a caller sends does;
an unknown key is ``created``. A figure is read from ``metrics_json``. A run without it (no
metrics, a kind that has not this figure, a value that is no number, a text that is not valid
JSON) comes last in both directions. Equal figures go newest first.
"""

from __future__ import annotations

DEFAULT = "created"
#: The keys that are a column of ``runs``.
COLUMNS = ("created", "alpha", "duration_ms", "dataset", "profile")
#: The keys that are a number of ``runs.metrics_json``.
FIGURES = ("total_return", "sharpe_ratio", "max_drawdown", "trades")
KEYS = COLUMNS + FIGURES


def _column(key: str, direction: str) -> str:
    return f"{key} {direction}"


def _figure(key: str, direction: str) -> str:
    # json_valid first: json_type and json_extract refuse a text that is not JSON.
    value = (
        "CASE WHEN json_valid(metrics_json) "
        f"AND json_type(metrics_json, '$.{key}') IN ('integer', 'real') "
        f"THEN json_extract(metrics_json, '$.{key}') END"
    )
    return f"{value} IS NULL, {value} {direction}, created DESC, rowid DESC"


_WAYS = ((True, "DESC"), (False, "ASC"))
_ORDERS: dict[tuple[str, bool], str] = {
    **{(key, down): _column(key, way) for key in COLUMNS for down, way in _WAYS},
    **{(key, down): _figure(key, way) for key in FIGURES for down, way in _WAYS},
}


def order_by(key: str, descending: bool) -> str:
    """The text after ``ORDER BY`` for ``key``; an unknown key sorts by :data:`DEFAULT`."""
    return _ORDERS.get((key, descending)) or _ORDERS[(DEFAULT, descending)]
