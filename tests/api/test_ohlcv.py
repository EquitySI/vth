"""The OHLCV store: one frame for every market, selections, aligned panels, the routes and the
example cross-market alphas (Spec 27 section 6). No network."""

from __future__ import annotations

import random
import shutil
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import accumulate
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from fastapi.testclient import TestClient
from test_sources import binance_handler, mock_http

from vector_trading.errors import ConfigError, DataError
from vector_trading.host import evaluate, get_alpha, registry
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import downloads, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source
from vector_trading.services.sources.base import Bar, Source, StreamBar
from vector_trading.services.sources.synthetic import SyntheticSource

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


@pytest.fixture
def api(tmp_path: Path) -> Iterator[TestClient]:
    registry.clear()
    app = create_app(load_settings({"VT_HOME": str(tmp_path)}), web_dist=tmp_path / "none")
    with TestClient(app) as client:
        yield client
    registry.clear()


def bars(symbol: str, ends: list[datetime], seed: int = 1, start: float = 100.0) -> pl.DataFrame:
    """A random walk with valid OHLCV rows, one per bar end."""
    rng = random.Random(seed)  # noqa: S311 - test data, not security
    close = list(
        accumulate((rng.gauss(0.0004, 0.01) for _ in ends), lambda p, r: p * (1 + r), initial=start)
    )[1:]
    open_ = [start, *close[:-1]]
    return pl.DataFrame(
        {
            "datetime": ends,
            "symbol": [symbol] * len(ends),
            "open": open_,
            "high": [max(o, c) * 1.004 for o, c in zip(open_, close, strict=True)],
            "low": [min(o, c) * 0.996 for o, c in zip(open_, close, strict=True)],
            "close": close,
            "volume": [1000.0 + i for i in range(len(ends))],
        },
        schema={"datetime": pl.Datetime("us", "UTC"), "symbol": pl.String, "open": pl.Float64,
                "high": pl.Float64, "low": pl.Float64, "close": pl.Float64, "volume": pl.Float64},
    )  # fmt: skip


def days(first: str, count: int, hour: int, weekdays_only: bool = False) -> list[datetime]:
    day = datetime.fromisoformat(first).replace(hour=hour, tzinfo=UTC)
    out = []
    while len(out) < count:
        if not weekdays_only or day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def put(
    settings: Settings, frame: pl.DataFrame, market: str, source: str, suffix: str = ""
) -> None:
    ohlcv.ingest(settings, frame, source=source, market=market, interval="1d", suffix=suffix)


@pytest.fixture
def mixed(settings: Settings) -> Settings:
    """A futures contract that closes 08:00 UTC on weekdays and Bitcoin (spot and perpetual) that
    closes 00:00 UTC every day: the two never share a timestamp."""
    clock = days("2024-01-01", 60, 8, weekdays_only=True)
    every = days("2024-01-01", 90, 0)
    put(settings, bars("FUT", clock, 1), "futures", "vietnam")
    put(settings, bars("IDX", clock, 2), "index", "vietnam")
    put(settings, bars("BTCUSDT", every, 3, 40000.0), "spot-usdt", "binance")
    put(settings, bars("BTCUSDT", every, 4, 40000.0), "perp-usdt", "binance", ".PERP")
    return settings


# ---- the store -------------------------------------------------------------------------------


def test_ingest_is_an_upsert_and_one_frame_holds_every_market(mixed: Settings) -> None:
    catalog = ohlcv.catalog(mixed)
    assert catalog["rows"] == 2 * 60 + 2 * 90
    assert {s["instrument"] for s in catalog["series"]} == {
        "FUT", "IDX", "BTCUSDT", "BTCUSDT.PERP"
    }  # fmt: skip
    assert {m["value"] for m in catalog["markets"]} == {
        "futures",
        "index",
        "spot-usdt",
        "perp-usdt",
    }
    again = bars("FUT", days("2024-01-01", 60, 8, weekdays_only=True), 1)
    assert ohlcv.ingest(
        mixed, again, source="vietnam", market="futures", interval="1d"
    ) == 0  # nothing new: the file is not rewritten  # fmt: skip
    assert ohlcv.catalog(mixed)["rows"] == catalog["rows"]
    more = bars("FUT", days("2024-03-25", 5, 8, weekdays_only=True), 9)
    ohlcv.ingest(mixed, more, source="vietnam", market="futures", interval="1d")
    assert ohlcv.catalog(mixed)["rows"] == catalog["rows"] + 5


def test_selection_by_symbol_market_instrument_and_any_column(mixed: Settings) -> None:
    def rows(**sel: Any) -> list[str]:
        out = ohlcv.query(mixed, sel, columns=["instrument"], limit=500)["rows"]
        return sorted({r[0] for r in out})

    assert rows(symbols=["BTCUSDT"]) == ["BTCUSDT", "BTCUSDT.PERP"]  # one symbol, two markets
    assert rows(symbols=["BTCUSDT"], markets=["perp-usdt"]) == ["BTCUSDT.PERP"]
    assert rows(instruments=["BTCUSDT"]) == ["BTCUSDT"]  # exact: spot only
    assert rows(sources=["vietnam"]) == ["FUT", "IDX"]
    assert rows(filters=[{"column": "close", "op": "gt", "value": 10000}]) == [
        "BTCUSDT", "BTCUSDT.PERP"
    ]  # fmt: skip
    cut = ohlcv.query(
        mixed, {"instruments": ["BTCUSDT"], "start": "2024-02-01", "end": "2024-02-10"}
    )
    assert cut["total"] == 10
    with pytest.raises(ConfigError, match="does not exist"):
        ohlcv.query(mixed, {"filters": [{"column": "nope", "op": "eq", "value": 1}]})


def test_remove_refuses_an_empty_selection(mixed: Settings) -> None:
    with pytest.raises(ConfigError, match="refusing to delete everything"):
        ohlcv.remove(mixed, {})
    assert ohlcv.remove(mixed, {"markets": ["index"]}) == 60
    assert "IDX" not in {s["instrument"] for s in ohlcv.catalog(mixed)["series"]}


def test_bars_for_a_chart_are_thinned_with_correct_ohlc(mixed: Settings) -> None:
    thin = ohlcv.bars(mixed, "BTCUSDT.PERP", "1d", max_points=10)
    assert 10 <= len(thin["close"]) <= 12
    raw = ohlcv.select(mixed, {"instruments": ["BTCUSDT.PERP"], "interval": "1d"}).collect()
    assert max(thin["high"]) == raw["high"].max() and min(thin["low"]) == raw["low"].min()
    assert sum(thin["volume"]) == pytest.approx(raw["volume"].sum())
    with pytest.raises(DataError, match="no bars"):
        ohlcv.bars(mixed, "NOPE", "1d")


# ---- panels ----------------------------------------------------------------------------------


def test_aligned_panel_stamps_the_latest_closed_bar_and_never_a_later_one(mixed: Settings) -> None:
    frame, info = ohlcv.panel_frame(
        mixed, {"instruments": ["FUT", "BTCUSDT", "IDX"], "interval": "1d", "align_to": "FUT"}
    )
    assert [i["instrument"] for i in info if i["clock"]] == ["FUT"]
    clock = frame.filter(pl.col("symbol") == "FUT")
    assert clock.height == 60 and clock["age_s"].to_list() == [0.0] * 60
    btc = frame.filter(pl.col("symbol") == "BTCUSDT")
    # every clock bar end (08:00) gets the BTC bar that closed at 00:00 the same day: 8 hours old
    assert btc.height == 60 and set(btc["age_s"].to_list()) == {8 * 3600.0}
    raw = ohlcv.select(mixed, {"instruments": ["BTCUSDT"], "interval": "1d"}).collect()
    joined = btc.join(
        raw.select(pl.col("datetime").alias("bar_end"), "close"),
        left_on=pl.col("datetime").dt.truncate("1d"),
        right_on="bar_end",
    )
    assert joined.height == 60 and (joined["close"] == joined["close_right"]).all()
    assert (frame["datetime"].dt.hour() == 8).all()  # every row sits on the clock's grid


def test_panel_tolerance_drops_stale_bars_and_clock_must_be_selected(mixed: Settings) -> None:
    stale = bars("OLD", days("2024-01-01", 5, 8, weekdays_only=True), 5)
    put(mixed, stale, "index", "vietnam")
    frame, _ = ohlcv.panel_frame(
        mixed, {"instruments": ["FUT", "OLD"], "interval": "1d", "align_to": "FUT"}
    )
    old = frame.filter(pl.col("symbol") == "OLD")
    assert old.height <= 10 and old["age_s"].max() <= 5 * 86400  # not carried forward for months
    far, _ = ohlcv.panel_frame(
        mixed,
        {"instruments": ["FUT", "OLD"], "interval": "1d", "align_to": "FUT", "tolerance_hours": 1},
    )
    assert far.filter(pl.col("symbol") == "OLD").height == 5  # only its own bar ends match
    with pytest.raises(ConfigError, match="not in the selection"):
        ohlcv.panel_frame(mixed, {"instruments": ["FUT"], "interval": "1d", "align_to": "NOPE"})


def test_panel_refuses_ambiguous_selections(mixed: Settings) -> None:
    put(mixed, bars("BTCUSDT", days("2024-01-01", 5, 0), 7), "spot-usdt", "other")
    with pytest.raises(ConfigError, match="exists in several markets"):
        ohlcv.panel_frame(mixed, {"instruments": ["BTCUSDT"], "interval": "1d"})
    ok, _ = ohlcv.panel_frame(
        mixed, {"instruments": ["BTCUSDT"], "sources": ["binance"], "interval": "1d"}
    )
    assert ok.height == 90
    ohlcv.ingest(
        mixed, bars("FUT", days("2024-01-01", 3, 8), 1), source="vietnam", market="futures",
        interval="1m",
    )  # fmt: skip
    with pytest.raises(ConfigError, match="several bar sizes"):
        ohlcv.panel_frame(mixed, {"instruments": ["FUT"]})
    with pytest.raises(DataError, match="matches no bars"):
        ohlcv.panel_frame(mixed, {"instruments": ["NONE"], "interval": "1d"})


def test_materialized_panel_is_a_dataset_a_backtest_can_read(mixed: Settings) -> None:
    saved = ohlcv.materialize(
        mixed,
        {"instruments": ["FUT", "BTCUSDT", "BTCUSDT.PERP"], "interval": "1d", "align_to": "FUT"},
        "view_a",
    )
    assert saved["total"] == 3 * 60 and saved["saved"]["id"] == "view_a"
    panel = data_service.load_panel(mixed, "view_a")
    assert panel.symbols == ["BTCUSDT", "BTCUSDT.PERP", "FUT"] and "age_s" in panel.columns
    info = data_service.dataset_info(mixed, "view_a")
    assert info["source"] == "ohlcv store" and info["refreshable"] is False
    meta = downloads.read_meta(mixed, "view_a")
    assert meta and meta["ohlcv"]["align_to"] == "FUT" and "source" not in meta
    with pytest.raises(ConfigError, match="not downloaded from a source"):
        downloads.refresh_body(mixed, "view_a")  # a clear error, not a KeyError
    with pytest.raises(ConfigError, match="invalid"):
        ohlcv.materialize(mixed, {"interval": "1d"}, "bad id!")


# ---- downloads feed the store ----------------------------------------------------------------


def test_binance_perp_is_its_own_market_with_its_own_endpoint_and_suffix(
    settings: Settings,
) -> None:
    urls: list[str] = []
    inner = binance_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(request.url.host)
        return inner(request)

    def run(market: str, dataset: str) -> None:
        downloads.run_download(
            settings,
            {"source": "binance", "market": market, "symbols": ["BTCUSDT"], "interval": "1d",
             "start": (datetime.now(UTC) - timedelta(days=12)).date().isoformat(),
             "dataset_id": dataset},
            http=Http(httpx.MockTransport(handler), sleep=lambda s: None),
        )  # fmt: skip

    run("spot-usdt", "spot")
    run("perp-usdt", "perp")
    assert set(urls) == {"data-api.binance.vision", "fapi.binance.com"}
    assert pl.read_parquet(settings.data_dir / "perp.parquet")["symbol"].unique().to_list() == [
        "BTCUSDT"  # the dataset file keeps the vendor's symbol
    ]
    by_market = {
        (s["market"], s["instrument"]) for s in ohlcv.catalog(settings)["series"]
    }  # the store names it apart
    assert by_market == {("spot-usdt", "BTCUSDT"), ("perp-usdt", "BTCUSDT.PERP")}
    both = ohlcv.query(settings, {"symbols": ["BTCUSDT"]}, columns=["market"], limit=500)
    assert {r[0] for r in both["rows"]} == {"spot-usdt", "perp-usdt"}
    assert get_source("binance", mock_http(binance_handler())).market("perp-usdt").suffix == ".PERP"


def test_sync_puts_older_datasets_into_the_store(settings: Settings) -> None:
    downloads.run_download(
        settings,
        {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"], "interval": "1d",
         "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "syn"},
    )  # fmt: skip
    shutil.rmtree(settings.data_dir / "store")
    assert ohlcv.catalog(settings)["rows"] == 0
    out = downloads.sync_ohlcv(settings)
    assert out["datasets"] == ["syn"] and ohlcv.catalog(settings)["rows"] == out["rows_added"] > 0


class _Pushed(Source):
    """A vendor that pushes the given batches of 1d bars."""

    id = "synthetic"
    streams = True
    markets = SyntheticSource.markets

    def __init__(self, batches: list[list[StreamBar]]) -> None:
        super().__init__()
        self.batches = batches

    def stream(self, market: Any, symbols: list[str], interval: str, cancel: Any) -> Any:
        yield from self.batches


def test_the_live_feed_writes_through_append_bars_and_never_before_the_first_bar(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading import _core
    from vector_trading.extensions import contracts

    downloads.run_download(
        settings,
        {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"], "interval": "1d",
         "start": "2024-01-10", "end": "2024-02-01", "dataset_id": "feed"},
    )  # fmt: skip
    target = settings.data_dir / "feed.parquet"
    before = data_service._read(target)
    first, last = before["datetime"].min(), before["datetime"].max()
    assert isinstance(first, datetime) and isinstance(last, datetime)

    def push(end: datetime, close: float) -> StreamBar:
        return StreamBar("ALPHA", "1d", Bar(end, close, close + 1, close - 1, close, 7.0))

    early, closed = push(first - timedelta(days=3), 50.0), push(last + timedelta(days=1), 60.0)
    forming = push(last + timedelta(days=2), 70.0)
    written: list[str] = []
    real = contracts.append_bars

    def spy(dataset_id: str, updates: Any, **options: Any) -> int:
        written.append(dataset_id)
        return real(dataset_id, updates, **options)

    monkeypatch.setattr(contracts, "append_bars", spy)
    events: list[tuple[str, dict[str, Any]]] = []
    out = downloads.run_stream(
        settings, "feed", downloads.read_meta(settings, "feed") or {},
        _Pushed([[early, closed, forming]]), _core.CancelToken(),
        lambda kind, payload: events.append((kind, payload)), flush_every=0.0,
        quote_every=60.0, clock=lambda: last + timedelta(days=1, hours=1), max_batches=1,
    )  # fmt: skip

    assert written == ["feed"]
    after = data_service._read(target)
    assert after.height == before.height + 1 and out["new_bars"] == 1
    assert after["datetime"].min() == first  # the early update did not extend it backwards
    assert after.filter(pl.col("datetime") == closed.bar.end)["close"].to_list() == [60.0]
    assert forming.bar.end not in after["datetime"].to_list()
    store = ohlcv.select(settings, {"instruments": ["ALPHA"], "interval": "1d"}).collect()
    assert closed.bar.end in store["datetime"].to_list()
    assert forming.bar.end not in store["datetime"].to_list()


# ---- routes ----------------------------------------------------------------------------------


def test_routes_catalog_query_bars_panel_delete(api: TestClient, tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)})
    put(settings, bars("FUT", days("2024-01-01", 30, 8, True), 1), "futures", "vietnam")
    put(
        settings,
        bars("BTCUSDT", days("2024-01-01", 40, 0), 3, 40000.0),
        "perp-usdt",
        "binance",
        ".PERP",
    )
    catalog = api.get("/api/v1/ohlcv/catalog").json()
    assert catalog["rows"] == 30 + 40 and [m["value"] for m in catalog["markets"]] == [
        "futures", "perp-usdt"
    ]  # fmt: skip
    q = api.post(
        "/api/v1/ohlcv/query",
        json={"markets": ["perp-usdt"], "columns": ["instrument", "close"], "limit": 3,
              "sort": "datetime", "descending": True},
    ).json()  # fmt: skip
    assert q["total"] == 40 and q["rows"][0][0] == "BTCUSDT.PERP"
    assert api.post("/api/v1/ohlcv/query", json={"interval": "1d", "filters": [
        {"column": "nope", "op": "eq", "value": 1}]}).status_code == 422  # fmt: skip
    b = api.get("/api/v1/ohlcv/bars", params={"instrument": "FUT", "interval": "1d"}).json()
    assert len(b["close"]) == 30
    body = {"instruments": ["FUT", "BTCUSDT.PERP"], "interval": "1d", "align_to": "FUT"}
    preview = api.post("/api/v1/ohlcv/panel", json=body).json()
    assert preview["saved"] is None and preview["total"] == 60 and "age_s" in preview["columns"]
    saved = api.post("/api/v1/ohlcv/panel", json={**body, "save_as": "xm"}).json()
    assert saved["saved"]["id"] == "xm" and saved["saved"]["source"] == "ohlcv store"
    assert "xm" in [d["id"] for d in api.get("/api/v1/datasets").json()]
    assert api.post("/api/v1/datasets/xm/refresh").status_code == 422
    assert api.post("/api/v1/ohlcv/delete", json={}).status_code == 422
    assert api.post("/api/v1/ohlcv/delete", json={"markets": ["futures"]}).json() == {"removed": 30}
    assert api.post("/api/v1/ohlcv/sync").json()["datasets"] == []


# ---- the example alphas ----------------------------------------------------------------------

MEMBERS = "ACB,BID,BSR,CTG,FPT,GAS,GVR,HDB,HPG,LPB,MBB,MCH,MSN,MWG,SAB,SHB,SSB,SSI,STB,TCB,TCX,VCB,VHM,VIB,VIC,VJC,VNM,VPB,VPL,VRE"


def test_example_alphas_register_and_trade_only_their_target(settings: Settings) -> None:
    registry.clear()
    assert registry.discover_alphas(REPO / "alphas") == {}
    clock = days("2023-01-02", 400, 8, weekdays_only=True)
    every = days("2022-12-01", 640, 0)
    for i, sym in enumerate(["VN30F1M", "VN30", *MEMBERS.split(",")]):
        put(settings, bars(sym, clock, i + 1, 1500.0), "hose" if i > 1 else "index", "vietnam")
    for i, sym in enumerate(["BTCUSDT", "ETHUSDT"]):
        put(settings, bars(sym, every, 50 + i, 30000.0), "spot-usdt", "binance")
        put(settings, bars(sym, every, 60 + i, 30000.0), "perp-usdt", "binance", ".PERP")
    vn = ohlcv.materialize(
        settings,
        {"instruments": ["VN30F1M", "VN30", "BTCUSDT", *MEMBERS.split(",")], "interval": "1d",
         "align_to": "VN30F1M"},
        "vn",
    )  # fmt: skip
    assert vn["total"] > 400 * 30
    panel = data_service.load_panel(settings, "vn")
    for name in (
        "vn30f_trend_vol", "vn30f_basis_reversion", "vn30f_breadth_regime", "vn30f_btc_risk_on"
    ):  # fmt: skip
        weights = evaluate(get_alpha(name), panel, None)
        sym, value = panel["symbol"].to_list(), weights.to_list()
        assert len(value) == len(sym)
        others = [v for s, v in zip(sym, value, strict=True) if s != "VN30F1M"]
        assert all(v == 0.0 for v in others), name  # nothing but the target is traded
        mine = [v for s, v in zip(sym, value, strict=True) if s == "VN30F1M" and v is not None]
        assert any(v != 0.0 for v in mine), name  # and it does take positions
    ohlcv.materialize(
        settings,
        {"instruments": ["BTCUSDT.PERP", "BTCUSDT", "ETHUSDT.PERP"], "interval": "1d",
         "align_to": "BTCUSDT.PERP"},
        "btc",
    )  # fmt: skip
    btc = data_service.load_panel(settings, "btc")
    weights = evaluate(get_alpha("btc_perp_basis_trend"), btc, None).to_list()
    sym = btc["symbol"].to_list()
    assert all(v == 0.0 for s, v in zip(sym, weights, strict=True) if s != "BTCUSDT.PERP")
    assert {v for s, v in zip(sym, weights, strict=True) if s == "BTCUSDT.PERP"} >= {1.0, -1.0}
    ohlcv.materialize(
        settings,
        {"instruments": ["BTCUSDT.PERP", "ETHUSDT.PERP"], "interval": "1d"},
        "ls",
    )  # fmt: skip
    ls = evaluate(get_alpha("crypto_perp_momentum_ls"), data_service.load_panel(settings, "ls"), {
        "top_pct": 0.5, "bottom_pct": 0.5})  # fmt: skip
    assert {v for v in ls.to_list() if v is not None} <= {-1.0, 0.0, 1.0}
    registry.clear()


def test_web_dist_environment_variable_serves_the_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>ui</title>")
    monkeypatch.setenv("WEB_DIST", str(dist))
    with TestClient(create_app(load_settings({"VT_HOME": str(tmp_path)}))) as client:
        assert (
            "<title>ui</title>" in client.get("/ohlcv").text
        )  # a client-side route falls back to the page
