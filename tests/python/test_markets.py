"""The broker markets, their dataset ids and their symbol lists (Spec 27 sections 15.1 to 15.3).

Every source answer is recorded and served by ``httpx.MockTransport``: nothing opens a socket.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import markets, symbol_lists
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, Http, get_source
from vector_trading.services.sources.base import USER_AGENT
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource


@pytest.fixture(autouse=True)
def no_vendor_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(BinanceSource, "_info", {})
    monkeypatch.setattr(DnseSource, "_cache", {})


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


class Vendor:
    """A recorded vendor: the answer by path, and every request that was made."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers[request.url.path]
        if callable(answer):
            answer = answer(request)
        return httpx.Response(200, json=answer)

    def http(self) -> Http:
        return Http(httpx.MockTransport(self), sleep=lambda seconds: None)

    def calls(self) -> list[str]:
        return [f"{r.url.host}{r.url.path}" for r in self.requests]


def _binance(count: int = 130) -> Vendor:
    """``count`` tradable USDT pairs with rising traded value, and pairs that must not rank."""

    def pair(symbol: str, **changes: Any) -> dict[str, Any]:
        base = symbol.removesuffix("USDT")
        row = {"symbol": symbol, "status": "TRADING", "quoteAsset": "USDT", "baseAsset": base}
        return {**row, **changes}

    names = [f"C{number:03d}USDT" for number in range(count)]
    listed = [pair(name) for name in names]
    listed += [
        pair("HALTUSDT", status="BREAK"),
        pair("NOSPOTUSDT", isSpotTradingAllowed=False),
        pair("BTCEUR", quoteAsset="EUR"),
        pair("BAD/PATHUSDT"),
        pair(names[0]),  # listed twice
    ]
    values = [{"symbol": name, "quoteVolume": str(1000 + i)} for i, name in enumerate(names)]
    values += [{"symbol": s, "quoteVolume": "1e12"} for s in ("HALTUSDT", "BAD/PATHUSDT")]
    values += [{"symbol": "UNLISTEDUSDT", "quoteVolume": "1e12"}]
    return Vendor({"/api/v3/exchangeInfo": {"symbols": listed}, "/api/v3/ticker/24hr": values})


def _dnse() -> Vendor:
    baskets = {
        "VN100": ["FPT", "ACB", "VNM"],
        "HOSE": ["ACB", "FPT", "VNM", "HPG"],
        "HNX": ["SHS"],
        "UPCOM": ["BSR"],
    }
    return Vendor({"/chart-api/symbols": lambda r: {"symbols": baskets[r.url.params["type"]]}})


# -- the markets ---------------------------------------------------------------------------------


def test_the_eight_markets_and_their_source_markets() -> None:
    assert [(m.id, m.broker, m.type, m.source_markets) for m in markets.MARKETS] == [
        ("binance_spot", "binance", "spot", ("spot-usdt",)),
        ("binance_perp", "binance", "perpetual", ("perp-usdt",)),
        ("bybit_spot", "bybit", "spot", ("spot-usdt",)),
        ("bybit_perp", "bybit", "perpetual", ("perp-usdt",)),
        ("okx_spot", "okx", "spot", ("spot-usdt",)),
        ("okx_perp", "okx", "perpetual", ("perp-usdt",)),
        ("dnse_stock", "dnse", "stock", ("hose", "hnx", "upcom")),
        ("dnse_futures", "dnse", "futures", ("futures",)),
    ]
    stock = markets.get("dnse_stock")
    assert (stock.broker_name, stock.currency, stock.timezone, stock.source_market) == (
        "DNSE",
        "VND",
        "Asia/Ho_Chi_Minh",
        None,
    )
    spot = markets.get("okx_spot")
    assert (spot.currency, spot.timezone, spot.source_market) == ("USDT", "UTC", "spot-usdt")
    for market in markets.MARKETS:
        known = {m.id: m for m in SOURCES[market.broker].markets}
        assert {known[m].currency for m in market.source_markets} == {market.currency}
        assert {known[m].timezone for m in market.source_markets} == {market.timezone}


@pytest.mark.parametrize("market", [m.id for m in markets.MARKETS])
@pytest.mark.parametrize("bar", ["1m", "1d"])
def test_a_dataset_id_is_made_and_read_back(market: str, bar: str) -> None:
    name = markets.dataset_id(market, bar)
    assert name == f"{market}_{bar}" and data_service.ID_RE.match(name)
    assert markets.parse_dataset_id(name) == (market, bar)


@pytest.mark.parametrize(
    "name",
    [
        "binance:spot-usdt:1d",
        "binance_spot:1d",
        "binance_spot_5m",
        "binance_spot",
        "kraken_spot_1d",
        "sample_panel",
        "",
    ],
)
def test_any_other_text_is_not_a_market_dataset(name: str) -> None:
    assert markets.of_dataset(name) is None
    with pytest.raises(ConfigError, match="not a market dataset id"):
        markets.parse_dataset_id(name)


def test_an_unknown_market_lists_the_eight() -> None:
    with pytest.raises(ConfigError) as refused:
        markets.get("binance:spot")
    assert all(m.id in str(refused.value) for m in markets.MARKETS)
    with pytest.raises(ConfigError):
        markets.dataset_id("binance_spot", "60m")


# -- the default list ----------------------------------------------------------------------------


def test_the_default_is_the_top_100_tradable_pairs_by_traded_value(settings: Settings) -> None:
    vendor = _binance()
    found = symbol_lists.get(settings, "binance_spot", vendor.http())
    names = [e["symbol"] for e in found["symbols"]]
    assert names == [f"C{number:03d}USDT" for number in range(129, 29, -1)]
    assert found["default_count"] == 100 and found["added"] == found["removed"] == []
    assert found["changed"] is None
    assert found["symbols"][0] == {
        "symbol": "C129USDT",
        "name": "C129/USDT",
        "category": None,
        "rank": 1,
        "value_per_day": 1129.0,
        "source_market": "spot-usdt",
    }
    assert vendor.calls() == [
        "data-api.binance.vision/api/v3/exchangeInfo",
        "data-api.binance.vision/api/v3/ticker/24hr",
    ]
    assert {r.headers["User-Agent"] for r in vendor.requests} == {USER_AGENT}
    assert all(r.method == "GET" and not r.url.query for r in vendor.requests)

    stored = json.loads((settings.data_dir / "markets" / "binance_spot.json").read_text())
    assert stored["schema"] == "vt.data.market.v1" and stored["default"] == names
    # a market with a list is never ranked again
    assert symbol_lists.get(settings, "binance_spot", vendor.http())["symbols"] == found["symbols"]
    assert len(vendor.requests) == 2


def test_missing_and_bad_values_rank_after_every_value(settings: Settings) -> None:
    listed = [
        {"symbol": f"{s}USDT", "status": "TRADING", "quoteAsset": "USDT", "baseAsset": s}
        for s in ("NONE", "NAN", "INF", "NEG", "TEXT", "BOOL", "ZERO", "ONE", "TWICE")
    ]
    values: list[Any] = [
        {"symbol": "NANUSDT", "quoteVolume": "NaN"},
        {"symbol": "INFUSDT", "quoteVolume": "inf"},
        {"symbol": "NEGUSDT", "quoteVolume": "-5"},
        {"symbol": "TEXTUSDT", "quoteVolume": "much"},
        {"symbol": "BOOLUSDT", "quoteVolume": True},
        {"symbol": "ZEROUSDT", "quoteVolume": "0"},
        {"symbol": "ONEUSDT", "quoteVolume": 1},
        {"symbol": "TWICEUSDT", "quoteVolume": "7"},
        "not a row",
    ]
    vendor = Vendor({"/api/v3/exchangeInfo": {"symbols": listed}, "/api/v3/ticker/24hr": values})
    found = symbol_lists.get(settings, "binance_spot", vendor.http())["symbols"]
    assert [(e["symbol"], e["value_per_day"]) for e in found] == [
        ("TWICEUSDT", 7.0),
        ("ONEUSDT", 1.0),
        ("ZEROUSDT", 0.0),
        ("BOOLUSDT", None),
        ("INFUSDT", None),
        ("NANUSDT", None),
        ("NEGUSDT", None),
        ("NONEUSDT", None),
        ("TEXTUSDT", None),
    ]


@pytest.mark.parametrize("tickers", [[], [{"symbol": "AUSDT"}]])
def test_a_ranking_without_any_value_saves_nothing(settings: Settings, tickers: list[Any]) -> None:
    listed = [{"symbol": "AUSDT", "status": "TRADING", "quoteAsset": "USDT"}]
    vendor = Vendor({"/api/v3/exchangeInfo": {"symbols": listed}, "/api/v3/ticker/24hr": tickers})
    with pytest.raises(DataError, match="nothing to rank"):
        symbol_lists.get(settings, "binance_spot", vendor.http())
    assert not (settings.data_dir / "markets" / "binance_spot.json").exists()


def test_bybit_ranks_by_turnover(settings: Settings) -> None:
    rows = [
        {"symbol": "AAAUSDT", "status": "Trading", "quoteCoin": "USDT", "baseCoin": "AAA"},
        {"symbol": "BBBUSDT", "status": "Trading", "quoteCoin": "USDT", "baseCoin": "BBB"},
        {"symbol": "OFFUSDT", "status": "Closed", "quoteCoin": "USDT"},
    ]
    tickers = [
        {"symbol": "AAAUSDT", "turnover24h": "10"},
        {"symbol": "BBBUSDT", "turnover24h": "20"},
        {"symbol": "OFFUSDT", "turnover24h": "99"},
    ]
    vendor = Vendor(
        {
            "/v5/market/instruments-info": {"retCode": 0, "result": {"list": rows}},
            "/v5/market/tickers": {"retCode": 0, "result": {"list": tickers}},
        }
    )
    found = symbol_lists.get(settings, "bybit_spot", vendor.http())["symbols"]
    assert [(e["symbol"], e["value_per_day"]) for e in found] == [
        ("BBBUSDT", 20.0),
        ("AAAUSDT", 10.0),
    ]
    assert vendor.calls() == [
        "api.bybit.com/v5/market/instruments-info",
        "api.bybit.com/v5/market/tickers",
    ]
    assert {r.url.params["category"] for r in vendor.requests} == {"spot"}


def test_an_okx_swap_ranks_by_base_volume_times_last_price(settings: Settings) -> None:
    rows = [
        {"instId": f"{base}-USDT-SWAP", "state": "live", "settleCcy": "USDT", "ctValCcy": base}
        for base in ("DEAR", "CHEAP", "NOPRICE")
    ]
    tickers = [
        {"instId": "DEAR-USDT-SWAP", "volCcy24h": "2", "last": "1000"},
        {"instId": "CHEAP-USDT-SWAP", "volCcy24h": "500", "last": "2"},
        {"instId": "NOPRICE-USDT-SWAP", "volCcy24h": "900"},
    ]
    vendor = Vendor(
        {
            "/api/v5/public/instruments": {"code": "0", "data": rows},
            "/api/v5/market/tickers": {"code": "0", "data": tickers},
        }
    )
    found = symbol_lists.get(settings, "okx_perp", vendor.http())["symbols"]
    assert [(e["symbol"], e["value_per_day"]) for e in found] == [
        ("DEAR-USDT-SWAP", 2000.0),
        ("CHEAP-USDT-SWAP", 1000.0),
        ("NOPRICE-USDT-SWAP", None),
    ]
    assert vendor.calls() == [
        "www.okx.com/api/v5/public/instruments",
        "www.okx.com/api/v5/market/tickers",
    ]


def test_dnse_stock_takes_the_vn100_basket_in_its_order(settings: Settings) -> None:
    vendor = _dnse()
    found = symbol_lists.get(settings, "dnse_stock", vendor.http())
    assert [(e["symbol"], e["rank"], e["value_per_day"]) for e in found["symbols"]] == [
        ("FPT", 1, None),
        ("ACB", 2, None),
        ("VNM", 3, None),
    ]
    assert {e["source_market"] for e in found["symbols"]} == {"hose"}
    assert [str(r.url) for r in vendor.requests] == [
        "https://api.dnse.com.vn/chart-api/symbols?type=VN100"
    ]


def test_dnse_futures_takes_every_contract_and_asks_nobody(settings: Settings) -> None:
    vendor = Vendor({})
    found = symbol_lists.get(settings, "dnse_futures", vendor.http())
    assert [e["symbol"] for e in found["symbols"]] == [
        "VN30F1M",
        "VN30F2M",
        "VN30F1Q",
        "VN30F2Q",
    ]
    assert found["default_count"] == 4 and vendor.requests == []


@pytest.mark.parametrize("source", ["vietnam", "yahoo", "hyperliquid", "dex", "synthetic"])
def test_the_other_sources_rank_nothing(source: str) -> None:
    vendor = Vendor({})
    found = get_source(source, vendor.http())
    for market in found.markets:
        assert found.rank(market, vendor.http()) == []
    assert vendor.requests == []


# -- the list ------------------------------------------------------------------------------------


def test_without_http_a_market_without_a_list_is_empty(settings: Settings) -> None:
    found = symbol_lists.get(settings, "dnse_stock")
    assert found == {
        "id": "dnse_stock",
        "broker": "dnse",
        "broker_name": "DNSE",
        "type": "stock",
        "currency": "VND",
        "symbols": [],
        "default_count": 0,
        "added": [],
        "removed": [],
        "changed": None,
        "downloaded": {"1m": [], "1d": []},
    }
    assert symbol_lists.missing(settings, "dnse_stock", "1d") == []
    assert not (settings.data_dir / "markets").exists()


def test_added_removed_and_missing(settings: Settings) -> None:
    vendor = _dnse()
    symbol_lists.get(settings, "dnse_stock", vendor.http())
    vendor.requests.clear()

    # keeping and removing reads nothing
    kept = symbol_lists.save(settings, "dnse_stock", ["vnm", "FPT", "fpt"], vendor.http())
    assert [e["symbol"] for e in kept["symbols"]] == ["FPT", "VNM"]  # the default's, by rank
    assert kept["removed"] == ["ACB"] and kept["added"] == [] and kept["changed"]
    assert vendor.requests == []

    added = symbol_lists.save(settings, "dnse_stock", ["SHS", "FPT", "BSR", "ACB"], vendor.http())
    assert [(e["symbol"], e["rank"], e["source_market"]) for e in added["symbols"]] == [
        ("FPT", 1, "hose"),
        ("ACB", 2, "hose"),
        ("SHS", None, "hnx"),
        ("BSR", None, "upcom"),
    ]
    assert added["added"] == ["SHS", "BSR"] and added["removed"] == ["VNM"]
    assert added["default_count"] == 3
    assert symbol_lists.missing(settings, "dnse_stock", "1d") == ["FPT", "ACB", "SHS", "BSR"]

    found = symbol_lists.find(settings, "dnse_stock", "s", vendor.http())
    assert [(e["symbol"], e["rank"]) for e in found] == [("SHS", None), ("BSR", None)]

    back = symbol_lists.reset(settings, "dnse_stock", vendor.http())
    assert back["changed"] is None and back["added"] == back["removed"] == []


def test_a_symbol_the_broker_does_not_list_is_refused(settings: Settings) -> None:
    vendor = _dnse()
    symbol_lists.get(settings, "dnse_stock", vendor.http())
    for symbols, named in ((["FPT", "NOPE"], "NOPE"), (["../etc"], "../ETC")):
        with pytest.raises(ConfigError, match=named.replace(".", r"\.")):
            symbol_lists.save(settings, "dnse_stock", symbols, vendor.http())
    with pytest.raises(ConfigError, match="at most 500"):
        symbol_lists.save(settings, "dnse_stock", [f"S{i}" for i in range(501)], vendor.http())
    assert symbol_lists.get(settings, "dnse_stock")["changed"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"symbols": [{"symbol": "../x"}]},
        {"schema": "other"},
        {"id": "okx_spot"},
        {"default": [1]},
        {"changed": 5},
        {
            "symbols": [
                {
                    "symbol": "A",
                    "name": "A",
                    "category": None,
                    "rank": 1,
                    "value_per_day": None,
                    "source_market": "perp-usdt",
                }
            ]
        },
    ],
)
def test_a_damaged_or_edited_list_file_is_refused(
    settings: Settings, change: dict[str, Any]
) -> None:
    symbol_lists.get(settings, "binance_spot", _binance(2).http())
    path = settings.data_dir / "markets" / "binance_spot.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **change}))
    with pytest.raises(DataError, match="cannot read the symbol list"):
        symbol_lists.get(settings, "binance_spot")
