"""``data markets list``, ``set``, ``reset`` and ``find`` (Spec 27 section 15.6) through the
commands, on a temporary home.

Every source answer is recorded and served by ``httpx.MockTransport``, and a socket cannot be
opened: nothing here reaches a network.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import polars as pl

from vector_trading import __version__
from vector_trading.cli import runner
from vector_trading.cli.main import app, root_command
from vector_trading.services import data_cache, markets, symbol_lists
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http
from vector_trading.services.sources.base import USER_AGENT
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource

pytestmark = pytest.mark.integration

SCHEMAS = Path(__file__).resolve().parents[2] / "vector_trading" / "cli" / "schemas"
TODAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
BEGAN = TODAY - timedelta(days=30)
DAY = timedelta(days=1)

#: The only requests a command over the lists may send: host and path, the reads of Spec 27
#: section 15.6 (the instrument list and the 24-hour tickers, or DNSE's symbol lists).
READS = {
    ("data-api.binance.vision", "/api/v3/exchangeInfo"),
    ("data-api.binance.vision", "/api/v3/ticker/24hr"),
    ("fapi.binance.com", "/fapi/v1/exchangeInfo"),
    ("fapi.binance.com", "/fapi/v1/ticker/24hr"),
    ("api.bybit.com", "/v5/market/instruments-info"),
    ("api.bybit.com", "/v5/market/tickers"),
    ("www.okx.com", "/api/v5/public/instruments"),
    ("www.okx.com", "/api/v5/market/tickers"),
    ("api.dnse.com.vn", "/chart-api/symbols"),
}
BINANCE_SPOT = {("data-api.binance.vision", "/api/v3/exchangeInfo"),
                ("data-api.binance.vision", "/api/v3/ticker/24hr")}  # fmt: skip


@pytest.fixture(autouse=True)
def no_socket_and_no_vendor_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a test of the symbol lists opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(BinanceSource, "_info", {})
    monkeypatch.setattr(DnseSource, "_cache", {})


class Vendors:
    """Every source of the eight markets as recorded: Binance spot has 130 pairs with rising
    traded values (``C000USDT`` the least), so its default is ``C129USDT`` to ``C030USDT``."""

    def __init__(self, pairs: dict[str, float] | None = None) -> None:
        self.pairs = pairs or {f"C{i:03d}USDT": 1000.0 + i for i in range(130)}
        self.requests: list[httpx.Request] = []
        self.down = False
        self.status: int | None = None  # a status the source answers with, never retried

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            return httpx.Response(503, text="the source is down")
        if self.status:
            return httpx.Response(self.status, text="the source refuses")
        path, query = request.url.path, request.url.params
        if path == "/api/v3/exchangeInfo":
            rows = [
                {
                    "symbol": s,
                    "status": "TRADING",
                    "quoteAsset": "USDT",
                    "baseAsset": s.removesuffix("USDT"),
                }
                for s in self.pairs
            ]
            return httpx.Response(200, json={"symbols": rows})
        if path == "/api/v3/ticker/24hr":
            rows = [{"symbol": s, "quoteVolume": str(v)} for s, v in self.pairs.items()]
            return httpx.Response(200, json=rows)
        if path == "/fapi/v1/exchangeInfo":
            rows = [
                {
                    "symbol": s,
                    "status": "TRADING",
                    "contractType": "PERPETUAL",
                    "quoteAsset": "USDT",
                }
                for s in ("PERPAUSDT", "PERPBUSDT")
            ]
            return httpx.Response(200, json={"symbols": rows})
        if path == "/fapi/v1/ticker/24hr":
            rows = [
                {"symbol": "PERPAUSDT", "quoteVolume": "9"},
                {"symbol": "PERPBUSDT", "quoteVolume": "5"},
            ]
            return httpx.Response(200, json=rows)
        if path == "/v5/market/instruments-info":
            rows = [
                {"symbol": f"{c}USDT", "status": "Trading", "quoteCoin": "USDT", "baseCoin": c}
                for c in ("BYA", "BYB")
            ]
            return httpx.Response(200, json={"retCode": 0, "result": {"list": rows}})
        if path == "/v5/market/tickers":
            rows = [
                {"symbol": "BYAUSDT", "turnover24h": "7"},
                {"symbol": "BYBUSDT", "turnover24h": "3"},
            ]
            return httpx.Response(200, json={"retCode": 0, "result": {"list": rows}})
        if path == "/api/v5/public/instruments":
            swap = query["instType"] == "SWAP"
            rows = [
                {"instId": f"{c}-USDT-SWAP", "state": "live", "settleCcy": "USDT", "ctValCcy": c}
                if swap
                else {"instId": f"{c}-USDT", "state": "live", "quoteCcy": "USDT", "baseCcy": c}
                for c in ("OKA", "OKB")
            ]
            return httpx.Response(200, json={"code": "0", "data": rows})
        if path == "/api/v5/market/tickers":
            swap = query["instType"] == "SWAP"
            suffix = "-USDT-SWAP" if swap else "-USDT"
            rows = [
                {"instId": f"OKA{suffix}", "volCcy24h": "4", "last": "2"},
                {"instId": f"OKB{suffix}", "volCcy24h": "1", "last": "2"},
            ]
            return httpx.Response(200, json={"code": "0", "data": rows})
        if path == "/chart-api/symbols":
            baskets = {
                "VN100": ["FPT", "ACB", "VNM"],
                "HOSE": ["ACB", "FPT", "VNM", "HPG"],
                "HNX": ["SHS"],
                "UPCOM": ["BSR"],
            }
            return httpx.Response(200, json={"symbols": baskets[query["type"]]})
        if path == "/api/v3/klines":
            first = datetime.fromtimestamp(int(query["startTime"]) / 1000, UTC)
            count = (TODAY - BEGAN).days
            days = [d for d in (BEGAN + i * DAY for i in range(count)) if d >= first]
            rows = [[int(d.timestamp() * 1000), "10", "11", "9", "10", "5"] for d in days]
            return httpx.Response(200, json=rows)
        raise AssertionError(f"unexpected request {request.url}")

    def reads(self) -> set[tuple[str, str]]:
        return {(r.url.host, r.url.path) for r in self.requests}

    def tickers(self) -> int:
        """How many 24-hour tickers of Binance spot were read."""
        return [r.url.path for r in self.requests].count("/api/v3/ticker/24hr")

    def asked(self, path: str = "/api/v3/klines") -> list[str]:
        return [r.url.params["symbol"] for r in self.requests if r.url.path == path]


class Home:
    def __init__(self, settings: Settings, vendors: Vendors) -> None:
        self.settings = settings
        self.vendors = vendors

    def http(self, cancel: Any = None, log: Any = None) -> Http:
        return Http(httpx.MockTransport(self.vendors), cancel=cancel, log=log, sleep=lambda s: None)

    def run(self, *argv: str) -> dict[str, Any]:
        shared = runner.Shared(settings=self.settings, http_factory=self.http)
        return runner.run_in_process(root_command(), list(argv), shared=shared)

    def ok(self, *argv: str) -> dict[str, Any]:
        envelope = self.run(*argv)
        assert envelope["ok"], envelope
        schema = SCHEMAS / f"{envelope['schema']}.json"
        if schema.is_file():
            Draft202012Validator(json.loads(schema.read_text())).validate(envelope)
        return envelope["data"]

    def error(self, *argv: str) -> dict[str, Any]:
        envelope = self.run(*argv)
        assert not envelope["ok"], envelope
        return envelope["error"]

    def market(self, name: str) -> dict[str, Any]:
        (found,) = [m for m in self.ok("data", "markets", "list")["items"] if m["id"] == name]
        return found

    def file(self, name: str) -> Path:
        return self.settings.data_dir / "markets" / f"{name}.json"

    def sent(self) -> int:
        return len(self.vendors.requests)

    def quiet(self) -> None:
        self.vendors.requests.clear()


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Home]:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_cache.clear()
    yield Home(settings, Vendors())
    data_cache.clear()


def symbols_of(market: dict[str, Any]) -> list[str]:
    return [e["symbol"] for e in market["symbols"]]


DEFAULT = [f"C{i:03d}USDT" for i in range(129, 29, -1)]


# -- list ----------------------------------------------------------------------------------------


def test_list_gives_every_market_in_order_and_ranks_those_without_a_list(home: Home) -> None:
    items = home.ok("data", "markets", "list")["items"]
    assert [m["id"] for m in items] == [m.id for m in markets.available()]
    spot = items[0]
    assert (spot["broker"], spot["broker_name"], spot["type"], spot["currency"]) == (
        "binance",
        "Binance",
        "spot",
        "USDT",
    )
    assert symbols_of(spot) == DEFAULT
    assert spot["default_count"] == 100 and spot["added"] == spot["removed"] == []
    assert spot["changed"] is None and spot["downloaded"] == {"1m": [], "1d": []}
    assert (spot["symbols"][0]["rank"], spot["symbols"][0]["value_per_day"]) == (1, 1129.0)
    assert spot["symbols"][0]["source_market"] == "spot-usdt"
    by_id = {m["id"]: m for m in items}
    assert symbols_of(by_id["dnse_stock"]) == ["FPT", "ACB", "VNM"]
    assert len(symbols_of(by_id["dnse_futures"])) == 4
    # every market has its file, written once
    assert sorted(p.name for p in (home.settings.data_dir / "markets").iterdir()) == sorted(
        f"{m.id}.json" for m in markets.available()
    )


def test_list_sends_only_the_named_reads_to_the_hosts_the_sources_use(home: Home) -> None:
    home.ok("data", "markets", "list")
    assert home.vendors.reads() <= READS
    assert {r.headers["user-agent"] for r in home.vendors.requests} == {USER_AGENT}
    assert USER_AGENT.startswith(f"vth/{__version__} (research; +https://github.com/")
    assert all(r.method == "GET" and not r.content for r in home.vendors.requests)
    # DNSE's futures need no request, and DNSE's stocks are ranked by the VN100 group alone
    dnse = [r.url.params["type"] for r in home.vendors.requests if r.url.host == "api.dnse.com.vn"]
    assert dnse == ["VN100"]


def test_list_of_markets_that_have_a_list_sends_no_request(home: Home) -> None:
    first = home.ok("data", "markets", "list")
    home.quiet()
    assert home.ok("data", "markets", "list") == first
    assert home.sent() == 0


def test_list_shows_what_each_dataset_holds_and_text_is_a_table(home: Home) -> None:
    home.ok("data", "markets", "list")
    result = CliRunner().invoke(app, ["data", "markets", "list", "--home", str(home.settings.home)])
    assert result.exit_code == 0, result.output
    assert "binance_spot" in result.output and "dnse_futures" in result.output
    assert not result.output.lstrip().startswith(("{", "#"))


# -- set -----------------------------------------------------------------------------------------


def test_set_that_only_keeps_and_removes_sends_no_request(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.quiet()
    # a symbol given twice (in any case, with blanks) is kept once
    spot = home.ok("data", "markets", "set", "binance_spot", " c128usdt, C129USDT ,C128USDT,")
    assert home.sent() == 0
    assert symbols_of(spot) == ["C129USDT", "C128USDT"]  # the default's, by rank
    assert [e["rank"] for e in spot["symbols"]] == [1, 2]
    assert spot["added"] == [] and spot["default_count"] == 100
    assert spot["removed"] == DEFAULT[2:]
    before = datetime.now(UTC) - timedelta(minutes=1)
    assert datetime.fromisoformat(spot["changed"]) > before


def test_set_that_adds_a_symbol_reads_only_the_instruments_and_the_tickers(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.quiet()
    spot = home.ok("data", "markets", "set", "binance_spot", "C000USDT,C050USDT,C129USDT,C001USDT")
    # the instrument list a source read an hour ago is kept, so it may not be read again
    assert home.vendors.tickers() == 1 and home.vendors.reads() <= BINANCE_SPOT
    assert {r.headers["user-agent"] for r in home.vendors.requests} == {USER_AGENT}
    # the default's symbols kept stay by rank, the added ones follow in the order given
    assert symbols_of(spot) == ["C129USDT", "C050USDT", "C000USDT", "C001USDT"]
    assert [e["rank"] for e in spot["symbols"]] == [1, 80, None, None]
    assert spot["added"] == ["C000USDT", "C001USDT"]
    assert spot["symbols"][2]["value_per_day"] == 1000.0
    assert spot["symbols"][2]["source_market"] == "spot-usdt"
    assert len(spot["removed"]) == 98
    again = home.market("binance_spot")  # saved: a list reads the file only
    assert again == spot


def test_set_looks_up_a_default_symbol_removed_before_and_gives_its_rank_back(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.ok("data", "markets", "set", "binance_spot", "C129USDT")
    home.quiet()
    spot = home.ok("data", "markets", "set", "binance_spot", "C129USDT,C100USDT")
    assert home.vendors.tickers() == 1 and home.vendors.reads() <= BINANCE_SPOT
    assert [(e["symbol"], e["rank"]) for e in spot["symbols"]] == [
        ("C129USDT", 1),
        ("C100USDT", 30),
    ]
    assert spot["added"] == []


def test_set_on_a_market_without_a_list_ranks_it_first(home: Home) -> None:
    assert not home.file("dnse_stock").exists()
    stock = home.ok("data", "markets", "set", "dnse_stock", "ACB")
    assert [r.url.params["type"] for r in home.vendors.requests] == ["VN100"]  # nothing to look up
    assert symbols_of(stock) == ["ACB"] and stock["removed"] == ["FPT", "VNM"]
    assert json.loads(home.file("dnse_stock").read_text())["default"] == ["FPT", "ACB", "VNM"]

    home.quiet()
    spot = home.ok("data", "markets", "set", "binance_spot", "C001USDT")
    assert home.vendors.reads() == BINANCE_SPOT
    assert home.vendors.requests[0].url.path == "/api/v3/exchangeInfo"  # the ranking is first
    assert symbols_of(spot) == ["C001USDT"] and spot["added"] == ["C001USDT"]
    assert spot["removed"] == DEFAULT and spot["default_count"] == 100
    assert json.loads(home.file("binance_spot").read_text())["default"] == DEFAULT


def test_set_on_a_stock_market_looks_up_a_symbol_in_the_exchange_lists(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.quiet()
    stock = home.ok("data", "markets", "set", "dnse_stock", "FPT,SHS,BSR")
    kinds = [r.url.params["type"] for r in home.vendors.requests]
    assert sorted(kinds) == ["HNX", "HOSE", "UPCOM"]
    assert [(e["symbol"], e["rank"], e["source_market"]) for e in stock["symbols"]] == [
        ("FPT", 1, "hose"),
        ("SHS", None, "hnx"),
        ("BSR", None, "upcom"),
    ]
    assert all(e["value_per_day"] is None for e in stock["symbols"])


def test_set_on_the_futures_reads_nothing(home: Home) -> None:
    futures = home.ok("data", "markets", "set", "dnse_futures", "VN30F1M,VN30F1Q")
    assert symbols_of(futures) == ["VN30F1M", "VN30F1Q"]
    assert home.sent() == 0


@pytest.mark.parametrize(
    ("symbols", "named", "asks"),
    [
        ("C129USDT,NOPEUSDT", "NOPEUSDT", True),
        ("c129usdt, nope ,C128USDT", "NOPE", True),
        ("../../etc/passwd", "../../ETC/PASSWD", False),
        ("C129USDT\nC128USDT", "C129USDT\\nC128USDT", False),
        ("\x1b[31mBTC", "\\x1b[31MBTC", False),
        ("A" * 65, "A" * 64, False),
    ],
)
def test_set_refuses_a_symbol_the_broker_does_not_list_and_names_it(
    home: Home, symbols: str, named: str, asks: bool
) -> None:
    home.ok("data", "markets", "list")
    saved = home.file("binance_spot").read_bytes()
    home.quiet()
    error = home.error("data", "markets", "set", "binance_spot", symbols)
    assert error["code"] == "CONFIG_ERROR" and named in error["message"]
    assert "binance_spot" in error["message"] or "lists no" in error["message"]
    # the list is as it was, with no half-written file beside it
    assert home.file("binance_spot").read_bytes() == saved
    assert sorted(p.name for p in home.file("binance_spot").parent.iterdir()) == sorted(
        f"{m.id}.json" for m in markets.available()
    )
    # a text that cannot be a symbol is refused before any read
    assert (home.sent() > 0) is asks
    assert home.vendors.reads() <= BINANCE_SPOT


def test_set_refuses_501_symbols_and_keeps_500(home: Home) -> None:
    home.ok("data", "markets", "list")
    saved = home.file("binance_spot").read_bytes()
    home.quiet()
    names = [f"S{i:03d}" for i in range(501)]
    error = home.error("data", "markets", "set", "binance_spot", ",".join(names))
    assert error["code"] == "CONFIG_ERROR" and "at most 500" in error["message"]
    assert "501" in error["message"]
    assert home.sent() == 0 and home.file("binance_spot").read_bytes() == saved
    # 500 given 501 times with one repeated is 500, and is not refused for its count
    error = home.error("data", "markets", "set", "binance_spot", ",".join([*names[:500], names[0]]))
    assert "lists no" in error["message"] and "at most" not in error["message"]


def test_set_refuses_an_unknown_market_and_names_it_and_the_eight(home: Home) -> None:
    error = home.error("data", "markets", "set", "kraken_spot", "BTCUSDT")
    assert error["code"] == "CONFIG_ERROR" and "'kraken_spot'" in error["message"]
    assert all(m.id in error["message"] for m in markets.MARKETS)
    assert home.sent() == 0 and not (home.settings.data_dir / "markets").exists()
    for bad in ("../binance_spot", "binance_spot_1d", "BINANCE_SPOT", ""):
        assert home.error("data", "markets", "set", bad, "BTCUSDT")["code"] == "CONFIG_ERROR"
    assert home.sent() == 0


def test_set_refuses_no_symbol(home: Home) -> None:
    home.ok("data", "markets", "list")
    for text in ("", " , ,"):
        error = home.error("data", "markets", "set", "binance_spot", text)
        assert error["code"] == "CONFIG_ERROR" and "binance_spot" in error["message"]
    assert len(symbols_of(home.market("binance_spot"))) == 100


def test_a_set_whose_lookup_fails_leaves_the_list_and_the_folder_as_they_were(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.ok("data", "markets", "set", "binance_spot", "C129USDT,C128USDT")
    folder = home.file("binance_spot").parent
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    home.vendors.down = True
    error = home.error("data", "markets", "set", "binance_spot", "C129USDT,C000USDT")
    assert error["message"]
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    home.vendors.down = False
    assert symbols_of(home.market("binance_spot")) == ["C129USDT", "C128USDT"]


# -- reset ---------------------------------------------------------------------------------------


def test_reset_ranks_again_and_makes_the_default_the_list(home: Home) -> None:
    home.ok("data", "markets", "list")
    changed = home.ok("data", "markets", "set", "binance_spot", "C129USDT,C000USDT")
    assert changed["changed"] and changed["added"] == ["C000USDT"]
    home.vendors.pairs["C000USDT"] = 5000.0  # it trades more than any pair since the first ranking
    home.quiet()
    spot = home.ok("data", "markets", "reset", "binance_spot")
    assert home.vendors.tickers() == 1 and home.vendors.reads() <= BINANCE_SPOT
    assert {r.headers["user-agent"] for r in home.vendors.requests} == {USER_AGENT}
    assert spot["changed"] is None and spot["added"] == spot["removed"] == []
    assert symbols_of(spot)[:2] == ["C000USDT", "C129USDT"] and len(spot["symbols"]) == 100
    assert "C030USDT" not in symbols_of(spot)
    assert spot["default_count"] == 100
    assert json.loads(home.file("binance_spot").read_text())["changed"] is None
    assert home.market("binance_spot") == spot


def test_reset_of_a_market_without_a_list_ranks_it(home: Home) -> None:
    stock = home.ok("data", "markets", "reset", "dnse_stock")
    assert symbols_of(stock) == ["FPT", "ACB", "VNM"] and stock["changed"] is None
    assert home.file("dnse_stock").is_file()


def test_reset_of_the_futures_reads_nothing(home: Home) -> None:
    futures = home.ok("data", "markets", "reset", "dnse_futures")
    assert len(symbols_of(futures)) == 4 and home.sent() == 0


def test_a_failed_reset_leaves_the_list_as_it_was(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.ok("data", "markets", "set", "binance_spot", "C129USDT")
    folder = home.file("binance_spot").parent
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    home.vendors.pairs = {}
    error = home.error("data", "markets", "reset", "binance_spot")
    assert "binance_spot" in error["message"]
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert symbols_of(home.market("binance_spot")) == ["C129USDT"]


def test_reset_refuses_an_unknown_market(home: Home) -> None:
    error = home.error("data", "markets", "reset", "nope")
    assert error["code"] == "CONFIG_ERROR" and "'nope'" in error["message"]
    assert home.sent() == 0


# -- find ----------------------------------------------------------------------------------------


def test_find_gives_the_symbols_whose_symbol_or_name_holds_the_query_by_traded_value(
    home: Home,
) -> None:
    home.ok("data", "markets", "list")
    home.quiet()
    found = home.ok("data", "markets", "find", "binance_spot", "c12")["items"]
    assert home.vendors.tickers() == 1 and home.vendors.reads() <= BINANCE_SPOT
    assert {r.headers["user-agent"] for r in home.vendors.requests} == {USER_AGENT}
    assert [e["symbol"] for e in found] == [f"C12{i}USDT" for i in range(9, -1, -1)]
    assert found[0] == {
        "symbol": "C129USDT",
        "name": "C129/USDT",
        "category": None,
        "rank": 1,
        "value_per_day": 1129.0,
        "source_market": "spot-usdt",
    }
    by_name = home.ok("data", "markets", "find", "binance_spot", "c000/usdt")["items"]
    assert [(e["symbol"], e["rank"]) for e in by_name] == [("C000USDT", None)]  # not in the top 100


def test_find_gives_at_most_50(home: Home) -> None:
    home.ok("data", "markets", "list")
    found = home.ok("data", "markets", "find", "binance_spot", "")["items"]
    assert len(found) == 50 and found[0]["symbol"] == "C129USDT"
    values = [e["value_per_day"] for e in found]
    assert values == sorted(values, reverse=True)


def test_find_changes_nothing_but_ranks_a_market_that_has_no_list(home: Home) -> None:
    found = home.ok("data", "markets", "find", "dnse_stock", "shs")["items"]
    assert [(e["symbol"], e["source_market"]) for e in found] == [("SHS", "hnx")]
    assert home.file("dnse_stock").is_file()
    kinds = sorted(r.url.params["type"] for r in home.vendors.requests)
    assert kinds == ["HNX", "HOSE", "UPCOM", "VN100"]
    saved = home.file("dnse_stock").read_bytes()
    home.ok("data", "markets", "find", "dnse_stock", "f")
    assert home.file("dnse_stock").read_bytes() == saved


def test_find_on_the_futures_reads_nothing_and_a_miss_is_an_empty_list(home: Home) -> None:
    found = home.ok("data", "markets", "find", "dnse_futures", "1q")["items"]
    assert [e["symbol"] for e in found] == ["VN30F1Q"]
    assert home.ok("data", "markets", "find", "dnse_futures", "zzz")["items"] == []
    assert home.sent() == 0


@pytest.mark.parametrize(
    "query",
    ["../../etc/passwd", "%2e%2e%2f", "a&b=c#d", "C1\r\nHost: evil", "\x1b[2J", "*", "' OR 1=1 --"],
)
def test_a_query_only_filters_what_the_source_listed(home: Home, query: str) -> None:
    home.ok("data", "markets", "list")
    home.quiet()
    found = home.ok("data", "markets", "find", "binance_spot", query)["items"]
    assert found == []
    # the same two reads as any find: the query is in no path, no parameter and no header
    assert home.vendors.tickers() == 1 and home.vendors.reads() <= BINANCE_SPOT
    assert all(not r.url.params and not r.content for r in home.vendors.requests)
    text = " ".join(f"{r.url} {dict(r.headers)}" for r in home.vendors.requests)
    assert query.strip() not in text
    assert sorted(p.name for p in home.file("binance_spot").parent.iterdir()) == sorted(
        f"{m.id}.json" for m in markets.available()
    )


def test_a_long_query_is_refused_before_any_read(home: Home) -> None:
    home.ok("data", "markets", "list")
    home.quiet()
    error = home.error("data", "markets", "find", "binance_spot", "C" * 65)
    assert error["code"] == "CONFIG_ERROR" and "64" in error["message"]
    assert home.sent() == 0
    assert home.ok("data", "markets", "find", "binance_spot", "C" * 64)["items"] == []


def test_find_refuses_an_unknown_market(home: Home) -> None:
    error = home.error("data", "markets", "find", "kraken_spot", "btc")
    assert error["code"] == "CONFIG_ERROR" and "'kraken_spot'" in error["message"]
    assert home.sent() == 0


def test_find_text_is_a_table_and_says_when_nothing_is_found(home: Home) -> None:
    home.ok("data", "markets", "list")
    out = CliRunner().invoke(
        app, ["data", "markets", "find", "dnse_futures", "1q", "--home", str(home.settings.home)]
    )
    assert out.exit_code == 0 and "VN30F1Q" in out.output
    none = CliRunner().invoke(
        app, ["data", "markets", "find", "dnse_futures", "zzz", "--home", str(home.settings.home)]
    )
    assert none.exit_code == 0 and "No symbol" in none.output


# -- the datasets --------------------------------------------------------------------------------


@pytest.fixture
def small(tmp_path: Path) -> Iterator[Home]:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_cache.clear()
    pairs = {"AAAUSDT": 300.0, "BBBUSDT": 200.0, "CCCUSDT": 100.0}
    yield Home(settings, Vendors(pairs))
    data_cache.clear()


def download(home: Home, *more: str) -> dict[str, Any]:
    start = BEGAN.strftime("%Y-%m-%d")
    return home.ok("data", "download", "--id", "binance_spot_1d", "--start", start, *more)


def held(home: Home) -> list[str]:
    frame = pl.read_parquet(home.settings.data_dir / "binance_spot_1d.parquet")
    return sorted(frame["symbol"].unique().to_list())


def test_a_download_after_set_fetches_the_new_list_and_set_deletes_no_bars(small: Home) -> None:
    home = small
    home.ok("data", "markets", "set", "binance_spot", "AAAUSDT,BBBUSDT")
    download(home)
    assert sorted(set(home.vendors.asked())) == ["AAAUSDT", "BBBUSDT"]
    assert held(home) == ["AAAUSDT", "BBBUSDT"]

    # BBB is taken out and CCC put in: the dataset keeps BBB's bars, the next download fetches CCC
    home.quiet()
    spot = home.ok("data", "markets", "set", "binance_spot", "AAAUSDT,CCCUSDT")
    assert spot["removed"] == ["BBBUSDT"] and spot["downloaded"]["1d"] == ["AAAUSDT", "BBBUSDT"]
    assert held(home) == ["AAAUSDT", "BBBUSDT"]
    home.quiet()
    download(home, "--mode", "merge")
    assert sorted(set(home.vendors.asked())) == ["AAAUSDT", "CCCUSDT"]
    assert held(home) == ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
    market = home.market("binance_spot")
    assert market["downloaded"]["1d"] == ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
    assert market["removed"] == ["BBBUSDT"] and market["downloaded"]["1m"] == []

    # a reset puts the default back and still deletes nothing
    home.ok("data", "markets", "reset", "binance_spot")
    assert held(home) == ["AAAUSDT", "BBBUSDT", "CCCUSDT"]


def test_a_refresh_after_set_fetches_the_symbol_the_list_gained(small: Home) -> None:
    home = small
    home.ok("data", "markets", "set", "binance_spot", "AAAUSDT")
    download(home)
    home.ok("data", "markets", "set", "binance_spot", "AAAUSDT,BBBUSDT")
    home.quiet()
    home.ok("data", "refresh", "binance_spot_1d")
    assert "BBBUSDT" in home.vendors.asked() and "CCCUSDT" not in home.vendors.asked()
    assert held(home) == ["AAAUSDT", "BBBUSDT"]


def test_the_list_file_is_the_list_a_download_without_symbols_uses(small: Home) -> None:
    home = small
    home.ok("data", "markets", "set", "binance_spot", "CCCUSDT")
    assert [e["symbol"] for e in symbol_lists.entries(home.settings, "binance_spot")] == ["CCCUSDT"]
    download(home)
    assert set(home.vendors.asked()) == {"CCCUSDT"}


# -- the commands as a person runs them: no client injected, the real Http ---------------------------


class Person(Home):
    """A person's run: nothing injects a client, so every command builds the real ``Http``,
    whose transport here answers from the recorded vendors. A socket cannot be opened."""

    def run(self, *argv: str) -> dict[str, Any]:
        shared = runner.Shared(settings=self.settings)
        assert shared.http_factory is None
        return runner.run_in_process(root_command(), list(argv), shared=shared)


@pytest.fixture
def person(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Person]:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_cache.clear()
    found = Person(settings, Vendors())

    def answer(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        return found.vendors(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", answer)
    yield found
    data_cache.clear()


HOSTS = {host for host, _ in READS}


def test_a_person_s_list_ranks_every_market_through_the_real_client(person: Person) -> None:
    items = person.ok("data", "markets", "list")["items"]
    by_id = {m["id"]: m for m in items}
    assert symbols_of(by_id["binance_spot"]) == DEFAULT
    assert by_id["binance_spot"]["default_count"] == 100
    assert all(m["default_count"] > 0 and m["symbols"] for m in items)
    assert person.vendors.reads() <= READS and person.sent() > 0
    assert {r.url.host for r in person.vendors.requests} <= HOSTS
    assert {r.headers["user-agent"] for r in person.vendors.requests} == {USER_AGENT}
    person.quiet()
    assert person.ok("data", "markets", "list")["items"] == items
    assert person.sent() == 0  # a market with a list reads no network


def test_a_person_s_set_sends_nothing_unless_it_adds_a_symbol(person: Person) -> None:
    person.ok("data", "markets", "list")
    person.quiet()
    kept = person.ok("data", "markets", "set", "binance_spot", "C129USDT,C128USDT")
    assert symbols_of(kept) == ["C129USDT", "C128USDT"] and person.sent() == 0
    added = person.ok("data", "markets", "set", "binance_spot", "C129USDT,C000USDT")
    assert added["added"] == ["C000USDT"]
    assert person.vendors.tickers() == 1 and person.vendors.reads() <= BINANCE_SPOT
    assert {r.url.host for r in person.vendors.requests} == {"data-api.binance.vision"}
    assert {r.headers["user-agent"] for r in person.vendors.requests} == {USER_AGENT}


def test_a_person_s_set_on_a_market_without_a_list_ranks_it_first(person: Person) -> None:
    stock = person.ok("data", "markets", "set", "dnse_stock", "ACB")
    assert symbols_of(stock) == ["ACB"] and stock["removed"] == ["FPT", "VNM"]
    assert [r.url.params["type"] for r in person.vendors.requests] == ["VN100"]
    assert {r.url.host for r in person.vendors.requests} == {"api.dnse.com.vn"}


def test_a_person_s_reset_and_find_reach_only_the_named_reads(person: Person) -> None:
    person.ok("data", "markets", "list")
    person.ok("data", "markets", "set", "binance_spot", "C129USDT")
    person.quiet()
    spot = person.ok("data", "markets", "reset", "binance_spot")
    assert len(spot["symbols"]) == 100 and spot["changed"] is None
    assert person.vendors.tickers() == 1 and person.vendors.reads() <= BINANCE_SPOT
    person.quiet()
    found = person.ok("data", "markets", "find", "binance_spot", "c12")["items"]
    assert found[0]["symbol"] == "C129USDT" and found[0]["rank"] == 1
    assert person.vendors.tickers() == 1 and person.vendors.reads() <= BINANCE_SPOT
    assert {r.headers["user-agent"] for r in person.vendors.requests} == {USER_AGENT}
    person.quiet()
    futures = person.ok("data", "markets", "find", "dnse_futures", "1q")["items"]
    assert [e["symbol"] for e in futures] == ["VN30F1Q"] and person.sent() == 0


def test_the_command_line_of_a_person_finds_a_symbol_through_the_real_client(
    person: Person,
) -> None:
    out = CliRunner().invoke(
        app,
        [
            "data",
            "markets",
            "find",
            "binance_spot",
            "c129",
            "--json",
            "--home",
            str(person.settings.home),
        ],
    )
    assert out.exit_code == 0, out.output
    assert json.loads(out.stdout)["data"]["items"][0]["symbol"] == "C129USDT"
    assert person.vendors.reads() <= BINANCE_SPOT and person.sent() > 0
    assert {r.headers["user-agent"] for r in person.vendors.requests} == {USER_AGENT}


def test_a_person_whose_network_is_down_gets_the_source_named_and_no_list(person: Person) -> None:
    person.vendors.status = 403
    error = person.error("data", "markets", "reset", "binance_spot")
    assert error["code"] != "INTERNAL" and error["message"]
    assert not person.file("binance_spot").exists()


class Moving(Vendors):
    """The recorded vendors, except that each read in ``moves`` answers a redirect."""

    def __init__(self, moves: dict[tuple[str, str], str]) -> None:
        super().__init__()
        self.moves = moves

    def __call__(self, request: httpx.Request) -> httpx.Response:
        target = self.moves.get((request.url.host, request.url.path))
        if target is None:
            return super().__call__(request)
        self.requests.append(request)
        return httpx.Response(302, headers={"Location": target})


@pytest.mark.parametrize(
    ("market", "read", "target", "message"),
    [
        ("binance_spot", ("data-api.binance.vision", "/api/v3/ticker/24hr"),
         "https://api.dnse.com.vn/chart-api/symbols", "asked for api.dnse.com.vn"),
        ("binance_perp", ("fapi.binance.com", "/fapi/v1/ticker/24hr"),
         "http://fapi.binance.com/fapi/v1/ticker/24hr", "left https"),
        ("dnse_stock", ("api.dnse.com.vn", "/chart-api/symbols"),
         "https://data-api.binance.vision/api/v3/ticker/24hr",
         "asked for data-api.binance.vision"),
        ("dnse_stock", ("api.dnse.com.vn", "/chart-api/symbols"),
         "http://api.dnse.com.vn/chart-api/symbols", "left https"),
    ],
)  # fmt: skip
def test_ranking_reaches_only_the_hosts_of_the_source_that_ranks(
    tmp_path: Path, market: str, read: tuple[str, str], target: str, message: str
) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_cache.clear()
    home = Home(settings, Moving({read: target}))
    error = home.error("data", "markets", "reset", market)
    assert message in error["message"]
    assert not home.file(market).exists()
    broker = market.partition("_")[0]
    own = {"binance": {"data-api.binance.vision", "fapi.binance.com"},
           "dnse": {"api.dnse.com.vn", "datafeed-krx.dnse.com.vn"}}[broker]  # fmt: skip
    sent = [(r.url.scheme, r.url.host) for r in home.vendors.requests]
    assert sent and {host for _, host in sent} <= own
    assert {scheme for scheme, _ in sent} == {"https"}
    data_cache.clear()
