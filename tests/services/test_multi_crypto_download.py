"""Multi-leg crypto downloads, panel names and merge rename (CDATA-02, Spec 27).

Two venues with the same raw ticker: Binance (a mock transport, no network) and the offline
synthetic source both serve ``BTCUSDT``.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import polars as pl
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading import _core
from vector_trading.cli.commands.data import parse_renames, parse_symbol_map
from vector_trading.cli.main import app as cli_app
from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import dataset_query, downloads, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, Http
from vector_trading.services.sources.base import Bar, Quote, Source, StreamBar
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.synthetic import SyntheticSource

PANEL = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
DAY_MS = 86_400_000
#: Every mocked Binance daily bar closes here, so its prices are easy to recognise.
CLOSE = {"BTCUSDT": 50_000.0, "ETHUSDT": 3_000.0}


class Venue:
    """A mock Binance: daily klines and the 24-hour ticker; it remembers every request."""

    def __init__(self) -> None:
        self.calls: list[httpx.URL] = []
        #: symbol -> open time (ms) of its last bar (a venue that stopped trading it)
        self.until: dict[str, int] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url)
        params = request.url.params
        if request.url.path.endswith("/klines"):
            symbol = params["symbol"]
            start, end = int(params["startTime"]), int(params["endTime"])
            end = min(end, self.until.get(symbol, end))
            price = CLOSE.get(symbol)
            rows = []
            opened = -(-start // DAY_MS) * DAY_MS
            while price is not None and opened <= end and len(rows) < 1000:
                rows.append([opened, price, price + 10, price - 10, price, 5.0])
                opened += DAY_MS
            return httpx.Response(200, json=rows)
        if request.url.path.endswith("/ticker/24hr"):
            wanted = json.loads(params["symbols"])
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": s,
                        "lastPrice": str(CLOSE[s]),
                        "priceChangePercent": "1.5",
                        "quoteVolume": "10",
                    }
                    for s in wanted
                    if s in CLOSE
                ],
            )
        return httpx.Response(404, json={})

    def http(self, cancel: Any = None, log: Any = None) -> Http:
        return Http(httpx.MockTransport(self), cancel=cancel, log=log, sleep=lambda s: None)


@pytest.fixture
def venue() -> Venue:
    return Venue()


@pytest.fixture
def settings(tmp_path: pathlib.Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def leg(source: str, symbols: list[str], **over: Any) -> dict[str, Any]:
    market = "spot-usdt" if source == "binance" else "random-walk"
    return {"source": source, "market": market, "symbols": symbols, **over}


def two_venues(**over: Any) -> dict[str, Any]:
    return {
        "legs": [
            leg("binance", ["BTCUSDT"], symbol_map={"BTCUSDT": "BTC_BINANCE"}),
            leg("synthetic", ["BTCUSDT"], symbol_map={"BTCUSDT": "BTC_SYNTH"}),
        ],
        "interval": "1d",
        "start": "2024-01-01",
        "end": "2024-02-01",
        "dataset_id": "venues",
        **over,
    }


def one_source(source: str = "synthetic", symbols: Any = None, **over: Any) -> dict[str, Any]:
    return {
        **leg(source, ["BTCUSDT"] if symbols is None else symbols),
        "interval": "1d",
        "start": "2024-01-01",
        "end": "2024-02-01",
        "dataset_id": "one",
        **over,
    }


def read(settings: Settings, dataset_id: str) -> pl.DataFrame:
    return pl.read_parquet(settings.data_dir / f"{dataset_id}.parquet")


def meta_of(settings: Settings, dataset_id: str) -> dict[str, Any]:
    found = downloads.read_meta(settings, dataset_id)
    assert found is not None
    return found


def stored_series(settings: Settings) -> set[tuple[str, str, str]]:
    return {(s["source"], s["market"], s["symbol"]) for s in ohlcv.catalog(settings)["series"]}


def bytes_of(settings: Settings, dataset_id: str) -> tuple[bytes, str]:
    return (
        (settings.data_dir / f"{dataset_id}.parquet").read_bytes(),
        downloads.meta_path(settings, dataset_id).read_text(),
    )


# ---- download --------------------------------------------------------------------------------


def test_two_venues_with_one_raw_ticker_keep_their_own_bars(
    settings: Settings, venue: Venue
) -> None:
    progress: list[str] = []
    out = downloads.run_download(
        settings,
        two_venues(),
        progress=lambda percent, label, info: progress.append(info.get("symbol", "")),
        http=venue.http(),
    )
    assert out["symbols"] == ["BTC_BINANCE", "BTC_SYNTH"] and out["skipped"] == []
    frame = read(settings, "venues")
    assert frame.columns == PANEL
    counts = dict(frame.group_by("symbol").len().iter_rows())
    assert counts == {"BTC_BINANCE": 31, "BTC_SYNTH": 31}
    assert out["rows"] == out["downloaded_rows"] == 62
    assert set(frame.filter(pl.col("symbol") == "BTC_BINANCE")["close"]) == {50_000.0}
    assert 50_000.0 not in set(frame.filter(pl.col("symbol") == "BTC_SYNTH")["close"])
    assert {"BTC_BINANCE", "BTC_SYNTH"} <= set(progress)
    assert {u.params["symbol"] for u in venue.calls} == {"BTCUSDT"}  # vendors see the raw name
    data_service.to_panel(frame)  # the Rust validator accepts it
    assert stored_series(settings) == {
        ("binance", "spot-usdt", "BTC_BINANCE"),
        ("synthetic", "random-walk", "BTC_SYNTH"),
    }


def test_composite_sidecar_records_every_leg(settings: Settings, venue: Venue) -> None:
    downloads.run_download(settings, two_venues(), http=venue.http())
    meta = meta_of(settings, "venues")
    assert meta["source"] == "composite" and meta["market"] == "multi"
    assert meta["interval"] == "1d" and meta["scale"] is None
    assert meta["symbols"] == ["BTC_BINANCE", "BTC_SYNTH"] == meta["request"]["symbols"]
    assert meta["legs"] == [
        {
            "source": "binance",
            "market": "spot-usdt",
            "interval": "1d",
            "scale": None,
            "symbols": ["BTCUSDT"],
            "symbol_map": {"BTCUSDT": "BTC_BINANCE"},
            "assigned_symbols": ["BTC_BINANCE"],
        },
        {
            "source": "synthetic",
            "market": "random-walk",
            "interval": "1d",
            "scale": None,
            "symbols": ["BTCUSDT"],
            "symbol_map": {"BTCUSDT": "BTC_SYNTH"},
            "assigned_symbols": ["BTC_SYNTH"],
        },
    ]
    info = data_service.dataset_info(settings, "venues")
    assert (info["source"], info["market"], info["refreshable"]) == ("composite", "multi", True)


def test_each_leg_applies_its_own_scale(settings: Settings, venue: Venue) -> None:
    body = two_venues()
    body["legs"][0]["scale"] = 2.0
    downloads.run_download(settings, body, http=venue.http())
    frame = read(settings, "venues")
    binance = frame.filter(pl.col("symbol") == "BTC_BINANCE")
    assert set(binance["close"]) == {100_000.0} and set(binance["high"]) == {100_020.0}
    assert set(binance["volume"]) == {5.0}  # volume is not a price
    plain = one_source(dataset_id="plain")
    downloads.run_download(settings, plain)
    synth = frame.filter(pl.col("symbol") == "BTC_SYNTH")
    assert synth["close"].to_list() == read(settings, "plain")["close"].to_list()
    assert [x["scale"] for x in meta_of(settings, "venues")["legs"]] == [2.0, None]
    scales = {s["symbol"]: s["scale"] for s in ohlcv.catalog(settings)["series"]}
    assert scales["BTC_BINANCE"] == 2.0 and scales["BTC_SYNTH"] == 1.0


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            two_venues(legs=[leg("binance", ["BTCUSDT"]), leg("synthetic", ["BTCUSDT"])]),
            id="same-raw-ticker-unnamed",
        ),
        pytest.param(
            two_venues(
                legs=[
                    leg("binance", ["BTCUSDT"], symbol_map={"BTCUSDT": " btc "}),
                    leg("synthetic", ["BTCUSDT"], symbol_map={"BTCUSDT": "BTC"}),
                ]
            ),
            id="names-equal-after-trim-and-case",
        ),
        pytest.param(
            two_venues(
                legs=[
                    leg("binance", ["BTCUSDT"]),
                    leg("synthetic", ["ALPHA"], symbol_map={"ALPHA": "BTCUSDT"}),
                ]
            ),
            id="mapped-onto-an-unmapped-ticker",
        ),
        pytest.param(
            two_venues(
                legs=[
                    leg("binance", ["BTCUSDT"]),
                    {"source": "binance", "market": "perp-usdt", "symbols": ["BTCUSDT"]},
                ]
            ),
            id="spot-and-perp",
        ),
        pytest.param(
            one_source(symbols=["ALPHA", "BRAVO"], symbol_map={"ALPHA": "X", "BRAVO": "X"}),
            id="two-symbols-one-name",
        ),
        pytest.param(
            one_source(symbols=["ALPHA", "BRAVO"], symbol_template="ONLY_{source}"),
            id="template-without-symbol",
        ),
    ],
)
def test_a_name_collision_fails_before_any_request(
    settings: Settings, venue: Venue, body: dict[str, Any]
) -> None:
    with pytest.raises(ConfigError, match="would both be stored as symbol"):
        downloads.run_download(settings, body, http=venue.http())
    with pytest.raises(ConfigError, match="would both be stored as symbol"):
        downloads.check_names(settings, body)
    assert venue.calls == []
    assert list(settings.data_dir.glob("*.parquet")) == []


def test_the_same_feed_listed_twice_is_one_feed(settings: Settings, venue: Venue) -> None:
    twice = [leg("binance", ["BTCUSDT"]), leg("binance", ["BTCUSDT", "ETHUSDT"])]
    out = downloads.run_download(settings, two_venues(legs=twice), http=venue.http())
    assert out["symbols"] == ["BTCUSDT", "ETHUSDT"] and out["downloaded_rows"] == 62
    assert meta_of(settings, "venues")["source"] == "binance"  # one leg is left
    twice[1] = leg("binance", ["BTCUSDT"], scale=10.0)
    with pytest.raises(ConfigError, match="different scales"):
        downloads.run_download(settings, two_venues(legs=twice), http=venue.http())


@pytest.mark.parametrize("name", ["", "   ", "BTC BINANCE", "A,B", "../X", "_X", "X" * 65, "A:B"])
def test_unsafe_names_are_refused(settings: Settings, name: str) -> None:
    body = one_source(symbol_map={"BTCUSDT": name})
    with pytest.raises(ConfigError, match="not a valid name"):
        downloads.run_download(settings, body)


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"symbol_template": "{symbol}_{venue}"}, "unknown placeholder"),
        ({"symbol_template": ""}, "not a valid name"),
        ({"symbol_map": {"ETHUSDT": "E"}}, "does not download"),
        ({"symbol_map": {"btcusdt": "A", "BTCUSDT": "B"}}, "twice with different names"),
        ({"symbol_map": {"BTCUSDT": 7}}, "must be text"),
        ({"symbol_map": ["BTCUSDT"]}, "must be an object"),
        ({"symbols": "BTCUSDT"}, "list of symbol names"),
    ],
)
def test_bad_naming_requests_say_what_is_wrong(
    settings: Settings, over: dict[str, Any], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        downloads.run_download(settings, one_source(**over))


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"legs": []}, "at least one leg"),
        ({"legs": ["binance"]}, "must be an object"),
        ({"legs": [{"source": "binance", "symbols": ["BTCUSDT"]}]}, "needs market"),
        ({"legs": [leg("binance", ["BTCUSDT"], symbolmap={})]}, "unknown field"),
        ({"source": "binance"}, "cannot also set source"),
        ({"scale": 2.0}, "cannot also set scale"),
        ({"symbol_map": {"BTCUSDT": "X"}}, "cannot also set symbol_map"),
        ({"legs": [leg("synthetic", [" "])]}, "at least one symbol"),
        ({"legs": [leg("synthetic", ["ALPHA"], scale=-1)]}, "scale"),
    ],
)
def test_bad_leg_requests_say_what_is_wrong(
    settings: Settings, venue: Venue, over: dict[str, Any], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        downloads.run_download(settings, two_venues(**over), http=venue.http())


def test_the_symbol_limit_counts_all_legs(settings: Settings) -> None:
    legs = [
        leg("synthetic", [f"{prefix}{i}" for i in range(251)], symbol_template="{symbol}")
        for prefix in ("A", "B")
    ]
    with pytest.raises(ConfigError, match="at most 500 symbols"):
        downloads.run_download(settings, two_venues(legs=legs))


def test_a_vendor_symbol_keeps_characters_a_new_name_may_not_have() -> None:
    assert downloads.assigned_name("^GSPC", "^GSPC") == "^GSPC"
    assert downloads.assigned_name(" eurusd_x ", "EURUSD=X") == "EURUSD_X"
    with pytest.raises(ConfigError, match="not a valid name"):
        downloads.assigned_name("^SPX", "^GSPC")


def test_template_names_every_leg_and_a_map_entry_wins(settings: Settings, venue: Venue) -> None:
    body = two_venues(
        legs=[
            leg("binance", ["BTCUSDT", "ETHUSDT"], symbol_map={"ethusdt": "ETH_BN"}),
            leg("synthetic", ["BTCUSDT"], symbol_template="{symbol}.{market}"),
        ],
        symbol_template="{symbol}_{source}",
    )
    out = downloads.run_download(settings, body, http=venue.http())
    assert out["symbols"] == ["BTCUSDT.RANDOM-WALK", "BTCUSDT_BINANCE", "ETH_BN"]


def test_a_leg_with_no_data_is_skipped_by_its_name(settings: Settings, venue: Venue) -> None:
    body = two_venues()
    body["legs"].append(leg("binance", ["NOPEUSDT"], symbol_map={"NOPEUSDT": "NOPE_BN"}))
    log: list[str] = []
    out = downloads.run_download(settings, body, log=log.append, http=venue.http())
    assert out["skipped"] == ["NOPE_BN"]
    assert any("NOPE_BN (binance/spot-usdt NOPEUSDT): no data" in line for line in log)
    meta = meta_of(settings, "venues")
    assert meta["symbols"] == ["BTC_BINANCE", "BTC_SYNTH"] and len(meta["legs"]) == 2


def _yahoo_day(request: httpx.Request) -> httpx.Response:
    day = int(datetime(2024, 1, 2, 14, tzinfo=UTC).timestamp())
    quote = {"open": [10], "high": [11], "low": [9], "close": [10.5], "volume": [100]}
    node = {"meta": {"gmtoffset": 0}, "timestamp": [day], "indicators": {"quote": [quote]}}
    return httpx.Response(200, json={"chart": {"result": [node]}})


def test_each_leg_is_paced_by_its_own_source_on_one_shared_client(
    settings: Settings, venue: Venue, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.sources import http as http_module

    now = [1000.0]
    events: list[tuple[str, Any]] = []

    def sleep(seconds: float) -> None:
        events.append(("sleep", round(seconds, 6)))
        now[0] += seconds

    def handler(request: httpx.Request) -> httpx.Response:
        events.append(("request", request.url.host))
        return _yahoo_day(request) if "yahoo" in request.url.host else venue(request)

    monkeypatch.setattr(http_module, "time", type("Clock", (), {"monotonic": lambda: now[0]}))
    body = {
        **two_venues(),
        "legs": [
            leg("binance", ["BTCUSDT", "ETHUSDT"]),
            {"source": "yahoo", "market": "global", "symbols": ["AAPL", "MSFT"]},
        ],
    }
    downloads.run_download(settings, body, http=Http(httpx.MockTransport(handler), sleep=sleep))

    waits: dict[str, list[float]] = {"binance": [], "yahoo": []}
    pending = 0.0
    for kind, value in events:
        if kind == "sleep":
            pending += value
            continue
        waits["yahoo" if "yahoo" in value else "binance"].append(pending)
        pending = 0.0
    # the first request of each source waits for nothing, the next ones for that source's delay
    assert waits["binance"] == [0.0] + [0.12] * (len(waits["binance"]) - 1)
    assert len(waits["binance"]) >= 2
    assert waits["yahoo"] == [0.0, 0.4]


# ---- single source: legacy parity and aliasing -----------------------------------------------


def test_a_legacy_request_writes_the_same_sidecar_and_refresh(settings: Settings) -> None:
    downloads.run_download(settings, one_source(symbols=["bravo", "ALPHA"]))
    meta = meta_of(settings, "one")
    assert list(meta) == [
        "id", "source", "market", "interval", "symbols", "scale", "created", "updated",
        "request", "skipped", "live", "engine",
    ]  # fmt: skip
    assert meta["source"] == "synthetic" and meta["market"] == "random-walk"
    assert meta["symbols"] == ["ALPHA", "BRAVO"] and meta["scale"] is None
    assert meta["request"]["symbols"] == ["BRAVO", "ALPHA"] and meta["engine"] == _core.version()
    frame = read(settings, "one")
    assert frame.columns == PANEL and set(frame["symbol"]) == {"ALPHA", "BRAVO"}
    body = downloads.refresh_body(settings, "one")
    assert set(body) == {
        "source", "market", "interval", "symbols", "start", "end", "scale", "dataset_id",
        "mode", "live", "refresh",
    }  # fmt: skip
    assert body["symbols"] == ["ALPHA", "BRAVO"] and body["mode"] == "merge"


def test_a_renamed_single_source_stays_a_single_source_dataset(
    settings: Settings, venue: Venue
) -> None:
    body = one_source("binance", ["BTCUSDT"], symbol_template="{symbol}_{source}")
    downloads.run_download(settings, body, http=venue.http())
    meta = meta_of(settings, "one")
    assert (meta["source"], meta["market"]) == ("binance", "spot-usdt") and "legs" not in meta
    assert meta["symbols"] == ["BTCUSDT"]
    assert meta["symbol_map"] == {"BTCUSDT": "BTCUSDT_BINANCE"}
    assert stored_series(settings) == {("binance", "spot-usdt", "BTCUSDT_BINANCE")}
    again = downloads.refresh_body(settings, "one")
    assert again["symbol_map"] == meta["symbol_map"] and "symbol_template" not in again
    downloads.run_download(settings, again, http=venue.http())
    assert set(read(settings, "one")["symbol"]) == {"BTCUSDT_BINANCE"}
    assert meta_of(settings, "one")["symbol_map"] == meta["symbol_map"]
    rows = downloads.quotes(settings, "one", venue.http())
    assert [(r["symbol"], r["price"]) for r in rows] == [("BTCUSDT_BINANCE", 50_000.0)]


def test_one_leg_written_as_legs_is_a_single_source_dataset(
    settings: Settings, venue: Venue
) -> None:
    body = two_venues(legs=[leg("binance", ["BTCUSDT"])])
    downloads.run_download(settings, body, http=venue.http())
    meta = meta_of(settings, "venues")
    assert meta["source"] == "binance" and "legs" not in meta and "symbol_map" not in meta


# ---- merge mode ------------------------------------------------------------------------------


def test_merge_mode_refuses_another_venue_under_a_name_in_use(
    settings: Settings, venue: Venue
) -> None:
    downloads.run_download(settings, one_source("binance"), http=venue.http())
    before = bytes_of(settings, "one")
    venue.calls.clear()
    other = one_source("synthetic", mode="merge")
    for call in (
        lambda: downloads.run_download(settings, other, http=venue.http()),
        lambda: downloads.check_names(settings, other),
    ):
        with pytest.raises(ConfigError, match="binance/spot-usdt BTCUSDT"):
            call()
    assert bytes_of(settings, "one") == before and venue.calls == []
    # replacing the dataset is not a merge: nothing is overwritten by accident
    downloads.run_download(settings, one_source("synthetic"), http=venue.http())
    assert meta_of(settings, "one")["source"] == "synthetic"


def test_merge_mode_adds_a_leg_to_a_dataset(settings: Settings, venue: Venue) -> None:
    downloads.run_download(settings, one_source("binance"), http=venue.http())
    added = one_source("synthetic", mode="merge", symbol_map={"BTCUSDT": "BTC_SYNTH"})
    out = downloads.run_download(settings, added, http=venue.http())
    assert out["symbols"] == ["BTCUSDT", "BTC_SYNTH"] and out["rows"] == 62
    meta = meta_of(settings, "one")
    assert meta["source"] == "composite" and meta["symbols"] == ["BTCUSDT", "BTC_SYNTH"]
    assert [(x["source"], x["assigned_symbols"]) for x in meta["legs"]] == [
        ("binance", ["BTCUSDT"]),
        ("synthetic", ["BTC_SYNTH"]),
    ]
    assert stored_series(settings) == {
        ("binance", "spot-usdt", "BTCUSDT"),
        ("synthetic", "random-walk", "BTC_SYNTH"),
    }


def test_symbols_of_one_source_with_two_scales_are_two_legs(settings: Settings) -> None:
    downloads.run_download(settings, one_source(symbols=["ALPHA"]))
    downloads.run_download(settings, one_source(symbols=["BRAVO"], mode="merge", scale=10.0))
    meta = meta_of(settings, "one")
    assert meta["source"] == "composite"
    assert [(x["symbols"], x["scale"]) for x in meta["legs"]] == [
        (["ALPHA"], None),
        (["BRAVO"], 10.0),
    ]
    assert [x["scale"] for x in downloads.refresh_body(settings, "one")["legs"]] == [None, 10.0]


def test_a_composite_dataset_has_one_bar_size(settings: Settings, venue: Venue) -> None:
    downloads.run_download(settings, two_venues(), http=venue.http())
    before = bytes_of(settings, "venues")
    minute = one_source(symbols=["ALPHA"], dataset_id="venues", mode="merge", interval="1m")
    with pytest.raises(ConfigError, match="one bar size"):
        downloads.run_download(settings, minute, http=venue.http())
    assert bytes_of(settings, "venues") == before


# ---- refresh, quotes, live -------------------------------------------------------------------


def test_refresh_continues_every_leg_under_its_names(settings: Settings, venue: Venue) -> None:
    body = two_venues()
    body["legs"][0]["scale"] = 2.0
    downloads.run_download(settings, body, http=venue.http())
    again = downloads.refresh_body(settings, "venues")
    assert again["mode"] == "merge" and again["interval"] == "1d" and "source" not in again
    assert [(x["source"], x["symbols"], x["symbol_map"], x["scale"]) for x in again["legs"]] == [
        ("binance", ["BTCUSDT"], {"BTCUSDT": "BTC_BINANCE"}, 2.0),
        ("synthetic", ["BTCUSDT"], {"BTCUSDT": "BTC_SYNTH"}, None),
    ]
    out = downloads.run_download(settings, {**again, "end": "2024-02-10"}, http=venue.http())
    frame = read(settings, "venues")
    assert out["symbols"] == ["BTC_BINANCE", "BTC_SYNTH"]
    assert dict(frame.group_by("symbol").len().iter_rows()) == {
        "BTC_BINANCE": 40,
        "BTC_SYNTH": 40,
    }
    assert frame.height == frame.select("symbol", "datetime").n_unique()
    assert set(frame.filter(pl.col("symbol") == "BTC_BINANCE")["close"]) == {100_000.0}
    meta = meta_of(settings, "venues")
    assert meta["source"] == "composite" and [x["scale"] for x in meta["legs"]] == [2.0, None]


def test_a_leg_that_lags_is_refreshed_from_its_own_last_bar(
    settings: Settings, venue: Venue
) -> None:
    venue.until["BTCUSDT"] = int(datetime(2024, 1, 9, tzinfo=UTC).timestamp() * 1000)
    downloads.run_download(settings, two_venues(), http=venue.http())
    again = downloads.refresh_body(settings, "venues")
    assert [x["start"][:10] for x in again["legs"]] == ["2024-01-08", "2024-01-30"]
    assert again["start"] == again["legs"][0]["start"]
    venue.until.clear()
    downloads.run_download(settings, {**again, "end": "2024-02-01"}, http=venue.http())
    binance = read(settings, "venues").filter(pl.col("symbol") == "BTC_BINANCE")
    assert binance.height == 31, "no gap between the old bars and the new ones"


def test_quotes_of_a_composite_dataset_use_names_and_scales(
    settings: Settings, venue: Venue
) -> None:
    body = two_venues()
    body["legs"][0]["scale"] = 2.0
    downloads.run_download(settings, body, http=venue.http())
    rows = {r["symbol"]: r for r in downloads.quotes(settings, "venues", venue.http())}
    assert set(rows) == {"BTC_BINANCE", "BTC_SYNTH"}
    assert rows["BTC_BINANCE"]["price"] == 100_000.0
    assert rows["BTC_BINANCE"]["change_pct"] == 1.5 and rows["BTC_SYNTH"]["price"] > 0


def test_a_dataset_of_several_legs_is_polled_at_the_pace_of_its_slowest_source(
    settings: Settings, venue: Venue, monkeypatch: pytest.MonkeyPatch
) -> None:
    downloads.run_download(settings, two_venues(), http=venue.http())
    monkeypatch.setattr(BinanceSource, "poll_seconds", lambda self, interval: 20.0)
    monkeypatch.setattr(SyntheticSource, "poll_seconds", lambda self, interval: 90.0)
    slept: list[float] = []
    downloads.run_live(
        settings,
        "venues",
        _core.CancelToken(),
        lambda kind, payload: None,
        http=venue.http(),
        max_polls=2,
        sleep=slept.append,
    )
    assert sum(slept) == 90.0
    # one leg that only loads history keeps the whole dataset from a feed
    monkeypatch.setattr(BinanceSource, "modes", ("offline",))
    with pytest.raises(ConfigError, match="'binance', which only loads history"):
        downloads.check_live(settings, "venues")


def test_live_polls_every_leg_and_reports_panel_names(
    settings: Settings, venue: Venue, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    body = two_venues(
        start=(now - timedelta(days=20)).isoformat(), end=(now - timedelta(days=5)).isoformat()
    )
    downloads.run_download(settings, body, http=venue.http())
    old_rows = read(settings, "venues").height
    # a leg whose vendor can push is still polled: the other legs need polling anyway
    monkeypatch.setattr(SyntheticSource, "streams", True)
    events: list[tuple[str, dict[str, Any]]] = []
    out = downloads.run_live(
        settings,
        "venues",
        _core.CancelToken(),
        lambda kind, payload: events.append((kind, payload)),
        http=venue.http(),
        max_polls=1,
    )
    assert out["polls"] == 1 and out["new_bars"] == read(settings, "venues").height - old_rows > 0
    assert [kind for kind, _ in events] == ["bar", "quote"]
    names = {"BTC_BINANCE", "BTC_SYNTH"}
    assert {r["symbol"] for r in events[0][1]["bars"]} == names
    assert {r["symbol"] for r in events[1][1]["quotes"]} == names
    assert set(read(settings, "venues")["symbol"]) == names
    assert meta_of(settings, "venues")["source"] == "composite"


class Pushing(Source):
    """A vendor that pushes one closed bar, spelling its symbol as the vendor does."""

    id = "synthetic"
    streams = True
    markets = SyntheticSource.markets

    def stream(self, market: Any, symbols: list[str], interval: str, cancel: Any) -> Iterator[Any]:
        assert symbols == ["BTCUSDT"]  # the vendor's name, not the dataset's
        end = datetime(2024, 3, 1, tzinfo=UTC)
        yield [StreamBar("BtcUsdt", interval, Bar(end, 10.0, 12.0, 9.0, 11.0, 1.0))]


def test_a_pushed_feed_keeps_the_assigned_name(settings: Settings) -> None:
    downloads.run_download(settings, one_source(symbol_map={"BTCUSDT": "BTC_SYNTH"}, scale=3.0))
    events: list[tuple[str, dict[str, Any]]] = []
    downloads.run_stream(
        settings,
        "one",
        meta_of(settings, "one"),
        Pushing(),
        _core.CancelToken(),
        lambda kind, payload: events.append((kind, payload)),
        flush_every=0.0,
        quote_every=0.0,
        max_batches=1,
    )
    assert [r["symbol"] for k, p in events if k == "bar" for r in p["bars"]] == ["BTC_SYNTH"]
    quoted = [q for k, p in events if k == "quote" for q in p["quotes"]]
    assert [(q["symbol"], q["price"]) for q in quoted] == [("BTC_SYNTH", 33.0)]
    frame = read(settings, "one")
    assert set(frame["symbol"]) == {"BTC_SYNTH"} and frame["close"][-1] == 33.0
    assert stored_series(settings) == {("synthetic", "random-walk", "BTC_SYNTH")}


def test_sync_puts_each_leg_into_the_store_under_its_source(
    settings: Settings, venue: Venue
) -> None:
    downloads.run_download(settings, two_venues(), http=venue.http())
    assert ohlcv.remove(settings, {"sources": ["binance", "synthetic"]}) == 62
    out = downloads.sync_ohlcv(settings)
    assert out == {"datasets": ["venues"], "rows_added": 62, "skipped": []}
    assert stored_series(settings) == {
        ("binance", "spot-usdt", "BTC_BINANCE"),
        ("synthetic", "random-walk", "BTC_SYNTH"),
    }


def test_every_source_of_a_composite_dataset_must_be_known(
    settings: Settings, venue: Venue, monkeypatch: pytest.MonkeyPatch
) -> None:
    downloads.run_download(settings, two_venues(), http=venue.http())
    monkeypatch.delitem(SOURCES, "binance")
    with pytest.raises(ConfigError, match="'binance' is in the plugin 'equitysi/"):
        downloads.quotes(settings, "venues", venue.http())


# ---- case-sensitive symbols ------------------------------------------------------------------


class CaseSensitive(SyntheticSource):
    """A venue where case is part of a symbol (a pool address, ``kPEPE``). Its quotes come back
    upper-cased, as some vendor endpoints spell them."""

    id = "cased"

    def normalize_symbol(self, symbol: str) -> str:
        return symbol.strip()

    def quotes(self, market: Any, symbols: list[str]) -> list[Quote]:
        return [Quote(s.upper(), 2.0) for s in symbols]


@pytest.fixture
def cased(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SOURCES, "cased", CaseSensitive)


def cased_body(**over: Any) -> dict[str, Any]:
    return one_source(
        source="cased",
        symbols=[" kPEPE ", "solana:Czfq3xZZ"],
        symbol_map={"kPEPE": "PEPE_HL"},
        **over,
    )


@pytest.mark.usefixtures("cased")
def test_a_case_sensitive_source_keeps_its_spelling(settings: Settings) -> None:
    body = cased_body()
    downloads.check_names(settings, body)
    out = downloads.run_download(settings, body)
    assert out["symbols"] == ["PEPE_HL", "solana:Czfq3xZZ"] and out["skipped"] == []
    meta = meta_of(settings, "one")
    assert meta["symbols"] == ["kPEPE", "solana:Czfq3xZZ"]
    assert meta["symbol_map"] == {"kPEPE": "PEPE_HL", "solana:Czfq3xZZ": "solana:Czfq3xZZ"}
    again = downloads.refresh_body(settings, "one")
    out = downloads.run_download(settings, {**again, "end": "2024-02-05"})
    assert out["symbols"] == ["PEPE_HL", "solana:Czfq3xZZ"]
    assert [r["symbol"] for r in downloads.quotes(settings, "one")] == [
        "PEPE_HL",
        "solana:Czfq3xZZ",
    ]


@pytest.mark.usefixtures("cased")
def test_case_makes_two_symbols_only_where_the_source_says_so(settings: Settings) -> None:
    both = one_source("cased", ["abc", "ABC"])
    downloads.check_names(settings, both)
    assert downloads.run_download(settings, both)["symbols"] == ["ABC", "abc"]
    wrong = cased_body() | {"symbol_map": {"KPEPE": "X"}}
    with pytest.raises(ConfigError, match="does not download"):
        downloads.run_download(settings, wrong)
    # every other source reads symbols and map keys in any case
    plain = one_source(symbols=["btcusdt", "BTCUSDT"], symbol_map={"BtcUsdt": "B"})
    assert downloads.run_download(settings, plain)["symbols"] == ["B"]


# ---- merge rename ----------------------------------------------------------------------------


@pytest.fixture
def venues_apart(settings: Settings, venue: Venue) -> Settings:
    """Two single-venue datasets that both call their bars BTCUSDT (and one has ETHUSDT)."""
    downloads.run_download(
        settings, one_source("binance", ["BTCUSDT", "ETHUSDT"], dataset_id="bn"), http=venue.http()
    )
    downloads.run_download(settings, one_source("synthetic", dataset_id="syn"))
    return settings


def test_merge_without_rename_refuses_two_venues(venues_apart: Settings) -> None:
    with pytest.raises(ConfigError, match="rename_map"):
        dataset_query.merge(venues_apart, {"datasets": ["bn", "syn"], "save_as": "legacy"})
    assert not (venues_apart.data_dir / "legacy.parquet").exists()


@pytest.mark.parametrize(
    ("rename_map", "symbols"),
    [
        (
            {"bn": {"BTCUSDT": "btc_binance"}, "syn": {"BTCUSDT": "BTC_SYNTH"}},
            ["BTC_BINANCE", "BTC_SYNTH", "ETHUSDT"],
        ),
        ({"syn": "SYN_"}, ["BTCUSDT", "ETHUSDT", "SYN_BTCUSDT"]),
        ({"bn": "BN_", "syn": "SYN_"}, ["BN_BTCUSDT", "BN_ETHUSDT", "SYN_BTCUSDT"]),
    ],
)
def test_merge_rename_keeps_both_venues(
    venues_apart: Settings, rename_map: dict[str, Any], symbols: list[str]
) -> None:
    out = dataset_query.merge(
        venues_apart,
        {"datasets": ["bn", "syn"], "rename_map": rename_map, "save_as": "both"},
    )
    assert out["conflicts"] == 0 and out["total"] == 93
    assert out["summary"]["symbols"] == symbols
    frame = read(venues_apart, "both")
    assert frame.columns == PANEL
    data_service.to_panel(frame)
    meta = meta_of(venues_apart, "both")
    assert meta["merged_from"] == ["bn", "syn"] and set(meta["rename_map"]) == set(rename_map)
    # the inputs are not changed
    assert set(read(venues_apart, "syn")["symbol"]) == {"BTCUSDT"}


def test_merge_rename_can_swap_names_and_select_by_the_old_ones(venues_apart: Settings) -> None:
    out = dataset_query.merge(
        venues_apart,
        {
            "datasets": ["bn", "syn"],
            "symbols": ["BTCUSDT"],
            "rename_map": {"syn": {"BTCUSDT": "BTC_SYNTH"}},
        },
    )
    assert out["summary"]["symbols"] == ["BTCUSDT", "BTC_SYNTH"]
    swapped = dataset_query.merge(
        venues_apart,
        {
            "datasets": ["bn", "syn"],
            "rename_map": {
                "bn": {"BTCUSDT": "ETHUSDT", "ETHUSDT": "BTCUSDT"},
                "syn": {"BTCUSDT": "BTC_SYNTH"},
            },
        },
    )
    assert swapped["summary"]["symbols"] == ["BTCUSDT", "BTC_SYNTH", "ETHUSDT"]


@pytest.mark.parametrize(
    "rename_map",
    [
        pytest.param({"bn": {"BTCUSDT": "X"}, "syn": {"BTCUSDT": "X"}}, id="two-datasets"),
        pytest.param({"bn": {"BTCUSDT": "X", "ETHUSDT": "X"}}, id="one-dataset"),
        pytest.param({"bn": {"ETHUSDT": "BTCUSDT"}}, id="onto-an-unrenamed-symbol"),
        pytest.param({"bn": "V_", "syn": "V_"}, id="same-prefix"),
        pytest.param({"syn": {"BTCUSDT": "BTCUSDT"}}, id="declared-distinct-but-kept"),
    ],
)
def test_merge_rename_collisions_fail_and_save_nothing(
    venues_apart: Settings, rename_map: dict[str, Any]
) -> None:
    body = {"datasets": ["bn", "syn"], "rename_map": rename_map, "save_as": "bad"}
    with pytest.raises(ConfigError, match="would all be merged as symbol"):
        dataset_query.merge(venues_apart, body)
    assert not (venues_apart.data_dir / "bad.parquet").exists()


@pytest.mark.parametrize(
    ("rename_map", "message"),
    [
        ({"other": "X_"}, "not being merged"),
        ({"bn": {"DOGEUSDT": "D"}}, "has no symbol DOGEUSDT"),
        ({"bn": {"BTCUSDT": "bad name"}}, "not a valid name"),
        ({"bn": "bad prefix "}, "not a valid name"),
        ({"bn": {}}, "non-empty"),
        ({"bn": ""}, "non-empty"),
        (["bn"], "must be an object"),
    ],
)
def test_bad_rename_maps_say_what_is_wrong(
    venues_apart: Settings, rename_map: Any, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        dataset_query.merge(venues_apart, {"datasets": ["bn", "syn"], "rename_map": rename_map})


def test_a_join_renames_before_it_joins(venues_apart: Settings) -> None:
    out = dataset_query.merge(
        venues_apart,
        {
            "datasets": ["bn", "syn"],
            "mode": "join",
            "rename_map": {"syn": {"BTCUSDT": "BTC_SYNTH"}},
        },
    )
    assert out["total"] == 93  # no key is shared any more, so the outer join stacks them
    assert "close_syn" in out["columns"]


# ---- HTTP API --------------------------------------------------------------------------------


@pytest.fixture
def api(settings: Settings, venue: Venue) -> Iterator[TestClient]:
    registry.clear()
    application = create_app(
        settings, web_dist=settings.data_dir / "no_ui", http_factory=venue.http
    )
    with TestClient(application) as client:
        yield client
    registry.clear()


def wait_job(client: TestClient, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def post_download(client: TestClient, body: dict[str, Any]) -> httpx.Response:
    return client.post("/api/v1/downloads", json={"live": False, **body})


def test_api_downloads_refreshes_and_quotes_a_composite_dataset(api: TestClient) -> None:
    started = post_download(api, two_venues())
    assert started.status_code == 202, started.text
    assert wait_job(api, started.json()["job_id"])["state"] == "succeeded"
    meta = api.get("/api/v1/datasets/venues/meta").json()
    assert meta["source"] == "composite" and len(meta["legs"]) == 2
    refreshed = api.post("/api/v1/datasets/venues/refresh")
    assert refreshed.status_code == 202
    job = wait_job(api, refreshed.json()["job_id"])
    assert job["state"] == "succeeded", job
    assert job["result"]["symbols"] == ["BTC_BINANCE", "BTC_SYNTH"]
    quotes = api.get("/api/v1/datasets/venues/quotes").json()
    assert sorted(q["symbol"] for q in quotes) == ["BTC_BINANCE", "BTC_SYNTH"]


def test_api_accepts_the_legacy_payload_and_single_source_names(api: TestClient) -> None:
    for body in (one_source(), one_source(dataset_id="named", symbol_template="{symbol}_X")):
        started = post_download(api, body)
        assert started.status_code == 202, started.text
        assert wait_job(api, started.json()["job_id"])["state"] == "succeeded"
    assert api.get("/api/v1/datasets/one/meta").json()["symbols"] == ["BTCUSDT"]
    named = api.get("/api/v1/datasets/named/meta").json()
    assert named["symbol_map"] == {"BTCUSDT": "BTCUSDT_X"}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            two_venues(legs=[leg("binance", ["BTCUSDT"]), leg("synthetic", ["BTCUSDT"])]),
            "would both be stored",
        ),
        (one_source(symbol_map={"BTCUSDT": "no good"}), "not a valid name"),
        ({"dataset_id": "x"}, "give source, market and symbols, or legs"),
        (two_venues(source="binance"), "cannot also set source"),
        (two_venues(legs=[leg("binance", ["BTCUSDT"], typo=1)]), "legs.0.typo"),
        (two_venues(legs=[]), "legs"),
    ],
)
def test_api_refuses_bad_requests_at_once(
    api: TestClient, body: dict[str, Any], message: str
) -> None:
    response = post_download(api, body)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert message in " ".join([error["message"], *error["problems"]])
    assert api.get("/api/v1/jobs").json() == []


def test_api_merge_takes_a_rename_map(api: TestClient) -> None:
    for body in (one_source("binance", dataset_id="bn"), one_source(dataset_id="syn")):
        assert wait_job(api, post_download(api, body).json()["job_id"])["state"] == "succeeded"
    merged = api.post(
        "/api/v1/datasets/merge",
        json={"datasets": ["bn", "syn"], "rename_map": {"syn": "SYN_"}, "save_as": "both"},
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["saved"]["symbols"] == ["BTCUSDT", "SYN_BTCUSDT"]
    clash = api.post(
        "/api/v1/datasets/merge",
        json={"datasets": ["bn", "syn"], "rename_map": {"bn": "A_", "syn": "A_"}},
    )
    assert clash.status_code == 422 and "A_BTCUSDT" in clash.json()["error"]["message"]


# ---- CLI -------------------------------------------------------------------------------------


def pbt(settings: Settings, *args: str, stdin: str | None = None) -> tuple[int, dict[str, Any]]:
    home = str(settings.data_dir.parent)
    result = CliRunner().invoke(cli_app, [*args, "--json", "--home", home], input=stdin)
    assert result.stdout, result.output
    return result.exit_code, json.loads(result.stdout)


DATES = ("--start", "2024-01-01", "--end", "2024-02-01")


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issue 456). Its standard output and error stay this
# process's pipes.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


def local_pbt(settings: Settings, *args: str) -> tuple[int, dict[str, Any]]:
    """``pbt``, but typed by a person on a real terminal."""
    home = str(settings.data_dir.parent)
    vth = str(pathlib.Path(sys.executable).parent / "vth")
    environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    done = subprocess.run(
        [sys.executable, "-c", TERMINAL, vth, *args, "--json", "--home", home],
        capture_output=True,
        text=True,
        env=environ,
        stdin=subprocess.DEVNULL,
        timeout=600,
    )
    assert done.stdout, done.stdout + done.stderr
    return done.returncode, json.loads(done.stdout)


def test_cli_downloads_legs_then_refreshes_quotes_and_goes_live(
    settings: Settings, tmp_path: pathlib.Path
) -> None:
    legs = [
        leg("synthetic", ["ALPHA"], symbol_map={"ALPHA": "A_ONE"}),
        leg("synthetic", ["BRAVO"], scale=10.0),
    ]
    spec = tmp_path / "legs.json"
    spec.write_text(json.dumps(legs))
    for source_of_legs in (json.dumps(legs), f"@{spec}"):
        code, out = local_pbt(
            settings, "data", "download", "--id", "mix", "--legs", source_of_legs, *DATES
        )
        assert code == 0, out
        assert out["data"]["symbols"] == ["A_ONE", "BRAVO"]
    assert meta_of(settings, "mix")["source"] == "composite"
    code, out = local_pbt(settings, "data", "refresh", "mix")
    assert code == 0 and out["data"]["symbols"] == ["A_ONE", "BRAVO"], out
    code, out = local_pbt(settings, "data", "quotes", "mix")
    assert code == 0 and sorted(r["symbol"] for r in out["data"]["items"]) == ["A_ONE", "BRAVO"]
    code, out = local_pbt(settings, "data", "live", "mix", "--max-polls", "1")
    assert code == 0 and out["data"]["polls"] == 1, out
    assert set(read(settings, "mix")["symbol"]) == {"A_ONE", "BRAVO"}


def test_cli_reads_legs_from_stdin_with_a_default_template(settings: Settings) -> None:
    legs = json.dumps([leg("synthetic", ["ALPHA"])])
    code, out = pbt(
        settings, "data", "download", "--id", "p", "--legs", "-",
        "--symbol-template", "{symbol}_{source}", *DATES, stdin=legs,
    )  # fmt: skip
    assert code == 0 and out["data"]["symbols"] == ["ALPHA_SYNTHETIC"], out


def test_cli_names_one_source_with_repeated_flags(settings: Settings) -> None:
    code, out = pbt(
        settings, "data", "download", "--id", "named", "-s", "synthetic", "-m", "random-walk",
        "--symbols", "ALPHA,BRAVO,CHARLIE", "--symbol-map", "alpha=A", "--symbol-map",
        "BRAVO=B", "--symbol-template", "{symbol}_SYN", *DATES,
    )  # fmt: skip
    assert code == 0, out
    assert out["data"]["symbols"] == ["A", "B", "CHARLIE_SYN"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((), "--source, --market and --symbols, or --legs"),
        (("-s", "synthetic", "--symbols", "ALPHA"), "--source, --market and --symbols"),
        (("--legs", "not json"), "--legs is not valid JSON"),
        (("--legs", "[]"), "at least one leg"),
        (("--legs", '[{"source":"synthetic"}]'), "needs market, symbols"),
        (("--legs", "[{}]", "-s", "synthetic"), "cannot also set source"),
        (
            ("-s", "synthetic", "-m", "random-walk", "--symbols", "ALPHA,BRAVO",
             "--symbol-map", "ALPHA=X,BRAVO=X"),
            "would both be stored",
        ),
    ],
)  # fmt: skip
def test_cli_download_errors_are_config_errors(
    settings: Settings, args: tuple[str, ...], message: str
) -> None:
    code, out = pbt(settings, "data", "download", "--id", "x", *args)
    assert code == 1 and out["error"]["code"] == "CONFIG_ERROR", out
    assert message in out["error"]["message"]


def test_cli_merge_renames(settings: Settings) -> None:
    for name in ("a", "b"):
        downloads.run_download(settings, one_source(dataset_id=name, symbols=["ALPHA", "BRAVO"]))
    code, out = pbt(
        settings, "data", "merge", "a", "b", "--rename", "a:ALPHA=A_ONE,BRAVO=B_ONE",
        "--rename", "b:B_", "--save-as", "ab",
    )  # fmt: skip
    assert code == 0, out
    assert out["data"]["saved"]["symbols"] == ["A_ONE", "B_ALPHA", "B_BRAVO", "B_ONE"]
    code, out = pbt(settings, "data", "merge", "a", "b", "--rename", "a:X_", "--rename", "b:X_")
    assert code == 1 and "X_ALPHA" in out["error"]["message"]


def test_flag_parsers() -> None:
    assert parse_symbol_map(None) == {}
    assert parse_symbol_map(["eurusd=x=EURUSD", "A=B, C=D"]) == {
        "eurusd=x": "EURUSD",  # the source decides about case
        "A": "B",
        "C": "D",
    }
    assert parse_renames(None) is None
    assert parse_renames(["a:P_", "b:X=Y", "b:EURUSD=X=EUR"]) == {
        "a": "P_",
        "b": {"X": "Y", "EURUSD=X": "EUR"},
    }
    for bad in (["BTC"], ["=X"], ["BTC="], ["A=B", "A=C"]):
        with pytest.raises(ConfigError, match="--symbol-map"):
            parse_symbol_map(bad)
    for bad in (["a"], [":P_"], ["a:"], ["a:P_", "a:Q_"], ["a:X=Y", "a:X=Z"], ["a:P_", "a:X=Y"]):
        with pytest.raises(ConfigError, match="--rename"):
            parse_renames(bad)
    with pytest.raises(ConfigError, match="OLD=NEW"):
        parse_renames(["a:X=Y,Z"])
