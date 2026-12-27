"""Binance spot klines (public market data only: no keys, no orders, Spec 14 section 6)."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    Bar,
    Chunk,
    DownloadRequest,
    Group,
    Http,
    Market,
    NotFound,
    Quote,
    Ranked,
    Source,
    SymbolInfo,
    by_value,
    traded_value,
    windows,
)

BASE = "https://data-api.binance.vision"  # public market-data mirror of api.binance.com
FUTURES = "https://fapi.binance.com"  # USD-M perpetual futures, public market data
KLINES = 1000  # bars per request (the API maximum is 1000 spot, 1500 futures)


class BinanceSource(Source):
    id = "binance"
    name = "Binance"
    description = (
        "Crypto spot and USDT-margined perpetual futures klines from Binance public market data."
    )
    notes = (
        "Public endpoints only. Prices are in the quote asset (USDT).",
        "Crypto is outside the Vietnamese regulated markets; use it for research and for 24/7 data.",
    )
    markets = (
        Market(
            "spot-usdt",
            "Spot, USDT pairs",
            "crypto",
            "USDT",
            "UTC",
            ("1m", "1d"),
            tradable=True,
            description="Spot pairs quoted in USDT.",
            profile="binance_spot",
        ),
        Market(
            "perp-usdt",
            "Perpetual futures, USDT-margined",
            "future",
            "USDT",
            "UTC",
            ("1m", "1d"),
            tradable=True,
            description="USDT-margined perpetual contracts. Same symbols as spot, so the panel names "
            "them BTCUSDT.PERP.",
            profile="binance_perp",
            suffix=".PERP",
        ),
    )
    min_delay = 0.12
    hosts = ("data-api.binance.vision", "fapi.binance.com")

    def download_hosts(self, market_id: str) -> tuple[str, ...]:
        """Perpetual futures have a host of their own; every other market is on the spot host."""
        return self.hosts[1:] if market_id.startswith("perp") else self.hosts[:1]

    _info: dict[str, tuple[float, list[dict[str, Any]]]] = {}  # per market, shared by instances

    def groups(self, market: Market) -> list[Group]:
        return [Group("MAJORS", "BTC, ETH, BNB, SOL, XRP")]

    def _exchange_info(self, market: Market) -> list[dict[str, Any]]:
        cached = BinanceSource._info.get(market.id)
        if cached and time.monotonic() - cached[0] < 3600:
            return cached[1]
        if market.id == "perp-usdt":
            data = self.http.get_json(f"{FUTURES}/fapi/v1/exchangeInfo")
            rows = [
                s
                for s in data.get("symbols", [])
                if s.get("status") == "TRADING" and s.get("contractType") == "PERPETUAL"
            ]
        else:
            data = self.http.get_json(f"{BASE}/api/v3/exchangeInfo")
            rows = [s for s in data.get("symbols", []) if s.get("status") == "TRADING"]
        BinanceSource._info[market.id] = (time.monotonic(), rows)
        return rows

    def symbols(
        self, market: Market, group: str | None = None, query: str | None = None, limit: int = 200
    ) -> list[SymbolInfo]:
        majors = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]
        out = []
        for s in self._exchange_info(market):
            if s.get("quoteAsset") != "USDT":
                continue
            if market.id == "spot-usdt" and not s.get("isSpotTradingAllowed", True):
                continue
            sym = s["symbol"]
            if group == "MAJORS" and sym not in majors:
                continue
            if query and query.upper() not in sym:
                continue
            out.append(SymbolInfo(sym, f"{s.get('baseAsset')}/USDT", "BINANCE", market.kind))
        out.sort(key=lambda i: (i.symbol not in majors, i.symbol))
        return out[:limit]

    def rank(self, market: Market, http: Http) -> list[Ranked]:
        """Every tradable pair by its quote volume of the 24-hour tickers."""
        self.http = self._bound(http)
        listed = self.symbols(market, limit=100_000)
        url = (
            f"{FUTURES}/fapi/v1/ticker/24hr"
            if market.id == "perp-usdt"
            else f"{BASE}/api/v3/ticker/24hr"
        )
        values = {
            str(row.get("symbol")): traded_value(row.get("quoteVolume"))
            for row in self.http.get_json(url) or []
            if isinstance(row, dict)
        }
        return by_value(listed, values)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        span = timedelta(seconds=INTERVAL_SECONDS[request.interval] * KLINES)
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(request.start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        seconds = INTERVAL_SECONDS[request.interval]
        try:
            url = (
                f"{FUTURES}/fapi/v1/klines"
                if request.market == "perp-usdt"
                else f"{BASE}/api/v3/klines"
            )
            rows = self.http.get_json(
                url,
                {
                    "symbol": chunk.symbol,
                    "interval": request.interval,
                    "startTime": int(chunk.start.timestamp() * 1000),
                    "endTime": int(chunk.end.timestamp() * 1000) - 1,
                    "limit": KLINES,
                },
            )
        except NotFound:
            return []
        if isinstance(rows, dict):  # {"code": -1121, "msg": "Invalid symbol."}
            raise ConfigError(f"Binance: {rows.get('msg', rows)} (symbol {chunk.symbol}).")
        out = []
        for k in rows:
            end = datetime.fromtimestamp(k[0] / 1000 + seconds, UTC)
            if end > datetime.now(UTC) + timedelta(seconds=1):
                continue  # the bar that is still forming
            out.append(Bar(end, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
        return out

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """Last traded price and the 24-hour change, one request for all symbols."""
        wanted = [s.upper() for s in symbols]
        if market.id == "perp-usdt":
            data = [
                row
                for row in self.http.get_json(f"{FUTURES}/fapi/v1/ticker/24hr") or []
                if row.get("symbol") in wanted
            ]
        else:
            data = self.http.get_json(
                f"{BASE}/api/v3/ticker/24hr",
                {"symbols": json.dumps(wanted, separators=(",", ":"))},
            )
        now = datetime.now(UTC)
        return [
            Quote(
                row["symbol"],
                float(row["lastPrice"]),
                float(row.get("priceChangePercent") or 0.0),
                float(row.get("quoteVolume") or 0.0),
                now,
                "",
            )
            for row in data or []
        ]
