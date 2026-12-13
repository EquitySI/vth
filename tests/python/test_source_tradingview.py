"""The TradingView source: a recorded scanner answer is replayed through a mock transport.

Nothing here reaches a network. The answers below were recorded from
``POST https://scanner.tradingview.com/global/scan`` (the guest endpoint, no login)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.testing import check_source
from vector_trading.services.sources import SOURCES, get_source
from vector_trading.services.sources.base import DownloadRequest, Http
from vector_trading.services.sources.tradingview import HOST, SCAN, TradingViewSource

DAILY_COLUMNS = [
    *(
        f"{f}{s}"
        for s in ("", "[1]", "[2]")
        for f in ("open", "high", "low", "close", "volume", "time")
    ),
    "timezone",
]
INTRADAY_COLUMNS = [f"{f}|60" for f in ("open", "high", "low", "close", "volume", "time")] + [
    "timezone"
]

#: NASDAQ:AAPL, the last three daily bars (bar opens 2026-12-11, -10 and -09 at 14:30 UTC).
AAPL_DAILY = [
    341.42, 342.3525, 338.15, 338.65, 41328814, 1796999400,
    348.2, 351.78, 340.87, 341.43, 40289095, 1796913000,
    353.56, 353.85, 348.14, 352.27, 31715054, 1796826600,
    "America/New_York",
]  # fmt: skip
#: NASDAQ:AAPL, the latest 60 minute bar (opened 2026-12-11 20:30 UTC).
AAPL_HOUR = [339.49, 340.35, 338.15, 338.45, 3252254, 1797021000, "America/New_York"]
#: FX:EURUSD opens its day at 22:00 UTC, the evening before.
EURUSD_DAILY = [
    1.0762, 1.08498, 1.07586, 1.07828, 211028, 1796940000,
    1.08903, 1.08976, 1.07541, 1.0763, 269638, 1796853600,
    1.08637, 1.08956, 1.08136, 1.08924, 216232, 1796767200,
    "America/New_York",
]  # fmt: skip
#: BINANCE:BTCUSDT on a UTC timezone: 24 hours a day.
BTC_DAILY = [
    47625.37, 48745.12, 47440.44, 47766.99, 12481.91097, 1797033600,
    None, None, None, None, None, None,
    None, None, None, None, None, None,
    "Etc/UTC",
]  # fmt: skip

ANSWERS = {
    ("NASDAQ:AAPL", "1d"): AAPL_DAILY,
    ("NASDAQ:AAPL", "60m"): AAPL_HOUR,
    ("FX:EURUSD", "1d"): EURUSD_DAILY,
    ("BINANCE:BTCUSDT", "1d"): BTC_DAILY,
}


class Scanner:
    """The recorded scanner: it keeps every request it served."""

    def __init__(self, answers: dict[tuple[str, str], list[Any]] | None = None) -> None:
        self.answers = ANSWERS if answers is None else answers
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        interval = "1d" if body["columns"] == DAILY_COLUMNS else "60m"
        rows = [
            {"s": ticker, "d": self.answers[ticker, interval]}
            for ticker in body["symbols"]["tickers"]
            if (ticker, interval) in self.answers
        ]
        return httpx.Response(200, json={"totalCount": len(rows), "data": rows})

    def source(self) -> TradingViewSource:
        return TradingViewSource(Http(transport=httpx.MockTransport(self), retries=0))


def request(symbols: list[str], interval: str = "1d") -> DownloadRequest:
    return DownloadRequest(
        "tradingview",
        "global",
        symbols,
        interval,
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2026, 12, 14, tzinfo=UTC),
    )


def day(d: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(2026, 12, d, hour, minute, tzinfo=UTC)


def test_daily_bars_are_the_last_three_ending_at_midnight_utc() -> None:
    scanner = Scanner()
    frame = scanner.source().load(request(["NASDAQ:AAPL"]))
    assert frame["datetime"].to_list() == [day(10), day(11), day(12)]
    assert frame["symbol"].to_list() == ["NASDAQ:AAPL"] * 3
    assert frame.row(2, named=True) == {
        "datetime": day(12),
        "symbol": "NASDAQ:AAPL",
        "open": 341.42,
        "high": 342.3525,
        "low": 338.15,
        "close": 338.65,
        "volume": 41328814.0,
    }
    assert frame["close"].to_list() == [352.27, 341.43, 338.65]


def test_one_request_per_symbol_sends_only_the_symbol_and_the_columns() -> None:
    scanner = Scanner()
    scanner.source().load(request(["NASDAQ:AAPL", "FX:EURUSD"]))
    assert len(scanner.requests) == 2
    for sent, ticker in zip(scanner.requests, ["NASDAQ:AAPL", "FX:EURUSD"], strict=True):
        assert sent.method == "POST"
        assert str(sent.url) == SCAN == f"https://{HOST}/global/scan"
        assert json.loads(sent.content) == {
            "symbols": {"tickers": [ticker]},
            "columns": DAILY_COLUMNS,
        }
        assert not sent.url.query
        for header in ("authorization", "cookie", "x-api-key"):
            assert header not in sent.headers


def test_only_the_declared_host_is_called() -> None:
    scanner = Scanner()
    source = scanner.source()
    source.load(request(["NASDAQ:AAPL"]))
    source.load(request(["NASDAQ:AAPL"], "60m"))
    source.load(request(["NASDAQ:NOPE"]))
    assert scanner.requests
    assert {r.url.host for r in scanner.requests} == set(TradingViewSource.hosts) == {HOST}
    assert {r.url.scheme for r in scanner.requests} == {"https"}


def test_an_intraday_interval_serves_the_latest_bar_and_ends_one_interval_after_its_open() -> None:
    scanner = Scanner()
    frame = scanner.source().load(request(["NASDAQ:AAPL"], "60m"))
    assert json.loads(scanner.requests[0].content)["columns"] == INTRADAY_COLUMNS
    assert frame.row(0, named=True) == {
        "datetime": day(11, 21, 30),
        "symbol": "NASDAQ:AAPL",
        "open": 339.49,
        "high": 340.35,
        "low": 338.15,
        "close": 338.45,
        "volume": 3252254.0,
    }
    assert frame.height == 1


def test_a_bar_that_ends_after_the_request_is_cut() -> None:
    short = request(["NASDAQ:AAPL"], "60m")
    short.end = day(11, 21, 0)
    assert Scanner().source().load(short).is_empty()


def test_the_bar_of_today_is_still_forming_and_is_not_loaded() -> None:
    opened = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    row = [10.0, 11.0, 9.0, 10.5, 100, int(opened.timestamp()), *[None] * 12, "Etc/UTC"]
    wide = request(["BINANCE:BTCUSDT"])
    wide.start, wide.end = opened - timedelta(days=3), opened + timedelta(days=3)
    source = Scanner({("BINANCE:BTCUSDT", "1d"): row}).source()
    assert source.fetch(source.plan(wide)[0], wide)  # the scanner does send it
    assert source.load(wide).is_empty()


def test_a_symbol_the_scanner_does_not_know_gives_no_bars() -> None:
    frame = Scanner().source().load(request(["NASDAQ:NOPE123"]))
    assert frame.is_empty()
    mixed = Scanner().source().load(request(["NASDAQ:NOPE123", "NASDAQ:AAPL"]))
    assert set(mixed["symbol"]) == {"NASDAQ:AAPL"}


def test_null_columns_drop_that_bar_only() -> None:
    frame = Scanner().source().load(request(["BINANCE:BTCUSDT"]))
    # the one real bar opened 2026-12-12 00:00 UTC and ends at midnight; the two older ones are null
    assert frame["close"].to_list() == [47766.99]
    assert frame["datetime"].to_list() == [day(13)]


def test_a_null_volume_is_zero_and_an_unknown_timezone_reads_the_day_in_utc() -> None:
    row = [341.42, 342.0, 338.15, 338.65, None, 1796999400, *[None] * 12, "Mars/Olympus"]
    scanner = Scanner({("NASDAQ:AAPL", "1d"): row})
    frame = scanner.source().load(request(["NASDAQ:AAPL"]))
    assert frame["volume"].to_list() == [0.0]
    assert frame["datetime"].to_list() == [day(12)]


def test_a_day_that_opens_the_evening_before_belongs_to_the_next_date() -> None:
    frame = Scanner().source().load(request(["FX:EURUSD"]))
    # opens 22:00 UTC on the 8th, 9th and 10th = 17:00 New York: the sessions of the 9th, 10th, 11th
    assert frame["datetime"].to_list() == [day(10), day(11), day(12)]


def test_a_short_answer_is_padded_with_nulls() -> None:
    scanner = Scanner({("NASDAQ:AAPL", "1d"): AAPL_DAILY[:6]})
    assert Scanner().source().load(request(["NASDAQ:AAPL"])).height == 3
    assert scanner.source().load(request(["NASDAQ:AAPL"])).height == 1


@pytest.mark.parametrize("status", [429, 500, 503])
def test_an_http_error_is_a_data_error_naming_the_host(status: int) -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    source = TradingViewSource(Http(transport=httpx.MockTransport(refuse), retries=0))
    with pytest.raises(DataError, match=HOST):
        source.load(request(["NASDAQ:AAPL"]))


def test_a_404_says_the_unofficial_endpoint_may_have_changed() -> None:
    source = TradingViewSource(
        Http(transport=httpx.MockTransport(lambda _: httpx.Response(404)), retries=0)
    )
    with pytest.raises(DataError, match="may have changed"):
        source.load(request(["NASDAQ:AAPL"]))


@pytest.mark.parametrize("payload", [[], {"data": None}, {"totalCount": 0}, "<html>"])
def test_an_answer_that_is_not_a_scan_is_a_data_error(payload: Any) -> None:
    source = TradingViewSource(
        Http(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)), retries=0)
    )
    with pytest.raises(DataError, match="not a scan result"):
        source.load(request(["NASDAQ:AAPL"]))


@pytest.mark.parametrize(
    "symbol", ["AAPL", "NASDAQ:", ":AAPL", "nasdaq aapl", "NASDAQ:AAPL/x", "A:B,C"]
)
def test_a_symbol_that_is_not_exchange_ticker_is_refused_before_any_request(symbol: str) -> None:
    scanner = Scanner()
    with pytest.raises(ConfigError, match="EXCHANGE:TICKER"):
        scanner.source().plan(request([symbol]))
    assert scanner.requests == []


@pytest.mark.parametrize(
    "symbol", ["BINANCE:BTCUSDT", "CME_MINI:ES1!", "NYSE:BRK.B", "TVC:US10Y", "HOSE:VNM"]
)
def test_the_usual_symbols_are_accepted(symbol: str) -> None:
    assert Scanner().source().plan(request([symbol]))[0].symbol == symbol


def test_an_interval_the_scanner_cannot_serve_is_refused() -> None:
    for interval in ("1w", "1M", "3m", "1h"):
        with pytest.raises(ConfigError, match="does not serve interval"):
            Scanner().source().plan(request(["NASDAQ:AAPL"], interval))


def test_symbols_are_upper_cased() -> None:
    assert Scanner().source().normalize_symbol(" nasdaq:aapl ") == "NASDAQ:AAPL"


def test_it_is_a_core_source_with_the_unofficial_warning() -> None:
    assert SOURCES["tradingview"] is TradingViewSource
    assert isinstance(get_source("tradingview"), TradingViewSource)
    notes = " ".join(TradingViewSource.notes).lower()
    for phrase in (
        "unofficial",
        "may break",
        "check tradingview's terms",
        "delayed",
        "last 3 daily bars",
    ):
        assert phrase in notes
    assert "00:00 utc" in notes


def test_it_passes_the_source_conformance_check() -> None:
    check_source(TradingViewSource)  # static, over a transport that refuses every request
    scanner = Scanner()
    check_source(
        TradingViewSource,
        http=Http(transport=httpx.MockTransport(scanner), retries=0),
        request=request(["NASDAQ:AAPL"]),
    )
    assert scanner.requests
