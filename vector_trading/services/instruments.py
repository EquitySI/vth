"""The instruments table (Spec 03 section 2): per-symbol ``sector``, ``lot_size``, ``min_qty``
and ``min_notional``, read from CSV or Parquet with ``--instruments PATH``.

The table is read once per command into a plain dict that the request carries::

    {"path": "...", "columns": ["lot_size", "sector"], "rows": {"BTCUSDT": {"lot_size": 0.001}}}

``columns`` lists the known columns the file has, ``rows`` keeps only the values that are set.
Other file columns are dropped (``tick_size`` is checked, then dropped: it is informational in
v1). The stored request and ``config_hash`` hold this content, never only the path.
"""

from __future__ import annotations

import csv
import io
import math
import os
import re
import stat
from collections import Counter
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
#: Every column name the reader knows; a header equal to one except for case or spaces is an error.
KNOWN = (SYMBOL, SECTOR, *NUMBERS)
#: The longest file value an error message repeats.
SHOWN = 40
#: The most symbols a warning names.
NAMED = 10

#: The largest file read, in bytes. Counted on the bytes read, not on the size ``stat`` gives.
MAX_BYTES = 64 * 1024 * 1024


def _shown(value: Any) -> str:
    text = str(value)
    return text if len(text) <= SHOWN else text[: SHOWN - 3] + "..."


def _near(name: str) -> str:
    """``name`` without case and surrounding spaces, inner spaces as ``_``."""
    return "_".join(name.lower().split())


def _check_header(names: list[str], label: str) -> None:
    """Refuse a repeated column name and a name that differs from a known column only by case or
    spaces; other extra columns are allowed. The errors name headers, never a cell."""
    repeated = sorted((name, count) for name, count in Counter(names).items() if count > 1)
    if repeated:
        listed = "; ".join(f"column '{_shown(n)}' appears {c} times" for n, c in repeated)
        raise ConfigError(f"{label}: {listed}. Give every column its own name.")
    near = {_near(k): k for k in KNOWN}
    for name in names:
        expected = near.get(_near(name))
        if expected is not None and name != expected:
            raise ConfigError(
                f"{label}: column '{_shown(name)}' looks like '{expected}'. Rename it to "
                f"'{expected}' (exact case, no spaces) or to a name the table does not use."
            )


#: What ``csv.Error`` means in strict mode, without repeating the parser's text.
_QUOTE_PROBLEMS = (
    ("end of data", "has a quoted value that is never closed"),
    ("expected after", "has text after a closing quote"),
)


def _line_break(value: str) -> bool:
    return "\n" in value or "\r" in value


def _cap() -> str:
    mib = 1024 * 1024
    return f"{MAX_BYTES // mib} MiB" if MAX_BYTES % mib == 0 else f"{MAX_BYTES} bytes"


def _not_regular(label: str) -> ConfigError:
    return ConfigError(f"{label} is not a regular file. Give the path of a CSV or Parquet file.")


def _read(path: Path, label: str) -> bytes:
    """The bytes of a regular file, at most :data:`MAX_BYTES`. The file is opened without
    blocking, so a FIFO or a device found after the check is refused, not waited on."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _not_regular(label)
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, min(1024 * 1024, MAX_BYTES + 1 - size)):
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_BYTES:
                raise ConfigError(
                    f"{label} is larger than {_cap()}. Keep only the symbols you trade."
                )
    finally:
        os.close(fd)
    return b"".join(chunks)


def _csv_frame(data: bytes, label: str) -> pl.DataFrame:
    """A CSV file as a table of text columns, read with the standard parser in strict mode: a
    quoted value that is never closed or text after a closing quote is an error, not a merged
    row. Only CR and LF end a line. Blank lines are skipped; a row with another number of fields
    than the header is an error (polars would fill or rename silently). A line break inside a
    ``symbol`` or ``sector`` value is refused: it is what a quote that hides rows leaves."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ConfigError(f"{label} is not UTF-8 text. Save it as UTF-8.") from None
    if "\x00" in text:
        raise ConfigError(f"{label} is not a valid CSV file (it holds a NUL byte).")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    header: list[str] | None = None
    records: list[list[str]] = []
    while True:
        first = reader.line_num + 1
        try:
            record = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            reason = next(
                (meaning for key, meaning in _QUOTE_PROBLEMS if key in str(exc)), "is not valid CSV"
            )
            raise ConfigError(
                f"{label}: the record that starts on line {first} {reason}. Close every quote "
                'and write a quote inside a quoted value as "".'
            ) from None
        if not record:
            continue
        if header is None:
            header = record
            _check_header(header, label)
            continue
        if len(record) != len(header):
            raise ConfigError(
                f"{label}: line {first} has {len(record)} fields, the header has "
                f"{len(header)}. Give every row one value per column (empty is allowed)."
            )
        _check_line_breaks(header, record, first, label)
        records.append(record)
    if header is None:
        raise ConfigError(f"{label} is empty. Write a header row with a 'symbol' column.")
    columns = {name: [r[i] for r in records] for i, name in enumerate(header)}
    return pl.DataFrame(columns, schema={name: pl.String for name in header})


def _check_line_breaks(header: list[str], record: list[str], line: int, label: str) -> None:
    fix = "Check the quotes on that line: a quote left open joins the next rows into one value."
    if SYMBOL in header and _line_break(record[header.index(SYMBOL)]):
        raise ConfigError(f"{label}: line {line}: a symbol holds a line break. {fix}")
    if SECTOR in header and _line_break(record[header.index(SECTOR)]):
        symbol = record[header.index(SYMBOL)].strip() if SYMBOL in header else "?"
        raise ConfigError(
            f"{label}: line {line}: the sector of '{_shown(symbol)}' holds a line break. {fix}"
        )


def _parquet_frame(data: bytes, label: str) -> pl.DataFrame:
    """A Parquet file as stored. The format can hold two columns with one name; polars refuses
    to read such a file, and the error names the column."""
    try:
        frame = pl.read_parquet(io.BytesIO(data))
    except pl.exceptions.DuplicateError as exc:
        found = re.search(r"column with name '(.*)' has more than one occurrence", str(exc))
        name = f" named '{_shown(found.group(1))}'" if found else " with one name"
        raise ConfigError(
            f"{label} has more than one column{name}. Give every column its own name."
        ) from None
    except OSError as exc:
        raise ConfigError(f"{label} cannot be read ({exc.strerror or 'read error'}).") from None
    except Exception:  # polars reports a malformed file with several error types
        raise ConfigError(f"{label} is not a valid Parquet file.") from None
    _check_header(list(frame.columns), label)
    return frame


def _frame(path: Path) -> pl.DataFrame:
    """The file as a table with every column read as text (CSV) or as stored (Parquet)."""
    label = f"--instruments: {path}"
    if not path.exists():
        raise ConfigError(f"{label} does not exist. Give the path of a CSV or Parquet file.")
    if path.is_dir():
        raise ConfigError(f"{label} is a directory. Give the path of a CSV or Parquet file.")
    if not path.is_file():
        raise _not_regular(label)
    if not os.access(path, os.R_OK):
        raise ConfigError(f"{label} cannot be read (permission denied).")
    suffix = path.suffix.lower()
    if suffix not in (".csv", ".parquet"):
        raise ConfigError(
            f"{label} has the unknown file type '{_shown(path.suffix) or 'none'}'. "
            "Use a .csv or .parquet file."
        )
    try:
        data = _read(path, label)
    except OSError as exc:
        raise ConfigError(f"{label} cannot be read ({exc.strerror or 'read error'}).") from None
    if suffix == ".csv":
        return _csv_frame(data, label)
    return _parquet_frame(data, label)


def _text(column: pl.Series, label: str) -> list[str | None]:
    if isinstance(column.dtype, pl.Categorical | pl.Enum):
        column = column.cast(pl.String)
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
    names = list(frame.columns)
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
