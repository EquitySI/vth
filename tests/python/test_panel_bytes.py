"""A panel as bytes and back (``_core._panel_to_bytes`` / ``_core._panel_from_bytes``): the
look-ahead check's child gets exactly the parent's panel, and bytes that are not a valid panel
are an error, never a panic or a wrong panel (Spec 06 section 3.5).

A panel on the trading day of a profile (a day offset other than 0) travels as ``VTPANEL2`` and
its offset; a panel on the UTC day, as a run with no profile has, is ``VTPANEL1``, byte for byte
the layout of ``_pack`` below."""

from __future__ import annotations

import math
import re
import struct
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core, ta
from vector_trading.errors import ConfigError, DataError
from vector_trading.host import lookahead_child
from vector_trading.services import check_process

HOUR = 3_600_000_000_000
FIRST, LAST = -(2**63), 2**63 - 1
DATETIME, FLOAT, INT, BOOL, TEXT = 1, 2, 3, 4, 5
PRICES = ("open", "high", "low", "close", "volume")


def _panel(rows: int = 6, symbols: tuple[str, ...] = ("Ä€", "B")) -> Any:
    times = [FIRST + (i // len(symbols)) * HOUR + (i % len(symbols)) for i in range(rows)]
    close = [100.0 + i for i in range(rows)]
    columns: dict[str, Any] = {
        "datetime": times,
        "symbol": [symbols[i % len(symbols)] for i in range(rows)],
    }
    columns.update({name: close for name in PRICES})
    return _core._panel_from_columns(columns, interval="1h")


def _same(copy: Any, panel: Any) -> None:
    assert copy.columns == panel.columns
    assert copy.dtypes == panel.dtypes
    assert copy.interval == panel.interval
    assert len(copy) == len(panel)
    assert _core._datetime_ns(copy) == _core._datetime_ns(panel)
    for name in panel.columns:
        if name == "datetime":
            continue
        here, there = copy[name].to_list(), panel[name].to_list()
        assert [_key(v) for v in here] == [_key(v) for v in there], name


def _key(value: Any) -> Any:
    """A value with its type, NaN, the sign of zero and null told apart."""
    if isinstance(value, float):
        return ("float", struct.pack("<d", value))
    return (type(value).__name__, value)


# ---- what a panel holds comes back exactly --------------------------------------------------


def test_every_value_kind_comes_back_exactly() -> None:
    panel = _panel()
    panel["extra"] = panel["close"] * 0.0 + 1.0
    extra = [1.0, float("nan"), None, -0.0, float("inf"), -float("inf")]
    panel = _core._panel_from_columns(
        {**{n: panel[n].to_list() for n in panel.columns if n != "datetime"},
         "datetime": _core._datetime_ns(panel), "extra": extra},
        interval="1h",
    )  # fmt: skip
    panel["flag"] = panel["extra"] > 0.5

    copy = _core._panel_from_bytes(_core._panel_to_bytes(panel), panel.interval)

    _same(copy, panel)
    assert [_key(v) for v in copy["extra"].to_list()] == [_key(v) for v in extra]
    assert copy["flag"].to_list() == panel["flag"].to_list()


def test_the_nanoseconds_of_both_ends_come_back() -> None:
    close = [1.0, 2.0, 3.0]
    panel = _core._panel_from_columns(
        {"datetime": [FIRST, 5, LAST], "symbol": ["A"] * 3, **{n: close for n in PRICES}},
        interval="1h",
    )

    copy = _core._panel_from_bytes(_core._panel_to_bytes(panel), "1h")

    assert _core._datetime_ns(copy) == [FIRST, 5, LAST]


def test_a_one_row_panel_comes_back() -> None:
    panel = _panel(rows=1, symbols=("Ω",))

    _same(_core._panel_from_bytes(_core._panel_to_bytes(panel), "1h"), panel)


def test_an_empty_panel_is_refused_as_any_empty_panel_is() -> None:
    with pytest.raises(DataError, match="the panel has no rows"):
        _core._panel_from_bytes(_pack(0, _price_columns(0)), "1h")


def test_integer_and_text_columns_come_back() -> None:
    rows = 3
    columns = [
        *_price_columns(rows),
        ("count", INT, [1, 0, 1], [FIRST, 0, LAST]),
        ("note", TEXT, [1, 1, 0], ["é€", "", ""]),
    ]

    panel = _core._panel_from_bytes(_pack(rows, columns), "1h")

    assert panel.dtypes["count"] == "Int64"
    assert panel["count"].to_list() == [FIRST, None, LAST]
    assert panel["note"].to_list() == ["é€", "", None]
    assert _core._panel_from_bytes(_core._panel_to_bytes(panel), "1h")["note"].to_list() == [
        "é€", "", None,
    ]  # fmt: skip
    assert _core._panel_to_bytes(panel) == _pack(rows, columns)


def test_the_row_order_and_the_interval_are_kept() -> None:
    panel = _panel(rows=8, symbols=("B", "A"))

    copy = _core._panel_from_bytes(_core._panel_to_bytes(panel), "15m")

    assert copy["symbol"].to_list() == panel["symbol"].to_list()
    assert _core._datetime_ns(copy) == _core._datetime_ns(panel)
    assert copy.interval == "15m"


def test_the_child_panel_is_the_parent_slice() -> None:
    panel = _panel(rows=40)
    times = sorted({ns for ns in _core._datetime_ns(panel) if ns is not None})
    from datetime import UTC, datetime, timedelta

    end = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=times[7] // 1000)
    piece = panel.slice_time(start=None, end=end)

    header, body = check_process.encode_panel(piece)
    copy = lookahead_child.build_panel(header, body)

    _same(copy, piece)
    assert len(copy) < len(panel)


def test_the_child_refuses_a_row_count_other_than_the_header() -> None:
    header, body = check_process.encode_panel(_panel())

    with pytest.raises(ValueError, match="rows, not"):
        lookahead_child.build_panel({**header, "rows": header["rows"] + 1}, body)


# ---- bad bytes are an error -----------------------------------------------------------------


def _price_columns(rows: int) -> list[tuple[str, int, list[int], list[Any]]]:
    times = [i * HOUR for i in range(rows)]
    out: list[tuple[str, int, list[int], list[Any]]] = [
        ("datetime", DATETIME, [1] * rows, times),
        ("symbol", TEXT, [1] * rows, ["A"] * rows),
    ]
    out += [(name, FLOAT, [1] * rows, [1.0 + i for i in range(rows)]) for name in PRICES]
    return out


def _pack(rows: int, columns: list[tuple[str, int, list[int], list[Any]]]) -> bytes:
    """Bytes in the layout of ``crates/vt-py/src/panel_bytes.rs``."""
    out = b"VTPANEL1" + struct.pack("<QI", rows, len(columns))
    for name, kind, valid, values in columns:
        raw = name.encode("utf-8")
        out += struct.pack("<I", len(raw)) + raw + bytes([kind]) + bytes(valid)
        if kind in (DATETIME, INT):
            out += b"".join(struct.pack("<q", v) for v in values)
        elif kind == FLOAT:
            out += b"".join(struct.pack("<d", v) for v in values)
        elif kind == BOOL:
            out += bytes(int(v) for v in values)
        else:
            data = [v.encode("utf-8") for v in values]
            ends = [0]
            for item in data:
                ends.append(ends[-1] + len(item))
            out += b"".join(struct.pack("<Q", e) for e in ends) + b"".join(data)
    return out


def _with(column: tuple[str, int, list[int], list[Any]]) -> bytes:
    return _pack(3, [*_price_columns(3), column])


def _text_bytes(valid: list[int], ends: list[int], data: bytes) -> bytes:
    head = _pack(3, _price_columns(3))
    head = head[:16] + struct.pack("<I", 8) + head[20:]
    name = b"note"
    return (
        head
        + struct.pack("<I", len(name))
        + name
        + bytes([TEXT])
        + bytes(valid)
        + b"".join(struct.pack("<Q", e) for e in ends)
        + data
    )


GOOD = _pack(3, _price_columns(3))

BAD = {
    "no bytes": b"",
    "another header": b"XXPANEL1" + GOOD[8:],
    "trailing bytes": GOOD + b"\x00",
    "a row count larger than the bytes": GOOD[:8] + struct.pack("<Q", 2**40) + GOOD[16:],
    "more columns than sent": GOOD[:16] + struct.pack("<I", 8) + GOOD[20:],
    "fewer columns than sent": GOOD[:16] + struct.pack("<I", 6) + GOOD[20:],
    "no symbol column": _pack(3, [c for c in _price_columns(3) if c[0] != "symbol"]),
    "no datetime column": _pack(3, [c for c in _price_columns(3) if c[0] != "datetime"]),
    "a column twice": _pack(3, [*_price_columns(3), ("close", FLOAT, [1, 1, 1], [1.0] * 3)]),
    "an unknown kind": _with(("x", 9, [1, 1, 1], [])),
    "a datetime kind on another column": _with(("x", DATETIME, [1, 1, 1], [0, 1, 2])),
    "a null datetime": _pack(3, [("datetime", DATETIME, [1, 0, 1], [0, 0, 2 * HOUR]), *_price_columns(3)[1:]]),
    "a validity byte of 2": _with(("x", FLOAT, [1, 2, 1], [1.0, 2.0, 3.0])),
    "a null float holding a value": _with(("x", FLOAT, [1, 0, 1], [1.0, 2.0, 3.0])),
    "a null integer holding a value": _with(("x", INT, [1, 0, 1], [1, 2, 3])),
    "a null boolean holding true": _with(("x", BOOL, [1, 0, 1], [1, 1, 0])),
    "a boolean byte of 2": _with(("x", BOOL, [1, 1, 1], [1, 2, 0])),
    "a column name that is not UTF-8": _pack(3, _price_columns(3)).replace(b"volume", b"vol\xffme"),
    "offsets that do not start at 0": _text_bytes([1, 1, 1], [1, 1, 2, 3], b"abc"),
    "offsets that fall": _text_bytes([1, 1, 1], [0, 2, 1, 3], b"abc"),
    "an offset past the text": _text_bytes([1, 1, 1], [0, 1, 2, 9], b"abc"),
    "text that is not UTF-8": _text_bytes([1, 1, 1], [0, 1, 2, 3], b"a\xffc"),
    "a null text holding text": _text_bytes([1, 0, 1], [0, 1, 2, 3], b"abc"),
    "rows out of order": _pack(3, [("datetime", DATETIME, [1, 1, 1], [2 * HOUR, HOUR, 0]), *_price_columns(3)[1:]]),
}  # fmt: skip


def test_the_good_bytes_of_these_cases_make_a_panel() -> None:
    assert len(_core._panel_from_bytes(GOOD, "1h")) == 3
    assert len(_core._panel_from_bytes(_text_bytes([1, 1, 1], [0, 1, 2, 3], b"abc"), "1h")) == 3


WHY = {
    "no bytes": "the header is cut short",
    "another header": "the header is not VTPANEL1",
    "trailing bytes": "bytes follow the last column",
    "a row count larger than the bytes": "the row count is larger than the bytes",
    "more columns than sent": "a column name is cut short",
    "fewer columns than sent": "bytes follow the last column",
    "no symbol column": "required column 'symbol' is missing",
    "no datetime column": "required column 'datetime' is missing",
    "a column twice": "column 'close' comes twice",
    "an unknown kind": "column 'x' has an unknown kind 9",
    "a datetime kind on another column": "only 'datetime' is a datetime column",
    "a null datetime": "only 'datetime' is a datetime column, and it has no null",
    "a validity byte of 2": "a validity byte of 'x' is not 0 or 1",
    "a null float holding a value": "a null of 'x' holds a value",
    "a null integer holding a value": "a null of 'x' holds a value",
    "a null boolean holding true": "a null of 'x' holds a value",
    "a boolean byte of 2": "a boolean of 'x' is not 0 or 1",
    "a column name that is not UTF-8": "a column name is not UTF-8",
    "offsets that do not start at 0": "the offsets of 'note' do not start at 0 and rise",
    "offsets that fall": "the offsets of 'note' do not start at 0 and rise",
    "an offset past the text": "the text of 'note' is cut short",
    "text that is not UTF-8": "'note' is not UTF-8",
    "a null text holding text": "a null of 'note' holds text",
    "rows out of order": "rows are not sorted by symbol then datetime",
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_bytes_that_are_not_a_valid_panel_are_an_error(name: str) -> None:
    with pytest.raises(DataError, match=re.escape(WHY[name])):
        _core._panel_from_bytes(BAD[name], "1h")


def test_every_cut_of_valid_bytes_is_an_error() -> None:
    data = _core._panel_to_bytes(_panel(rows=4))
    for size in range(len(data)):
        with pytest.raises(DataError):
            _core._panel_from_bytes(data[:size], "1h")


def test_an_unknown_interval_is_an_error() -> None:
    with pytest.raises(ConfigError, match="interval must be one of"):
        _core._panel_from_bytes(GOOD, "fortnight")


def test_a_float_copied_through_bytes_keeps_its_bits() -> None:
    values = [math.nan, -0.0, 0.0, math.inf, -math.inf, 5e-324, 1.7976931348623157e308]
    rows = len(values)
    columns = [*_price_columns(rows), ("x", FLOAT, [1] * rows, values)]

    panel = _core._panel_from_bytes(_pack(rows, columns), "1h")

    assert [struct.pack("<d", v) for v in panel["x"].to_list()] == [
        struct.pack("<d", v) for v in values
    ]
    assert _core._panel_to_bytes(panel) == _pack(rows, columns)


# ---- the trading day offset of the run's profile --------------------------------------------

PLUS7 = 7 * HOUR
DAY = 24 * HOUR


def _day_bytes(offset: int, body: bytes = GOOD) -> bytes:
    return b"VTPANEL2" + struct.pack("<q", offset) + body[8:]


def test_a_panel_on_the_utc_day_keeps_the_first_layout() -> None:
    panel = _core._panel_from_bytes(GOOD, "1h")

    assert panel._day_offset_ns == 0
    assert _core._panel_to_bytes(panel) == GOOD
    assert _core._panel_to_bytes(panel._with_day_offset(0)) == GOOD
    assert _core._panel_from_bytes(GOOD, "1h")._day_offset_ns == 0


@pytest.mark.parametrize("offset", [PLUS7, -5 * HOUR, DAY - 1, 1 - DAY])
def test_a_day_offset_travels_after_the_second_header(offset: int) -> None:
    panel = _core._panel_from_bytes(GOOD, "1h")._with_day_offset(offset)

    data = _core._panel_to_bytes(panel)

    assert data == _day_bytes(offset)
    copy = _core._panel_from_bytes(data, "1h")
    assert copy._day_offset_ns == offset
    _same(copy, panel)
    assert _core._panel_to_bytes(copy) == data


def test_the_child_panel_keeps_the_day_offset_and_its_sessions() -> None:
    first = 1_704_103_200_000_000_000  # 2024-01-01T10:00:00Z
    rows = 48
    close = [100.0 + i for i in range(rows)]
    panel = _core._panel_from_columns(
        {
            "datetime": [first + (i % 24) * HOUR for i in range(rows)],
            "symbol": ["A"] * 24 + ["B"] * 24,
            **{name: close for name in PRICES},
        },
        interval="1h",
    )._with_day_offset(PLUS7)

    header, body = check_process.encode_panel(panel)
    copy = lookahead_child.build_panel(header, body)

    assert copy._day_offset_ns == PLUS7
    _same(copy, panel)
    starts = ta.session_start(copy["close"]).to_list()
    assert starts == ta.session_start(panel["close"]).to_list()
    ends = _core._datetime_ns(copy)
    assert [i for i, s in enumerate(starts) if s] == [
        i for i, end in enumerate(ends) if i % 24 == 0 or (end + PLUS7) % DAY == 0
    ]


@pytest.mark.parametrize("offset", [0, DAY, -DAY, FIRST, LAST])
def test_a_day_offset_that_is_0_or_a_day_is_an_error(offset: int) -> None:
    with pytest.raises(DataError, match=re.escape(f"the day offset {offset} ns is 0 or a whole")):
        _core._panel_from_bytes(_day_bytes(offset), "1h")


def test_every_cut_of_bytes_with_a_day_offset_is_an_error() -> None:
    data = _day_bytes(PLUS7)
    for size in range(len(data)):
        with pytest.raises(DataError):
            _core._panel_from_bytes(data[:size], "1h")
    with pytest.raises(DataError, match="the day offset is cut short"):
        _core._panel_from_bytes(data[:12], "1h")
