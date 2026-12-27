"""DNSE: history parsing, the catalog, the protobuf feed, the MQTT client and the live stream that
fills the store (Spec 27 sections 2a and 5.2), and what the DNSE connector tells a person after an
order request with an unknown outcome (Spec 33 section 5.6). No network: HTTP is mocked and the
broker is an in-memory object."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorError,
    OrderRejected,
    VenueUnavailable,
)
from vector_trading.connectors.models import ConnectorConfig, Environment, OrderAck, OrderStatus
from vector_trading.connectors.venues.dnse.base import TOKEN_TTL
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import (
    ACCOUNT_NO,
    ContractCase,
    DnseMock,
    MockClock,
)
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST, Context, map_error
from vector_trading.errors import CancelledError
from vector_trading.services import data as data_service
from vector_trading.services import downloads, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source
from vector_trading.services.sources import dnse as dnse_module
from vector_trading.services.sources import mqtt as mqtt_module
from vector_trading.services.sources.base import Bar, DownloadRequest, StreamBar, StreamError
from vector_trading.services.sources.dnse import bar_end, decode_ohlc
from vector_trading.services.sources.mqtt import (
    CONNACK,
    PUBLISH,
    SUBACK,
    MqttClient,
    MqttError,
    _packet,
    _text,
    _varint,
    split_packets,
)

UTC_DAY = datetime(2026, 11, 16, tzinfo=UTC)
START = int(datetime(2026, 11, 16, 2, 15, tzinfo=UTC).timestamp())  # 09:15 in Hanoi


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def http(handler: Any) -> Http:
    return Http(httpx.MockTransport(handler), sleep=lambda s: None)


def chart(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, dict(request.url.params)
    if path.endswith("/symbols"):
        names = {
            "VN30": ["FPT", "VNM"],
            "HOSE": ["AAA", "FPT", "VNM"],
            "index": ["VN30", "VNINDEX"],
        }
        return httpx.Response(200, json={"symbols": names.get(q["type"], [])})
    if q["symbol"] == "NOPE":
        return httpx.Response(200, json={"t": None, "o": None, "h": None, "l": None, "c": None,
                                         "v": None, "nextTime": 0})  # fmt: skip
    if q["resolution"] == "1":
        stamps = [START, START + 60, START + 120]
    else:  # daily: the first bar is dated 02:00 UTC (recent), the second 00:00 UTC (older)
        stamps = [START - 86400, int(UTC_DAY.timestamp()) - 3 * 3600 + 3 * 3600]
    n = len(stamps)
    return httpx.Response(
        200,
        json={"t": stamps, "o": [50.0] * n, "h": [51.0] * n, "l": [49.0] * n,
              "c": [50.5] * n, "v": [1000] * n, "nextTime": 0},
    )  # fmt: skip


# ---- history ---------------------------------------------------------------------------------


def test_minute_bars_end_a_minute_after_their_start_and_stock_prices_are_in_vnd() -> None:
    source = get_source("dnse", http(chart))
    now = datetime.now(UTC)
    request = DownloadRequest("dnse", "hose", ["FPT"], "1m", now - timedelta(days=5), now)
    [chunk] = source.plan(request)
    bars = source.fetch(chunk, request)
    assert [b.end for b in bars] == [
        datetime.fromtimestamp(START + 60 * (i + 1), UTC) for i in range(3)
    ]
    assert (bars[0].open, bars[0].high, bars[0].close, bars[0].volume) == (
        50000.0,
        51000.0,
        50500.0,
        1000.0,
    )


def test_daily_bars_end_at_the_close_of_their_hanoi_trading_day() -> None:
    assert bar_end("1d", datetime(2026, 11, 16, 2, 0, tzinfo=UTC)) == datetime(
        2026, 11, 16, 7, 45, tzinfo=UTC
    )
    assert bar_end("1d", datetime(2026, 11, 16, 0, 0, tzinfo=UTC)) == datetime(
        2026, 11, 16, 7, 45, tzinfo=UTC
    )
    assert bar_end("1m", datetime(2026, 11, 16, 2, 15, tzinfo=UTC)) == datetime(
        2026, 11, 16, 2, 16, tzinfo=UTC
    )


def test_futures_and_indices_are_points_and_an_empty_range_is_no_bars() -> None:
    source = get_source("dnse", http(chart))
    now = datetime.now(UTC)
    request = DownloadRequest("dnse", "index", ["VN30"], "1d", now - timedelta(days=5), now)
    [chunk] = source.plan(request)
    assert source.fetch(chunk, request)[0].close == 50.5  # not multiplied
    gone = DownloadRequest("dnse", "hose", ["NOPE"], "1m", now - timedelta(days=5), now)
    [chunk] = source.plan(gone)
    assert source.fetch(chunk, gone) == []  # the vendor answers null arrays


def test_minute_history_of_stocks_is_clamped_and_other_sizes_are_refused() -> None:
    source = get_source("dnse", http(chart))
    now = datetime.now(UTC)
    request = DownloadRequest("dnse", "hose", ["FPT"], "1m", now - timedelta(days=400), now)
    source.plan(request)
    assert "clamped_start" in request.extra
    futures = DownloadRequest("dnse", "futures", ["VN30F1M"], "1m", now - timedelta(days=400), now)
    source.plan(futures)
    assert "clamped_start" not in futures.extra  # futures keep years of minutes
    from vector_trading.errors import ConfigError

    with pytest.raises(ConfigError, match="does not serve interval '60m'"):
        source.plan(DownloadRequest("dnse", "hose", ["FPT"], "60m", now - timedelta(days=5), now))


def test_catalog_lists_groups_symbols_and_futures() -> None:
    source = get_source("dnse", http(chart))
    hose = source.market("hose")
    assert [g.id for g in source.groups(hose)] == ["VN30", "VN100"]
    assert [s.symbol for s in source.symbols(hose, group="VN30")] == ["FPT", "VNM"]
    assert [s.symbol for s in source.symbols(hose, query="aa")] == ["AAA"]
    assert [s.symbol for s in source.symbols(source.market("futures"))][:2] == [
        "VN30F1M",
        "VN30F2M",
    ]
    assert not source.market("index").tradable


def test_a_dnse_download_fills_the_1m_store(settings: Settings) -> None:
    now = datetime.now(UTC)
    out = downloads.run_download(
        settings,
        {"source": "dnse", "market": "hose", "symbols": ["FPT", "VNM"], "interval": "1m",
         "start": (now - timedelta(days=5)).isoformat(), "dataset_id": "vn30_1m"},
        http=http(chart),
    )  # fmt: skip
    assert out["rows"] == 6
    catalog = ohlcv.catalog(settings)
    assert {i["value"]: i["rows"] for i in catalog["intervals"]} == {"1m": 6}
    assert (settings.data_dir / "store" / "1m").is_dir()


# ---- the feed --------------------------------------------------------------------------------


def pb_varint(n: int) -> bytes:
    return _varint(n)


def pb_message(
    start: int, o: float, h: float, low: float, c: float, volume: int, symbol: str
) -> bytes:
    inner = pb_varint(1 << 3) + pb_varint(start)
    for number, value in ((2, o), (3, h), (4, low), (5, c)):
        inner += pb_varint(number << 3 | 5) + struct.pack("<f", value)
    inner += pb_varint(6 << 3) + pb_varint(volume)
    inner += pb_varint(7 << 3 | 2) + pb_varint(len(symbol)) + symbol.encode()
    inner += pb_varint(9 << 3) + pb_varint(start + 20) + pb_varint(10 << 3) + pb_varint(2)
    return pb_varint(1 << 3) + pb_varint(7) + pb_varint(2 << 3 | 2) + pb_varint(len(inner)) + inner


def test_the_protobuf_ohlc_message_is_decoded_with_float32_noise_removed() -> None:
    payload = pb_message(START, 6.82, 6.9, 6.8, 6.85, 1100, "AAA")
    update = decode_ohlc(payload, "1m", 1000.0)
    assert update == StreamBar(
        "AAA", "1m",
        Bar(datetime.fromtimestamp(START + 60, UTC), 6820.0, 6900.0, 6800.0, 6850.0, 1100.0),
    )  # fmt: skip
    assert decode_ohlc(b"\x08\x07", "1m") is None  # not a bar
    assert decode_ohlc(b"\xff\xff\xff", "1m") is None  # not protobuf at all


class Broker:
    """An in-memory MQTT 5 broker: accepts the connection, confirms subscriptions, and delivers
    what a test queues. ``refuse`` makes it answer 'not authorized'."""

    def __init__(self, refuse: bool = False, refuse_topics: bool = False) -> None:
        self.inbox: list[bytes] = []
        self.waiting: list[bytes] = []
        self.sent: list[bytes] = []
        self.refuse, self.refuse_topics = refuse, refuse_topics
        self.topics: list[str] = []
        self.closed = False

    def publish(self, topic: str, payload: bytes) -> None:
        """Queue a message: delivered after the subscription is confirmed, as a broker does."""
        body = _text(topic) + b"\x00" + payload
        (self.inbox if self.topics else self.waiting).append(_packet(PUBLISH << 4, body))

    def send(self, data: bytes) -> None:
        self.sent.append(data)
        for first, body in split_packets(data):
            kind = first >> 4
            if kind == 1:
                self.inbox.append(_packet(CONNACK << 4, bytes([0, 135 if self.refuse else 0, 0])))
            elif kind == 8:
                pid = body[:2]
                i = 3
                n = 0
                while i < len(body):
                    size = struct.unpack(">H", body[i : i + 2])[0]
                    self.topics.append(body[i + 2 : i + 2 + size].decode())
                    i += 2 + size + 1
                    n += 1
                codes = bytes([135 if self.refuse_topics else 0] * n)
                self.inbox.append(_packet(SUBACK << 4, pid + b"\x00" + codes))
                self.inbox.extend(self.waiting)
                self.waiting.clear()

    def recv(self, timeout: float) -> bytes | None:
        return self.inbox.pop(0) if self.inbox else None

    def close(self) -> None:
        self.closed = True


def test_the_mqtt_client_connects_subscribes_and_yields_messages() -> None:
    broker = Broker()
    client = MqttClient("wss://feed", transport=lambda: broker)
    client.connect()
    client.subscribe(["a/1", "a/+"])
    broker.publish("a/1", b"hello")
    messages = client.messages(tick=0.01)
    assert next(messages) == ("a/1", b"hello")
    assert next(messages) is None  # silence: the caller may check its cancel token
    assert broker.topics == ["a/1", "a/+"]
    client.close()
    assert broker.closed


def test_a_refused_connection_or_topic_is_a_clear_error() -> None:
    with pytest.raises(MqttError, match="not authorized"):
        MqttClient("wss://feed", transport=lambda: Broker(refuse=True)).connect()
    client = MqttClient("wss://feed", transport=lambda: Broker(refuse_topics=True))
    client.connect()
    with pytest.raises(MqttError, match="refused 1 topic"):
        client.subscribe(["x/y"])


def test_the_feed_of_dnse_opens_only_the_socket_its_class_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[Any, str, dict[str, Any]]] = []

    def refuse(source: Any, url: str, **options: Any) -> Any:
        asked.append((source, url, options))
        raise StreamError("no socket in a test")

    monkeypatch.setattr(mqtt_module, "open_socket", refuse)
    source = get_source("dnse", http(chart))
    with pytest.raises(MqttError, match="no socket in a test"):
        next(source.stream(source.market("hose"), ["FPT"], "1m", None))
    [(given, url, options)] = asked
    assert given is source and url == "wss://datafeed-krx.dnse.com.vn/wss"
    assert options["origin"] == "https://banggia.dnse.com.vn"
    assert options["subprotocols"] == ["mqtt"]


class Cancel:
    def __init__(self, after: int) -> None:
        self.left = after

    def check(self) -> None:
        self.left -= 1
        if self.left < 0:
            raise CancelledError("stopped")


def test_the_source_stream_subscribes_per_symbol_and_batches_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = Broker()
    monkeypatch.setattr(
        dnse_module,
        "MqttClient",
        lambda uri, source, origin=None: MqttClient(uri, transport=lambda: broker),
    )
    source = get_source("dnse", http(chart))
    stream = source.stream(source.market("hose"), ["FPT", "VNM"], "1m", Cancel(50))
    broker.publish(
        "quotes/krx/mdds/v2/ohlc/stock/1/FPT", pb_message(START, 50.0, 51.0, 49.0, 50.5, 10, "FPT")
    )
    broker.publish(
        "quotes/krx/mdds/v2/ohlc/stock/1/FPT", pb_message(START, 50.0, 51.0, 49.0, 50.6, 12, "FPT")
    )
    first = next(stream)
    assert [u.symbol for u in first] == ["FPT", "FPT"] and first[-1].bar.close == 50600.0
    assert broker.topics == [
        "quotes/krx/mdds/v2/ohlc/stock/1/FPT",
        "quotes/krx/mdds/v2/ohlc/stock/1/VNM",
    ]
    stream.close()


def test_a_big_universe_uses_one_wildcard_topic(monkeypatch: pytest.MonkeyPatch) -> None:
    broker = Broker()
    monkeypatch.setattr(
        dnse_module,
        "MqttClient",
        lambda uri, source, origin=None: MqttClient(uri, transport=lambda: broker),
    )
    source = get_source("dnse", http(chart))
    names = [f"S{i:03d}" for i in range(400)]
    stream = source.stream(source.market("hose"), names, "1m", Cancel(50))
    broker.publish(
        "quotes/krx/mdds/v2/ohlc/stock/1/S001", pb_message(START, 5.0, 5.0, 5.0, 5.0, 1, "S001")
    )
    broker.publish(
        "quotes/krx/mdds/v2/ohlc/stock/1/OTHER", pb_message(START, 5.0, 5.0, 5.0, 5.0, 1, "OTHER")
    )
    assert [u.symbol for u in next(stream)] == ["S001"]  # the others are filtered out
    assert broker.topics == ["quotes/krx/mdds/v2/ohlc/stock/1/+"]
    stream.close()


# ---- the live consumer -----------------------------------------------------------------------


class Scripted:
    """A pushed source: yields the given batches, then ends the stream."""

    def __init__(self, batches: list[list[StreamBar]]) -> None:
        self.batches = batches
        self.streams = True
        self._real = get_source("dnse", http(chart))

    def market(self, market_id: str) -> Any:
        return self._real.market(market_id)

    def stream(
        self, market: Any, symbols: list[str], interval: str, cancel: Any
    ) -> Iterator[list[StreamBar]]:
        yield from self.batches


def update(symbol: str, minute: int, close: float, volume: float = 10.0) -> StreamBar:
    end = datetime(2026, 11, 16, 2, 15, tzinfo=UTC) + timedelta(minutes=minute)
    return StreamBar(symbol, "1m", Bar(end, 50000.0, close + 100, 49900.0, close, volume))


def test_the_live_stream_stores_closed_bars_once_and_never_a_forming_bar(
    settings: Settings,
) -> None:
    now = datetime.now(UTC)
    downloads.run_download(
        settings,
        {"source": "dnse", "market": "hose", "symbols": ["FPT"], "interval": "1m",
         "start": (now - timedelta(days=5)).isoformat(), "dataset_id": "live1m"},
        http=http(chart),
    )  # fmt: skip
    clock = datetime(2026, 11, 16, 2, 20, 30, tzinfo=UTC)  # bars ending 02:16 .. 02:20 are closed
    batches = [
        [update("FPT", 5, 50400.0)],  # ends 02:20: closed
        [update("FPT", 6, 50500.0)],  # ends 02:21: still forming
        [update("FPT", 6, 50600.0, 30.0)],  # the forming bar is re-sent
    ]
    events: list[tuple[str, dict[str, Any]]] = []
    out = downloads.run_stream(
        settings, "live1m", downloads.read_meta(settings, "live1m") or {}, Scripted(batches),  # type: ignore[arg-type]
        Cancel(100), lambda kind, payload: events.append((kind, payload)),
        flush_every=0.0, quote_every=0.0, clock=lambda: clock, max_batches=3,
    )  # fmt: skip
    stored = (
        ohlcv.select(settings, {"instruments": ["FPT"], "interval": "1m"})
        .sort("datetime")
        .collect()
    )
    ends = stored["datetime"].to_list()
    assert datetime(2026, 11, 16, 2, 20, tzinfo=UTC) in ends  # the closed bar is in
    assert datetime(2026, 11, 16, 2, 21, tzinfo=UTC) not in ends  # the forming one is not
    assert any(kind == "bar" for kind, _ in events) and any(kind == "quote" for kind, _ in events)
    assert out["new_bars"] >= 1
    # the dataset file followed the store
    panel = data_service.load_panel(settings, "live1m")
    assert panel.end is not None and panel.end >= datetime(2026, 11, 16, 2, 20, tzinfo=UTC)


def test_a_late_correction_of_a_stored_bar_replaces_it_and_a_repeat_adds_nothing(
    settings: Settings,
) -> None:
    now = datetime.now(UTC)
    downloads.run_download(
        settings,
        {"source": "dnse", "market": "hose", "symbols": ["FPT"], "interval": "1m",
         "start": (now - timedelta(days=5)).isoformat(), "dataset_id": "live2m"},
        http=http(chart),
    )  # fmt: skip
    clock = datetime(2026, 11, 16, 2, 30, tzinfo=UTC)
    meta = downloads.read_meta(settings, "live2m") or {}

    def run(batch: list[StreamBar]) -> None:
        downloads.run_stream(
            settings, "live2m", meta, Scripted([batch]),  # type: ignore[arg-type]
            Cancel(100), lambda k, p: None, flush_every=0.0, quote_every=0.0,
            clock=lambda: clock, max_batches=1,
        )  # fmt: skip

    run([update("FPT", 5, 50400.0)])
    before = ohlcv.catalog(settings)["rows"]
    run([update("FPT", 5, 50400.0)])  # the same bar again
    assert ohlcv.catalog(settings)["rows"] == before
    run([update("FPT", 5, 50450.0, 99.0)])  # corrected by the vendor
    rows = ohlcv.select(settings, {"instruments": ["FPT"], "interval": "1m"}).collect()
    fixed = rows.filter(pl.col("datetime") == datetime(2026, 11, 16, 2, 20, tzinfo=UTC))
    assert fixed["close"].item() == 50450.0 and fixed["volume"].item() == 99.0
    assert rows["datetime"].is_unique().all()


def test_a_pushed_feed_loads_what_it_missed_before_every_connection(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    downloads.run_download(
        settings,
        {"source": "dnse", "market": "hose", "symbols": ["FPT"], "interval": "1m",
         "start": (now - timedelta(days=5)).isoformat(), "dataset_id": "gap1m"},
        http=http(chart),
    )  # fmt: skip
    order: list[str] = []
    real = downloads.run_download

    def counted(*args: Any, **kwargs: Any) -> dict[str, Any]:
        order.append("load")
        return real(*args, **kwargs)

    def broken(self: Any, *args: Any) -> Iterator[list[StreamBar]]:
        order.append("connect")
        raise StreamError("the link broke")
        yield []

    monkeypatch.setattr(downloads, "run_download", counted)
    monkeypatch.setattr(type(get_source("dnse", http(chart))), "stream", broken)
    slept: list[float] = []
    before = ohlcv.catalog(settings)["rows"]
    with pytest.raises(StreamError):
        downloads.run_live(
            settings, "gap1m", Cancel(10_000), lambda kind, payload: None,
            http=http(chart), sleep=slept.append,
        )  # fmt: skip
    assert order == ["load", "connect"] * 5
    assert sum(slept) >= 4 * 14  # history is asked for no faster than a poll
    assert ohlcv.catalog(settings)["rows"] == before  # the same bars again add nothing


# ---- the connector after an unknown outcome (Spec 33 section 5.6) -------------------------------

ORDERS = f"/accounts/{ACCOUNT_NO}/orders"
RECONCILE = "reconcile at DNSE with open_orders and fills_since before using a new id."


class Desk:
    """A signed-in ``dnse-sandbox`` account over ``DnseMock``; ``fail`` breaks the order request."""

    def __init__(self, fail: type[httpx.TransportError] | None = None) -> None:
        self.case = ContractCase()
        self.clock = MockClock()
        self.mock = DnseMock(self.clock)
        self.fail = fail
        self.order_requests = 0
        self.cancel_requests = 0
        #: Canned answers by method (``POST`` a submit, ``DELETE`` a cancel), each used once.
        self.replies: dict[str, httpx.Response] = {}
        self.http = httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(self.send)
        )
        config = ConnectorConfig(
            connector_id="dnse-sandbox",
            account="main",
            environment=Environment.SANDBOX,
            fields=self.case.credentials(),
        )
        self.connector = DnseSandbox(config, http=self.http, clock=self.clock)

    def send(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == ORDERS:
            self.order_requests += 1
            if self.fail is not None:
                raise self.fail("the order request got no answer", request=request)
        if request.method == "DELETE" and request.url.path.startswith(f"{ORDERS}/"):
            self.cancel_requests += 1
        if request.url.path.startswith(ORDERS) and request.method in self.replies:
            return self.replies.pop(request.method)
        return self.mock.handler(request)

    def submit(self, before: Callable[[], None] = lambda: None) -> ConnectorError:
        """Sign in, run ``before``, submit one valid order and return the error it raised."""

        async def run() -> ConnectorError:
            try:
                await self.case._login(self.connector)
                instrument = await self.case._first(self.connector)
                order = self.case.sample_order(instrument, "c1")
                before()
                with pytest.raises(ConnectorError) as caught:
                    await self.connector.submit(order)
                return caught.value
            finally:
                await self.http.aclose()

        return asyncio.run(run())

    def cancel(self) -> ConnectorError:
        """Sign in, submit one valid order, cancel it and return the error the cancel raised."""

        async def run() -> ConnectorError:
            try:
                await self.case._login(self.connector)
                instrument = await self.case._first(self.connector)
                await self.connector.submit(self.case.sample_order(instrument, "c1"))
                with pytest.raises(ConnectorError) as caught:
                    await self.connector.cancel("c1")
                return caught.value
            finally:
                await self.http.aclose()

        return asyncio.run(run())


def test_a_timed_out_order_request_says_the_outcome_is_unknown_and_to_reconcile() -> None:
    desk = Desk(fail=httpx.ReadTimeout)
    error = desk.submit()
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.details == {"retry_after": 1.0}
    assert str(error) == (
        "DNSE timed out for account 'dnse-sandbox:main'; the outcome is unknown. "
        "Reconcile at DNSE with open_orders and fills_since before using a new id."
    )
    assert desk.order_requests == 1


def test_an_order_request_dnse_never_answered_says_to_check_the_network_and_reconcile() -> None:
    desk = Desk(fail=httpx.ConnectError)
    error = desk.submit()
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.details == {"retry_after": 1.0}
    assert str(error) == (
        "DNSE could not be reached for account 'dnse-sandbox:main'; the outcome is unknown. "
        f"Check the network, then {RECONCILE}"
    )
    assert desk.order_requests == 1


def test_a_refused_trading_token_asks_for_the_otp_step_then_reconcile() -> None:
    desk = Desk()
    error = desk.submit(lambda: desk.mock.reject_next_order_with_code("401", status=401))
    assert type(error) is AuthRequired
    assert error.code == "CONNECTOR_AUTH_REQUIRED"
    assert error.details["step"]["id"] == "otp"
    assert (
        str(error)
        == f"DNSE refused the trading token. Complete the otp step again, then {RECONCILE}"
    )
    assert desk.order_requests == 1
    assert desk.mock.emails_sent == 0


def test_an_expired_trading_token_asks_for_the_otp_step_then_reconcile() -> None:
    desk = Desk()
    error = desk.submit(lambda: desk.clock.advance(TOKEN_TTL + timedelta(seconds=1)))
    assert type(error) is AuthRequired
    assert error.code == "CONNECTOR_AUTH_REQUIRED"
    assert error.details["step"]["id"] == "otp"
    assert str(error) == (
        f"the DNSE trading token expired after 8 hours. Complete the otp step, then {RECONCILE}"
    )
    assert desk.order_requests == 0
    assert desk.mock.emails_sent == 0


# ---- a server error on an order write (Spec 33 section 5.6) --------------------------------------

UNKNOWN = (
    "the outcome is unknown. Reconcile at DNSE with open_orders and fills_since before using a "
    "new id."
)


def server_error(status: int, code: str | None, retry_after: str | None = None) -> httpx.Response:
    body: dict[str, Any] = {"status": status, "message": "System error"}
    if code is not None:
        body["code"] = code
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return httpx.Response(status, json=body, headers=headers)


@pytest.mark.parametrize(
    ("status", "code", "shown"),
    [(503, None, "HTTP 503, no code"), (500, "OA-009", "HTTP 500, OA-009"),
     (400, "OA-009", "HTTP 400, OA-009")],
)  # fmt: skip
def test_a_server_error_on_a_submit_says_the_outcome_is_unknown_and_to_reconcile(
    status: int, code: str | None, shown: str
) -> None:
    desk = Desk()
    error = desk.submit(lambda: desk.replies.update(POST=server_error(status, code)))
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.exit_code == 5
    assert error.details == {"retry_after": 1.0}
    assert str(error) == f"DNSE is unavailable for account 'dnse-sandbox:main' ({shown}); {UNKNOWN}"
    assert desk.order_requests == 1
    assert desk.replies == {}


def test_a_server_error_on_a_cancel_says_the_outcome_is_unknown_and_to_reconcile() -> None:
    desk = Desk()
    desk.replies["DELETE"] = server_error(503, "OA-009", retry_after="2")
    error = desk.cancel()
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.exit_code == 5
    assert error.details == {"retry_after": 2.0}
    assert str(error) == (
        f"DNSE is unavailable for account 'dnse-sandbox:main' (HTTP 503, OA-009); {UNKNOWN}"
    )
    assert desk.order_requests == 1
    assert desk.cancel_requests == 1


def test_a_server_error_on_a_read_says_retry_later() -> None:
    desk = Desk()

    async def run() -> ConnectorError:
        try:
            await desk.case._login(desk.connector)
            desk.mock.inject("unavailable")
            with pytest.raises(ConnectorError) as caught:
                await desk.connector.open_orders()
            return caught.value
        finally:
            await desk.http.aclose()

    error = asyncio.run(run())
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.details == {"retry_after": 1.0}
    assert str(error) == (
        "DNSE is unavailable for account 'dnse-sandbox:main' (HTTP 503, OA-009). Retry later."
    )
    assert desk.order_requests == 0


ORDER_WRITES = {Context.SUBMIT, Context.CANCEL}


@pytest.mark.parametrize("context", list(Context), ids=lambda context: context.value)
def test_map_error_names_reconcile_after_a_server_error_only_for_an_order_write(
    context: Context,
) -> None:
    error = map_error(
        status=502,
        code=None,
        venue_message="Bad gateway",
        context=context,
        account="dnse:main",
        retry=3.0,
    )
    then = UNKNOWN if context in ORDER_WRITES else "Retry later."
    separator = "; " if context in ORDER_WRITES else ". "
    assert type(error) is VenueUnavailable
    assert error.details == {"retry_after": 3.0}
    assert (
        str(error)
        == f"DNSE is unavailable for account 'dnse:main' (HTTP 502, no code){separator}{then}"
    )


def test_a_submit_dnse_accepts_returns_its_ack_after_one_order_request() -> None:
    desk = Desk()

    async def run() -> OrderAck:
        try:
            await desk.case._login(desk.connector)
            instrument = await desk.case._first(desk.connector)
            return await desk.connector.submit(desk.case.sample_order(instrument, "c1"))
        finally:
            await desk.http.aclose()

    ack = asyncio.run(run())
    assert ack.client_order_id == "c1"
    assert ack.venue_order_id
    assert ack.duplicate is False
    assert ack.status is OrderStatus.PENDING
    assert desk.order_requests == 1


def test_a_rejected_submit_is_an_order_rejection_with_the_venue_code() -> None:
    desk = Desk()
    error = desk.submit(lambda: desk.mock.reject_next_order_with_code("OA-003", message="Bad"))
    assert type(error) is OrderRejected
    assert error.code == "ORDER_REJECTED"
    assert error.details == {"venue_code": "OA-003", "retryable": False, "venue_message": "Bad"}
    assert str(error) == (
        "DNSE rejected the order for account 'dnse-sandbox:main' (OA-003). "
        "Check the order against the venue rules and the buying power."
    )
    assert desk.order_requests == 1
