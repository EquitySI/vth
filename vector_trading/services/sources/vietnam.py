"""The Vietnam market: stocks (HOSE, HNX, UPCOM), ETFs, VN30 futures and indices.

Uses public market-data endpoints (no key). Verified behaviour:

* prices are quoted in **thousand VND** and are multiplied by 1,000;
* daily bars are dated at 00:00 UTC of the trading day and end at the 15:00 Asia/Ho_Chi_Minh close
  (08:00 UTC); intraday bars carry their **start** time;
* intraday history reaches back only about 31 days, whatever the resolution, and a longer request
  returns no bars at all, so the planner clamps the period;
* index and futures quotes are points; a futures contract is worth points x 100,000 VND.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading.services.sources.base import (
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
    Source,
    SymbolInfo,
    daily_end,
    windows,
)

HISTORY = "https://iboard-api.ssi.com.vn/statistics/charts/history"
QUERY = "https://iboard-query.ssi.com.vn/stock"
INTRADAY_DEPTH_DAYS = 31
LOCAL = timedelta(hours=7)  # Asia/Ho_Chi_Minh
_RESOLUTION = {"1m": "1", "1d": "1D"}
_SECONDS = {"1m": 60}
_ALL = ("1m", "1d")

_HOSE_GROUPS = [
    ("VN30", "VN30: 30 largest, most liquid"),
    ("VN100", "VN100: top 100"),
    ("VNMID", "VNMidCap"),
    ("VNSML", "VNSmallCap"),
    ("VNDIAMOND", "VN Diamond"),
    ("VNFINLEAD", "VN Fin Lead"),
    ("VNX50", "VNX50"),
    ("VNALL", "VN All Share"),
]
_FUTURES = [
    ("VN30F1M", "VN30 index future, nearest month"),
    ("VN30F2M", "VN30 index future, second month"),
    ("VN30F1Q", "VN30 index future, nearest quarter"),
    ("VN30F2Q", "VN30 index future, second quarter"),
]
_INDICES = [
    ("VNINDEX", "VN-Index"),
    ("VN30", "VN30"),
    ("VN100", "VN100"),
    ("HNXIndex", "HNX-Index"),
    ("HNX30", "HNX30"),
]
_ETFS = [
    ("E1VFVN30", "VFMVN30 ETF"),
    ("FUEVFVND", "VFMVN Diamond ETF"),
    ("FUESSV30", "VN30 ETF"),
    ("FUEMAV30", "MAFM VN30 ETF"),
]


class VietnamSource(Source):
    id = "vietnam"
    name = "Vietnam market"
    description = "Vietnamese stocks, ETFs, VN30 futures and indices, with realtime quotes."
    notes = (
        "Prices are converted from thousand VND to VND.",
        f"Intraday history reaches back about {INTRADAY_DEPTH_DAYS} days; daily history goes back more than a decade.",
        "Futures are continuous contracts quoted in points; the download scales them by 100,000 so one "
        "contract is its value in VND (Spec 27 section 2).",
        "Indices are data only: they cannot be traded.",
        "Realtime quotes (last price, change, volume) are available for stocks, ETFs and indices; "
        "futures use the last one-minute bar.",
    )
    markets = (
        Market(
            "hose",
            "HOSE stocks",
            "stock",
            "VND",
            "Asia/Ho_Chi_Minh",
            _ALL,
            True,
            True,
            None,
            "Ho Chi Minh Stock Exchange (about 410 stocks). Covered warrants are excluded.",
            "vn_stock_hose",
            close=VN_CLOSE,
        ),
        Market(
            "hnx",
            "HNX stocks",
            "stock",
            "VND",
            "Asia/Ho_Chi_Minh",
            _ALL,
            True,
            True,
            None,
            "Hanoi Stock Exchange (about 300 stocks).",
            "vn_stock_hnx",
            close=VN_CLOSE,
        ),
        Market(
            "upcom",
            "UPCOM stocks",
            "stock",
            "VND",
            "Asia/Ho_Chi_Minh",
            _ALL,
            True,
            True,
            None,
            "Unlisted Public Company Market (about 800 stocks).",
            "vn_stock_upcom",
            close=VN_UPCOM_CLOSE,
        ),
        Market(
            "etf",
            "ETFs",
            "etf",
            "VND",
            "Asia/Ho_Chi_Minh",
            _ALL,
            True,
            True,
            None,
            "Exchange-traded funds listed on HOSE.",
            "vn_stock_hose",
            close=VN_CLOSE,
        ),
        Market(
            "futures",
            "VN30 futures",
            "future",
            "VND",
            "Asia/Ho_Chi_Minh",
            _ALL,
            True,
            True,
            100_000.0,
            "Index futures on the VN30, continuous contracts (shorting is possible).",
            "vn_futures_vn30",
            close=VN_CLOSE,
        ),
        Market(
            "index",
            "Indices (data only)",
            "index",
            "points",
            "Asia/Ho_Chi_Minh",
            _ALL,
            True,
            False,
            None,
            "Market indices. They cannot be traded; use them as a benchmark or a signal.",
            None,
            close=VN_CLOSE,
        ),
    )
    min_delay = 0.15
    _cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    # ---- symbols -----------------------------------------------------------------------------

    def _list(self, path: str) -> list[dict[str, Any]]:
        cached = VietnamSource._cache.get(path)
        if cached and time.monotonic() - cached[0] < 1800:
            return cached[1]
        data = (self.http.get_json(f"{QUERY}/{path}") or {}).get("data") or []
        VietnamSource._cache[path] = (time.monotonic(), data)
        return data

    def groups(self, market: Market) -> list[Group]:
        if market.id == "hose":
            return [Group(i, n) for i, n in _HOSE_GROUPS]
        if market.id == "hnx":
            return [Group("HNX30", "HNX30: 30 largest")]
        return []

    def symbols(
        self, market: Market, group: str | None = None, query: str | None = None, limit: int = 200
    ) -> list[SymbolInfo]:
        q = (query or "").upper()
        if market.id in ("futures", "index", "etf"):
            table = {"futures": _FUTURES, "index": _INDICES, "etf": _ETFS}[market.id]
            kind = {"futures": "future", "index": "index", "etf": "etf"}[market.id]
            return [
                SymbolInfo(s, n, "HNX" if market.id == "futures" else "", kind, market.tradable)
                for s, n in table
                if not q or q in s or q in n.upper()
            ][:limit]
        rows = self._list(f"group/{group}") if group else self._list(f"exchange/{market.id}")
        out = []
        for r in rows:
            if r.get("stockType") not in ("s", "m", None):
                continue  # covered warrants ('w') and ETFs ('e') have their own markets
            symbol = r.get("stockSymbol") or ""
            name = r.get("companyNameVi") or r.get("companyNameEn") or ""
            if q and q not in symbol and q not in name.upper():
                continue
            out.append(SymbolInfo(symbol, name, str(r.get("exchange", market.id)).upper(), "stock"))
        out.sort(key=lambda i: i.symbol)
        return out[:limit]

    # ---- download ----------------------------------------------------------------------------

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        market = self.check(request)
        start = request.start
        if request.interval != "1d":
            floor = datetime.now(UTC) - timedelta(days=INTRADAY_DEPTH_DAYS)
            if start < floor:
                request.extra["clamped_start"] = floor.isoformat()
                start = floor
            span = timedelta(days=INTRADAY_DEPTH_DAYS)
        else:
            span = timedelta(days=365 * 4)
        _ = market
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        try:
            payload = self.http.get_json(
                HISTORY,
                {
                    "resolution": _RESOLUTION[request.interval],
                    "symbol": chunk.symbol,
                    "from": int(chunk.start.timestamp()),
                    "to": int(chunk.end.timestamp()),
                },
            )
        except NotFound:
            return []
        data = (payload or {}).get("data") or {}
        stamps = data.get("t") or []
        if not stamps:
            return []
        market = self.market(request.market)
        factor = 1000.0 if market.kind in ("stock", "etf") else 1.0
        out: list[Bar] = []
        for i, ts in enumerate(stamps):
            moment = datetime.fromtimestamp(ts, UTC)
            end = (
                daily_end((moment + LOCAL).date(), VN_TIMEZONE, market.close)
                if request.interval == "1d"
                else moment + timedelta(seconds=_SECONDS[request.interval])
            )
            out.append(
                Bar(
                    end,
                    float(data["o"][i]) * factor,
                    float(data["h"][i]) * factor,
                    float(data["l"][i]) * factor,
                    float(data["c"][i]) * factor,
                    float(data["v"][i]),
                )
            )
        return out

    # ---- realtime ----------------------------------------------------------------------------

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """Last price, change and volume. The snapshot endpoints quote VND (not thousands)."""
        if market.kind == "future":
            return super().quotes(market, symbols)
        now = datetime.now(UTC)
        out: list[Quote] = []
        for symbol in symbols:
            try:
                if market.kind == "index":
                    data = (
                        self.http.get_json(f"{QUERY.rsplit('/', 1)[0]}/exchange-index/{symbol}")
                        or {}
                    ).get("data")
                    if data:
                        out.append(
                            Quote(
                                symbol,
                                float(data["indexValue"]),
                                float(data.get("changePercent") or 0.0),
                                float(data.get("allQty") or 0.0),
                                now,
                                "",
                            )
                        )
                    continue
                data = (self.http.get_json(f"{QUERY}/{symbol}") or {}).get("data")
            except NotFound:
                continue
            if not data:
                continue
            price = data.get("matchedPrice") or data.get("priorClosePrice") or data.get("refPrice")
            if not price:
                continue
            out.append(
                Quote(
                    symbol,
                    float(price),
                    float(data.get("priceChangePercent") or 0.0),
                    float(data.get("stockVol") or 0.0),
                    now,
                    str(data.get("exchangeSession") or ""),
                )
            )
        return out
