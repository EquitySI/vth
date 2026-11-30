"""Stored run series: their stored forms, and their thinning for charts (Spec 26 rule 8).

A table series (columns of one type each) is stored as Parquet (:data:`PARQUET`); anything else
as zlib of its JSON (:data:`JSON`), the bytes of :func:`compressed`. An ``equity`` table of at
least :data:`CHART_MIN_ROWS` rows also gets a chart index (:func:`chart_of`): the candidate rows
of each block of :data:`CHART_BLOCK` rows, from which :func:`thin_chart` thins it without
reading the table. Python polars is imported inside the functions, so ``vth version`` stays
fast.
"""

from __future__ import annotations

import io
import json
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import polars as pl

#: The stored forms of a series (``run_series.format``); NULL is a row stored as JSON before
#: the column existed.
JSON = "json+zlib"
PARQUET = "parquet+zstd"

#: Rows of one chart block, and the fewest rows of an equity table that gets a chart index.
CHART_BLOCK = 64
CHART_MIN_ROWS = 16_384
#: The chart answers only when a bucket holds at least this many blocks, so rounding a bucket up
#: to whole blocks makes it less than 1/16 larger.
CHART_MIN_BLOCKS = 16

#: The Python type of every value of a Parquet column, and the column type it is stored as.
_COLUMN_TYPES = {float: "Float64", int: "Int64", bool: "Boolean", str: "String"}


def compressed(series: dict[str, Any]) -> list[tuple[str, bytes]]:
    """``(name, zlib of the JSON)`` of each series, in the order of ``series``. The texts are
    made one after the other, the one with the most values first; zlib does not hold the GIL,
    so each text is compressed on its own thread while the next one is made. The bytes are
    those of compressing them one by one."""
    if not series:
        return []
    largest_first = sorted(series, key=lambda name: -_values(series[name]))
    with ThreadPoolExecutor(max_workers=len(series), thread_name_prefix="vt-series") as pool:
        blobs = {
            name: _compressing(pool, json.dumps(series[name]).encode("utf-8"))
            for name in largest_first
        }
        return [(name, blobs[name]()) for name in series]


def _compressing(pool: ThreadPoolExecutor, text: bytes) -> Callable[[], bytes]:
    """Starts compressing ``text`` on a thread of ``pool``; the call returned gives the bytes.
    A pool takes no work once the main thread has ended, while the interpreter still waits
    for a job that is storing its run, and when no thread can start: then ``text`` is
    compressed here."""
    try:
        return pool.submit(zlib.compress, text, 6).result
    except RuntimeError:
        blob = zlib.compress(text, 6)
        return lambda: blob


def _values(payload: Any) -> int:
    """The number of values of a table of columns; 0 for any other payload."""
    if not isinstance(payload, dict):
        return 0
    return sum(len(column) for column in payload.values() if isinstance(column, list))


def downsample(columns: dict[str, list[Any]], key: str, max_points: int) -> dict[str, list[Any]]:
    """At most about ``max_points`` rows: per bucket the first and last row and the rows holding
    the minimum and maximum of ``key``, in time order. The first and last rows are always kept."""
    n = len(next(iter(columns.values()), []))
    if n <= max_points or max_points < 4:
        return columns
    return downsample_sized(columns, key, _bucket(n, max_points))


def _bucket(n: int, max_points: int) -> int:
    """The bucket size of :func:`downsample` for ``n`` rows."""
    return max(1, -(-n * 4 // max_points))


def downsample_sized(columns: dict[str, list[Any]], key: str, size: int) -> dict[str, list[Any]]:
    """The rows :func:`downsample` keeps with buckets of ``size`` rows."""
    n = len(next(iter(columns.values()), []))
    values = columns[key]
    keep: set[int] = {0, n - 1}
    for start in range(0, n, size):
        end = min(n, start + size)
        keep.update({start, end - 1})
        keep.update(_extremes(values, start, end))
    rows = sorted(keep)
    return {name: [col[i] for i in rows] for name, col in columns.items()}


def _extremes(values: list[Any], start: int, end: int) -> tuple[int, ...]:
    """The rows of the minimum and the maximum of ``values[start:end]``, ``None`` left out: of
    equal minima the first, of equal maxima the last."""
    bucket = values[start:end]
    if None not in bucket:
        low = min(bucket)
        high = max(bucket)
        # A NaN is not equal to itself, so it cannot be found by value: take the slow path.
        if low == low and high == high:
            last = len(bucket) - 1 - bucket[::-1].index(high)
            return (start + bucket.index(low), start + last)
    window = [(values[i], i) for i in range(start, end) if values[i] is not None]
    if not window:
        return ()
    return (min(window)[1], max(window)[1])


# -- stored forms --------------------------------------------------------------------------------


def encoded(series: dict[str, Any]) -> list[tuple[str, bytes, str, bytes | None]]:
    """``(name, payload, format, chart)`` of each series, in the order of ``series``: Parquet for
    a table (:func:`table_of`), else the bytes of :func:`compressed`. ``chart`` is the chart
    index of an ``equity`` table (:func:`chart_of`), else None."""
    tables: dict[str, tuple[bytes, bytes | None]] = {}
    for name, payload in series.items():
        frame = table_of(payload)
        if frame is None:
            continue
        blob = _parquet(frame)
        if blob is not None:
            tables[name] = (blob, chart_of(frame) if name == "equity" else None)
    blobs = dict(compressed({k: v for k, v in series.items() if k not in tables}))
    out: list[tuple[str, bytes, str, bytes | None]] = []
    for name in series:
        if name in tables:
            out.append((name, tables[name][0], PARQUET, tables[name][1]))
        else:
            out.append((name, blobs[name], JSON, None))
    return out


def table_of(payload: Any) -> pl.DataFrame | None:
    """``payload`` as a table that reads back as exactly the same Python values, or None.

    It must be a dict of text names to lists of one length (at least one row), and the values of
    each list other than ``None`` must all have one type of :data:`_COLUMN_TYPES` (``bool`` is
    not ``int``). An integer outside 64 bits, a text that is not UTF-8 or a name the table
    renames gives None."""
    import polars as pl

    if not isinstance(payload, dict) or not payload:
        return None
    columns: list[pl.Series] = []
    rows: set[int] = set()
    for name, values in payload.items():
        if type(name) is not str or type(values) is not list:
            return None
        kinds = set(map(type, values))
        kinds.discard(type(None))
        if len(kinds) > 1 or not kinds <= _COLUMN_TYPES.keys():
            return None
        dtype = getattr(pl, _COLUMN_TYPES[kinds.pop()]) if kinds else pl.Null
        rows.add(len(values))
        try:
            columns.append(pl.Series(name, values, dtype=dtype, strict=True))
        except Exception:  # polars reports a value it cannot hold with several error types
            return None
    if len(rows) != 1 or 0 in rows:
        return None
    frame = pl.DataFrame(columns)
    return frame if frame.columns == list(payload) else None


def _parquet(frame: pl.DataFrame) -> bytes | None:
    buffer = io.BytesIO()
    try:
        frame.write_parquet(buffer, compression="zstd", statistics=False)
    except Exception:  # a table Parquet cannot hold stays JSON
        return None
    return buffer.getvalue()


def table(payload: bytes, fmt: str | None) -> Any:
    """A stored payload: a ``DataFrame`` for :data:`PARQUET`, the decoded JSON for :data:`JSON`
    or ``None`` (a row from before the format column). Raises ``ValueError`` for another
    format."""
    if fmt is None or fmt == JSON:
        return json.loads(zlib.decompress(payload))
    if fmt == PARQUET:
        import polars as pl

        return pl.read_parquet(io.BytesIO(payload))
    raise ValueError(fmt)


def decoded(payload: bytes, fmt: str | None) -> Any:
    """A stored payload as the Python values that were stored."""
    found = table(payload, fmt)
    if fmt == PARQUET:
        return found.to_dict(as_series=False)
    return found


# -- thinning a table ----------------------------------------------------------------------------


def _thinnable(frame: pl.DataFrame, key: str) -> pl.Series | None:
    """The ``key`` column when :func:`pick_rows` gives exactly :func:`downsample`'s rows: a
    Float64 or Int64 column with no NaN."""
    import polars as pl

    if key not in frame.columns:
        return None
    values = frame[key]
    if values.dtype == pl.Int64:
        return values
    if values.dtype == pl.Float64 and not values.is_nan().any():
        return values
    return None


def thin(found: Any, key: str, max_points: int) -> dict[str, list[Any]]:
    """:func:`downsample` of a stored series as :func:`table` returns it, with the same result.
    Of a table only the kept rows become Python values."""
    import polars as pl

    if not isinstance(found, pl.DataFrame):
        return downsample(found, key, max_points)
    n = found.height
    values = _thinnable(found, key)
    if n <= max_points or max_points < 4 or values is None:
        return downsample(found.to_dict(as_series=False), key, max_points)
    rows = pick_rows(values, _bucket(n, max_points))
    return found[rows].to_dict(as_series=False)


def pick_rows(values: pl.Series, size: int) -> list[int]:
    """The rows :func:`downsample_sized` keeps of a Float64 or Int64 column with no NaN, sorted:
    per bucket of ``size`` rows the first and last row, the first row holding the minimum and
    the last row holding the maximum, nulls left out. -0.0 counts as equal to 0.0."""
    import polars as pl

    n = len(values)
    if values.dtype == pl.Float64:
        values = values + 0.0  # -0.0 becomes 0.0, so equal values tie as in Python
    buckets = -(-n // size)
    blocks = values.extend_constant(None, buckets * size - n).reshape((buckets, size))
    starts = pl.int_range(0, buckets * size, size, eager=True, dtype=pl.Int64)
    picks = pl.DataFrame(
        {
            "start": starts,
            "low": blocks.arr.arg_min().cast(pl.Int64),
            "high": blocks.arr.reverse().arr.arg_max().cast(pl.Int64),
        }
    ).select(
        pl.col("start"),
        last=pl.min_horizontal(pl.col("start") + size, pl.lit(n, pl.Int64)) - 1,
        low=pl.col("start") + pl.col("low"),
        high=pl.col("start") + (size - 1) - pl.col("high"),
    )
    rows = pl.concat([picks[c].drop_nulls() for c in ("start", "last", "low", "high")])
    return list(rows.unique().sort().to_list())


# -- the chart index of an equity table ----------------------------------------------------------


def chart_of(frame: pl.DataFrame, key: str = "equity") -> bytes | None:
    """The chart index of an equity table, or None: Parquet of the rows :func:`pick_rows` keeps
    with buckets of :data:`CHART_BLOCK` rows, every column, plus ``__row`` (the row) and
    ``__block`` (the block size). Only for a table of at least :data:`CHART_MIN_ROWS` rows whose
    ``key`` column :func:`pick_rows` can read and with no column named ``__...``."""
    import polars as pl

    values = _thinnable(frame, key)
    if values is None or frame.height < CHART_MIN_ROWS:
        return None
    if any(name.startswith("__") for name in frame.columns):
        return None
    rows = pick_rows(values, CHART_BLOCK)
    picked = frame[rows].with_columns(
        __row=pl.Series(rows, dtype=pl.Int64), __block=pl.lit(CHART_BLOCK, pl.Int64)
    )
    return _parquet(picked)


def thin_chart(chart: bytes, max_points: int, key: str = "equity") -> dict[str, list[Any]] | None:
    """The equity body from its chart index, or None when the index cannot answer (then use
    :func:`thin`): :func:`downsample_sized` of the whole table with the bucket of
    :func:`downsample` rounded up to whole blocks. It answers only when the table has more than
    ``max_points`` rows and a bucket holds at least :data:`CHART_MIN_BLOCKS` blocks."""
    import polars as pl

    found = pl.read_parquet(io.BytesIO(chart))
    if found.height == 0:
        return None
    n = int(found["__row"][-1]) + 1
    block = int(found["__block"][0])
    size = _bucket(n, max_points)
    if n <= max_points or max_points < 4 or size < CHART_MIN_BLOCKS * block:
        return None
    span = block * -(-size // block)
    level = pl.col(key) + 0.0 if found[key].dtype == pl.Float64 else pl.col(key)
    row = pl.col("__row")
    kept = (
        found.with_columns(bucket=row // span, level=level)
        .group_by("bucket", maintain_order=True)
        .agg(
            first=row.first(),
            last=row.last(),
            low=row.filter(pl.col("level") == pl.col("level").min()).first(),
            high=row.filter(pl.col("level") == pl.col("level").max()).last(),
        )
    )
    rows = pl.concat([kept[c].drop_nulls() for c in ("first", "last", "low", "high")]).unique()
    picked = found.filter(row.is_in(rows.to_list())).sort("__row")
    return picked.drop("__row", "__block").to_dict(as_series=False)
