"""``data.iso_range`` gives what main's list-based version gave, for every input.

``main_iso_range`` below is a verbatim copy of ``iso_range`` and ``_utc_ns`` at main 8a05308
(``vector_trading/services/data.py``). Each case is run through both, and the outcome must be the
same: the same pair of strings, or the same exception type and message.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import polars as pl
import pytest

from vector_trading.errors import DataError
from vector_trading.services import data

# -- main 8a05308, copied unchanged ---------------------------------------------------------------


def main_utc_ns(column: pl.Series) -> list[int]:
    if column.dtype == pl.String:
        column = column.str.to_datetime(time_zone="UTC")
    if isinstance(column.dtype, pl.Datetime):
        if column.dtype.time_zone is None:
            column = column.dt.replace_time_zone("UTC")
        column = column.dt.epoch("ns")
    if column.dtype.is_integer():
        if column.null_count():
            raise DataError(
                "column 'datetime' has missing values. Drop or fix those rows; every bar needs "
                "a time."
            )
        return [int(v) for v in column.to_list()]
    raise DataError(
        f"column 'datetime' has type {column.dtype}. Use a UTC datetime, an ISO string or UTC "
        "nanoseconds."
    )


def main_iso(ns: int) -> str:
    return datetime.fromtimestamp(ns // 1_000_000_000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def main_iso_range(column: pl.Series) -> tuple[str | None, str | None]:
    try:
        ns = main_utc_ns(column.drop_nulls())
    except (DataError, pl.exceptions.PolarsError):
        return None, None
    if not ns:
        return None, None
    return main_iso(min(ns)), main_iso(max(ns))


# -- the cases ------------------------------------------------------------------------------------


def naive(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    """A naive time (no zone), the input of a column without a time zone."""
    return datetime(year, month, day, hour, minute, tzinfo=UTC).replace(tzinfo=None)


T0 = naive(2024, 1, 1, 1)
STEPS = [T0 + timedelta(hours=h, seconds=s) for h, s in [(5, 7), (0, 0), (3, 59), (9, 1)]]
I64_MAX = 2**63 - 1


def dt_series(unit: str, zone: str | None, values: list[Any] | None = None) -> pl.Series:
    raw = STEPS if values is None else values
    series = pl.Series("datetime", raw, dtype=pl.Datetime(unit))  # type: ignore[arg-type]
    return series.dt.replace_time_zone(zone) if zone else series


CASES: dict[str, pl.Series] = {
    "empty datetime": pl.Series("datetime", [], dtype=pl.Datetime("ns")),
    "empty string": pl.Series("datetime", [], dtype=pl.String),
    "empty int": pl.Series("datetime", [], dtype=pl.Int64),
    "null dtype": pl.Series("datetime", [None, None]),
    "empty null dtype": pl.Series("datetime", [], dtype=pl.Null),
    "all-null datetime": pl.Series("datetime", [None, None], dtype=pl.Datetime("us", "UTC")),
    "all-null string": pl.Series("datetime", [None, None], dtype=pl.String),
    "all-null int": pl.Series("datetime", [None, None], dtype=pl.Int64),
    "datetime with nulls": dt_series("ns", "UTC", [None, *STEPS, None]),
    "string with nulls": pl.Series("datetime", [None, "2024-01-01T05:00:00Z", None, "2024-01-01"]),
    "int with nulls": pl.Series("datetime", [None, 1_704_070_800_000_000_000, None]),
    "one value": dt_series("ns", "UTC", [T0]),
    "string unparsable": pl.Series("datetime", ["2024-01-01T00:00:00Z", "not a time"]),
    "string all unparsable": pl.Series("datetime", ["x", "y"]),
    "string date only": pl.Series("datetime", ["2024-03-01", "2023-12-31"]),
    "string no zone": pl.Series("datetime", ["2024-03-01 10:00:00", "2023-12-31 23:59:59"]),
    "string with Z": pl.Series("datetime", ["2024-03-01T10:00:00Z", "2023-12-31T23:59:59Z"]),
    "string with offset": pl.Series(
        "datetime", ["2024-03-01T10:00:00+07:00", "2024-03-01T01:00:00-05:00"]
    ),
    "string with fraction": pl.Series(
        "datetime", ["2024-03-01T10:00:00.999999Z", "2024-03-01T09:59:59.000001Z"]
    ),
    "string mixed formats": pl.Series("datetime", ["2024-03-01T10:00:00Z", "2024-03-01"]),
    "string year 1500": pl.Series("datetime", ["1500-01-01T00:00:00Z", "2024-01-01T00:00:00Z"]),
    "string year 3000": pl.Series("datetime", ["3000-01-01T00:00:00Z", "2024-01-01T00:00:00Z"]),
    "categorical": pl.Series("datetime", ["2024-01-01T00:00:00Z"], dtype=pl.Categorical),
    "int8": pl.Series("datetime", [1, -3, 7], dtype=pl.Int8),
    "int16": pl.Series("datetime", [1, -300, 7], dtype=pl.Int16),
    "int32": pl.Series("datetime", [1, 2_000_000_000, -7], dtype=pl.Int32),
    "int64": pl.Series("datetime", [1_704_070_800_000_000_000, 1_600_000_000_000_000_000]),
    "int64 negative": pl.Series("datetime", [-1_704_070_800_000_000_000, 5], dtype=pl.Int64),
    "int64 ends": pl.Series("datetime", [-(2**63), I64_MAX], dtype=pl.Int64),
    "int64 year 2116": pl.Series("datetime", [0, 2**62], dtype=pl.Int64),
    "int64 year 1823": pl.Series("datetime", [-(2**62), 0], dtype=pl.Int64),
    "uint8": pl.Series("datetime", [1, 200], dtype=pl.UInt8),
    "uint32": pl.Series("datetime", [1, 4_000_000_000], dtype=pl.UInt32),
    "uint64 above i64": pl.Series("datetime", [1, 2**64 - 1], dtype=pl.UInt64),
    "uint64 in range": pl.Series("datetime", [1_704_070_800_000_000_000, 3], dtype=pl.UInt64),
    "int128": pl.Series("datetime", [1_704_070_800_000_000_000, -5], dtype=pl.Int128),
    "int128 huge": pl.Series("datetime", [0, 2**100], dtype=pl.Int128),
    "int128 huge negative": pl.Series("datetime", [-(2**100), 0], dtype=pl.Int128),
    "float": pl.Series("datetime", [1.0, 2.0]),
    "float with nan": pl.Series("datetime", [float("nan"), 2.0]),
    "boolean": pl.Series("datetime", [True, False]),
    "date": pl.Series("datetime", [date(2024, 1, 1), date(2023, 1, 1)]),
    "time": pl.Series("datetime", [time(1, 0), time(2, 0)]),
    "duration": pl.Series("datetime", [timedelta(hours=1), timedelta(hours=2)]),
    "decimal": pl.Series("datetime", [Decimal("1.5"), Decimal("2.5")]),
    "list": pl.Series("datetime", [[1, 2], [3]]),
    "struct": pl.Series("datetime", [{"a": 1}, {"a": 2}]),
    "binary": pl.Series("datetime", [b"a", b"b"]),
    "object": pl.Series("datetime", [object(), object()], dtype=pl.Object),
}
for unit in ("ns", "us", "ms"):
    for zone in (None, "UTC", "Asia/Ho_Chi_Minh", "America/New_York", "Europe/London"):
        CASES[f"datetime {unit} {zone}"] = dt_series(unit, zone)
# Times outside the nanosecond range (1677 to 2262) exist only in microsecond and millisecond units.
for unit in ("us", "ms"):
    CASES[f"datetime {unit} year 1500"] = dt_series(unit, None, [naive(1500, 6, 1), T0])
    CASES[f"datetime {unit} year 2500"] = dt_series(unit, "UTC", [naive(2500, 6, 1), T0])
    CASES[f"datetime {unit} year 9999"] = dt_series(unit, None, [naive(9999, 12, 31), T0])
    CASES[f"datetime {unit} year 1"] = dt_series(unit, None, [naive(1, 1, 1), T0])
CASES["datetime ns ends"] = pl.Series("datetime", [-(2**63) + 1, I64_MAX]).cast(pl.Datetime("ns"))
# The repeated hour of a fall-back change in a zone.
CASES["datetime DST repeat"] = pl.Series(
    "datetime", [naive(2024, 11, 3, 1, 30), naive(2024, 11, 3, 0, 30)]
).dt.replace_time_zone("America/New_York", ambiguous="earliest")


def outcome(function: Any, column: pl.Series) -> tuple[str, Any]:
    try:
        return "value", function(column.clone())
    except Exception as exc:  # the same exception, or none, is the contract
        return "raised", (type(exc), str(exc))


@pytest.mark.parametrize("name", sorted(CASES))
def test_iso_range_gives_what_main_gave(name: str) -> None:
    column = CASES[name]
    assert outcome(data.iso_range, column) == outcome(main_iso_range, column)


def test_the_cases_reach_every_outcome_of_main() -> None:
    """The cases cover a found range, (None, None) and a raised error."""
    seen = {name: outcome(main_iso_range, column) for name, column in CASES.items()}
    assert seen["datetime ns UTC"] == ("value", ("2024-01-01T01:00:00Z", "2024-01-01T10:00:01Z"))
    assert seen["date"] == ("value", (None, None))
    assert seen["string unparsable"] == ("value", (None, None))
    assert seen["int128 huge"][0] == "raised"
    assert seen["datetime us year 2500"] == ("value", (None, None))  # no nanosecond epoch


def test_iso_range_leaves_its_input_unchanged() -> None:
    column = dt_series("ns", None, [None, *STEPS])
    before = column.clone()
    data.iso_range(column)
    assert column.equals(before)
    assert column.dtype == before.dtype
