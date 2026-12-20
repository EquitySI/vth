"""The run weights of a stored backtest (``runs series --what weights``, Spec 03 section 4.1).

``vt-core`` records them after each bar's fills, one row per held symbol, from the account that
makes the bar's equity row; the backtest stores them as the run series ``weights``. This module
only reads that table: it computes no weight.
"""

from __future__ import annotations

from typing import Any

from vector_trading.services.series import downsample

__all__ = ["KEY", "WEIGHTS", "select"]

#: The name of the stored series.
WEIGHTS = "weights"
#: The column the thinning keeps the extremes of.
KEY = "weight"


def select(
    table: dict[str, list[Any]], symbol: str | None, max_points: int
) -> dict[str, list[Any]]:
    """The stored run weights ``table``: only ``symbol``'s rows when it is given, then thinned to
    about ``max_points`` rows on ``weight`` as the other curves are."""
    if symbol is not None:
        keep = [i for i, s in enumerate(table["symbol"]) if s == symbol]
        table = {k: [v[i] for i in keep] for k, v in table.items()}
    return downsample(table, KEY, max_points)
