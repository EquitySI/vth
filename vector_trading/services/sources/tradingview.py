"""TradingView quote scanner: stocks, futures, FX and crypto worldwide (unofficial public endpoint).

One request per symbol: ``POST https://scanner.tradingview.com/global/scan``. The body holds the
symbol and the column names, nothing else; there is no login, key or cookie. The scanner serves
recent bars only: the last three daily bars, and for an intraday size the latest bar.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.sources.base import (
    Bar,
    Chunk,
    DownloadRequest,
    Market,
    NotFound,
    Source,
    daily_end,
)

HOST = "scanner.tradingview.com"
SCREENER = "global"
SCAN = f"https://{HOST}/{SCREENER}/scan"

#: The scanner's suffix of an intraday size, in minutes. ``|1D`` answers null, and ``col|15[1]`` too:
#: an intraday column holds the latest bar only.
_INTRADAY = {
    "1m": "1",
    "5m": "5",
    "15m": "15",
    "30m": "30",
    "60m": "60",
    "120m": "120",
    "240m": "240",
}
_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "60m": 60, "120m": 120, "240m": 240}
#: How many daily bars the scanner holds: ``col``, ``col[1]`` and ``col[2]``; ``col[3]`` is null.
DAILY_BARS = 3
_FIELDS = ("open", "high", "low", "close", "volume", "time")
#: A daily bar that opens at or after this local hour belongs to the next date (FX, futures).
_EVENING = 16
_SYMBOL = re.compile(r"[A-Z0-9_]+:[A-Z0-9_.!&-]+")


def _columns(interval: str) -> list[str]:
    """The column names of one request, ending with the exchange's time zone."""
    if interval == "1d":
        names = [f"{f}[{n}]" if n else f for n in range(DAILY_BARS) for f in _FIELDS]
    else:
        names = [f"{f}|{_INTRADAY[interval]}" for f in _FIELDS]
    return [*names, "timezone"]


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class TradingViewSource(Source):
    id = "tradingview"
    name = "TradingView"
    description = (
        "Global stocks, futures, FX and crypto, recent bars only. "
        "Type EXCHANGE:TICKER such as NASDAQ:AAPL, BINANCE:BTCUSDT, HOSE:VNM."
    )
    notes = (
        "Unofficial public endpoint (the quote scanner, no login or key): it may break, "
        "rate-limit or change; check TradingView's terms before relying on it.",
        "Quotes are delayed where the exchange requires it, often by 15 minutes.",
        "Recent bars only: the last 3 daily bars, and for an intraday size only the latest bar "
        "of each symbol. Use another source for history.",
        "Daily bars end at 00:00 UTC of the day after their trading day, as yahoo's do, because "
        "the global market mixes exchanges and has no single close (Spec 27 section 10.3). The "
        "trading day is read in the exchange's own time zone.",
        "Symbols are EXCHANGE:TICKER. A symbol the scanner does not know gives no bars.",
    )
    markets = (
        Market(
            SCREENER,
            "Global (EXCHANGE:TICKER)",
            "any",
            "USD",
            "UTC",
            ("1m", "5m", "15m", "30m", "60m", "120m", "240m", "1d"),
            description="Any symbol the scanner knows. Prices are in the listing currency.",
        ),
    )
    min_delay = 0.5
    #: The only host this source contacts (the manifest field ``hosts`` of Spec 41 section 5).
    hosts = (HOST,)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        for symbol in request.symbols:
            if not _SYMBOL.fullmatch(symbol):
                raise ConfigError(
                    f"'{symbol}' is not a TradingView symbol. Write EXCHANGE:TICKER, "
                    "such as NASDAQ:AAPL, BINANCE:BTCUSDT or HOSE:VNM."
                )
        return [Chunk(symbol, request.start, request.end) for symbol in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        columns = _columns(request.interval)
        try:
            data: Any = self.http.post_json(
                SCAN, {"symbols": {"tickers": [chunk.symbol]}, "columns": columns}
            )
        except NotFound as exc:
            raise DataError(
                f"{HOST} answered 404: the unofficial scanner endpoint may have changed."
            ) from exc
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise DataError(f"{HOST} answered something that is not a scan result.")
        values = next(
            (
                r["d"]
                for r in rows
                if isinstance(r, dict)
                and str(r.get("s", "")).upper() == chunk.symbol
                and isinstance(r.get("d"), list)
            ),
            None,
        )
        if values is None:
            return []
        values = [*values, *([None] * (len(columns) - len(values)))]
        zone = _zone(values[-1])
        count = DAILY_BARS if request.interval == "1d" else 1
        out: list[Bar] = []
        for n in range(count):
            o, h, lo, c, v, ts = (_number(x) for x in values[n * 6 : n * 6 + 6])
            if o is None or h is None or lo is None or c is None or ts is None:
                continue
            opened = datetime.fromtimestamp(ts, UTC)
            if request.interval == "1d":
                end = daily_end(_trading_day(opened, zone), "UTC", "24:00")
            else:
                end = opened + timedelta(minutes=_MINUTES[request.interval])
            if chunk.start < end <= chunk.end:
                out.append(Bar(end, o, h, lo, c, v or 0.0))
        return sorted(out, key=lambda b: b.end)


def _zone(name: Any) -> ZoneInfo:
    try:
        return ZoneInfo(name) if isinstance(name, str) else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")


def _trading_day(opened: datetime, zone: ZoneInfo) -> date:
    """The trading day of a daily bar that opened at ``opened``: its date in the exchange's zone,
    and the next date when it opened in the evening (from 16:00: FX and futures open the evening
    before their day)."""
    local = opened.astimezone(zone)
    return local.date() + timedelta(days=1) if local.hour >= _EVENING else local.date()
