"""Bybit spot and USDT-margined linear perpetual historical OHLCV (public REST v5, no auth)."""

from __future__ import annotations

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

__all__ = ["BybitSource"]

BASE = "https://api.bybit.com"
KLINES = 1000  # /v5/market/kline maximum limit per request
_INTERVAL = {"1m": "1", "1d": "D"}
_CATEGORY = {"spot-usdt": "spot", "perp-usdt": "linear"}
_MAJORS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "BNBUSDT")


def _check_result(payload: Any, context: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ConfigError(f"Bybit returned unexpected payload for {context}.")
    ret_code = payload.get("retCode")
    if ret_code not in (None, 0):
        raise ConfigError(f"Bybit: {payload.get('retMsg') or payload} ({context}).")
    result = payload.get("result")
    return result if isinstance(result, dict) else {}


class BybitSource(Source):
    """Bybit v5 public market data source for ``spot-usdt`` and ``perp-usdt`` (linear)."""

    id = "bybit"
    name = "Bybit"
    description = (
        "Crypto spot and USDT-margined linear perpetual futures from Bybit v5 public market data."
    )
    notes = (
        "Public endpoints only. Prices are in USDT.",
        "Spot and linear perpetuals share symbols such as BTCUSDT; the panel names perpetuals BTCUSDT.PERP.",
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
            description="USDT-margined linear perpetual contracts. Panel names them BTCUSDT.PERP.",
            profile="binance_perp",
            suffix=".PERP",
        ),
    )
    min_delay = 0.1

    def __init__(self, http: Http | None = None) -> None:
        super().__init__(http)
        self._info: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def groups(self, market: Market) -> list[Group]:
        return [Group("MAJORS", "BTC, ETH, SOL, XRP, DOGE, BNB")]

    def _instruments(self, market: Market) -> list[dict[str, Any]]:
        cached = self._info.get(market.id)
        if cached and time.monotonic() - cached[0] < 3600:
            return cached[1]
        category = _CATEGORY[market.id]
        rows: list[dict[str, Any]] = []
        cursor = ""
        seen_cursors: set[str] = set()
        while True:
            params: dict[str, Any] = {"category": category, "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            payload = self.http.get_json(f"{BASE}/v5/market/instruments-info", params)
            result = _check_result(payload, f"instruments-info {category}")
            page_rows = result.get("list") or []
            rows.extend(r for r in page_rows if isinstance(r, dict))
            next_cursor = str(result.get("nextPageCursor") or "")
            if not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        self._info[market.id] = (time.monotonic(), rows)
        return rows

    def symbols(
        self,
        market: Market,
        group: str | None = None,
        query: str | None = None,
        limit: int = 200,
    ) -> list[SymbolInfo]:
        q = (query or "").strip().upper()
        out: list[SymbolInfo] = []
        for row in self._instruments(market):
            if row.get("status", "Trading") != "Trading":
                continue
            if row.get("quoteCoin") != "USDT":
                continue
            if (
                market.id == "perp-usdt"
                and row.get("contractType", "LinearPerpetual") != "LinearPerpetual"
            ):
                continue
            sym = str(row.get("symbol") or "")
            if not sym:
                continue
            if group == "MAJORS" and sym not in _MAJORS:
                continue
            base = str(row.get("baseCoin") or sym.removesuffix("USDT"))
            name = f"{base}/USDT"
            if q and q not in sym.upper() and q not in name.upper():
                continue
            out.append(SymbolInfo(sym, name, "BYBIT", market.kind, market.tradable))
        out.sort(key=lambda item: (item.symbol not in _MAJORS, item.symbol))
        return out[:limit]

    def rank(self, market: Market, http: Http) -> list[Ranked]:
        """Every tradable pair by its 24-hour turnover in USDT."""
        self.http = http
        listed = self.symbols(market, limit=100_000)
        category = _CATEGORY[market.id]
        payload = http.get_json(f"{BASE}/v5/market/tickers", {"category": category})
        rows = _check_result(payload, f"tickers {category}").get("list") or []
        values = {
            str(row.get("symbol")): traded_value(row.get("turnover24h"))
            for row in rows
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
        category = _CATEGORY[request.market]
        start_ms = int(chunk.start.timestamp() * 1000)
        end_ms = int(chunk.end.timestamp() * 1000)
        try:
            payload = self.http.get_json(
                f"{BASE}/v5/market/kline",
                {
                    "category": category,
                    "symbol": chunk.symbol,
                    "interval": _INTERVAL[request.interval],
                    "start": start_ms,
                    "end": end_ms - 1,
                    "limit": KLINES,
                },
            )
        except NotFound:
            return []
        result = _check_result(payload, f"symbol {chunk.symbol}")
        rows = result.get("list") or []
        cutoff = datetime.now(UTC) + timedelta(seconds=1)
        by_end: dict[datetime, Bar] = {}
        for row in rows:
            open_ms = int(row[0])
            if open_ms < start_ms or open_ms >= end_ms:
                continue
            end = datetime.fromtimestamp(open_ms / 1000 + seconds, UTC)
            if end > cutoff:
                continue
            by_end[end] = Bar(
                end,
                float(row[1]),
                float(row[2]),
                float(row[3]),
                float(row[4]),
                float(row[5]),
            )
        return [by_end[k] for k in sorted(by_end)]

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """Latest price, 24h change and turnover from Bybit v5 market tickers."""
        category = _CATEGORY[market.id]
        payload = self.http.get_json(f"{BASE}/v5/market/tickers", {"category": category})
        result = _check_result(payload, f"tickers {category}")
        wanted = {s.upper() for s in symbols}
        ts_raw = payload.get("time") if isinstance(payload, dict) else None
        at = datetime.fromtimestamp(int(ts_raw) / 1000, UTC) if ts_raw else datetime.now(UTC)
        out: list[Quote] = []
        for row in result.get("list") or []:
            if not isinstance(row, dict):
                continue
            sym = str(row.get("symbol") or "")
            if sym.upper() not in wanted:
                continue
            last_raw = row.get("lastPrice")
            if not last_raw:
                continue
            change_pct = float(row.get("price24hPcnt") or 0.0) * 100.0
            volume = float(row.get("turnover24h") or row.get("volume24h") or 0.0)
            out.append(Quote(sym, float(last_raw), change_pct, volume, at, ""))
        return out
