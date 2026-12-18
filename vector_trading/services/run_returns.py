"""The daily returns of a stored run (``runs series --what returns``).

The returns are the engine's: ``_core.daily_returns`` buckets the stored equity table by trading
date in the profile time zone and measures each date against the one before it, the first
against the initial cash, exactly as the return metrics do. The table read is the stored
Parquet equity table, every bar of it, never the thinned chart.

The time zone, the currency and the initial cash are those the run used, read from its stored
inputs (``config_json``). A book is measured in UTC against the book's initial cash, as its own
metrics are. A run stored without inputs reads its profile as it is now and the initial cash of
its request.
"""

from __future__ import annotations

from typing import Any

from vector_trading import _core
from vector_trading.errors import AlphaNotFoundError
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

__all__ = ["daily_returns"]

UTC_TEXT = "%Y-%m-%dT%H:%M:%SZ"


def _datetimes_ns(values: Any) -> list[int]:
    """Bar times (ISO text in UTC, or datetimes) as UTC nanoseconds."""
    import polars as pl

    column = values if isinstance(values, pl.Series) else pl.Series("datetime", values)
    if column.dtype == pl.String:
        column = column.str.to_datetime(UTC_TEXT, time_zone="UTC", time_unit="ns")
    elif isinstance(column.dtype, pl.Datetime) and column.dtype.time_zone is None:
        column = column.dt.replace_time_zone("UTC")
    return [int(v) for v in column.dt.epoch("ns").to_list()]


def _book_basis(run: dict[str, Any]) -> tuple[float, str, str | None]:
    from vector_trading.services.book import SETTING_KEYS

    mapping = (run.get("request") or {}).get("book") or {}
    settings = {k: mapping[k] for k in SETTING_KEYS if k in mapping}
    return float(_core.BacktestConfig.from_dict(settings).initial_cash), "UTC", None


def _stored_basis(inputs: dict[str, Any]) -> tuple[float, str, str | None] | None:
    profile = inputs.get("profile")
    config = inputs.get("config")
    if not isinstance(profile, dict) or not isinstance(config, dict):
        return None
    cash = config.get("initial_cash")
    timezone = profile.get("timezone")
    if not isinstance(cash, int | float) or not isinstance(timezone, str):
        return None
    currency = profile.get("currency")
    return float(cash), timezone, currency if isinstance(currency, str) else None


def _current_basis(settings: Settings, run: dict[str, Any]) -> tuple[float, str, str | None]:
    from vector_trading.services import profiles

    request = run.get("request") or {}
    cash = float(_core.BacktestConfig.from_dict(request.get("config") or {}).initial_cash)
    try:
        profile = profiles.get_profile(
            settings, run.get("profile") or "binance_spot", kinds=("spot", "stock", "future")
        )
    except Exception:  # a profile removed since the run: its dates read in UTC
        return cash, "UTC", None
    return cash, str(profile.timezone), str(profile.currency)


def basis(settings: Settings, store: Store, run: dict[str, Any]) -> tuple[float, str, str | None]:
    """``(initial cash, time zone, currency)`` the run's returns are measured with."""
    if (run.get("request") or {}).get("book"):
        return _book_basis(run)
    inputs = store.run_inputs(run["id"])
    found = _stored_basis(inputs) if inputs is not None else None
    return found if found is not None else _current_basis(settings, run)


def daily_returns(
    settings: Settings, store: Store, run: dict[str, Any], table: str = "equity"
) -> dict[str, Any]:
    """``{timezone, currency, initial_cash, days, date, equity, return}`` of the run's ``table``.

    ``date`` is ``YYYY-MM-DD`` in the time zone; ``return`` is a share (0.004 is +0.4 %).
    ``AlphaNotFoundError`` when the run has no such table.
    """
    found = store.get_series_table(run["id"], table)
    if found is None:
        raise AlphaNotFoundError(f"run '{run['id']}' has no '{table}' table.")
    if isinstance(found, dict):
        times, equity = found.get("datetime"), found.get("equity")
    else:
        names = set(found.columns)
        times = found["datetime"] if "datetime" in names else None
        equity = found["equity"].to_list() if "equity" in names else None
    if times is None or equity is None:
        raise AlphaNotFoundError(f"run '{run['id']}' has no equity column in '{table}'.")
    cash, timezone, currency = basis(settings, store, run)
    rows = _core.daily_returns(cash, timezone, _datetimes_ns(times), [float(v) for v in equity])
    return {
        "timezone": timezone,
        "currency": currency,
        "initial_cash": cash,
        "days": len(rows),
        "date": [row[0] for row in rows],
        "equity": [row[1] for row in rows],
        "return": [row[2] for row in rows],
    }
