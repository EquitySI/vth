"""OKX spot and USDT-margined perpetual swap historical OHLCV (public REST v5, no auth)."""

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

__all__ = ["OkxSource"]

BASE = "https://www.okx.com"
KLINES = 100  # /api/v5/market/history-candles maximum per request
_BAR = {"1m": "1m", "1d": "1Dutc"}
_INST_TYPE = {"spot-usdt": "SPOT", "perp-usdt": "SWAP"}
_MAJORS = {
    "spot-usdt": ("BTC-USDT", "ETH-USDT", "SOL-USDT", "XRP-USDT", "DOGE-USDT"),
    "perp-usdt": (
        "BTC-USDT-SWAP",
        "ETH-USDT-SWAP",
        "SOL-USDT-SWAP",
        "XRP-USDT-SWAP",
        "DOGE-USDT-SWAP",
    ),
}


def _check_envelope(payload: Any, context: str) -> list[Any]:
    if not isinstance(payload, dict):
        raise ConfigError(f"OKX returned unexpected payload for {context}.")
    code = payload.get("code")
    if code not in (None, "0", 0):
        raise ConfigError(f"OKX: {payload.get('msg') or payload} ({context}).")
    data = payload.get("data")
    return list(data) if isinstance(data, list) else []


class OkxSource(Source):
    """OKX public market data source for ``spot-usdt`` and ``perp-usdt`` (SWAP)."""

    id = "okx"
    name = "OKX"
    description = "Crypto spot and USDT-margined perpetual swaps from OKX public v5 market data."
    notes = (
        "Public endpoints only. Prices are in USDT.",
        "Daily bars use 1Dutc so bar ends align with 00:00 UTC.",
        "Historical candles use /market/history-candles and fall back to /market/candles for recent bars.",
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
            description="Spot pairs quoted in USDT (e.g. BTC-USDT).",
            profile="binance_spot",
        ),
        Market(
            "perp-usdt",
            "Perpetual swaps, USDT-margined",
            "future",
            "USDT",
            "UTC",
            ("1m", "1d"),
            tradable=True,
            description="USDT-margined perpetual swap contracts (e.g. BTC-USDT-SWAP).",
            profile="binance_perp",
        ),
    )
    min_delay = 0.12

    def __init__(self, http: Http | None = None) -> None:
        super().__init__(http)
        self._info: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def groups(self, market: Market) -> list[Group]:
        return [Group("MAJORS", "BTC, ETH, SOL, XRP, DOGE")]

    def _instruments(self, market: Market) -> list[dict[str, Any]]:
        cached = self._info.get(market.id)
        if cached and time.monotonic() - cached[0] < 3600:
            return cached[1]
        inst_type = _INST_TYPE[market.id]
        payload = self.http.get_json(f"{BASE}/api/v5/public/instruments", {"instType": inst_type})
        rows = [
            row
            for row in _check_envelope(payload, f"instruments {inst_type}")
            if isinstance(row, dict) and row.get("state", "live") == "live"
        ]
        self._info[market.id] = (time.monotonic(), rows)
        return rows

    def symbols(
        self,
        market: Market,
        group: str | None = None,
        query: str | None = None,
        limit: int = 200,
    ) -> list[SymbolInfo]:
        majors = _MAJORS.get(market.id, ())
        q = (query or "").strip().upper()
        out: list[SymbolInfo] = []
        for row in self._instruments(market):
            inst_id = str(row.get("instId") or "")
            if not inst_id:
                continue
            if market.id == "spot-usdt":
                quote = row.get("quoteCcy")
                if quote != "USDT" and not (quote is None and inst_id.endswith("-USDT")):
                    continue
                base = str(row.get("baseCcy") or inst_id.split("-")[0])
                name = f"{base}/USDT"
            else:
                settle = row.get("settleCcy")
                if settle != "USDT" and not (settle is None and inst_id.endswith("-USDT-SWAP")):
                    continue
                if row.get("ctType", "linear") != "linear":
                    continue
                base = str(row.get("ctValCcy") or row.get("baseCcy") or inst_id.split("-")[0])
                name = f"{base}/USDT Perp"
            if group == "MAJORS" and inst_id not in majors:
                continue
            if q and q not in inst_id.upper() and q not in name.upper():
                continue
            out.append(SymbolInfo(inst_id, name, "OKX", market.kind, market.tradable))
        out.sort(key=lambda item: (item.symbol not in majors, item.symbol))
        return out[:limit]

    def rank(self, market: Market, http: Http) -> list[Ranked]:
        """Every live instrument by its 24-hour traded value in USDT: a spot pair's quote
        volume, a swap's base volume times its last price."""
        self.http = http
        listed = self.symbols(market, limit=100_000)
        inst_type = _INST_TYPE[market.id]
        payload = http.get_json(f"{BASE}/api/v5/market/tickers", {"instType": inst_type})
        values: dict[str, float | None] = {}
        for row in _check_envelope(payload, f"tickers {inst_type}"):
            if not isinstance(row, dict):
                continue
            # ``volCcy24h`` is in the quote currency for spot and the base currency for a swap
            price = row.get("last") if inst_type == "SWAP" else 1
            values[str(row.get("instId"))] = traded_value(row.get("volCcy24h"), price)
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
        start_ms = int(chunk.start.timestamp() * 1000)
        end_ms = int(chunk.end.timestamp() * 1000)
        params = {
            "instId": chunk.symbol,
            "bar": _BAR[request.interval],
            "after": str(end_ms),
            "limit": str(KLINES),
        }
        try:
            payload = self.http.get_json(f"{BASE}/api/v5/market/history-candles", params)
        except NotFound:
            return []
        rows = _check_envelope(payload, f"symbol {chunk.symbol}")
        now = datetime.now(UTC)
        need_recent = not rows
        if rows and chunk.end >= now - timedelta(days=2):
            newest_ms = max(int(r[0]) for r in rows)
            cutoff_ms = int(
                (min(chunk.end, now) - timedelta(seconds=seconds * 2)).timestamp() * 1000
            )
            if newest_ms < cutoff_ms:
                need_recent = True
        if need_recent:
            try:
                recent_payload = self.http.get_json(f"{BASE}/api/v5/market/candles", params)
                rows = [*rows, *_check_envelope(recent_payload, f"symbol {chunk.symbol}")]
            except NotFound:
                pass
        by_end: dict[datetime, Bar] = {}
        cutoff = now + timedelta(seconds=1)
        is_swap = request.market == "perp-usdt"
        for row in rows:
            open_ms = int(row[0])
            if open_ms < start_ms or open_ms >= end_ms:
                continue
            end = datetime.fromtimestamp(open_ms / 1000 + seconds, UTC)
            if end > cutoff:
                continue
            # OKX SWAP row[5] is contract count; row[6] (volCcy) is base-coin volume.
            vol_idx = 6 if is_swap and len(row) > 6 else 5
            by_end[end] = Bar(
                end,
                float(row[1]),
                float(row[2]),
                float(row[3]),
                float(row[4]),
                float(row[vol_idx]),
            )
        return [by_end[k] for k in sorted(by_end)]

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """Latest price, 24h change and 24h volume (quote for spot, base for SWAP) from OKX market tickers."""
        inst_type = _INST_TYPE[market.id]
        payload = self.http.get_json(f"{BASE}/api/v5/market/tickers", {"instType": inst_type})
        rows = _check_envelope(payload, f"tickers {inst_type}")
        wanted = {s.upper() for s in symbols}
        now = datetime.now(UTC)
        out: list[Quote] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            inst_id = str(row.get("instId") or "")
            if inst_id.upper() not in wanted:
                continue
            last_raw = row.get("last")
            if not last_raw:
                continue
            last = float(last_raw)
            open24 = float(row.get("open24h") or 0.0)
            change_pct = 100.0 * (last - open24) / open24 if open24 > 0 else 0.0
            vol = float(row.get("volCcy24h") or row.get("vol24h") or 0.0)
            ts_raw = row.get("ts")
            at = datetime.fromtimestamp(int(ts_raw) / 1000, UTC) if ts_raw else now
            out.append(Quote(inst_id, last, change_pct, vol, at, ""))
        return out
