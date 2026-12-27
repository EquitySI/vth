"""DNSE: Vietnamese stocks, VN30 futures and indices, with a realtime bar stream (Spec 27 section 2a).

Public market data of the DNSE web price board, no login:

* **History**: ``GET chart-api/v2/ohlcs/{stock|derivative|index}`` with ``symbol``,
  ``resolution`` (``1`` minute, ``1D`` day) and ``from``/``to`` in Unix seconds. One call returns the
  whole range as parallel arrays ``t o h l c v``. ``t`` is the bar **start**; a daily bar is dated
  at the trading day and ends at its market's close in Asia/Ho_Chi_Minh (14:45, UPCOM 15:00).
  Stock prices are in thousand VND (multiplied by 1,000 here); indices and futures are points (a
  futures contract is worth points x 100,000 VND).
* **Depth**: 1-minute stock bars go back about three months, 1-minute futures to 2019 and indices
  to 2020, daily bars to 2010-2014. Minutes without a trade have no bar.
* **Catalog**: ``chart-api/symbols?type=HOSE|HNX|UPCOM|VN30|VN100|HNX30|index``.
* **Realtime**: MQTT 5 over WebSocket (``wss://datafeed-krx.dnse.com.vn/wss``), anonymous, topic
  ``quotes/krx/mdds/v2/ohlc/{type}/{1|1D}/{symbol}`` (``+`` for every symbol), protobuf payload.
  A bar is re-sent on every trade of its minute with the open, high, low, close and volume so far;
  the broker also replays the last bar of every topic on subscribe. DNSE's LightSpeed feeds need a
  customer's sign-in and are not used: API V2 streams at ``ws-openapi.dnse.com.vn`` (WebSocket),
  the older V1 at ``datafeed-lts-krx.dnse.com.vn`` (MQTT).
"""

from __future__ import annotations

import struct
import time
from collections.abc import Iterator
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
    Http,
    Market,
    NotFound,
    Ranked,
    Source,
    StreamBar,
    SymbolInfo,
    daily_end,
    windows,
)
from vector_trading.services.sources.mqtt import MqttClient

CHART = "https://api.dnse.com.vn/chart-api"
FEED = "wss://datafeed-krx.dnse.com.vn/wss"
ORIGIN = "https://banggia.dnse.com.vn"
STOCK_MINUTE_DEPTH_DAYS = 95
LOCAL = timedelta(hours=7)  # Asia/Ho_Chi_Minh
_RESOLUTION = {"1m": "1", "1d": "1D"}
_TYPE = {
    "hose": "stock",
    "hnx": "stock",
    "upcom": "stock",
    "futures": "derivative",
    "index": "index",
}
_EXCHANGE = {"hose": "HOSE", "hnx": "HNX", "upcom": "UPCOM"}
_FUTURES = [
    ("VN30F1M", "VN30 index future, nearest month"),
    ("VN30F2M", "VN30 index future, second month"),
    ("VN30F1Q", "VN30 index future, nearest quarter"),
    ("VN30F2Q", "VN30 index future, second quarter"),
]
_GROUPS = {
    "hose": [("VN30", "VN30: 30 largest, most liquid"), ("VN100", "VN100: top 100")],
    "hnx": [("HNX30", "HNX30: 30 largest")],
}
_STOCK = ("hose", "hnx", "upcom")


def _factor(market: Market) -> float:
    return 1000.0 if market.kind in ("stock", "etf") else 1.0


def bar_end(interval: str, start: datetime, close: str = VN_CLOSE) -> datetime:
    """The end of the bar that starts at ``start``: a minute later, or the market's ``close`` on
    the trading day (the Vietnamese calendar date of ``start``) for a daily bar."""
    if interval == "1m":
        return start + timedelta(minutes=1)
    day = (start + LOCAL).date()
    return daily_end(day, VN_TIMEZONE, close)


# ---- protobuf --------------------------------------------------------------------------------


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        byte = buf[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, i
        shift += 7


def fields(buf: bytes) -> dict[int, Any]:
    """The fields of a protobuf message by number (the last value of a repeated field): varints as
    ints, 32-bit as floats, 64-bit as doubles, length-delimited as bytes."""
    out: dict[int, Any] = {}
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            out[number], i = _varint(buf, i)
        elif wire == 1:
            out[number] = struct.unpack("<d", buf[i : i + 8])[0]
            i += 8
        elif wire == 2:
            size, i = _varint(buf, i)
            out[number] = buf[i : i + size]
            i += size
        elif wire == 5:
            out[number] = struct.unpack("<f", buf[i : i + 4])[0]
            i += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")
    return out


def decode_ohlc(
    payload: bytes, interval: str, factor: float = 1.0, close: str = VN_CLOSE
) -> StreamBar | None:
    """One OHLC update of the feed: field 1 is the bar start (Unix seconds), 2 to 5 the open,
    high, low and close as 32-bit floats, 6 the volume, 7 the symbol. ``None`` for a message that
    is not a bar."""
    try:
        inner = fields(payload).get(2)
        if not isinstance(inner, bytes):
            return None
        f = fields(inner)
        symbol = f[7].decode()
        start = datetime.fromtimestamp(int(f[1]), UTC)
        o, h, low, c = (round(round(float(f[n]), 4) * factor, 4) for n in (2, 3, 4, 5))  # float32
        return StreamBar(
            symbol,
            interval,
            Bar(bar_end(interval, start, close), o, h, low, c, float(f.get(6, 0))),
        )
    except (KeyError, ValueError, struct.error, IndexError, UnicodeDecodeError):
        return None


class DnseSource(Source):
    id = "dnse"
    name = "DNSE"
    description = (
        "Vietnamese stocks (HOSE, HNX, UPCOM), VN30 futures and indices from the DNSE price board, "
        "with a realtime bar stream."
    )
    notes = (
        "Prices are converted from thousand VND to VND; index and futures quotes are points "
        "(futures are scaled by 100,000 so one contract is its value in VND).",
        f"1-minute stock history reaches back about {STOCK_MINUTE_DEPTH_DAYS} days; futures and "
        "indices go back years; daily history goes back more than a decade.",
        "Bars are 1m and 1d only; 60m and 120m bars are resampled from 1m when a panel is built.",
        "A live dataset follows the feed: closed bars are stored once their minute is over.",
    )
    streams = True
    min_delay = 0.1
    hosts = ("api.dnse.com.vn", "datafeed-krx.dnse.com.vn")

    def download_hosts(self, market_id: str) -> tuple[str, ...]:
        """Only the chart host; the other one is the live feed."""
        return self.hosts[:1]

    markets = (
        Market(
            "hose",
            "HOSE stocks",
            "stock",
            "VND",
            "Asia/Ho_Chi_Minh",
            ("1m", "1d"),
            True,
            True,
            None,
            "Ho Chi Minh Stock Exchange, including ETFs and covered warrants.",
            "vn_stock_hose",
            close=VN_CLOSE,
        ),
        Market(
            "hnx",
            "HNX stocks",
            "stock",
            "VND",
            "Asia/Ho_Chi_Minh",
            ("1m", "1d"),
            True,
            True,
            None,
            "Hanoi Stock Exchange.",
            "vn_stock_hnx",
            close=VN_CLOSE,
        ),
        Market(
            "upcom",
            "UPCOM stocks",
            "stock",
            "VND",
            "Asia/Ho_Chi_Minh",
            ("1m", "1d"),
            True,
            True,
            None,
            "Unlisted Public Company Market.",
            "vn_stock_upcom",
            close=VN_UPCOM_CLOSE,
        ),
        Market(
            "futures",
            "VN30 futures",
            "future",
            "VND",
            "Asia/Ho_Chi_Minh",
            ("1m", "1d"),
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
            ("1m", "1d"),
            True,
            False,
            None,
            "Market indices. They cannot be traded; use them as a benchmark or a signal.",
            None,
            close=VN_CLOSE,
        ),
    )
    _cache: dict[str, tuple[float, list[str]]] = {}

    # ---- symbols -----------------------------------------------------------------------------

    def _list(self, kind: str) -> list[str]:
        cached = DnseSource._cache.get(kind)
        if cached and time.monotonic() - cached[0] < 1800:
            return cached[1]
        data = self.http.get_json(f"{CHART}/symbols", {"type": kind}) or {}
        names = [str(s) for s in data.get("symbols") or []]
        DnseSource._cache[kind] = (time.monotonic(), names)
        return names

    def groups(self, market: Market) -> list[Group]:
        return [Group(i, n) for i, n in _GROUPS.get(market.id, [])]

    def symbols(
        self, market: Market, group: str | None = None, query: str | None = None, limit: int = 200
    ) -> list[SymbolInfo]:
        q = (query or "").upper()
        if market.id == "futures":
            rows = [(s, n) for s, n in _FUTURES]
        else:
            kind = group or ("index" if market.id == "index" else _EXCHANGE[market.id])
            rows = [(s, "") for s in self._list(kind)]
        exchange = _EXCHANGE.get(market.id, "")
        out = [
            SymbolInfo(s, n, exchange, market.kind, market.tradable)
            for s, n in rows
            if not q or q in s.upper() or q in n.upper()
        ]
        if market.id != "futures":
            out.sort(key=lambda i: i.symbol)  # contracts keep their order of expiry
        return out[:limit]

    def rank(self, market: Market, http: Http) -> list[Ranked]:
        """The default stocks are the VN100 basket in DNSE's order (HOSE only), and the default
        futures every contract; DNSE serves no traded values."""
        self.http = self._bound(http)
        if market.id == "futures":
            return [Ranked(symbol, name) for symbol, name in _FUTURES]
        if market.id == "hose":
            return [Ranked(symbol) for symbol in dict.fromkeys(self._list("VN100"))]
        return []

    # ---- download ----------------------------------------------------------------------------

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        start = request.start
        if request.interval == "1m" and request.market in _STOCK:
            floor = datetime.now(UTC) - timedelta(days=STOCK_MINUTE_DEPTH_DAYS)
            if start < floor:
                request.extra["clamped_start"] = floor.isoformat()
                start = floor
        span = timedelta(days=180 if request.interval == "1m" else 3650)
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        market = self.market(request.market)
        try:
            data = (
                self.http.get_json(
                    f"{CHART}/v2/ohlcs/{_TYPE[market.id]}",
                    {
                        "symbol": chunk.symbol,
                        "resolution": _RESOLUTION[request.interval],
                        "from": int(chunk.start.timestamp()),
                        "to": int(chunk.end.timestamp()),
                    },
                )
                or {}
            )
        except NotFound:
            return []
        stamps = data.get("t") or []  # null when there is nothing in the range
        factor = _factor(market)
        out: list[Bar] = []
        for i, ts in enumerate(stamps):
            end = bar_end(request.interval, datetime.fromtimestamp(ts, UTC), market.close)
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

    def stream(
        self, market: Market, symbols: list[str], interval: str, cancel: Any
    ) -> Iterator[list[StreamBar]]:
        kind, resolution = _TYPE[market.id], _RESOLUTION[interval]
        wanted = {s.upper() for s in symbols}
        every = len(wanted) > 300  # one wildcard topic is lighter than hundreds of subscriptions
        topics = (
            [f"quotes/krx/mdds/v2/ohlc/{kind}/{resolution}/+"]
            if every
            else [f"quotes/krx/mdds/v2/ohlc/{kind}/{resolution}/{s}" for s in sorted(wanted)]
        )
        factor = _factor(market)
        client = MqttClient(FEED, source=self, origin=ORIGIN)
        client.connect()
        try:
            client.subscribe(topics)
            batch: list[StreamBar] = []
            last = time.monotonic()
            for message in client.messages(tick=0.5):
                if cancel is not None:
                    cancel.check()
                if message is not None:
                    update = decode_ohlc(message[1], interval, factor, market.close)
                    if update is not None and (not every or update.symbol in wanted):
                        batch.append(update)
                if batch and (message is None or time.monotonic() - last >= 0.5):
                    yield batch
                    batch, last = [], time.monotonic()
        finally:
            client.close()
