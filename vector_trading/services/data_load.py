"""The file or folder a person brings to ``load_data`` (Spec 14 section 3), read into a panel.

The input rules (names matched without case and their aliases, ``adj_close`` left out, dates
stamped at the session close of the profile, times without a zone read as UTC) are those of the
Rust read, ``_core.read_panel_file``. A file of a type only Python's Polars holds, and a CSV whose
times mix formats, are read here instead, with their names as written.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.lazy import polars as pl
from vector_trading.services import data as data_service

#: The files ``load_data`` reads; a folder is read as its ``.parquet`` files.
DATA_SUFFIXES = (".parquet", ".csv")
#: How the Rust read starts its error for text times that are not of one format.
_MIXED_TIMES = "cannot read column 'datetime' as times"
#: The columns the panel rules check.
_CHECKED = (*data_service.REQUIRED, "adj_factor")


def source_path(path: str | Path) -> Path:
    """``path`` as the file or folder to read; refuses another suffix and a missing file."""
    source = Path(path).expanduser()
    if source.is_dir():
        return source
    if source.suffix not in DATA_SUFFIXES:
        raise ConfigError(
            f"load_data reads a .parquet or .csv file or a folder of .parquet files, got "
            f"'{source.name}'."
        )
    if not source.is_file():
        raise DataError(f"file '{source}' was not found.")
    return source


def bound(value: datetime | str | None, label: str) -> datetime | None:
    """A ``start`` or ``end`` as a UTC datetime: a datetime, or ISO 8601 text such as
    ``2024-01-31`` or ``2024-01-31T00:00:00Z``. Without a zone it is UTC."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            raise ConfigError(
                f"{label} '{value}' is not an ISO date or time. Use 2024-01-31 or "
                "2024-01-31T00:00:00Z."
            ) from None
    if not isinstance(value, datetime):
        raise ConfigError(f"{label} must be a datetime or ISO text, got {type(value).__name__}.")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def symbol_list(symbols: Sequence[str] | None) -> list[str] | None:
    """The symbols to keep, or ``None`` for every symbol."""
    if symbols is None:
        return None
    if isinstance(symbols, str) or not all(isinstance(s, str) for s in symbols):
        raise ConfigError("symbols must be a list of symbol names, such as ['BTCUSDT'].")
    return list(symbols)


def read(
    source: Path,
    symbols: list[str] | None,
    start: datetime | None,
    end: datetime | None,
    interval: str | None,
    profile: Any,
) -> tuple[Any, list[str]]:
    """The panel of ``source`` cut by symbols and time, and the notices of the read."""
    try:
        return _core.read_panel_file(str(source), symbols, start, end, interval, profile)
    except DataError as exc:
        python_only = "python_only" in exc.details
        mixed = source.suffix == ".csv" and str(exc).startswith(_MIXED_TIMES)
        if source.is_dir() or not (python_only or mixed):
            raise
        refused = exc
    try:
        frame = data_service._read(source)
        if symbols is not None:
            frame = frame.filter(pl.col("symbol").cast(pl.String).is_in(symbols))
        panel = data_service.to_panel(frame, interval)
    except Exception:
        raise refused from None
    return panel.slice_time(start, end), []


def problems(panel: Any, profile: Any) -> list[dict[str, Any]]:
    """Every error and warning of the panel by the Rust rules (Spec 14 section 4)."""
    columns: dict[str, list[Any]] = {"datetime": _core._datetime_ns(panel)}
    for name in panel.columns:
        if name in _CHECKED and name != "datetime":
            columns[name] = panel[name].to_list()
    return list(_core.panel_problems(columns, profile))
