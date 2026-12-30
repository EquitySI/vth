"""``_core.load_dataset`` against the Python road it replaces, and ``dataset_info`` from the sidecar
(Spec 27 section 11.6): the same panel for every file, a clear error for a bad one, and a sidecar
trusted only for the file it was written for. Temporary homes only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError, VectorTradingError
from vector_trading.services import data, data_bars, data_read, dataset_meta, dataset_query
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

START = datetime(2026, 3, 2, 3, 0, tzinfo=UTC)
PRICES = ("open", "high", "low", "close", "volume")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def rows(symbols: Sequence[str] = ("AAA", "BBB", "CCC"), bars: int = 12) -> pl.DataFrame:
    times, names, prices = [], [], []
    for number, symbol in enumerate(symbols):
        for i in range(bars):
            times.append(START + timedelta(hours=i))
            names.append(symbol)
            prices.append(10.0 + number + i / 8)
    columns: dict[str, Any] = {"datetime": times, "symbol": names}
    columns |= {name: prices for name in PRICES}
    return pl.DataFrame(columns).with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))


def snapshot(panel: Any) -> tuple[Any, ...]:
    return (
        panel.columns,
        panel.dtypes,
        panel.interval,
        _core._datetime_ns(panel),
        repr(panel.head(len(panel))),  # NaN and null compare by how they print
    )


def outcome(load: Callable[[], Any]) -> tuple[Any, ...]:
    try:
        return snapshot(load())
    except VectorTradingError as error:
        return (type(error), str(error))


def both(
    settings: Settings,
    dataset_id: str,
    symbols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> tuple[Any, ...]:
    """The new road and the old one give the same panel or the same error."""
    data._PANELS.clear()
    new = outcome(lambda: data.load_panel(settings, dataset_id, symbols, start, end))
    old = outcome(lambda: data.to_panel(data.read_frame(settings, dataset_id, symbols, start, end)))
    assert new == old
    return new


def store(settings: Settings, frame: pl.DataFrame, dataset_id: str = "d") -> Path:
    path = settings.data_dir / f"{dataset_id}.parquet"
    frame.write_parquet(path, row_group_size=7)
    return path


CUTS: list[tuple[list[str] | None, str | None, str | None]] = [
    (None, None, None),
    (["BBB"], None, None),
    (["CCC", "AAA"], "2026-03-02T05:00:00Z", "2026-03-02T09:00:00Z"),
    (None, "2026-03-02T12:00:00+07:00", None),
    (None, None, "2026-03-02T05:00:00.000001Z"),
    (None, "2026-03-02T05:00:00.000001Z", None),
    (None, "2026-03-02T06:00:00", None),  # no offset: local time, as before
    ([], "", ""),
    (["nobody"], None, None),
    (None, "2030-01-01T00:00:00Z", None),
    (None, "1900-01-01T00:00:00Z", "2200-01-01T00:00:00Z"),
]


@pytest.mark.parametrize("cut", CUTS)
def test_the_sample_and_its_cuts_give_the_same_panel(
    settings: Settings, cut: tuple[list[str] | None, str | None, str | None]
) -> None:
    data.generate_sample(settings, "sample_panel", symbols=3, bars_per_symbol=50)
    symbols, start, end = cut
    if symbols:
        symbols = [
            {"AAA": "BTCUSDT", "BBB": "ETHUSDT", "CCC": "SOLUSDT"}.get(s, s) for s in symbols
        ]
    both(settings, "sample_panel", symbols, start, end)


def test_a_bound_outside_what_nanoseconds_hold_keeps_every_bar(settings: Settings) -> None:
    store(settings, rows())
    panel = data.load_panel(settings, "d", None, "1000-01-01T00:00:00Z", "2999-01-01T00:00:00Z")
    assert len(panel) == 36


# ---- what a start and an end mean ------------------------------------------------------------------

#: Written as, the instant of a start and the instant of an end.
BOUNDS = [
    ("2024-03-31", "2024-03-31T00:00:00Z", "2024-04-01T00:00:00Z"),
    ("2024-02-28", "2024-02-28T00:00:00Z", "2024-02-29T00:00:00Z"),
    ("20241231", "2024-12-31T00:00:00Z", "2025-01-01T00:00:00Z"),
    ("9999-12-31", "9999-12-31T00:00:00Z", "9999-12-31T23:59:59Z"),
    ("2024-03-31T00:00:00", "2024-03-31T00:00:00Z", "2024-03-31T00:00:00Z"),
    ("2024-03-31 07:45", "2024-03-31T07:45:00Z", "2024-03-31T07:45:00Z"),
    ("2024-03-31T00:00:00Z", "2024-03-31T00:00:00Z", "2024-03-31T00:00:00Z"),
    ("2024-03-31T00:00:00+07:00", "2024-03-30T17:00:00Z", "2024-03-30T17:00:00Z"),
    ("2024-03-31T00:00:00-05:00", "2024-03-31T05:00:00Z", "2024-03-31T05:00:00Z"),
]


@pytest.mark.parametrize(("text", "first", "last"), BOUNDS)
def test_what_a_start_and_an_end_mean(text: str, first: str, last: str) -> None:
    assert data_read._at(text) == datetime.fromisoformat(first)
    assert data_read._at(text, last=True) == datetime.fromisoformat(last)


@pytest.mark.parametrize(
    "text",
    ["1711843200", "never", "2024-13-01", "2024-03-31T25:00", "2024-03-31Z", "2024-03-31+07:00"],
)
def test_a_bound_that_is_no_date_and_no_time_is_refused(settings: Settings, text: str) -> None:
    """The last two are no ISO 8601 time: read on, ``+07:00`` would be seven o'clock."""
    store(settings, rows())
    for start, end in ((text, None), (None, text)):
        for read in (data.load_panel, data.read_frame, dataset_query.query):
            with pytest.raises(ConfigError, match="is not a date or time"):
                read(settings, "d", start=start, end=end)


@pytest.mark.parametrize(
    ("start", "end", "bars"),
    [
        (None, None, 120),
        (None, "2024-03-31", 91),
        (None, "2024-03-31T00:00:00", 90),
        (None, "2024-03-31T00:00:00+07:00", 89),
        ("2024-03-31", None, 31),
        ("2024-03-31", "2024-03-31", 2),
        ("1000-01-01", "9999-12-31", 120),
    ],
)
def test_every_reader_of_a_dataset_keeps_the_same_bars(
    settings: Settings, start: str | None, end: str | None, bars: int
) -> None:
    """120 daily bars, stamped 2024-01-02 to 2024-04-30 at 00:00 UTC."""
    times = [datetime(2024, 1, 2, tzinfo=UTC) + timedelta(days=i) for i in range(120)]
    frame = pl.DataFrame({"datetime": times, "symbol": "AAA"} | dict.fromkeys(PRICES, 1.0))
    store(settings, frame)
    cut = {"start": start, "end": end}
    assert len(data.load_panel(settings, "d", **cut)) == bars
    assert data.read_frame(settings, "d", **cut).height == bars
    assert len(data_bars.bars(settings, "d", "AAA", start, end)["datetime"]) == bars
    assert dataset_query.query(settings, "d", **cut)["total"] == bars
    assert dataset_query.stats(settings, "d", **cut)["rows"] == bars


def test_a_read_without_bounds_gives_the_whole_dataset(settings: Settings) -> None:
    """What a paper and a live session read: they pass no start and no end."""
    store(settings, rows())
    whole = snapshot(data.load_panel(settings, "d"))
    assert whole == snapshot(data.to_panel(rows()))


def test_a_bar_exactly_at_a_bound_with_a_fraction_is_kept(settings: Settings) -> None:
    at = datetime(2024, 3, 31, 0, 0, 0, 100_001, tzinfo=UTC)
    beside = timedelta(microseconds=1)
    times = [at - beside, at, at + beside]
    store(settings, pl.DataFrame({"datetime": times, "symbol": "AAA"} | dict.fromkeys(PRICES, 1.0)))
    text = at.isoformat()
    for read in (data.load_panel, data.read_frame):
        assert read(settings, "d", None, text, text)["datetime"].to_list() == [at]


def _times(dtype: pl.DataType) -> Callable[[pl.DataFrame], pl.DataFrame]:
    return lambda frame: frame.with_columns(pl.col("datetime").cast(dtype))


def _column(name: str, values: pl.Expr) -> Callable[[pl.DataFrame], pl.DataFrame]:
    return lambda frame: frame.with_columns(values.alias(name))


ROW = pl.int_range(pl.len())
SHAPES: dict[str, Callable[[pl.DataFrame], pl.DataFrame]] = {
    "ms": _times(pl.Datetime("ms", "UTC")),
    "us_naive": _times(pl.Datetime("us")),
    "ns_naive": _times(pl.Datetime("ns")),
    "other_zone": _times(pl.Datetime("us", "Asia/Ho_Chi_Minh")),
    "integer_ns": lambda f: f.with_columns(pl.col("datetime").dt.epoch("ns")),
    "text_z": _column("datetime", pl.col("datetime").dt.strftime("%Y-%m-%dT%H:%M:%SZ")),
    "text_offset": _column(
        "datetime",
        pl.col("datetime").dt.convert_time_zone("Asia/Tokyo").dt.strftime("%Y-%m-%d %H:%M:%S%:z"),
    ),
    "text_naive": _column("datetime", pl.col("datetime").dt.strftime("%Y-%m-%d %H:%M:%S")),
    "categorical_symbol": _column("symbol", pl.col("symbol").cast(pl.Categorical)),
    "enum_symbol": _column("symbol", pl.col("symbol").cast(pl.Enum(["AAA", "BBB", "CCC"]))),
    "int8": _column("extra", (ROW % 100).cast(pl.Int8)),
    "int16": _column("extra", ROW.cast(pl.Int16)),
    "uint8": _column("extra", (ROW % 200).cast(pl.UInt8)),
    "uint16": _column("extra", ROW.cast(pl.UInt16)),
    "uint32": _column("extra", ROW.cast(pl.UInt32)),
    "uint64": _column("extra", ROW.cast(pl.UInt64)),
    "float32": _column("extra", (ROW / 7).cast(pl.Float32)),
    "decimal": _column("extra", pl.lit(Decimal("1.25"))),
    "decimal_prices": lambda f: f.with_columns(pl.col(*PRICES).cast(pl.Decimal(18, 3))),
    "int128": _column("extra", ROW.cast(pl.Int128)),
    "array": _column("extra", pl.concat_list("open", "close").cast(pl.Array(pl.Float64, 2))),
    "integer_prices": lambda f: f.with_columns(pl.col(*PRICES).cast(pl.Int64)),
    "null_and_nan": _column(
        "extra",
        pl.when(ROW % 3 == 0).then(None).when(ROW % 3 == 1).then(float("nan")).otherwise(1.5),
    ),
    "adj_factor": _column("adj_factor", pl.lit(1.0)),
    "other_columns": lambda f: f.with_columns(
        flag=pl.lit(True),
        note=pl.lit("x"),
        day=pl.col("datetime").dt.date(),
        when=pl.col("datetime"),
        many=pl.concat_list("open", "close"),
        pair=pl.struct("open", "close"),
        raw=pl.lit(b"x"),
        nothing=pl.lit(None),
    ),
    "reordered": lambda f: f.select("close", "volume", "symbol", "low", "datetime", "high", "open"),
    "unsorted": lambda f: f.sample(fraction=1.0, shuffle=True, seed=3),
    # refusals
    "null_time": _column("datetime", pl.when(ROW == 4).then(None).otherwise(pl.col("datetime"))),
    "no_times": _column("datetime", pl.lit(None, dtype=pl.Datetime("ns", "UTC"))),
    "date_times": _column("datetime", pl.col("datetime").dt.date()),
    "float_times": _column("datetime", pl.col("datetime").dt.epoch("s").cast(pl.Float64)),
    "null_symbol": _column("symbol", pl.when(ROW == 4).then(None).otherwise(pl.col("symbol"))),
    "null_price": _column("close", pl.when(ROW == 4).then(None).otherwise(pl.col("close"))),
    "nan_price": _column("close", pl.when(ROW == 4).then(float("nan")).otherwise(pl.col("close"))),
    "text_price": _column("close", pl.col("close").cast(pl.String)),
    "duplicate_bar": lambda f: pl.concat([f, f.head(1)]),
    "no_volume": lambda f: f.drop("volume"),
    "no_symbol_column": lambda f: f.drop("symbol"),
    "no_rows": lambda f: f.head(0),
}


@pytest.mark.parametrize("shape", SHAPES)
def test_every_shape_of_a_parquet_file_reads_as_before(settings: Settings, shape: str) -> None:
    store(settings, SHAPES[shape](rows()))
    data._PANELS.clear()
    new = outcome(lambda: data.load_panel(settings, "d"))
    if shape == "no_symbol_column":
        assert new[0] is DataError and "missing column(s) symbol" in new[1]
        return
    if shape == "null_symbol":  # the old road stopped with a TypeError
        assert new[0] is DataError and "null in required column 'symbol'" in new[1]
        return
    whole = outcome(lambda: data.to_panel(data.read_frame(settings, "d")))
    assert new == whole
    if whole[0] is not DataError:
        both(settings, "d", ["CCC", "AAA"], "2026-03-02T05:00:00Z", "2026-03-02T09:00:00Z")


def test_a_period_still_reports_a_missing_time(settings: Settings) -> None:
    store(settings, SHAPES["null_time"](rows()))
    found = both(settings, "d", None, "2026-03-02T09:00:00Z", None)
    assert found[0] is DataError and "has missing values" in found[1]


def test_more_symbols_than_the_scan_tests_one_by_one(settings: Settings) -> None:
    names = [f"S{i:03}" for i in range(150)]
    store(settings, rows(names, bars=3))
    found = both(settings, "d", [*names[10:100], "nobody"])
    assert found[0][:2] == ["datetime", "symbol"]
    assert len(found[3]) == 90 * 3


CSV = (
    "datetime,symbol,open,high,low,close,volume,note\n"
    "2026-03-02T04:00:00Z,AAA,1,2,0.5,1.5,10,x\n"
    "2026-03-02T05:00:00Z,AAA,1.5,2,1,2,11,\n"
    "2026-03-02T04:00:00Z,7203,3,4,2,3,12,y\n"
)
CSVS = {
    "plain": CSV.encode(),
    "crlf": CSV.replace("\n", "\r\n").encode(),
    "bom": b"\xef\xbb\xbf" + CSV.encode(),
    "bom_crlf": b"\xef\xbb\xbf" + CSV.replace("\n", "\r\n").encode(),
    "no_last_newline": CSV.rstrip("\n").encode(),
    "offsets": CSV.replace("00:00Z", "00:00+07:00").encode(),
    "naive": CSV.replace("00:00Z", "00:00").encode(),
    "integer_ns": b"datetime,symbol,open,high,low,close,volume\n1772424000000000000,7,1,1,1,1,1\n",
    "empty_time": CSV.replace("2026-03-02T05:00:00Z", "").encode(),
    "empty_price": CSV.replace(",2,11,", ",,11,").encode(),
    "empty_column": b"datetime,symbol,open,high,low,close,volume\n2026-03-02T04:00:00Z,A,1,1,1,1,\n",
    "header_only": CSV.splitlines()[0].encode() + b"\n",
    "huge_integer": CSV.replace(",12,y", ",99999999999999999999,y").encode(),
}


@pytest.mark.parametrize("name", CSVS)
def test_a_csv_dataset_reads_as_before(settings: Settings, name: str) -> None:
    (settings.data_dir / "d.csv").write_bytes(CSVS[name])
    both(settings, "d")
    both(settings, "d", ["AAA"] if name != "integer_ns" else None, "2026-03-02T04:30:00Z", None)


def test_load_panel_reads_no_column_in_python(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    data.generate_sample(settings, "sample_panel", symbols=2, bars_per_symbol=30)

    def fail(*_args: object) -> None:
        raise AssertionError("a column went through Python")

    monkeypatch.setattr(data_read, "_read", fail)
    monkeypatch.setattr(data_read, "to_panel", fail)
    data._PANELS.clear()
    assert len(data.load_panel(settings, "sample_panel")) == 60


def test_the_binding_says_which_column_this_build_does_not_hold(settings: Settings) -> None:
    path = store(settings, SHAPES["decimal"](rows()))
    with pytest.raises(DataError, match="does not hold") as caught:
        _core.load_dataset(str(path), None, None, None, None)
    assert caught.value.details == {"python_only": "extra"}


def test_the_arguments_of_the_binding_are_checked(settings: Settings) -> None:
    path = str(store(settings, rows()))
    assert len(_core.load_dataset(path, None, None, None, None)) == 36
    assert _core.load_dataset(path, ("AAA",), None, None, "60m").interval == "60m"
    with pytest.raises(ConfigError, match="cache must be a DataCache or None"):
        _core.load_dataset(path, None, None, None, None, cache=object())
    with pytest.raises(ConfigError, match="timezone-aware"):
        _core.load_dataset(path, None, datetime(2026, 3, 2), None, None)  # noqa: DTZ001 - refused
    with pytest.raises(TypeError):
        _core.load_dataset(path, "AAA", None, None, None)


def _refused(path: Path) -> str:
    with pytest.raises(DataError) as caught:
        _core.load_dataset(str(path), None, None, None, None)
    return str(caught.value)


@pytest.mark.parametrize("content", [b"", b"PAR1", b"PAR1garbagePAR1", b"\x00" * 4096])
def test_a_damaged_parquet_file_is_refused_by_name(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "d.parquet"
    path.write_bytes(content)
    assert _refused(path).startswith("cannot read d.parquet:")


DAMAGED = """
    import random, sys
    from pathlib import Path
    from vector_trading import _core
    from vector_trading.errors import VectorTradingError
    folder, good = Path(sys.argv[1]), Path(sys.argv[1], "d.parquet").read_bytes()
    rng = random.Random(11)
    refused = 0
    for case in range(400):
        broken = bytearray(good)
        if case % 3 == 0:
            del broken[rng.randrange(1, len(good)) :]
        else:
            for _ in range(rng.choice([1, 4, 32])):
                broken[rng.randrange(len(good))] = rng.randrange(256)
        path = folder / f"{case}.parquet"
        path.write_bytes(bytes(broken))
        try:
            _core.load_dataset(str(path), None, None, None, None)
        except VectorTradingError:
            refused += 1
    print(refused)
"""


def test_damaged_bytes_do_not_take_the_process_down(tmp_path: Path) -> None:
    # Some of these cases ended the process before the footer was checked. One kind still can: a
    # list length in the footer that Polars tries to allocate (about 3 in 6,000 damaged files),
    # in the decoder that Python's Polars shares.
    rows().write_parquet(tmp_path / "d.parquet", row_group_size=7)
    # in a child: an abort would end the test run, and this must fail instead
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(DAMAGED), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    assert int(done.stdout) > 200


def test_what_is_not_a_regular_file_is_refused_at_once(tmp_path: Path) -> None:
    folder = tmp_path / "folder.parquet"
    folder.mkdir()
    assert "not a regular file" in _refused(folder)
    pipe = tmp_path / "pipe.csv"
    os.mkfifo(pipe)
    assert "not a regular file" in _refused(pipe)
    assert _refused(tmp_path / "gone.parquet").startswith("cannot read gone.parquet:")


# ---- dataset_info from the sidecar --------------------------------------------------------------


def _unsigned(path: Path) -> dict[str, Any]:
    """``dataset_info`` computed from the rows: the sidecar records no file to trust."""
    sidecar = dataset_meta.sidecar_path(path)
    kept = sidecar.read_bytes()
    meta = json.loads(kept)
    meta["file_size"] = None
    sidecar.write_text(json.dumps(meta))
    try:
        return data._facts(path.stem, path, path)
    finally:
        sidecar.write_bytes(kept)


def _no_rows(monkeypatch: pytest.MonkeyPatch, *, hashing: bool = False) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the file was read")

    monkeypatch.setattr(data_read, "fingerprint_file", fail)
    if not hashing:
        monkeypatch.setattr(data_read, "_read", fail)


def _sample(settings: Settings) -> Path:
    data.generate_sample(settings, "d", symbols=3, bars_per_symbol=40)
    return settings.data_dir / "d.parquet"


def _imported(settings: Settings) -> Path:
    path = settings.home / "in.parquet"
    rows().write_parquet(path)
    data.save_upload(settings, "d", "in.parquet", path.read_bytes(), "dnse", "hose")
    return settings.data_dir / "d.parquet"


@pytest.mark.parametrize("make", [_sample, _imported])
def test_a_matching_sidecar_gives_the_facts_without_reading_a_row(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, make: Callable[[Settings], Path]
) -> None:
    path = make(settings)
    expected = _unsigned(path)
    _no_rows(monkeypatch)
    found = data.dataset_info(settings, "d")
    assert found == expected
    assert list(found) == list(expected)
    assert data.list_datasets(settings) == [expected]


def test_a_replaced_file_is_hashed_again_and_its_sidecar_left_alone(settings: Settings) -> None:
    path = _sample(settings)
    sidecar = dataset_meta.sidecar_path(path)
    recorded = sidecar.read_bytes()
    rows().write_parquet(path)  # no sidecar written for these bytes
    info = data.dataset_info(settings, "d")
    assert info["fingerprint"] == data.fingerprint_file(path)
    assert info["fingerprint"] != json.loads(recorded)["fingerprint"]
    assert (info["rows"], info["symbols"]) == (36, ["AAA", "BBB", "CCC"])
    assert sidecar.read_bytes() == recorded


def test_a_newer_modification_time_alone_makes_the_sidecar_stale(settings: Settings) -> None:
    path = _sample(settings)
    status = path.stat()
    assert dataset_meta.current(path, status) is not None
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + 1))
    assert dataset_meta.current(path, path.stat()) is None


DAMAGE: dict[str, dict[str, Any]] = {
    "rows": {"rows": 7},
    "rows_text": {"rows": "120"},
    "columns": {"columns": [{"name": "datetime"}]},
    "columns_shape": {"columns": "datetime"},
    "fingerprint": {"fingerprint": "vt1:nothing"},
    "first": {"first": "yesterday"},
    "last": {"last": None},
    "interval": {"interval": 60},
    "instrument_name": {"instruments": [{"name": 5}]},
    "size": {"file_size": 1},
    "mtime": {"file_mtime_ns": "0"},
    "kind": {"kind": "nothing"},
    "schema": {"schema": "vt.dataset.v9"},
    "origin": {"origin": {}},
}


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_sidecar_is_not_trusted(settings: Settings, damage: str) -> None:
    path = _sample(settings)
    sidecar = dataset_meta.sidecar_path(path)
    meta = json.loads(sidecar.read_text()) | DAMAGE[damage]
    sidecar.write_text(json.dumps(meta))
    info = data.dataset_info(settings, "d")
    assert info["rows"] == 120
    assert info["fingerprint"] == data.fingerprint_file(path)
    assert info["symbols"] == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    assert info["interval"] == "60m"


def test_a_sidecar_that_is_not_json_is_reported_not_trusted(settings: Settings) -> None:
    path = _sample(settings)
    dataset_meta.sidecar_path(path).write_text("{")
    info = data.dataset_info(settings, "d")
    assert info["rows"] == 120
    assert "cannot read d.meta.json" in info["problems"][0]


def test_instruments_that_are_not_the_files_symbols_are_not_recorded_as_current(
    settings: Settings,
) -> None:
    path = settings.data_dir / "d.parquet"
    described = dataset_meta.sample("test", 1, ["AAA", "BBB", "CCC", "NOBARS"], interval="60m")
    dataset_meta.save(path, rows(), described)
    assert dataset_meta.current(path, path.stat()) is None
    assert data.dataset_info(settings, "d")["symbols"] == ["AAA", "BBB", "CCC"]


def test_a_csv_takes_its_fingerprint_from_a_matching_sidecar(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = CSVS["plain"]
    data.save_upload(settings, "d", "d.csv", content)
    expected = data.fingerprint_file(settings.data_dir / "d.csv")
    _no_rows(monkeypatch, hashing=True)
    info = data.dataset_info(settings, "d")
    assert (info["fingerprint"], info["rows"]) == (expected, 3)


# ---- BACK-09: the split keeps every name; an id is matched whole ------------------------------


def test_data_reexports_the_names_of_the_read_and_bars_modules() -> None:
    names = [
        "ID_RE", "REQUIRED", "WHOLE_FILE_LIMIT", "END_BYTES", "dataset_info", "fingerprint_file",
        "interval_of", "iso_range", "list_datasets", "load_panel", "preview", "read_frame",
        "to_panel", "_at", "_facts", "_footer_agrees", "_iso", "_migrate", "_path", "_read",
        "_utc_ns", "_utc_ns_column",
    ]  # fmt: skip
    for name in names:
        assert getattr(data, name) is getattr(data_read, name), name
    assert data.bars is data_bars.bars


@pytest.mark.parametrize("dataset_id", ["d\n", "d\r", "d\n\n", "\nd", "d e", "-d", "d" * 65])
def test_an_id_that_is_not_whole_is_refused(settings: Settings, dataset_id: str) -> None:
    (settings.data_dir / "d.csv").write_bytes(CSVS["plain"])
    data.list_datasets(settings)  # the home is brought up to date first
    before = sorted(p.name for p in settings.data_dir.iterdir())
    assert data.ID_RE.fullmatch(dataset_id) is None
    assert data.ID_RE.match(dataset_id) is None  # callers that still use match refuse it too
    for call in (data.dataset_info, data.read_frame, data.load_panel):
        with pytest.raises(ConfigError, match="is invalid"):
            call(settings, dataset_id)
    with pytest.raises(ConfigError, match="is invalid"):
        data.preview(settings, dataset_id, None, 5)
    with pytest.raises(ConfigError, match="is invalid"):
        data.bars(settings, dataset_id, "AAA")
    with pytest.raises(ConfigError, match="is invalid"):
        data.generate_sample(settings, dataset_id, symbols=1, bars_per_symbol=20)
    with pytest.raises(ConfigError, match="is invalid"):
        data.save_upload(settings, dataset_id, "d.csv", CSVS["plain"])
    assert sorted(p.name for p in settings.data_dir.iterdir()) == before


def test_a_file_whose_name_ends_in_a_newline_is_not_listed(settings: Settings) -> None:
    (settings.data_dir / "d.csv").write_bytes(CSVS["plain"])
    (settings.data_dir / "e\n.csv").write_bytes(CSVS["plain"])
    assert [d["id"] for d in data.list_datasets(settings)] == ["d"]


def test_the_longest_id_is_still_valid(settings: Settings) -> None:
    longest = "d" + "_.-9" * 15 + "abc"
    assert len(longest) == 64
    data.save_upload(settings, longest, "x.csv", CSVS["plain"])
    assert data.dataset_info(settings, longest)["rows"] == 3
