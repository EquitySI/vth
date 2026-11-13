"""Small hand-written panels for the Series and DataFrame tests (SER lane)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vector_trading import _core

START = datetime(2026, 1, 1, tzinfo=UTC)


def hours(n: int) -> datetime:
    """The bar end `n` hours after the start of the test calendar."""
    return START + timedelta(hours=n)


def make_panel(rows: list[tuple[str, int, float]], **extra: list[float | None]) -> _core.DataFrame:
    """Panel from `(symbol, hour, close)` rows, sorted by symbol then hour."""
    from vector_trading import _core

    rows = sorted(rows, key=lambda r: (r[0], r[1]))
    close = [r[2] for r in rows]
    columns: dict[str, list[Any]] = {
        "datetime": [hours(r[1]) for r in rows],
        "symbol": [r[0] for r in rows],
        "open": close,
        "high": [c + 1.0 for c in close],
        "low": [max(c - 1.0, 0.5) for c in close],
        "close": close,
        "volume": [100.0] * len(rows),
    }
    columns.update(extra)
    return _core._panel_from_columns(columns, interval="1h")


def two_symbols() -> _core.DataFrame:
    """A closes 1, 2, 3 and B closes 10, 20, 30 on the same three bars."""
    return make_panel(
        [
            ("A", 1, 1.0),
            ("A", 2, 2.0),
            ("A", 3, 3.0),
            ("B", 1, 10.0),
            ("B", 2, 20.0),
            ("B", 3, 30.0),
        ]
    )


def only_a() -> _core.DataFrame:
    """The A rows of `two_symbols()` alone."""
    return make_panel([("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0)])


def values(series: _core.Series) -> list[Any]:
    """The values of a Series as a list (None for null)."""
    return series.to_list()
