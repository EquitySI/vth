"""A made-up market-data vendor for the tests of the core's own rules: the source seam, the broker
markets and the checker. It parses no real vendor's answers; those tests are in the plugins.

``FakeVendor`` is the source, on made-up hosts under ``vendor.example``.
``serve`` puts it into ``SOURCES`` for one test, under its own id or under the id of a source that is
a plugin, so the broker markets of that id are offered. ``Answers`` is its server, a handler for
``httpx.MockTransport``: nothing opens a socket.

What the vendor answers, all JSON (a time is Unix milliseconds)::

    GET /<market>/symbols[?group=G]  [{"symbol", "name", "halted"}]
    GET /<market>/values             {symbol: the value traded in 24 hours}
    GET /<market>/bars?symbol&interval&from&to&limit
                                     [[open time, open, high, low, close, volume]], 404: none
    GET /<market>/quotes?symbols=A,B [{"symbol", "price", "change", "volume"}]
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from vector_trading.errors import ConfigError
from vector_trading.services import sources
from vector_trading.services.sources import SOURCES, Http
from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    VN_CLOSE,
    VN_TIMEZONE,
    VN_UPCOM_CLOSE,
    Bar,
    Chunk,
    DownloadRequest,
    Group,
    Market,
    NotFound,
    Quote,
    Ranked,
    Source,
    StreamBar,
    SymbolInfo,
    by_value,
    daily_end,
    traded_value,
    windows,
)

HOST = "vendor.example"
FUTURES_HOST = "futures.vendor.example"
#: The host of the Vietnamese markets, so two sources of one test have two hosts.
VIETNAM_HOST = "vn.vendor.example"
#: The most bars of one answer.
LIMIT = 1000
BARS = ("1m", "1d")


def _vietnam(market_id: str, kind: str, close: str, **more: Any) -> Market:
    return Market(
        market_id,
        market_id.upper(),
        kind,
        "VND",
        VN_TIMEZONE,
        BARS,
        domestic=True,
        close=close,
        **more,
    )


CRYPTO = (
    Market("spot-usdt", "Spot, USDT pairs", "crypto", "USDT", "UTC", BARS, profile="binance_spot"),
    Market("perp-usdt", "Perpetual futures", "future", "USDT", "UTC", BARS, suffix=".PERP"),
)
VIETNAM = (
    _vietnam("hose", "stock", VN_CLOSE, profile="vn_stock_hose"),
    _vietnam("hnx", "stock", VN_CLOSE, profile="vn_stock_hnx"),
    _vietnam("upcom", "stock", VN_UPCOM_CLOSE, profile="vn_stock_upcom"),
    _vietnam("futures", "future", VN_CLOSE, profile="vn_futures_vn30", default_scale=100_000.0),
    Market("index", "Indices", "index", "points", VN_TIMEZONE, BARS, True, False, close=VN_CLOSE),
)
WORLD = (Market("global", "World", "any", "USD", "UTC", BARS),)
CONTRACTS = ("VN30F1M", "VN30F2M", "VN30F1Q", "VN30F2Q")


class FakeVendor(Source):
    id = "vendor"
    name = "Fake vendor"
    description = "Made-up bars for tests."
    notes = ("No real vendor.",)
    markets: tuple[Market, ...] = CRYPTO
    min_delay = 0.12
    hosts = (HOST, FUTURES_HOST)

    def _url(self, market_id: str, what: str) -> str:
        return f"https://{self.download_hosts(market_id)[0]}/{market_id}/{what}"

    def download_hosts(self, market_id: str) -> tuple[str, ...]:
        return self.hosts[1:] if market_id == "perp-usdt" else self.hosts[:1]

    def groups(self, market: Market) -> list[Group]:
        return [Group("VN100", "VN100", 100)] if market.id == "hose" else []

    def symbols(
        self, market: Market, group: str | None = None, query: str | None = None, limit: int = 200
    ) -> list[SymbolInfo]:
        if market.id == "futures":
            rows = [{"symbol": symbol} for symbol in CONTRACTS]
        else:
            rows = self.http.get_json(self._url(market.id, "symbols"), group and {"group": group})
        found = [
            SymbolInfo(r["symbol"], r.get("name", ""), self.name.upper(), market.kind)
            for r in rows
            if not r.get("halted") and (query or "").upper() in r["symbol"]
        ]
        return found[:limit]

    def rank(self, market: Market, http: Http) -> list[Ranked]:
        """By traded value; a Vietnamese market has none: the VN100 in its order, every contract."""
        self.http = self._bound(http)
        if market in WORLD or market.id in ("hnx", "upcom", "index"):
            return []
        if market in VIETNAM:
            group = "VN100" if market.id == "hose" else None
            return [Ranked(i.symbol, i.name) for i in self.symbols(market, group, limit=LIMIT)]
        listed = self.symbols(market, limit=100_000)
        values = self.http.get_json(self._url(market.id, "values")) or {}
        return by_value(listed, {symbol: traded_value(value) for symbol, value in values.items()})

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        span = timedelta(seconds=INTERVAL_SECONDS[request.interval] * LIMIT)
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(request.start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        market = self.market(request.market)
        query = {
            "symbol": chunk.symbol, "interval": request.interval, "limit": LIMIT,
            "from": int(chunk.start.timestamp() * 1000),
            "to": int(chunk.end.timestamp() * 1000) - 1,
        }  # fmt: skip
        try:
            rows = self.http.get_json(self._url(market.id, "bars"), query)
        except NotFound:
            return []
        if isinstance(rows, dict):
            raise ConfigError(f"{self.name}: {rows['error']} (symbol {chunk.symbol}).")
        bars = [
            Bar(self._end(market, request.interval, int(r[0])), *map(float, r[1:6])) for r in rows
        ]
        return [bar for bar in bars if bar.end <= datetime.now(UTC)]

    def _end(self, market: Market, interval: str, opened: int) -> datetime:
        start = datetime.fromtimestamp(opened / 1000, UTC)
        if interval == "1d" and market.close != "24:00":
            return daily_end(start.date(), market.timezone, market.close)
        return start + timedelta(seconds=INTERVAL_SECONDS[interval])

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        rows = self.http.get_json(
            self._url(market.id, "quotes"), {"symbols": ",".join(s.upper() for s in symbols)}
        )
        now = datetime.now(UTC)
        return [
            Quote(r["symbol"], float(r["price"]), float(r.get("change", 0.0)),
                  float(r.get("volume", 0.0)), now)
            for r in rows
        ]  # fmt: skip


class PushingVendor(FakeVendor):
    """A vendor that pushes: ``batches`` are what its stream gives, then the stream ends."""

    streams = True
    batches: Sequence[list[StreamBar]] = ()

    def stream(
        self, market: Market, symbols: list[str], interval: str, cancel: Any
    ) -> Iterator[list[StreamBar]]:
        yield from self.batches


#: What the fake serves under the id of a source that is a plugin.
AS: Mapping[str, tuple[str, tuple[Market, ...]]] = {
    "vendor": ("Fake vendor", CRYPTO),
    "binance": ("Binance", CRYPTO),
    "dnse": ("DNSE", VIETNAM),
    "yahoo": ("Yahoo", WORLD),
    "tradingview": ("TradingView", WORLD),
}


def serve(
    monkeypatch: pytest.MonkeyPatch, *ids: str, base: type[FakeVendor] = FakeVendor
) -> dict[str, type[FakeVendor]]:
    """Put the fake vendor into ``SOURCES`` for this test, under its own id or under each of
    ``ids``; the classes by id."""
    len(SOURCES)  # read the installed ones first
    served = {}
    for source_id in ids or ("vendor",):
        name, markets = AS[source_id]
        fields: dict[str, Any] = {"id": source_id, "name": name, "markets": markets}
        if markets is VIETNAM:
            fields["hosts"] = (VIETNAM_HOST,)
        served[source_id] = type(f"Fake{name.replace(' ', '')}", (base,), fields)
        monkeypatch.setitem(SOURCES, source_id, served[source_id])
    return served


def in_core(monkeypatch: pytest.MonkeyPatch, *ids: str) -> dict[str, type[FakeVendor]]:
    """The core as it is while it has a class of its own for each of ``ids``, which have a plugin
    too: the rules of a takeover (Spec 27 section 3.1). The classes by id."""
    classes = serve(monkeypatch, *(ids or ("binance", "dnse", "yahoo", "tradingview")))
    for source_id, cls in classes.items():
        monkeypatch.setitem(sources._CORE, source_id, cls)
    return classes


def millis(when: datetime) -> int:
    return int(when.timestamp() * 1000)


#: ``bars`` of a symbol: ``(symbol, interval, from, to)`` to rows, ``None`` for a 404.
Bars = Callable[[str, str, int, int], "list[list[float]] | dict[str, str] | None"]


def steady(symbol: str, interval: str, first: int, last: int) -> list[list[float]]:
    """A bar at each step of the clock in ``[first, last]``, at the same price."""
    step = INTERVAL_SECONDS[interval] * 1000
    opened = range(-(-first // step) * step, last + 1, step)
    return [[at, 100.0, 101.0, 99.0, 100.5, 10.0] for at in opened][:LIMIT]


class Answers:
    """The vendor's server. ``symbols`` is by market, or by ``market?group``; every request is kept."""

    def __init__(
        self,
        symbols: Mapping[str, Sequence[str | dict[str, Any]]] | None = None,
        values: Mapping[str, Mapping[str, Any]] | None = None,
        bars: Bars = steady,
        prices: Mapping[str, float] | None = None,
        refused: Sequence[str] = (),
    ) -> None:
        self.symbols = dict(symbols or {})
        self.values = dict(values or {})
        self.bars = bars
        self.prices = dict(prices or {})
        self.refused = refused  # the symbols whose bars it answers with a 400
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        _, market, what = request.url.path.split("/")
        query = request.url.params
        if what == "symbols":
            key = f"{market}?{query['group']}" if "group" in query else market
            rows = [s if isinstance(s, dict) else {"symbol": s} for s in self.symbols[key]]
            return httpx.Response(200, json=rows)
        if what == "values":
            return httpx.Response(200, json=self.values.get(market, {}))
        if what == "quotes":
            asked = query["symbols"].split(",")
            found = [{"symbol": s, "price": self.prices[s]} for s in asked if s in self.prices]
            return httpx.Response(200, json=[{**q, "change": 1.5, "volume": 10} for q in found])
        if query["symbol"] in self.refused:
            return httpx.Response(400, json={"error": "Invalid symbol."})
        found_bars = self.bars(
            query["symbol"], query["interval"], int(query["from"]), int(query["to"])
        )
        if found_bars is None:
            return httpx.Response(404, json={"error": "no such symbol"})
        return httpx.Response(200, json=found_bars)

    def http(self, cancel: Any = None, log: Any = None) -> Http:
        return Http(httpx.MockTransport(self), cancel=cancel, log=log, sleep=lambda seconds: None)

    def asked(self, what: str = "bars") -> list[str]:
        """The symbols of each request for ``what``, else its market."""
        found = [r.url for r in self.requests if r.url.path.endswith(f"/{what}")]
        return [url.params.get("symbol") or url.path.split("/")[1] for url in found]
