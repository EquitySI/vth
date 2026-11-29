"""Chart downsampling of long series (Spec 26 rule 8): the rows kept, and the same rows as the
plain per-bucket scan for every input, NaN, ``None``, ties and signed zeros included."""

from __future__ import annotations

import math
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from vector_trading.services.series import downsample


def reference(columns: dict[str, list[Any]], key: str, max_points: int) -> dict[str, list[Any]]:
    """The rule written as the plain scan: per bucket the first and last row and the rows of the
    smallest and largest ``(value, row)`` pair, ``None`` left out."""
    n = len(next(iter(columns.values()), []))
    if n <= max_points or max_points < 4:
        return columns
    size = max(1, -(-n * 4 // max_points))
    values = columns[key]
    keep: set[int] = {0, n - 1}
    for start in range(0, n, size):
        end = min(n, start + size)
        window = [(values[i], i) for i in range(start, end) if values[i] is not None]
        keep.update({start, end - 1})
        if window:
            keep.add(min(window)[1])
            keep.add(max(window)[1])
    rows = sorted(keep)
    return {name: [col[i] for i in rows] for name, col in columns.items()}


def table(values: list[Any]) -> dict[str, list[Any]]:
    return {"datetime": list(range(len(values))), "equity": values}


def same(a: dict[str, list[Any]], b: dict[str, list[Any]]) -> bool:
    """Equal row for row, NaN equal to NaN and ``0.0`` not equal to ``-0.0``."""
    if a.keys() != b.keys():
        return False
    for name in a:
        if len(a[name]) != len(b[name]):
            return False
        for x, y in zip(a[name], b[name], strict=True):
            if isinstance(x, float) and isinstance(y, float):
                if math.isnan(x) and math.isnan(y):
                    continue
                if x != y or math.copysign(1.0, x) != math.copysign(1.0, y):
                    return False
            elif x != y or type(x) is not type(y):
                return False
    return True


def test_a_short_series_is_returned_whole() -> None:
    columns = table([1.0, 2.0, 3.0])
    assert downsample(columns, "equity", 10) is columns


def test_each_bucket_keeps_its_ends_and_its_extremes_in_time_order() -> None:
    values = [5.0, 1.0, 9.0, 4.0, 7.0, 3.0, 8.0, 2.0, 6.0, 0.5, 4.5, 4.0]
    out = downsample(table(values), "equity", 8)  # buckets of 6 rows
    assert out["datetime"] == [0, 1, 2, 5, 6, 9, 11]
    assert out["equity"] == [values[i] for i in out["datetime"]]


def test_equal_minima_keep_the_first_and_equal_maxima_the_last() -> None:
    values = [2.0, 1.0, 3.0, 1.0, 3.0, 2.0, 2.0, 2.0]
    out = downsample(table(values), "equity", 4)  # one bucket of 8 rows
    assert out["datetime"] == [0, 1, 4, 7]


def test_none_is_left_out_and_a_bucket_of_none_keeps_only_its_ends() -> None:
    values: list[Any] = [None, 4.0, None, 0.0, None, None, None, None]
    out = downsample(table(values), "equity", 7)  # buckets of 5 and 3 rows
    assert out["datetime"] == [0, 1, 3, 4, 5, 7]


def test_nan_rows_are_chosen_as_the_plain_scan_chooses_them() -> None:
    nan = math.nan
    for values in ([nan, 1.0, 2.0, nan], [1.0, nan, 0.0, nan], [nan, nan, nan, nan, 1.0]):
        columns = table(values * 3)
        assert same(downsample(columns, "equity", 4), reference(columns, "equity", 4))


numbers = st.one_of(
    st.none(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.sampled_from([0.0, -0.0, 1.0, -1.0, math.nan, math.inf]),
    st.integers(min_value=-3, max_value=3),
)


@settings(max_examples=400, deadline=None)
@given(values=st.lists(numbers, max_size=120), max_points=st.integers(min_value=0, max_value=40))
def test_the_rows_kept_match_the_plain_scan(values: list[Any], max_points: int) -> None:
    columns = {**table(values), "cash": [float(i) for i in range(len(values))]}
    assert same(downsample(columns, "equity", max_points), reference(columns, "equity", max_points))


def test_one_shared_nan_object_is_chosen_as_the_plain_scan_chooses_it() -> None:
    nan = float("nan")  # the same object in every row: found by identity, not by value
    columns = table([nan, 2.0, nan, 1.0] * 4)
    assert same(downsample(columns, "equity", 4), reference(columns, "equity", 4))
