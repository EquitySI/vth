"""Series operators and methods through the Python class (Spec 04, sections 2 to 6)."""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest
from panels import make_panel, only_a, two_symbols, values

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors


def test_close_is_a_series_with_one_value_per_row() -> None:
    close = two_symbols()["close"]
    assert (close.name, close.dtype, len(close)) == ("close", "Float64", 6)
    assert values(close) == [1.0, 2.0, 3.0, 10.0, 20.0, 30.0]
    assert "Series" in repr(close)


def test_arithmetic_with_scalars_and_reflected_forms() -> None:
    c = two_symbols()["close"]
    assert values(c + 1)[:3] == [2.0, 3.0, 4.0]
    assert values(1 + c)[:3] == [2.0, 3.0, 4.0]
    assert values(10 - c)[:3] == [9.0, 8.0, 7.0]
    assert values(c * 2.0)[3] == 20.0
    assert values(60 / c)[5] == 2.0
    assert values(c**2)[4] == 400.0
    assert values(2**c)[:2] == [2.0, 4.0]
    assert values(-c)[0] == -1.0
    assert values(abs(-c))[0] == 1.0


def test_series_with_series_is_row_by_row() -> None:
    c = two_symbols()["close"]
    assert values(c * c)[5] == 900.0
    assert values(c - c) == [0.0] * 6


def test_division_by_zero_gives_null_not_inf_or_nan() -> None:
    c = two_symbols()["close"]
    zero = c - c
    for result in (c / zero, zero / zero, c // zero, c % 0, c / 0):
        assert values(result) == [None] * 6


def test_floor_division_and_modulo_follow_python() -> None:
    c = make_panel([("A", 1, 7.0), ("A", 2, 7.0)])["close"]
    assert values(c // 2)[0] == 3.0
    assert values(c % 2)[0] == 1.0
    assert values(c % -2)[0] == -1.0
    assert values(c // -2)[0] == -4.0
    assert values(7 // c)[0] == 1.0


def test_comparisons_return_boolean_series_with_null_propagation() -> None:
    c = two_symbols()["close"]
    flags = c > 2
    assert flags.dtype == "Boolean"
    assert values(flags)[:4] == [False, False, True, True]
    assert values(c <= c)[0] is True
    assert values(c != 3)[2] is False
    assert values(c == 10)[3] is True
    holes = c.where(c > 2)
    assert values(holes > 1)[:3] == [None, None, True]


def test_comparison_operators_are_not_hashable_but_series_compare_elementwise() -> None:
    c = two_symbols()["close"]
    assert isinstance(c == c, _core.Series)
    with pytest.raises(TypeError):
        hash(c)


def test_string_series_compare_with_text() -> None:
    symbol = two_symbols()["symbol"]
    assert values(symbol != "A") == [False, False, False, True, True, True]
    assert values(symbol == "B")[5] is True
    with pytest.raises(TypeError):
        symbol < "B"  # noqa: B015
    with pytest.raises(TypeError):
        symbol + 1


def test_kleene_logic() -> None:
    c = two_symbols()["close"]
    t, f = c > 0, c < 0
    null = (c.where(c < 0)) > 0
    assert values(null)[0] is None
    assert values(null & f)[0] is False
    assert values(null & t)[0] is None
    assert values(null | t)[0] is True
    assert values(null | f)[0] is None
    assert values(t ^ f)[0] is True
    assert values(~t)[0] is False
    assert values(~null)[0] is None
    assert values(t & False)[0] is False
    assert values(True & t)[0] is True


def test_logic_on_non_boolean_is_a_type_error_with_advice() -> None:
    c = two_symbols()["close"]
    with pytest.raises(TypeError, match="Compare"):
        c & c
    with pytest.raises(TypeError, match="Compare"):
        ~c  # noqa: B018
    with pytest.raises(TypeError, match="Compare"):
        (c > 1) & 1  # type: ignore[operator]


def test_bool_cast_to_numbers_in_arithmetic() -> None:
    c = two_symbols()["close"]
    up = c > 2
    assert values(up * 10)[:4] == [0.0, 0.0, 10.0, 10.0]
    assert values(up + up)[2] == 2.0
    assert values(up - up)[2] == 0.0


def test_ambiguous_truth_value_is_a_type_error() -> None:
    c = two_symbols()["close"]
    with pytest.raises(TypeError, match="ambiguous"):
        bool(c > 1)
    with pytest.raises(TypeError):
        1 < c < 5  # noqa: B015


def test_unsupported_operand_types_raise_type_error() -> None:
    c = two_symbols()["close"]
    with pytest.raises(TypeError):
        c + [1, 2]  # type: ignore[operator]  # noqa: RUF005
    with pytest.raises(TypeError):
        c + None  # type: ignore[operator]
    with pytest.raises(TypeError):
        c + "x"


def test_series_of_two_dataframes_cannot_be_combined() -> None:
    a, b = two_symbols()["close"], two_symbols()["close"]
    operations: list[Callable[[], object]] = [
        lambda: a + b,
        lambda: a > b,
        lambda: (a > 1) & (b > 1),
        lambda: a.where(b > 1),
    ]
    for operation in operations:
        with pytest.raises(errors.AlphaError, match="Series come from different DataFrames"):
            operation()


def test_elementwise_methods() -> None:
    c = make_panel([("A", 1, 4.0), ("A", 2, 0.5), ("A", 3, 1.0)])["close"]
    assert values(c.sqrt())[0] == 2.0
    assert values(c.log())[2] == 0.0
    assert math.isclose(values(c.exp())[2], math.e, rel_tol=1e-15)
    assert math.isclose(values(c.log1p())[1], math.log1p(0.5), rel_tol=1e-15)
    assert values((c - 5).sign()) == [-1.0, -1.0, -1.0]
    assert values((c - 4).sign())[0] == 0.0
    assert values((c - 5).abs())[0] == 1.0


def test_log_and_sqrt_of_invalid_values_are_null() -> None:
    c = make_panel([("A", 1, 4.0), ("A", 2, 1.0)])["close"] - 4  # 0, -3
    assert values(c.log()) == [None, None]
    assert values(c.sqrt()) == [0.0, None]


def test_round_clip_astype() -> None:
    c = make_panel([("A", 1, 0.5), ("A", 2, 1.5), ("A", 3, 2.5), ("A", 4, 1234.5678)])["close"]
    assert values(c.round()) == [0.0, 2.0, 2.0, 1235.0]
    assert values(c.round(2))[3] == 1234.57
    assert values(round(c, 2))[3] == 1234.57
    assert values(c.clip(lower=1.0, upper=2.0)) == [1.0, 1.5, 2.0, 2.0]
    assert values(c.clip(upper=1.0))[3] == 1.0
    assert values(c.astype(int)) == [0, 1, 2, 1234]
    assert c.astype("int").dtype == "Int64"
    assert values(c.astype(bool))[0] is True
    assert values(c.astype(str))[3] == "1234.5678"
    assert values(c.astype(str).astype(float))[3] == 1234.5678
    with pytest.raises(TypeError):
        c.astype(list)  # type: ignore[arg-type]
    with pytest.raises(errors.ConfigError, match="lower <= upper"):
        c.clip(lower=3, upper=1)


def test_null_tests_fillna_where_mask_isin() -> None:
    df = two_symbols()
    c = df["close"]
    holes = c.where(c > 2)
    assert values(holes.isna())[:3] == [True, True, False]
    assert values(holes.isnull())[:3] == [True, True, False]
    assert values(holes.notna())[:3] == [False, False, True]
    assert values(holes.notnull())[:3] == [False, False, True]
    assert values(holes.fillna(0))[:3] == [0.0, 0.0, 3.0]
    assert values(c.where(c > 2, 0.0))[:3] == [0.0, 0.0, 3.0]
    assert values(c.mask(c > 2))[:4] == [1.0, 2.0, None, None]
    assert values(c.mask(c > 2, -c))[2] == -3.0
    assert values(df["symbol"].isin(["B"])) == [False, False, False, True, True, True]
    assert values(c.isin([2, 30.0]))[1] is True
    with pytest.raises(TypeError):
        c.where(5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        c.fillna("x")


def test_shift_first_row_of_each_symbol_is_null() -> None:
    c = two_symbols()["close"]
    assert values(c.shift(1)) == [None, 1.0, 2.0, None, 10.0, 20.0]
    assert values(c.shift()) == values(c.shift(1))
    assert values(c.shift(2)) == [None, None, 1.0, None, None, 10.0]


def test_diff_pct_change_ffill_cumulative_are_per_symbol() -> None:
    c = two_symbols()["close"]
    assert values(c.diff()) == [None, 1.0, 1.0, None, 10.0, 10.0]
    assert values(c.pct_change())[:3] == [None, 1.0, 0.5]
    assert values(c.cumsum()) == [1.0, 3.0, 6.0, 10.0, 30.0, 60.0]
    assert values(c.cumprod())[2] == 6.0
    assert values(c.cummax()) == values(c)
    assert values((-c).cummin()) == values(-c)
    holes = c.where((c != 2) & (c != 10))
    assert values(holes.ffill()) == [1.0, 1.0, 3.0, None, 20.0, 30.0]
    assert values(holes.ffill(limit=1))[1] == 1.0
    for periods in (0, -1):
        with pytest.raises(errors.ConfigError):
            c.diff(periods)
        with pytest.raises(errors.ConfigError):
            c.pct_change(periods)


def test_rolling_mean_is_null_for_the_first_rows_of_each_symbol() -> None:
    c = two_symbols()["close"]
    assert values(c.rolling(3).mean()) == [None, None, 2.0, None, None, 20.0]
    assert values(c.rolling(2).mean()) == [None, 1.5, 2.5, None, 15.0, 25.0]
    assert values(c.rolling(3, min_periods=1).sum()) == [1.0, 3.0, 6.0, 10.0, 30.0, 60.0]
    assert "Rolling" in repr(c.rolling(3))


def test_rolling_statistics() -> None:
    s = make_panel(
        [("A", i + 1, v) for i, v in enumerate([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0])]
    )["close"]
    r = s.rolling(4)
    assert values(r.mean())[3] == 3.5
    assert values(r.var())[3] == 1.0
    assert values(r.std())[3] == 1.0
    assert values(r.var(ddof=0))[3] == 0.75
    assert values(r.sum())[4] == 17.0
    assert values(r.min())[4] == 4.0
    assert values(r.max())[7] == 9.0
    assert values(r.median())[7] == 6.0
    assert values(r.quantile(0.5))[7] == 6.0
    assert values(r.rank(pct=False))[7] == 4.0  # 9 is the largest of [5, 5, 7, 9]
    assert values(r.rank())[7] == 1.0
    assert values(r.count())[:4] == [1.0, 2.0, 3.0, 4.0]
    assert values(r.zscore())[3] is not None
    assert values(r.skew())[3] is not None
    assert values(r.kurt())[3] is not None
    with pytest.raises(errors.ConfigError):
        r.quantile(2.0)


def test_rolling_validation() -> None:
    c = two_symbols()["close"]
    for window, min_periods in ((0, None), (3, 0), (3, 4)):
        with pytest.raises(errors.ConfigError):
            c.rolling(window, min_periods=min_periods)


def test_ewm_matches_the_recursive_filter() -> None:
    s = make_panel([("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0)])["close"]
    mean = values(s.ewm(alpha=0.5).mean())
    assert mean == pytest.approx([1.0, 1.5, 2.25])
    assert values(s.ewm(span=3).mean()) == pytest.approx(mean)
    assert values(s.ewm(alpha=0.5, adjust=True).mean())[1] == pytest.approx(2.5 / 1.5)
    assert values(s.ewm(alpha=0.5, min_periods=2).mean())[0] is None
    assert values(s.ewm(alpha=0.5).std())[0] is None
    assert values(s.ewm(alpha=0.5).var())[2] is not None
    with pytest.raises(errors.ConfigError, match="exactly one"):
        s.ewm()
    with pytest.raises(errors.ConfigError):
        s.ewm(span=3, alpha=0.5)


def test_two_symbol_isolation_for_every_time_axis_method() -> None:
    both, alone = two_symbols()["close"], only_a()["close"]
    operations: dict[str, Callable[[_core.Series], _core.Series]] = {
        "shift": lambda s: s.shift(1),
        "diff": lambda s: s.diff(),
        "pct_change": lambda s: s.pct_change(),
        "ffill": lambda s: s.ffill(),
        "cumsum": lambda s: s.cumsum(),
        "rolling_mean": lambda s: s.rolling(2).mean(),
        "rolling_std": lambda s: s.rolling(2).std(),
        "ewm_mean": lambda s: s.ewm(span=3).mean(),
    }
    for name, operation in operations.items():
        assert values(operation(both))[:3] == values(operation(alone)), name


def test_head_tail_to_list_name_dtype_len() -> None:
    close = two_symbols()["close"]
    head = close.head(2)
    assert list(head) == ["datetime", "symbol", "value"]
    assert head["symbol"] == ["A", "A"]
    assert head["value"] == [1.0, 2.0]
    assert head["datetime"][0].tzinfo is not None
    assert close.tail(1)["symbol"] == ["B"]
    assert len(close.head()) == 3


def test_to_polars_needs_the_interop_feature() -> None:
    with pytest.raises(errors.ConfigError, match="interop"):
        two_symbols()["close"].to_polars()
