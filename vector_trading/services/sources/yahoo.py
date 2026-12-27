"""Yahoo Finance chart data: stocks, ETFs, FX and crypto worldwide (unofficial public endpoint)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading.services.sources.base import (
    Bar,
    Chunk,
    DownloadRequest,
    Market,
    NotFound,
    Source,
    SymbolInfo,
    windows,
)

CHART = "https://query1.finance.yahoo.com/v8/finance/chart"
SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"
_RANGE_DAYS = {"1m": 7, "1d": 36500}
_SECONDS = {"1m": 60, "1d": 86400}


class YahooSource(Source):
    id = "yahoo"
    name = "Yahoo Finance"
    description = "Global stocks, ETFs, indices, FX and crypto. Type a ticker such as AAPL, ^GSPC, EURUSD=X, BTC-USD."
    notes = (
        "Unofficial public endpoint: it may rate-limit or change; check Yahoo's terms before relying on it.",
        "Daily bars end at 00:00 UTC of the next day so symbols of different exchanges line up. "
        "Prices are as quoted by Yahoo (split-adjusted, not dividend-adjusted).",
        "Intraday history is limited: 1m about 7 days. Larger minute bars (60m, 120m) are resampled from 1m.",
    )
    markets = (
        Market(
            "global",
            "Global (any ticker)",
            "any",
            "USD",
            "UTC",
            ("1m", "1d"),
            description="Any ticker Yahoo knows. Search by name or type the ticker.",
        ),
    )
    min_delay = 0.4
    hosts = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")

    def download_hosts(self, market_id: str) -> tuple[str, ...]:
        """Only the chart host; the other one answers the symbol search."""
        return self.hosts[:1]

    def symbols(self, market, group=None, query=None, limit=200):  # type: ignore[no-untyped-def]
        if not query:
            return []
        data = self.http.get_json(
            SEARCH, {"q": query, "quotesCount": min(limit, 25), "newsCount": 0}
        )
        return [
            SymbolInfo(
                q["symbol"],
                q.get("shortname") or q.get("longname") or "",
                q.get("exchDisp") or q.get("exchange") or "",
                (q.get("quoteType") or "stock").lower(),
            )
            for q in data.get("quotes", [])
            if q.get("symbol")
        ]

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        span = timedelta(days=_RANGE_DAYS[request.interval])
        start = max(request.start, request.end - span)
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        try:
            data: Any = self.http.get_json(
                f"{CHART}/{chunk.symbol}",
                {
                    "interval": request.interval,
                    "period1": int(chunk.start.timestamp()),
                    "period2": int(chunk.end.timestamp()),
                    "events": "div,splits",
                },
            )
        except NotFound:
            return []
        result = (data.get("chart") or {}).get("result") or []
        if not result:
            return []
        node = result[0]
        quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
        stamps = node.get("timestamp") or []
        out: list[Bar] = []
        seconds = _SECONDS[request.interval]
        for i, ts in enumerate(stamps):
            o, h, lo, c = (
                quote.get(k, [None] * len(stamps))[i] for k in ("open", "high", "low", "close")
            )
            if None in (o, h, lo, c):
                continue
            v = (quote.get("volume") or [0] * len(stamps))[i] or 0
            if request.interval == "1d":
                day = datetime.fromtimestamp(ts + (node.get("meta") or {}).get("gmtoffset", 0), UTC)
                end = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)
            else:
                end = datetime.fromtimestamp(ts + seconds, UTC)
            out.append(Bar(end, float(o), float(h), float(lo), float(c), float(v)))
        return out
