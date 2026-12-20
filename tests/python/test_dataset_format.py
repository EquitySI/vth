"""The one dataset format (Spec 27 section 10): columns and time unit from every source, the
daily close, the ``vt.dataset.v2`` sidecar of every writer, the venue rule of a union and the
one-time migration. Mocked vendors and temporary homes only."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import (
    data,
    data_migrate,
    dataset_meta,
    dataset_query,
    downloads,
    ohlcv,
)
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, Http

pytestmark = pytest.mark.integration

PANEL = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
TIME = pl.Datetime("ns", "UTC")
Z = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
NULLABLE = {"type": ["string", "null"]}


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    """An object with exactly these properties, all required."""
    return {
        "type": "object",
        "required": list(properties),
        "properties": properties,
        "additionalProperties": False,
    }


def _origin(kind: str, properties: dict[str, Any]) -> dict[str, Any]:
    return _object({"type": {"const": kind}, **properties})


LEG = _object(
    {
        "source": {"type": "string"},
        "market": {"type": "string"},
        "symbols": {"type": "array"},
        "symbol_map": {"type": "object"},
        "scale": {"type": ["number", "null"]},
        "start": NULLABLE,
    }
)
#: Spec 27 sections 10.5 and 15.2.
SIDECAR = _object(
    {
        "schema": {"const": "vt.dataset.v2"},
        "id": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"},
        "kind": {"enum": ["venue", "panel", "import", "sample", "market"]},
        "market_id": NULLABLE,
        "source": NULLABLE,
        "market": NULLABLE,
        "interval": NULLABLE,
        "timezone": {"const": "UTC"},
        "unit": NULLABLE,
        "instruments": {
            "type": "array",
            "items": _object(
                {
                    "name": {"type": "string"},
                    "source": NULLABLE,
                    "market": NULLABLE,
                    "vendor_symbol": NULLABLE,
                    "unit": NULLABLE,
                    "scale": {"type": "number"},
                }
            ),
        },
        "columns": {
            "type": "array",
            "items": _object(
                {"name": {"type": "string"}, "type": {"type": "string"}, "from": NULLABLE}
            ),
        },
        "rows": {"type": "integer"},
        "first": {"type": ["string", "null"], "pattern": Z},
        "last": {"type": ["string", "null"], "pattern": Z},
        "fingerprint": {"type": "string", "pattern": r"^vt1:[0-9a-f]{64}$"},
        "file_size": {"type": "integer"},
        "file_mtime_ns": {"type": "string", "pattern": r"^\d+$"},
        "origin": {
            "oneOf": [
                _origin(
                    "download",
                    {
                        "request": _object(
                            {
                                "start": {"type": ["string", "null"], "pattern": Z},
                                "end": {"type": ["string", "null"], "pattern": Z},
                                "symbols": {"type": "array"},
                            }
                        ),
                        "legs": {"type": "array", "items": LEG, "minItems": 1},
                        "skipped": {"type": "array"},
                        "live": {"type": "boolean"},
                    },
                ),
                _origin(
                    "merge",
                    {
                        "inputs": {"type": "array"},
                        "mode": {"enum": ["union", "join"]},
                        "prefer": {"enum": ["first", "last"]},
                        "rename_map": {"type": ["object", "null"]},
                    },
                ),
                _origin(
                    "panel",
                    {"selection": {"type": "object"}, "alpha": NULLABLE, "recipe_key": NULLABLE},
                ),
                _origin("import", {"file": {"type": "string", "pattern": r"^[^/\\]+$"}}),
                _origin("sample", {"generator": {"type": "string"}, "seed": {"type": "integer"}}),
            ]
        },
        "created": {"type": "string", "pattern": Z},
        "updated": {"type": "string", "pattern": Z},
        "engine": {"type": "string"},
    }
)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def mock_http(handler: Any) -> Http:
    return Http(httpx.MockTransport(handler), sleep=lambda s: None)


def _epoch(when: datetime) -> int:
    return int(when.timestamp())


def vendor_days(*days: str, hour: int = 0) -> list[int]:
    return [_epoch(datetime.fromisoformat(f"{d}T{hour:02d}:00:00+00:00")) for d in days]


def vietnamese(request: httpx.Request) -> httpx.Response:
    """DNSE (``t`` arrays) and the other Vietnamese vendor (the same under ``data``)."""
    stamps = vendor_days("2024-03-04", "2024-03-05")
    bars = {
        "t": stamps,
        "o": [20.0, 21.0],
        "h": [22.0, 23.0],
        "l": [19.0, 20.0],
        "c": [21.0, 22.0],
        "v": [100.0, 200.0],
    }
    if "charts/history" in str(request.url):
        return httpx.Response(200, json={"code": "SUCCESS", "data": bars})
    return httpx.Response(200, json=bars)


def get(settings: Settings, name: str, handler: Any = vietnamese, **body: Any) -> dict[str, Any]:
    request = {
        "source": "dnse",
        "market": "hose",
        "symbols": ["FPT"],
        "interval": "1d",
        "start": "2024-03-01",
        "end": "2024-03-31",
        "dataset_id": name,
        **body,
    }
    return downloads.run_download(settings, request, http=mock_http(handler))


def synthetic(settings: Settings, name: str, symbols: list[str], **body: Any) -> None:
    get(
        settings,
        name,
        source="synthetic",
        market="random-walk",
        symbols=symbols,
        **body,
    )


def sidecar(settings: Settings, name: str) -> dict[str, Any]:
    return json.loads((settings.data_dir / f"{name}.meta.json").read_text())


def valid(settings: Settings, name: str) -> dict[str, Any]:
    """The sidecar of ``name``, checked against the format and against its file."""
    meta = sidecar(settings, name)
    jsonschema.validate(meta, SIDECAR)
    path = data._path(settings, name)
    assert meta["id"] == name
    assert meta["fingerprint"] == data.fingerprint_file(path)
    assert meta["file_size"] == path.stat().st_size
    assert meta["file_mtime_ns"] == str(path.stat().st_mtime_ns)
    frame = data._read(path)
    assert meta["rows"] == frame.height
    assert [(c["name"], c["type"]) for c in meta["columns"]] == [
        (n, str(t)) for n, t in frame.schema.items()
    ]
    return meta


def times(settings: Settings, name: str, symbol: str | None = None) -> list[datetime]:
    frame = pl.read_parquet(settings.data_dir / f"{name}.parquet")
    if symbol:
        frame = frame.filter(pl.col("symbol") == symbol)
    return frame.sort("datetime")["datetime"].to_list()


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)  # type: ignore[misc,arg-type]


# ---- columns, types, the daily close ----------------------------------------------------------


def _recent(step: timedelta, count: int = 3) -> list[datetime]:
    """The starts of the last ``count`` closed periods of ``step``."""
    now = datetime.now(UTC)
    midnight = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return [midnight - step * (count - i + 1) for i in range(count)]


def _crypto(request: httpx.Request) -> httpx.Response:
    """One daily candle answer in the shape of each crypto vendor."""
    host, path = request.url.host, request.url.path
    starts = _recent(timedelta(days=1))
    millis = [_epoch(s) * 1000 for s in starts]
    if "binance" in host:
        rows = [[ms, "1", "2", "0.5", "1.5", "10", ms + 86_399_999] for ms in millis]
        return httpx.Response(200, json=rows)
    if "okx" in host:
        rows = [[str(ms), "1", "2", "0.5", "1.5", "10", "10", "15", "1"] for ms in millis[::-1]]
        return httpx.Response(200, json={"code": "0", "data": rows})
    if "bybit" in host:
        rows = [[str(ms), "1", "2", "0.5", "1.5", "10", "15"] for ms in millis[::-1]]
        return httpx.Response(200, json={"retCode": 0, "result": {"list": rows}})
    if "hyperliquid" in host:
        rows = [
            {"t": ms, "T": ms + 86_399_999, "o": "1", "h": "2", "l": "0.5", "c": "1.5", "v": "10"}
            for ms in millis
        ]
        return httpx.Response(200, json=rows)
    if "geckoterminal" in host:
        rows = [[_epoch(s), 1, 2, 0.5, 1.5, 10] for s in starts[::-1]]
        return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": rows}}})
    if "yahoo" in host:
        quote = {k: [1.0] * 3 for k in ("open", "low", "close", "volume")}
        quote["high"] = [2.0] * 3
        result = {
            "meta": {"gmtoffset": 0},
            "timestamp": [_epoch(s) for s in starts],
            "indicators": {"quote": [quote]},
        }
        return httpx.Response(200, json={"chart": {"result": [result]}})
    if "tradingview" in host:
        opens = [_epoch(s) for s in starts[::-1]]
        values = [x for t in opens for x in (1.0, 2.0, 0.5, 1.5, 10.0, t)]
        return httpx.Response(
            200, json={"totalCount": 1, "data": [{"s": "NASDAQ:AAPL", "d": [*values, "Etc/UTC"]}]}
        )
    return httpx.Response(404, json={"path": path})


SYMBOL = {
    "dnse": ("hose", "FPT"),
    "vietnam": ("hose", "FPT"),
    "binance": ("spot-usdt", "BTCUSDT"),
    "okx": ("spot-usdt", "BTC-USDT"),
    "bybit": ("spot-usdt", "BTCUSDT"),
    "hyperliquid": ("perp-usdc", "BTC"),
    "dex": ("pools", "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"),
    "yahoo": ("global", "AAPL"),
    "tradingview": ("global", "NASDAQ:AAPL"),
    "synthetic": ("random-walk", "ALPHA"),
}


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_every_source_writes_the_same_columns_and_types(settings: Settings, source: str) -> None:
    market, symbol = SYMBOL[source]
    handler = vietnamese if source in ("dnse", "vietnam") else _crypto
    now = datetime.now(UTC)
    window = {} if source in ("dnse", "vietnam") else {
        "start": (now - timedelta(days=6)).isoformat(),
        "end": now.isoformat(),
    }  # fmt: skip
    get(settings, "one", handler, source=source, market=market, symbols=[symbol], **window)
    frame = pl.read_parquet(settings.data_dir / "one.parquet")
    assert frame.columns == PANEL
    assert list(frame.dtypes) == [TIME, pl.String, *[pl.Float64] * 5]
    assert frame.equals(frame.sort(["symbol", "datetime"]))
    meta = valid(settings, "one")
    assert (meta["kind"], meta["source"], meta["market"]) == ("venue", source, market)
    assert meta["interval"] == "1d"


@pytest.mark.parametrize("source", ["dnse"])
@pytest.mark.parametrize(("market", "minute"), [("hose", (7, 45)), ("upcom", (8, 0))])
def test_a_vietnamese_daily_bar_ends_at_its_markets_close(
    settings: Settings, source: str, market: str, minute: tuple[int, int]
) -> None:
    get(settings, "vn", source=source, market=market)
    assert times(settings, "vn") == [utc(2024, 3, 4, *minute), utc(2024, 3, 5, *minute)]


def _minutes(settings: Settings, market: str, ends: list[datetime]) -> None:
    n = len(ends)
    ohlcv.ingest_columns(
        settings,
        {
            "datetime": ends,
            "symbol": ["FPT"] * n,
            **{k: [10.0] * n for k in ("open", "high", "low", "close", "volume")},
        },
        source="dnse",
        market=market,
        interval="1m",
    )


@pytest.mark.parametrize(("market", "minute"), [("hose", (7, 45)), ("upcom", (8, 0))])
def test_a_resampled_daily_bar_ends_at_the_close_when_trading_stopped_early(
    settings: Settings, market: str, minute: tuple[int, int]
) -> None:
    # the last trade of the day is at 10:12 local time; two later days close the bucket
    _minutes(
        settings,
        market,
        [utc(2026, 11, 16, 2, 16), utc(2026, 11, 16, 3, 13), utc(2026, 11, 18, 2, 16)],
    )
    frame, _ = ohlcv.panel_frame(settings, {"instruments": ["FPT"], "interval": "1d"})
    assert frame["datetime"].to_list() == [utc(2026, 11, 16, *minute)]
    assert frame.dtypes[0] == TIME


# ---- every writer's sidecar -------------------------------------------------------------------


def test_a_download_and_its_refresh_write_the_sidecar(settings: Settings) -> None:
    get(settings, "vn", live=True)
    first = valid(settings, "vn")
    assert first["kind"] == "venue" and first["unit"] == "VND"
    assert first["instruments"] == [
        {"name": "FPT", "source": "dnse", "market": "hose", "vendor_symbol": "FPT",
         "unit": "VND", "scale": 1.0}
    ]  # fmt: skip
    assert first["origin"]["live"] is True
    assert first["origin"]["request"] == {
        "start": "2024-03-01T00:00:00Z",
        "end": first["origin"]["request"]["end"],
        "symbols": ["FPT"],
    }
    downloads.run_download(
        settings, downloads.refresh_body(settings, "vn"), http=mock_http(vietnamese)
    )
    assert valid(settings, "vn")["created"] == first["created"]


@pytest.mark.parametrize(("scale", "unit"), [(None, "VND"), (1, "points")])
def test_a_futures_download_records_the_scale_and_the_unit(
    settings: Settings, scale: float | None, unit: str
) -> None:
    get(settings, "f", market="futures", symbols=["VN30F1M"], scale=scale)
    meta = valid(settings, "f")
    assert meta["unit"] == unit
    assert meta["instruments"][0]["scale"] == (scale or 100_000.0)


def test_a_download_with_legs_is_a_panel(settings: Settings) -> None:
    legs = [
        {"source": "dnse", "market": "index", "symbols": ["VN30"]},
        {"source": "dnse", "market": "futures", "symbols": ["VN30F1M"], "scale": 1},
    ]
    downloads.run_download(
        settings,
        {"legs": legs, "interval": "1d", "start": "2024-03-01", "end": "2024-03-31",
         "dataset_id": "basis"},
        http=mock_http(vietnamese),
    )  # fmt: skip
    meta = valid(settings, "basis")
    assert (meta["kind"], meta["source"], meta["market"]) == ("panel", None, None)
    assert meta["unit"] == "points"
    assert dataset_meta.read(settings.data_dir / "basis.parquet")["venues"] == [
        {"source": "dnse", "market": "futures"},
        {"source": "dnse", "market": "index"},
    ]
    info = data.dataset_info(settings, "basis")
    assert (info["source"], info["market"], info["refreshable"]) == ("composite", "multi", True)


def test_a_merge_download_never_adds_another_venue_under_a_name(settings: Settings) -> None:
    data.save_upload(settings, "mine", "mine.parquet", _parquet("FPT"), "dnse", "hnx")
    before = _bytes(settings, "mine")
    with pytest.raises(ConfigError, match="holds dnse/hnx bars"):
        get(settings, "mine", mode="merge")
    assert _bytes(settings, "mine") == before
    # bars of other names stay recorded beside the downloaded ones
    data.save_upload(settings, "own", "own.parquet", _parquet("OTHER"))
    get(settings, "own", mode="merge")
    meta = valid(settings, "own")
    assert meta["kind"] == "panel"
    assert [(i["name"], i["source"]) for i in meta["instruments"]] == [
        ("FPT", "dnse"),
        ("OTHER", None),
    ]


def test_a_live_feed_that_changes_the_file_rewrites_the_sidecar(settings: Settings) -> None:
    get(settings, "vn")
    old = valid(settings, "vn")
    frame = pl.DataFrame(
        {
            "datetime": [utc(2024, 3, 6, 7, 45)],
            "symbol": ["FPT"],
            **{k: [30.0] for k in ("open", "high", "low", "close", "volume")},
        },
        schema=downloads._SCHEMA,
    )
    assert downloads._append_to_dataset(settings, "vn", frame) == 1
    new = valid(settings, "vn")
    assert new["rows"] == old["rows"] + 1 and new["last"] == "2024-03-06T07:45:00Z"
    assert new["origin"] == old["origin"] and new["created"] == old["created"]


def test_a_sample_and_an_import_write_the_sidecar(settings: Settings) -> None:
    data.generate_sample(settings, "s", symbols=2, bars_per_symbol=50, seed=3)
    meta = valid(settings, "s")
    assert meta["kind"] == "sample" and meta["interval"] == "60m"
    assert meta["origin"] == {"type": "sample", "generator": data.SAMPLE_GENERATOR, "seed": 3}
    assert times(settings, "s")[0].tzinfo is not None
    assert pl.read_parquet(settings.data_dir / "s.parquet").dtypes[0] == TIME

    data.save_upload(settings, "i", "/somewhere/else/bars.csv", _csv("ABC"))
    meta = valid(settings, "i")
    assert (meta["kind"], meta["source"], meta["market"]) == ("import", None, None)
    assert meta["origin"] == {"type": "import", "file": "bars.csv"}

    data.save_upload(settings, "v", "bars.csv", _csv("ABC"), "alpaca", "us-stocks")
    meta = valid(settings, "v")
    assert (meta["source"], meta["market"]) == ("alpaca", "us-stocks")
    assert data.dataset_info(settings, "v")["venues"] == [
        {"source": "alpaca", "market": "us-stocks"}
    ]


@pytest.mark.parametrize(
    ("source", "market"), [("binance", None), (None, "spot-usdt"), ("Binance", "spot-usdt")]
)
def test_an_import_takes_a_whole_lowercase_venue_or_none(
    settings: Settings, source: str | None, market: str | None
) -> None:
    with pytest.raises(ConfigError):
        data.save_upload(settings, "x", "bars.csv", _csv("ABC"), source, market)
    assert list(settings.data_dir.iterdir()) == []


def test_deleting_a_dataset_deletes_its_sidecar(settings: Settings) -> None:
    data.generate_sample(settings, "s", bars_per_symbol=20)
    data.delete_dataset(settings, "s")
    assert not (settings.data_dir / "s.meta.json").exists()


def test_a_saved_selection_and_an_alpha_recipe_write_the_sidecar(settings: Settings) -> None:
    get(settings, "vn", market="futures", symbols=["VN30F1M"])
    ohlcv.materialize(settings, {"instruments": ["VN30F1M"], "interval": "1d"}, "view")
    meta = valid(settings, "view")
    assert meta["kind"] == "panel" and meta["origin"]["type"] == "panel"
    assert meta["instruments"] == [
        {"name": "VN30F1M", "source": "dnse", "market": "futures", "vendor_symbol": "VN30F1M",
         "unit": "VND", "scale": 100_000.0}
    ]  # fmt: skip

    recipe = {"instruments": ["VN30F1M"], "interval": "1d"}
    name = ohlcv.build_for_alpha(settings, "mine", recipe)
    built = valid(settings, name)
    assert built["origin"]["alpha"] == "mine" and built["origin"]["recipe_key"]
    stamp = (settings.data_dir / f"{name}.parquet").stat().st_mtime_ns
    assert ohlcv.build_for_alpha(settings, "mine", recipe) == name
    assert (settings.data_dir / f"{name}.parquet").stat().st_mtime_ns == stamp
    assert sidecar(settings, name) == built


def _csv(symbol: str) -> bytes:
    rows = ["datetime,symbol,open,high,low,close,volume"]
    rows += [f"2024-01-0{d}T00:00:00Z,{symbol},1,2,0.5,1.5,10" for d in (2, 3, 4)]
    return ("\n".join(rows) + "\n").encode()


def _bytes(settings: Settings, name: str) -> dict[str, bytes]:
    return {
        p.name: p.read_bytes()
        for p in settings.data_dir.iterdir()
        if p.is_file() and p.name.split(".")[0] == name
    }


def _writers(settings: Settings) -> dict[str, Callable[[], Any]]:
    return {
        "download": lambda: get(settings, "d", symbols=["FPT", "VNM"]),
        "merge": lambda: dataset_query.merge(settings, {"datasets": ["a", "b"], "save_as": "d"}),
        "panel": lambda: ohlcv.materialize(settings, {"instruments": ["FPT"]}, "d"),
        "sample": lambda: data.generate_sample(settings, "d", bars_per_symbol=30),
        "import": lambda: data.save_upload(settings, "d", "d.parquet", _parquet("NEW")),
    }


def _parquet(symbol: str) -> bytes:
    out = io.BytesIO()
    pl.read_csv(io.BytesIO(_csv(symbol))).write_parquet(out)
    return out.getvalue()


@pytest.mark.parametrize("writer", ["download", "merge", "panel", "sample", "import"])
@pytest.mark.parametrize("failing", ["parquet", "sidecar"])
def test_a_write_that_fails_leaves_the_old_file_and_sidecar_whole(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, writer: str, failing: str
) -> None:
    synthetic(settings, "a", ["ALPHA"])
    synthetic(settings, "b", ["BRAVO"])
    get(settings, "d")
    before = _bytes(settings, "d")

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError(28, "No space left on device")

    if failing == "sidecar":
        monkeypatch.setattr(dataset_meta, "encode", broken)
    elif writer == "import":
        monkeypatch.setattr(data, "_write_new", broken)
    else:
        monkeypatch.setattr(pl.DataFrame, "write_parquet", broken)
    with pytest.raises(OSError, match="No space"):
        _writers(settings)[writer]()
    assert _bytes(settings, "d") == before
    assert not [p.name for p in settings.data_dir.iterdir() if p.name.endswith(".tmp")]


def test_a_sidecar_with_a_byte_order_mark_and_crlf_reads(settings: Settings) -> None:
    get(settings, "vn")
    path = settings.data_dir / "vn.meta.json"
    meta = json.loads(path.read_text())
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(meta, indent=2).replace("\n", "\r\n").encode())
    assert dataset_meta.read(settings.data_dir / "vn.parquet")["market"] == "hose"
    assert downloads.read_meta(settings, "vn")["source"] == "dnse"  # type: ignore[index]


@pytest.mark.parametrize(
    "text",
    ["{", "[]", '{"schema": "vt.dataset.v9"}', '{"schema": "vt.dataset.v2"}', '{"id": "x"}'],
)
def test_a_sidecar_that_cannot_be_read_is_reported_not_taken_as_missing(
    settings: Settings, text: str
) -> None:
    get(settings, "vn")
    (settings.data_dir / "vn.meta.json").write_text(text)
    with pytest.raises(DataError, match=r"vn\.meta\.json"):
        dataset_meta.read(settings.data_dir / "vn.parquet")
    (item,) = data.list_datasets(settings)
    assert item["kind"] is None and item["venues"] == []
    assert "vn.meta.json" in item["problems"][0]


# ---- the venue rule of a union ----------------------------------------------------------------


def _venue(settings: Settings, name: str, source: str, symbol: str = "BTCUSDT") -> None:
    data.save_upload(settings, name, "x.csv", _csv(symbol), source, "spot-usdt")


def test_a_union_refuses_one_name_held_by_two_venues(settings: Settings) -> None:
    _venue(settings, "majors", "binance")
    _venue(settings, "other", "bybit")
    with pytest.raises(ConfigError) as refused:
        dataset_query.merge(settings, {"datasets": ["majors", "other"], "save_as": "both"})
    assert str(refused.value) == (
        "BTCUSDT is in binance spot-usdt (majors) and in bybit spot-usdt (other). "
        "Give each a name with rename_map."
    )
    assert not (settings.data_dir / "both.parquet").exists()
    saved = dataset_query.merge(
        settings,
        {"datasets": ["majors", "other"], "rename_map": {"other": "BYBIT_"}, "save_as": "both"},
    )
    assert saved["total"] == 6
    meta = valid(settings, "both")
    assert meta["kind"] == "panel"
    assert [(i["name"], i["source"], i["vendor_symbol"]) for i in meta["instruments"]] == [
        ("BTCUSDT", "binance", None),
        ("BYBIT_BTCUSDT", "bybit", None),
    ]


@pytest.mark.parametrize("other", ["unknown", "sample"])
def test_an_unknown_venue_and_a_sample_are_venues_of_their_own(
    settings: Settings, other: str
) -> None:
    _venue(settings, "majors", "binance")
    if other == "unknown":
        data.save_upload(settings, "other", "x.csv", _csv("BTCUSDT"))
    else:
        data.generate_sample(settings, "other", symbols=1, bars_per_symbol=20)
    with pytest.raises(ConfigError, match=r"BTCUSDT is in binance spot-usdt \(majors\)"):
        dataset_query.merge(settings, {"datasets": ["majors", "other"]})


def test_a_union_of_one_venue_dedupes(settings: Settings) -> None:
    _venue(settings, "a", "binance")
    _venue(settings, "b", "binance")
    out = dataset_query.merge(settings, {"datasets": ["a", "b"], "save_as": "ab"})
    assert out["total"] == 3 and out["conflicts"] == 3
    meta = valid(settings, "ab")
    assert [i["name"] for i in meta["instruments"]] == ["BTCUSDT"]
    assert dataset_meta.read(settings.data_dir / "ab.parquet")["venues"] == [
        {"source": "binance", "market": "spot-usdt"}
    ]
    assert pl.read_parquet(settings.data_dir / "ab.parquet").dtypes[0] == TIME


def test_a_join_keeps_both_venues_and_says_where_each_column_came_from(
    settings: Settings,
) -> None:
    _venue(settings, "a", "binance")
    _venue(settings, "b", "bybit")
    dataset_query.merge(settings, {"datasets": ["a", "b"], "mode": "join", "save_as": "j"})
    meta = valid(settings, "j")
    sources = {c["name"]: c["from"] for c in meta["columns"]}
    assert sources["datetime"] is None and sources["symbol"] is None
    assert sources["close"] == "a" and sources["close_b"] == "b"
    assert [i["source"] for i in meta["instruments"]] == ["binance", "bybit"]


# ---- the command line -------------------------------------------------------------------------


def _cli(settings: Settings, *args: str, stdin: str | None = None) -> dict[str, Any]:
    result = CliRunner().invoke(app, [*args, "--home", str(settings.home), "--json"], input=stdin)
    assert result.exit_code == 0, result.stdout + result.stderr
    return json.loads(result.stdout)["data"]


def test_data_import_list_and_show_name_the_venue(settings: Settings) -> None:
    _cli(
        settings,
        "data", "import", "-", "--id", "mine", "--filename", "mine.parquet", "--base64",
        "--source", "alpaca", "--market", "us-stocks",
        stdin=base64.b64encode(_parquet("AAPL")).decode(),
    )  # fmt: skip
    data.generate_sample(settings, "s", bars_per_symbol=20)
    listed = {d["id"]: d for d in _cli(settings, "data", "list")["items"]}
    assert listed["mine"]["kind"] == "import"
    assert listed["mine"]["venues"] == [{"source": "alpaca", "market": "us-stocks"}]
    assert (listed["s"]["kind"], listed["s"]["venues"]) == ("sample", [])
    shown = _cli(settings, "data", "show", "mine")
    assert shown["instruments"] == shown["recipe"]["instruments"]
    assert shown["recipe"] == sidecar(settings, "mine")
    text = CliRunner().invoke(app, ["data", "list", "--home", str(settings.home)]).stdout
    assert "alpaca us-stocks" in text and "Generated sample" in text


@pytest.mark.parametrize(
    ("source", "market"),
    [("alpaca", None), (None, "us"), ("Alpaca", "us"), ("alpaca", "us stocks"), ("alpaca\n", "us")],
)
def test_an_import_refuses_half_a_venue_or_a_bad_id(
    settings: Settings, source: str | None, market: str | None
) -> None:
    with pytest.raises(ConfigError):
        data.save_upload(settings, "mine", "mine.parquet", _parquet("AAPL"), source, market)
    assert list(settings.data_dir.glob("mine*")) == []


# ---- the migration ----------------------------------------------------------------------------


def _old_bars(path: Path, rows: list[tuple[datetime, str]]) -> None:
    """A file as an earlier version wrote it: microseconds, UTC."""
    n = len(rows)
    pl.DataFrame(
        {
            "datetime": [r[0] for r in rows],
            "symbol": [r[1] for r in rows],
            **{k: [float(i + 1) for i in range(n)] for k in PANEL[2:]},
        },
        schema_overrides={"datetime": pl.Datetime("us", "UTC")},
    ).write_parquet(path)


def _old_download(
    settings: Settings, name: str, source: str, market: str, symbol: str, **extra: Any
) -> None:
    meta = {
        "id": name,
        "source": source,
        "market": market,
        "interval": "1d",
        "symbols": [symbol],
        "scale": None,
        "created": "2024-04-01T00:00:00Z",
        "updated": "2024-04-02T00:00:00Z",
        "request": {
            "start": "2024-03-01T00:00:00+00:00",
            "end": "2024-03-31T00:00:00+00:00",
            "symbols": [symbol],
        },
        "skipped": [],
        "live": False,
        "engine": "0.8.0",
        **extra,
    }
    (settings.data_dir / f"{name}.meta.json").write_text(json.dumps(meta))


DAY1, DAY2 = utc(2024, 3, 4), utc(2024, 3, 5)
OLD, NEW = timedelta(hours=8), timedelta(hours=7, minutes=45)


def _old_store(settings: Settings) -> Path:
    folder = settings.data_dir / "store" / "1d"
    folder.mkdir(parents=True)
    rows = [
        ("dnse", "hose", "FPT"),
        ("vietnam", "futures", "VN30F1M"),
        ("dnse", "upcom", "BSR"),
        ("yahoo", "global", "AAPL"),
    ]
    n = len(rows)
    pl.DataFrame(
        {
            "datetime": [DAY1 + OLD] * n,
            "source": [r[0] for r in rows],
            "market": [r[1] for r in rows],
            "symbol": [r[2] for r in rows],
            "instrument": [r[2] for r in rows],
            **{k: [1.0] * n for k in PANEL[2:]},
            "scale": [1.0] * n,
        },
        schema_overrides={"datetime": TIME},
    ).sort(["datetime", "source", "market", "symbol"]).write_parquet(folder / "2024.parquet")
    return folder / "2024.parquet"


def _old_home(settings: Settings) -> None:
    folder = settings.data_dir
    for name, source, market, symbol in (
        ("hose", "dnse", "hose", "FPT"),
        ("upcom", "vietnam", "upcom", "BSR"),
        ("crypto", "binance", "spot-usdt", "BTCUSDT"),
    ):
        _old_bars(folder / f"{name}.parquet", [(DAY1 + OLD, symbol), (DAY2 + OLD, symbol)])
        _old_download(settings, name, source, market, symbol)
    _old_bars(folder / "legs.parquet", [(DAY1 + OLD, "FPT"), (DAY1 + OLD, "BTCUSDT")])
    legs = [
        {"source": s, "market": m, "interval": "1d", "scale": None, "symbols": [n],
         "symbol_map": {n: n}, "assigned_symbols": [n]}
        for s, m, n in (("dnse", "hose", "FPT"), ("binance", "spot-usdt", "BTCUSDT"))
    ]  # fmt: skip
    _old_download(settings, "legs", "composite", "multi", "FPT", legs=legs)
    _old_bars(folder / "plain.parquet", [(DAY1 + OLD, "FPT")])
    (folder / "typed.csv").write_bytes(_csv("ABC"))
    _old_bars(folder / "merged.parquet", [(DAY1 + OLD, "FPT")])
    (folder / "merged.meta.json").write_text(
        json.dumps(
            {"id": "merged", "merged_from": ["hose", "plain"], "mode": "union",
             "updated": "2024-04-02T10:00:00.5+00:00"}
        )
    )  # fmt: skip


def _snapshot(settings: Settings) -> dict[str, tuple[str, int]]:
    return {
        str(p.relative_to(settings.data_dir)): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            p.stat().st_mtime_ns,
        )
        for p in sorted(settings.data_dir.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def again() -> Callable[[Settings], None]:
    """Start the migration as a new process would."""

    def start(settings: Settings) -> None:
        data_migrate._DONE.discard(settings.data_dir)
        data_migrate.ensure(settings)

    return start


def test_the_migration_restamps_vietnamese_daily_bars_once(
    settings: Settings, again: Callable[[Settings], None]
) -> None:
    store = _old_store(settings)
    _old_home(settings)
    again(settings)

    assert times(settings, "hose") == [DAY1 + NEW, DAY2 + NEW]
    assert times(settings, "upcom") == [DAY1 + OLD, DAY2 + OLD]  # UPCOM closes at 15:00
    assert times(settings, "crypto") == [DAY1 + OLD, DAY2 + OLD]
    assert times(settings, "legs", "FPT") == [DAY1 + NEW]
    assert times(settings, "legs", "BTCUSDT") == [DAY1 + OLD]
    assert times(settings, "plain") == [DAY1 + OLD]  # nothing says where it is from
    rows = {
        (r["source"], r["market"]): r["datetime"]
        for r in pl.read_parquet(store).iter_rows(named=True)
    }
    assert rows == {
        ("dnse", "hose"): DAY1 + NEW,
        ("vietnam", "futures"): DAY1 + NEW,
        ("dnse", "upcom"): DAY1 + OLD,
        ("yahoo", "global"): DAY1 + OLD,
    }
    for name in ("hose", "upcom", "crypto", "legs", "plain", "merged"):
        valid(settings, name)
    assert sidecar(settings, "hose")["created"] == "2024-04-01T00:00:00Z"
    assert sidecar(settings, "legs")["kind"] == "panel"
    assert sidecar(settings, "plain")["kind"] == "import"
    assert sidecar(settings, "typed")["origin"] == {"type": "import", "file": "typed.csv"}
    merged = sidecar(settings, "merged")
    assert merged["origin"]["inputs"] == ["hose", "plain"]
    assert merged["updated"] == "2024-04-02T10:00:00Z"
    marker = json.loads((settings.data_dir / data_migrate.MARKER).read_text())
    assert marker["restamped"] == ["hose", "legs"] and marker["store"] == ["2024.parquet"]

    done = _snapshot(settings)
    again(settings)
    assert _snapshot(settings) == done
    (settings.data_dir / data_migrate.MARKER).unlink()
    again(settings)  # and without the marker no bar moves a second time
    after = _snapshot(settings)
    done.pop(data_migrate.MARKER)
    after.pop(data_migrate.MARKER)
    assert after == done


def test_a_bar_already_at_the_close_is_kept_over_the_old_one(
    settings: Settings, again: Callable[[Settings], None]
) -> None:
    _old_bars(settings.data_dir / "hose.parquet", [(DAY1 + NEW, "FPT"), (DAY1 + OLD, "FPT")])
    _old_download(settings, "hose", "dnse", "hose", "FPT")
    again(settings)
    frame = pl.read_parquet(settings.data_dir / "hose.parquet")
    assert frame.select("datetime", "close").rows() == [(DAY1 + NEW, 1.0)]


@pytest.mark.parametrize("stop_at", ["hose.parquet", "hose.meta.json", "legs.meta.json"])
def test_an_interrupted_migration_loses_nothing_and_runs_again(
    settings: Settings,
    again: Callable[[Settings], None],
    monkeypatch: pytest.MonkeyPatch,
    stop_at: str,
) -> None:
    _old_home(settings)
    real = os.replace

    class Killed(BaseException):
        pass

    def killed(source: Any, target: Any) -> None:
        if Path(target).name == stop_at:
            raise Killed
        real(source, target)

    monkeypatch.setattr(os, "replace", killed)
    with pytest.raises(Killed):
        again(settings)
    monkeypatch.setattr(os, "replace", real)
    assert not (settings.data_dir / data_migrate.MARKER).exists()
    for path in settings.data_dir.glob("*.parquet"):
        assert pl.read_parquet(path).height > 0  # whole, old or new
    again(settings)
    assert times(settings, "hose") == [DAY1 + NEW, DAY2 + NEW]
    assert times(settings, "legs", "FPT") == [DAY1 + NEW]
    for name in ("hose", "legs", "plain"):
        valid(settings, name)
    assert (settings.data_dir / data_migrate.MARKER).is_file()


def test_a_damaged_file_is_reported_and_left_as_it_was(
    settings: Settings,
    again: Callable[[Settings], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _old_home(settings)
    (settings.data_dir / "hose.meta.json").write_text('{"source": "dnse",')
    (settings.data_dir / "crypto.parquet").write_bytes(b"not parquet")
    (settings.data_dir / "upcom.meta.json").write_text('{"id": "upcom"}')
    broken = ("hose.parquet", "hose.meta.json", "crypto.parquet", "crypto.meta.json",
              "upcom.parquet", "upcom.meta.json")  # fmt: skip
    before = {n: (settings.data_dir / n).read_bytes() for n in broken}
    again(settings)
    assert {n: (settings.data_dir / n).read_bytes() for n in broken} == before
    for name in ("hose.parquet", "crypto.parquet", "upcom.parquet"):
        assert f"could not migrate {name}" in caplog.text
    assert times(settings, "legs", "FPT") == [DAY1 + NEW]  # the others are done
    assert not (settings.data_dir / data_migrate.MARKER).exists()
    # repaired, the next start finishes
    (settings.data_dir / "hose.meta.json").unlink()
    _old_download(settings, "hose", "dnse", "hose", "FPT")
    (settings.data_dir / "crypto.parquet").unlink()
    (settings.data_dir / "upcom.meta.json").unlink()
    again(settings)
    assert times(settings, "hose") == [DAY1 + NEW, DAY2 + NEW]
    assert (settings.data_dir / data_migrate.MARKER).is_file()


def test_the_first_read_of_an_old_home_runs_the_migration(settings: Settings) -> None:
    _old_home(settings)
    listed = {d["id"]: d for d in data.list_datasets(settings)}
    assert listed["hose"]["end"] == "2024-03-05T07:45:00Z"
    assert (listed["hose"]["kind"], listed["hose"]["refreshable"]) == ("venue", True)


def test_a_new_home_gets_only_the_marker(settings: Settings, again: Callable[..., None]) -> None:
    again(settings)
    assert [p.name for p in settings.data_dir.iterdir()] == [data_migrate.MARKER]
    data.generate_sample(settings, "first", symbols=1, bars_per_symbol=20)
    files = _snapshot(settings)
    again(settings)  # the next start has nothing to move and writes nothing
    assert _snapshot(settings) == files


def _old_panel(settings: Settings, name: str, clock: str | None) -> None:
    """A saved daily selection of a Vietnamese future and a coin, on a clock or not."""
    rows = [(DAY2 + OLD, "BTC"), (DAY2 + OLD, "FUT")] if clock else [
        (DAY2, "BTC"),
        (DAY2 + OLD, "FUT"),
    ]  # fmt: skip
    _old_bars(settings.data_dir / f"{name}.parquet", rows)
    if clock:
        path = settings.data_dir / f"{name}.parquet"
        pl.read_parquet(path).with_columns(
            pl.when(pl.col("symbol") == "BTC").then(8 * 3600.0).otherwise(0.0).alias("age_s")
        ).write_parquet(path)
    instruments = [
        {"instrument": i, "source": s, "market": m, "read_at": "1d"}
        for i, s, m in (("BTC", "binance", "spot-usdt"), ("FUT", "dnse", "futures"))
    ]
    selection = {"instruments": ["FUT", "BTC"], "interval": "1d"}
    if clock:
        selection["align_to"] = clock
    (settings.data_dir / f"{name}.meta.json").write_text(
        json.dumps(
            {"id": name, "ohlcv": selection, "instruments": instruments,
             "created": "2024-04-01T00:00:00Z", "updated": "2024-04-01T00:00:00Z",
             "recipe_key": "abc", "alpha": "mine"}
        )
    )  # fmt: skip


def test_the_migration_moves_saved_daily_selections(
    settings: Settings, again: Callable[[Settings], None]
) -> None:
    _old_panel(settings, "apart", None)
    _old_panel(settings, "clocked", "FUT")
    again(settings)
    assert times(settings, "apart", "FUT") == [DAY2 + NEW]
    assert times(settings, "apart", "BTC") == [DAY2]
    frame = pl.read_parquet(settings.data_dir / "clocked.parquet")
    assert frame["datetime"].to_list() == [DAY2 + NEW] * 2
    assert frame["age_s"].to_list() == [8 * 3600.0 - 900.0, 0.0]
    meta = valid(settings, "clocked")
    assert meta["origin"]["recipe_key"] == "abc" and meta["origin"]["alpha"] == "mine"


# -- load_data: the input rules of Spec 14 sections 2 and 3 ---------------------------------------

CRYPTO = {
    "market_id": "test_crypto", "currency": "USDT", "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
    "allow_short": False, "lot_size": 0.01, "taker_fee_bps": 10.0,
}  # fmt: skip
HANOI = {
    **CRYPTO, "market_id": "test_hanoi", "currency": "VND", "timezone": "Asia/Ho_Chi_Minh",
    "trading_sessions": ["09:00-11:30", "13:00-14:45"], "trading_days_per_year": 250,
}  # fmt: skip


def _hourly(symbol: str, hours: int, **extra: Any) -> pl.DataFrame:
    """``hours`` hourly bars of ``symbol`` from 2024-01-02 01:00 UTC; prices 100, 101, ..."""
    close = [100.0 + h for h in range(hours)]
    return pl.DataFrame(
        {
            "datetime": [utc(2024, 1, 2, 1) + timedelta(hours=h) for h in range(hours)],
            "symbol": [symbol] * hours,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": [10.0] * hours,
            **extra,
        }
    )


def _profile(fields: dict[str, Any]) -> Any:
    from vector_trading import _core

    return _core.MarketProfile(**fields)


def test_load_data_matches_names_without_case_and_ignores_adj_close(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from vector_trading import load_data

    path = tmp_path / "mine.csv"
    path.write_text(
        "Timestamp,Ticker,Open,HIGH,low,Close,Vol,Adj_Close\n"
        "2024-01-02T01:00:00Z,AAA,1,2,1,2,10,1.5\n"
        "2024-01-02T02:00:00Z,AAA,2,3,2,3,10,2.5\n"
    )
    with caplog.at_level("WARNING", logger="vector_trading.api"):
        df = load_data(path, validate=False)
    assert df.columns == ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    assert df.symbols == ["AAA"] and df["volume"].to_list() == [10.0, 10.0]
    assert "column 'Adj_Close' is ignored" in caplog.text
    for alias in ("date", "time", "ts", "TS"):
        path.write_text(f"{alias},code,open,high,low,close,vol\n2024-01-02T01:00:00Z,B,1,1,1,1,1\n")
        assert load_data(path, validate=False).symbols == ["B"], alias


def test_load_data_reads_times_without_a_zone_as_utc_with_a_notice(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from vector_trading import load_data

    path = tmp_path / "naive.parquet"
    frame = _hourly("AAA", 3)
    frame.with_columns(pl.col("datetime").dt.replace_time_zone(None)).write_parquet(path)
    with caplog.at_level("WARNING", logger="vector_trading.api"):
        df = load_data(path, validate=False)
    assert df.start == utc(2024, 1, 2, 1)
    assert "without a time zone; they are read as UTC" in caplog.text
    caplog.clear()
    frame.write_parquet(path)
    with caplog.at_level("WARNING", logger="vector_trading.api"):
        load_data(path, validate=False)
    assert "time zone" not in caplog.text


def test_load_data_stamps_dates_at_the_session_close_of_the_profile(tmp_path: Path) -> None:
    from vector_trading import load_data

    path = tmp_path / "daily.csv"
    path.write_text(
        "date,symbol,open,high,low,close,volume\n"
        "2024-01-02,FPT,1,1,1,1,1\n2024-01-03,FPT,1,1,1,1,1\n"
    )
    with pytest.raises(DataError, match=r"dates without a time of day\. Give a profile"):
        load_data(path)
    crypto = load_data(path, _profile(CRYPTO), validate=False)
    assert crypto.start == utc(2024, 1, 3) and crypto.end == utc(2024, 1, 4)
    hanoi = load_data(path, _profile(HANOI), validate=False)
    assert hanoi.start == utc(2024, 1, 2, 7, 45) and hanoi.end == utc(2024, 1, 3, 7, 45)
    days = tmp_path / "daily.parquet"
    pl.DataFrame(
        {
            "Date": [date(2024, 1, 2), date(2024, 1, 3)],
            "symbol": ["FPT", "FPT"],
            **{c: [1.0, 1.0] for c in ("open", "high", "low", "close", "volume")},
        }
    ).write_parquet(days)
    late = load_data(days, _profile(HANOI), start="2024-01-03", validate=False)
    assert late.start == utc(2024, 1, 3, 7, 45) and len(late) == 1


def test_load_data_reads_a_folder_of_parquet_files_and_its_fingerprint(tmp_path: Path) -> None:
    from vector_trading import load_data

    folder = tmp_path / "bars"
    folder.mkdir()
    for symbol in ("BBB", "AAA"):
        _hourly(symbol, 3).drop("symbol").write_parquet(folder / f"{symbol}.parquet")
    _hourly("ZZZ", 3).rename({"symbol": "ticker"}).write_parquet(folder / "more.parquet")
    df = load_data(folder, validate=False)
    assert sorted(df.symbols) == ["AAA", "BBB", "ZZZ"] and len(df) == 9

    first = data.fingerprint_file(folder)
    lines = "".join(
        f"{name}\0{data.fingerprint_file(folder / name)}\n"
        for name in ("AAA.parquet", "BBB.parquet", "more.parquet")
    )
    assert first == "vt1:" + hashlib.sha256(lines.encode()).hexdigest()
    (folder / "notes.csv").write_text("not read")
    (folder / "inner.parquet").mkdir()
    (folder / "CCC.parquet").symlink_to(folder / "AAA.parquet")
    assert data.fingerprint_file(folder) == first
    assert sorted(load_data(folder, validate=False).symbols) == ["AAA", "BBB", "ZZZ"]
    _hourly("AAA", 4).drop("symbol").write_parquet(folder / "AAA.parquet")
    assert data.fingerprint_file(folder) != first

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(DataError, match=r"has no \.parquet file"):
        load_data(empty)


def test_load_data_cuts_by_symbols_and_time_and_forces_the_interval(tmp_path: Path) -> None:
    from vector_trading import load_data

    path = tmp_path / "two.parquet"
    pl.concat([_hourly("AAA", 6), _hourly("BBB", 6)]).write_parquet(path)
    whole = load_data(path, validate=False)
    assert whole.interval == "60m" and len(whole) == 12
    cut = load_data(
        path,
        symbols=["BBB"],
        start="2024-01-02T02:00:00Z",
        end=datetime(2024, 1, 2, 4),  # noqa: DTZ001 - a datetime without a zone is UTC
        interval="4h",
        validate=False,
    )
    assert cut.symbols == ["BBB"] and cut.interval == "240m"
    assert (cut.start, cut.end) == (utc(2024, 1, 2, 2), utc(2024, 1, 2, 4))
    with pytest.raises(ConfigError, match="list of symbol names"):
        load_data(path, symbols="AAA")  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="start 'soon' is not an ISO date"):
        load_data(path, start="soon")
    with pytest.raises(ConfigError, match=r"\.parquet or \.csv file or a folder"):
        load_data(tmp_path / "two.txt")


def test_load_data_validates_unless_told_not_to(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from vector_trading import load_data

    # an error rule is part of what a panel is: refused either way
    path = tmp_path / "adjusted.parquet"
    _hourly("AAA", 3, adj_factor=[0.5, 0.5, 0.5]).write_parquet(path)
    for validate in (True, False):
        with pytest.raises(DataError, match=r"adj_factor other than 1\.0"):
            load_data(path, validate=validate)
    short = tmp_path / "short.parquet"
    _hourly("AAA", 3).write_parquet(short)
    with caplog.at_level("WARNING", logger="vector_trading.api"):
        load_data(short)
    assert "short_history" in caplog.text
    caplog.clear()
    with caplog.at_level("WARNING", logger="vector_trading.api"):
        load_data(short, validate=False)
    assert caplog.text == ""
