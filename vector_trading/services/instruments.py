"""The instruments table (Spec 03 section 2): per-symbol ``sector``, ``lot_size``, ``min_qty``
and ``min_notional``, read from CSV or Parquet with ``--instruments PATH``.

The table is read once per command into a plain dict that the request carries::

    {"path": "...", "columns": ["lot_size", "sector"], "rows": {"BTCUSDT": {"lot_size": 0.001}}}

``columns`` lists the known columns the file has, ``rows`` keeps only the values that are set.
Other file columns are dropped (``tick_size`` is checked, then dropped: it is informational in
v1). The stored request and ``config_hash`` hold this content, never only the path.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading.errors import ConfigError

SYMBOL = "symbol"
SECTOR = "sector"
#: The size columns that override the profile defaults, in the order of Spec 03.
SIZES = ("lot_size", "min_qty", "min_notional")
#: Numeric columns that are checked; only ``SIZES`` reach the simulator.
NUMBERS = (*SIZES, "tick_size")
#: The columns kept in the request and in ``config_hash``, besides ``symbol``.
KEPT = (SECTOR, *SIZES)
#: The longest file value an error message repeats.
SHOWN = 40
#: The most symbols a warning names.
NAMED = 10


def _shown(value: Any) -> str:
    text = str(value)
    return text if len(text) <= SHOWN else text[: SHOWN - 3] + "..."


def _frame(path: Path) -> pl.DataFrame:
    """The file as a table with every column read as text (CSV) or as stored (Parquet)."""
    label = f"--instruments: {path}"
    if not path.exists():
        raise ConfigError(f"{label} does not exist. Give the path of a CSV or Parquet file.")
    if path.is_dir():
        raise ConfigError(f"{label} is a directory. Give the path of a CSV or Parquet file.")
    if not os.access(path, os.R_OK):
        raise ConfigError(f"{label} cannot be read (permission denied).")
    suffix = path.suffix.lower()
    if suffix not in (".csv", ".parquet"):
        raise ConfigError(
            f"{label} has the unknown file type '{_shown(path.suffix) or 'none'}'. "
            "Use a .csv or .parquet file."
        )
    try:
        if suffix == ".csv":
            return pl.read_csv(path, infer_schema=False)
        return pl.read_parquet(path)
    except pl.exceptions.NoDataError:
        raise ConfigError(f"{label} is empty. Write a header row with a 'symbol' column.") from None
    except OSError as exc:
        raise ConfigError(f"{label} cannot be read ({exc.strerror or 'read error'}).") from None
    except Exception:  # polars reports a malformed file with several error types
        kind = "CSV" if suffix == ".csv" else "Parquet"
        raise ConfigError(f"{label} is not a valid {kind} file.") from None


def _text(column: pl.Series, label: str) -> list[str | None]:
    if column.dtype not in (pl.String, pl.Null):
        raise ConfigError(f"{label}: column '{column.name}' must be text, got {column.dtype}.")
    return [None if v is None or not str(v).strip() else str(v).strip() for v in column]


def _number(value: Any, name: str, symbol: str, label: str) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        number = math.nan
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ConfigError(
                f"{label}: {name} of '{_shown(symbol)}' is '{_shown(value)}', not a number."
            ) from None
    if not math.isfinite(number) or number <= 0:
        raise ConfigError(
            f"{label}: {name} of '{_shown(symbol)}' must be a positive number, got "
            f"'{_shown(value)}'. Fix the row or leave the cell empty to use the profile value."
        )
    return number


def read_instruments(path: str | Path) -> dict[str, Any]:
    """The table at ``path`` as ``{path, columns, rows}``. Raises :class:`ConfigError` for a
    missing, unreadable, empty or malformed file, a missing ``symbol`` column, an empty or
    repeated symbol, and a value that is not a positive finite number. Rows of symbols that are
    not in a dataset are kept: the simulator never looks them up."""
    file = Path(path)
    label = f"--instruments: {file}"
    frame = _frame(file)
    names = [str(n).strip() for n in frame.columns]
    frame.columns = names
    if SYMBOL not in names:
        raise ConfigError(f"{label} has no '{SYMBOL}' column. Its first row must name the columns.")
    if frame.height == 0:
        raise ConfigError(f"{label} has a header but no rows. Add one row per symbol.")
    symbols = _text(frame[SYMBOL], label)
    sectors = _text(frame[SECTOR], label) if SECTOR in names else [None] * frame.height
    rows: dict[str, dict[str, Any]] = {}
    for i, symbol in enumerate(symbols):
        if symbol is None:
            raise ConfigError(f"{label}: row {i + 1} has no symbol. Fill or drop the row.")
        if symbol in rows:
            raise ConfigError(f"{label}: symbol '{_shown(symbol)}' has more than one row.")
        row: dict[str, Any] = {}
        if sectors[i] is not None:
            row[SECTOR] = sectors[i]
        for name in NUMBERS:
            if name in names:
                value = _number(frame[name][i], name, symbol, label)
                if value is not None and name in SIZES:
                    row[name] = value
        rows[symbol] = row
    columns = sorted(name for name in KEPT if name in names)
    return {"path": str(file), "columns": columns, "rows": rows}


def table_of(request: dict[str, Any]) -> dict[str, Any] | None:
    """The instruments table a request carries, or ``None``."""
    table = request.get("instruments")
    return table if isinstance(table, dict) else None


def hash_input(request: dict[str, Any]) -> dict[str, Any] | None:
    """What of the table goes into ``config_hash``: its columns and rows, not its path."""
    table = table_of(request)
    if table is None:
        return None
    return {"columns": table["columns"], "rows": table["rows"]}


def size_rules(request: dict[str, Any]) -> dict[str, dict[str, float]] | None:
    """``{symbol: {lot_size, min_qty, min_notional}}`` for ``simulate(instruments=...)``, or
    ``None`` without a table. A value left empty keeps the profile default."""
    table = table_of(request)
    if table is None:
        return None
    out: dict[str, dict[str, float]] = {}
    for symbol, row in table["rows"].items():
        sizes = {k: v for k, v in row.items() if k in SIZES}
        if sizes:
            out[symbol] = sizes
    return out


def sectors_of(request: dict[str, Any]) -> dict[str, str] | None:
    """The sector of each symbol: the table's ``sector`` column, then ``--sectors`` over it (the
    flag wins for the symbols it names). ``None`` when neither gives a sector."""
    out: dict[str, str] = {}
    table = table_of(request)
    if table is not None:
        out.update({s: r[SECTOR] for s, r in table["rows"].items() if SECTOR in r})
    out.update(request.get("sectors") or {})
    return out or None


def _sector_cap(risk: Any) -> bool:
    cap = risk.get("max_sector_weight") if isinstance(risk, dict) else None
    return cap is not None


def require_columns(request: dict[str, Any]) -> None:
    """Raise :class:`ConfigError` when a feature needs a column the run does not have
    (Spec 03 section 2): ``max_sector_weight`` needs a sector, from the table's ``sector``
    column or from ``--sectors``. Called before the alpha runs and before a run is stored."""
    if not _sector_cap(request.get("risk")) or sectors_of(request):
        return
    table = table_of(request)
    if table is None:
        raise ConfigError(
            "max_sector_weight needs a 'sector' column in the instruments table. "
            "Pass --instruments PATH."
        )
    if SECTOR not in table["columns"]:
        raise ConfigError(
            f"max_sector_weight needs a 'sector' column in the instruments table "
            f"{table['path']}; it has {', '.join([SYMBOL, *table['columns']])}."
        )
    raise ConfigError(
        f"max_sector_weight needs a sector, but every 'sector' cell of the instruments table "
        f"{table['path']} is empty."
    )


def sector_warnings(request: dict[str, Any], symbols: list[str]) -> list[str]:
    """A warning naming the panel symbols that have no sector while ``max_sector_weight`` is
    set: the sector cap does not apply to them."""
    if not _sector_cap(request.get("risk")):
        return []
    sectors = sectors_of(request) or {}
    missing = sorted(s for s in set(symbols) if s not in sectors)
    if not missing:
        return []
    named = ", ".join(missing[:NAMED])
    more = f" and {len(missing) - NAMED} more" if len(missing) > NAMED else ""
    return [
        f"max_sector_weight does not apply to {len(missing)} symbols with no sector: "
        f"{named}{more}. Give them a sector in the instruments table or --sectors."
    ]
