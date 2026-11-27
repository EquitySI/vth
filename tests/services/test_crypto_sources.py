"""Unit tests for OKX, Bybit, Hyperliquid and DEX pool OHLCV sources (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services import downloads, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, describe_sources, get_source
from vector_trading.services.sources.base import Chunk, DownloadRequest

NOW = datetime.now(UTC)


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


# ---- Registry & describe_sources -------------------------------------------------------------


def test_describe_sources_registers_all_crypto_sources_after_vietnam() -> None:
    described = describe_sources()
    ids = [entry["id"] for entry in described]
    assert ids[:2] == ["dnse", "vietnam"]
    for source_id in ("okx", "bybit", "hyperliquid", "dex"):
        assert source_id in ids

    by_id = {entry["id"]: entry for entry in described}
    assert [m["id"] for m in by_id["okx"]["markets"]] == ["spot-usdt", "perp-usdt"]
    assert [m["id"] for m in by_id["bybit"]["markets"]] == ["spot-usdt", "perp-usdt"]
    assert by_id["bybit"]["markets"][1]["suffix"] == ".PERP"
    assert [m["id"] for m in by_id["hyperliquid"]["markets"]] == ["perp-usdc", "spot-usdc"]
    assert [m["id"] for m in by_id["dex"]["markets"]] == ["pools"]
    for source_id in ("okx", "bybit", "hyperliquid", "dex"):
        for market in by_id[source_id]["markets"]:
            assert market["intervals"] == ["1m", "1d"]


# ---- OKX -------------------------------------------------------------------------------------


def okx_handler(calls: list[str] | None = None, *, empty_history: bool = False) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if calls is not None:
            calls.append(f"{path}?{request.url.query.decode()}")
        params = request.url.params
        if path == "/api/v5/public/instruments":
            inst_type = params["instType"]
            if inst_type == "SPOT":
                return httpx.Response(
                    200,
                    json={
                        "code": "0",
                        "data": [
                            {
                                "instId": "ETH-USDT",
                                "baseCcy": "ETH",
                                "quoteCcy": "USDT",
                                "state": "live",
                            },
                            {
                                "instId": "BTC-USDT",
                                "baseCcy": "BTC",
                                "quoteCcy": "USDT",
                                "state": "live",
                            },
                            {
                                "instId": "BTC-EUR",
                                "baseCcy": "BTC",
                                "quoteCcy": "EUR",
                                "state": "live",
                            },
                            {
                                "instId": "DEAD-USDT",
                                "baseCcy": "DEAD",
                                "quoteCcy": "USDT",
                                "state": "suspend",
                            },
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "instId": "BTC-USDT-SWAP",
                            "ctValCcy": "BTC",
                            "settleCcy": "USDT",
                            "ctType": "linear",
                            "state": "live",
                        },
                        {
                            "instId": "BTC-USD-SWAP",
                            "ctValCcy": "USD",
                            "settleCcy": "BTC",
                            "ctType": "inverse",
                            "state": "live",
                        },
                    ],
                },
            )
        if path in ("/api/v5/market/history-candles", "/api/v5/market/candles"):
            inst_id = params["instId"]
            if inst_id == "BAD-USDT":
                return httpx.Response(
                    200, json={"code": "51001", "msg": "Instrument ID does not exist", "data": []}
                )
            if path == "/api/v5/market/history-candles" and empty_history:
                return httpx.Response(200, json={"code": "0", "data": []})
            bar = params["bar"]
            step_ms = 60_000 if bar == "1m" else 86_400_000
            after_ms = int(params["after"])
            limit = int(params["limit"])
            # Include one still-forming bar when after_ms is near NOW
            t0 = (after_ms // step_ms - 3) * step_ms
            rows = []
            for i in range(4):
                ts = t0 + i * step_ms
                if ts < after_ms:
                    rows.append([str(ts), "100", "105", "95", "102", "1000", "10.5", "1050", "1"])
            rows.reverse()  # OKX returns reverse-chronological
            return httpx.Response(200, json={"code": "0", "data": rows[:limit]})
        if path == "/api/v5/market/tickers":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "instId": "BTC-USDT",
                            "last": "55000",
                            "open24h": "50000",
                            "volCcy24h": "123456789",
                            "ts": "1710000000000",
                        },
                        {
                            "instId": "SOL-USDT",
                            "last": "150",
                            "open24h": "150",
                            "volCcy24h": "500000",
                            "ts": "1710000000000",
                        },
                    ],
                },
            )
        return httpx.Response(404)

    return handler


def test_okx_symbols_pagination_bar_end_and_recent_fallback() -> None:
    source = get_source("okx", mock_http(okx_handler()))
    spot = source.market("spot-usdt")
    perp = source.market("perp-usdt")
    assert [s.symbol for s in source.symbols(spot)] == ["BTC-USDT", "ETH-USDT"]
    assert [s.symbol for s in source.symbols(spot, group="MAJORS", query="eth")] == ["ETH-USDT"]
    assert [s.symbol for s in source.symbols(perp)] == ["BTC-USDT-SWAP"]

    start = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
    end = datetime(2024, 1, 1, 4, 10, tzinfo=UTC)  # 250 minutes -> 3 chunks of 100
    req = DownloadRequest("okx", "spot-usdt", ["BTC-USDT"], "1m", start, end)
    chunks = source.plan(req)
    assert len(chunks) == 3

    bars = source.fetch(chunks[0], req)
    assert [b.end for b in bars] == sorted(b.end for b in bars)
    assert bars[-1].end == chunks[0].start + timedelta(minutes=100)
    assert bars[-1].volume == 1000.0  # spot uses row[5]

    swap_req = DownloadRequest("okx", "perp-usdt", ["BTC-USDT-SWAP"], "1m", start, end)
    swap_bars = source.fetch(source.plan(swap_req)[0], swap_req)
    assert swap_bars[-1].volume == 10.5  # SWAP uses row[6] (base-coin volCcy)

    # Daily bars use 1Dutc and UTC bar end
    calls: list[str] = []
    recent_src = get_source("okx", mock_http(okx_handler(calls, empty_history=True)))
    recent_req = DownloadRequest(
        "okx", "spot-usdt", ["BTC-USDT"], "1d", NOW - timedelta(days=5), NOW + timedelta(days=2)
    )
    recent_bars = recent_src.fetch(recent_src.plan(recent_req)[0], recent_req)
    assert any("/api/v5/market/history-candles" in c for c in calls)
    assert any("/api/v5/market/candles" in c for c in calls)
    assert any("bar=1Dutc" in c for c in calls)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in recent_bars)

    bad_req = DownloadRequest(
        "okx", "spot-usdt", ["BAD-USDT"], "1d", start, start + timedelta(days=2)
    )
    with pytest.raises(ConfigError, match="Instrument ID does not exist"):
        source.fetch(source.plan(bad_req)[0], bad_req)


def test_okx_quotes() -> None:
    source = get_source("okx", mock_http(okx_handler()))
    quotes = source.quotes(source.market("spot-usdt"), ["btc-usdt"])
    assert len(quotes) == 1
    assert quotes[0].symbol == "BTC-USDT"
    assert quotes[0].price == 55000.0
    assert quotes[0].change_pct == pytest.approx(10.0)
    assert quotes[0].volume == 123456789.0


# ---- Bybit -----------------------------------------------------------------------------------


def bybit_handler(calls: list[str] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        if calls is not None:
            calls.append(f"{path}?{request.url.query.decode()}")
        if path == "/v5/market/instruments-info":
            cat = params["category"]
            cursor = params.get("cursor", "")
            if cat == "spot":
                return httpx.Response(
                    200,
                    json={
                        "retCode": 0,
                        "result": {
                            "list": [
                                {
                                    "symbol": "BTCUSDT",
                                    "baseCoin": "BTC",
                                    "quoteCoin": "USDT",
                                    "status": "Trading",
                                },
                                {
                                    "symbol": "ETHUSDC",
                                    "baseCoin": "ETH",
                                    "quoteCoin": "USDC",
                                    "status": "Trading",
                                },
                            ],
                            "nextPageCursor": "",
                        },
                    },
                )
            if not cursor:
                return httpx.Response(
                    200,
                    json={
                        "retCode": 0,
                        "result": {
                            "list": [
                                {
                                    "symbol": "SOLUSDT",
                                    "baseCoin": "SOL",
                                    "quoteCoin": "USDT",
                                    "contractType": "LinearPerpetual",
                                    "status": "Trading",
                                },
                                {
                                    "symbol": "BTCUSDT-28MAR25",
                                    "baseCoin": "BTC",
                                    "quoteCoin": "USDT",
                                    "contractType": "LinearFutures",
                                    "status": "Trading",
                                },
                            ],
                            "nextPageCursor": "page2",
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "result": {
                        "list": [
                            {
                                "symbol": "BTCUSDT",
                                "baseCoin": "BTC",
                                "quoteCoin": "USDT",
                                "contractType": "LinearPerpetual",
                                "status": "Trading",
                            }
                        ],
                        "nextPageCursor": "",
                    },
                },
            )
        if path == "/v5/market/kline":
            if params["symbol"] == "BAD":
                return httpx.Response(
                    200, json={"retCode": 10001, "retMsg": "Not supported symbols", "result": {}}
                )
            step_ms = 60_000 if params["interval"] == "1" else 86_400_000
            start_ms = int(params["start"])
            end_ms = int(params["end"])
            limit = int(params["limit"])
            t = (start_ms + step_ms - 1) // step_ms * step_ms
            rows = []
            while t <= end_ms and len(rows) < limit:
                rows.append([str(t), "200", "205", "195", "202", "50", "10000"])
                t += step_ms
            rows.reverse()  # Bybit returns reverse-chronological
            return httpx.Response(
                200, json={"retCode": 0, "result": {"symbol": params["symbol"], "list": rows}}
            )
        if path == "/v5/market/tickers":
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "time": 1710000000000,
                    "result": {
                        "list": [
                            {
                                "symbol": "BTCUSDT",
                                "lastPrice": "68000",
                                "price24hPcnt": "0.025",
                                "turnover24h": "900000000",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404)

    return handler


def test_bybit_symbols_cursor_pagination_bar_end_and_quotes() -> None:
    source = get_source("bybit", mock_http(bybit_handler()))
    spot = source.market("spot-usdt")
    perp = source.market("perp-usdt")
    assert [s.symbol for s in source.symbols(spot)] == ["BTCUSDT"]
    assert [s.symbol for s in source.symbols(perp)] == ["BTCUSDT", "SOLUSDT"]
    assert perp.suffix == ".PERP"

    req = DownloadRequest(
        "bybit",
        "perp-usdt",
        ["BTCUSDT"],
        "1m",
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 2, tzinfo=UTC),
    )
    chunks = source.plan(req)
    assert len(chunks) == 2
    bars = [b for c in chunks for b in source.fetch(c, req)]
    assert len(bars) == 1440
    assert bars[0].end == datetime(2024, 1, 1, 0, 1, tzinfo=UTC)
    assert bars[-1].end == datetime(2024, 1, 2, 0, 0, tzinfo=UTC)

    # Forming bar beyond now+1s is excluded
    future_req = DownloadRequest(
        "bybit", "spot-usdt", ["BTCUSDT"], "1d", NOW - timedelta(days=2), NOW + timedelta(days=2)
    )
    future_bars = source.fetch(source.plan(future_req)[0], future_req)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in future_bars)

    quotes = source.quotes(perp, ["BTCUSDT"])
    assert len(quotes) == 1
    assert quotes[0].price == 68000.0
    assert quotes[0].change_pct == pytest.approx(2.5)
    assert quotes[0].volume == 900000000.0

    bad_req = DownloadRequest("bybit", "spot-usdt", ["BAD"], "1d", NOW - timedelta(days=3), NOW)
    with pytest.raises(ConfigError, match="Not supported symbols"):
        source.fetch(source.plan(bad_req)[0], bad_req)


# ---- Hyperliquid -----------------------------------------------------------------------------


def hyperliquid_handler(
    requests_seen: list[dict[str, Any]] | None = None, *, rate_limit_once: bool = False
) -> Any:
    attempts = {"candles": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/info"
        body = json.loads(request.content.decode())
        if requests_seen is not None:
            requests_seen.append(body)
        req_type = body["type"]
        if req_type == "meta":
            return httpx.Response(
                200,
                json={
                    "universe": [
                        {"name": "ETH", "szDecimals": 4, "maxLeverage": 50},
                        {"name": "BTC", "szDecimals": 5, "maxLeverage": 50},
                        {"name": "DEAD", "szDecimals": 2, "isDelisted": True},
                    ]
                },
            )
        if req_type == "spotMeta":
            return httpx.Response(
                200,
                json={
                    "tokens": [
                        {"name": "USDC", "index": 0},
                        {"name": "PURR", "index": 1},
                        {"name": "HYPE", "index": 150},
                    ],
                    "universe": [
                        {"tokens": [1, 0], "name": "PURR/USDC", "index": 0},
                        {"tokens": [150, 0], "name": "@107", "index": 107},
                    ],
                },
            )
        if req_type == "candleSnapshot":
            attempts["candles"] += 1
            if rate_limit_once and attempts["candles"] == 1:
                return httpx.Response(429, headers={"Retry-After": "1"})
            req = body["req"]
            step_ms = 60_000 if req["interval"] == "1m" else 86_400_000
            t0 = (int(req["startTime"]) + step_ms - 1) // step_ms * step_ms
            t1 = int(req["endTime"])
            rows = []
            t = t0
            while t <= t1 and len(rows) < 5:
                rows.append(
                    {
                        "t": t,
                        "T": t + step_ms - 1,
                        "s": req["coin"],
                        "i": req["interval"],
                        "o": "10.0",
                        "h": "11.0",
                        "l": "9.5",
                        "c": "10.5",
                        "v": "250.0",
                    }
                )
                t += step_ms
            return httpx.Response(200, json=rows)
        if req_type == "metaAndAssetCtxs":
            return httpx.Response(
                200,
                json=[
                    {"universe": [{"name": "BTC"}, {"name": "ETH"}]},
                    [
                        {"midPx": "65000.0", "prevDayPx": "62500.0", "dayNtlVlm": "500000000"},
                        {"markPx": "3200.0", "prevDayPx": "3200.0", "dayNtlVlm": "200000000"},
                    ],
                ],
            )
        if req_type == "allMids":
            return httpx.Response(200, json={"PURR/USDC": "0.25", "@107": "24.5"})
        return httpx.Response(404)

    return handler


def test_hyperliquid_perp_spot_candles_retry_and_quotes() -> None:
    seen: list[dict[str, Any]] = []
    source = get_source("hyperliquid", mock_http(hyperliquid_handler(seen, rate_limit_once=True)))
    perp = source.market("perp-usdc")
    spot = source.market("spot-usdc")

    assert [s.symbol for s in source.symbols(perp)] == ["BTC", "ETH"]
    assert [s.symbol for s in source.symbols(spot)] == ["HYPE/USDC", "PURR/USDC"]

    # Spot display symbol HYPE/USDC resolves to @107 in candleSnapshot
    spot_req = DownloadRequest(
        "hyperliquid",
        "spot-usdc",
        ["HYPE/USDC"],
        "1m",
        datetime(2024, 5, 1, 0, 0, tzinfo=UTC),
        datetime(2024, 5, 1, 0, 10, tzinfo=UTC),
    )
    bars = source.fetch(source.plan(spot_req)[0], spot_req)
    assert len(bars) == 5
    assert bars[0].end == datetime(2024, 5, 1, 0, 1, tzinfo=UTC)
    candle_calls = [r for r in seen if r["type"] == "candleSnapshot"]
    assert len(candle_calls) == 2  # retried once after 429
    assert candle_calls[-1]["req"]["coin"] == "@107"

    # Hyperliquid chunks at 5,000 bars
    big_req = DownloadRequest(
        "hyperliquid",
        "perp-usdc",
        ["BTC"],
        "1m",
        datetime(2024, 5, 1, 0, 0, tzinfo=UTC),
        datetime(2024, 5, 5, 0, 0, tzinfo=UTC),  # 5,760 minutes -> 2 chunks
    )
    assert len(source.plan(big_req)) == 2

    # Forming bar exclusion
    perp_req = DownloadRequest(
        "hyperliquid", "perp-usdc", ["BTC"], "1d", NOW - timedelta(days=1), NOW + timedelta(days=2)
    )
    perp_bars = source.fetch(source.plan(perp_req)[0], perp_req)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in perp_bars)

    perp_quotes = source.quotes(perp, ["BTC"])
    assert len(perp_quotes) == 1
    assert perp_quotes[0].price == 65000.0
    assert perp_quotes[0].change_pct == pytest.approx(4.0)

    spot_quotes = source.quotes(spot, ["HYPE/USDC", "PURR/USDC"])
    assert {q.symbol: q.price for q in spot_quotes} == {"HYPE/USDC": 24.5, "PURR/USDC": 0.25}


def test_hyperliquid_honors_cancel_token() -> None:
    from vector_trading import _core

    token = _core.CancelToken()
    token.cancel()
    source = get_source("hyperliquid", mock_http(hyperliquid_handler(), cancel=token))
    with pytest.raises(CancelledError):
        source.symbols(source.market("perp-usdc"))


# ---- DEX (GeckoTerminal) ---------------------------------------------------------------------


def dex_handler(calls: list[str] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if calls is not None:
            calls.append(f"{path}?{request.url.query.decode()}")
        if path == "/api/v2/networks/trending_pools":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "eth_0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
                            "type": "pool",
                            "attributes": {
                                "address": "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
                                "name": "WETH / USDC 0.05%",
                            },
                            "relationships": {
                                "network": {"data": {"id": "eth", "type": "network"}},
                                "dex": {"data": {"id": "uniswap_v3", "type": "dex"}},
                            },
                        }
                    ],
                    "included": [
                        {
                            "id": "uniswap_v3",
                            "type": "dex",
                            "attributes": {"name": "Uniswap V3 (Ethereum)"},
                        }
                    ],
                },
            )
        if path == "/api/v2/networks/solana/trending_pools":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "solana_58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2",
                            "type": "pool",
                            "attributes": {
                                "address": "58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2",
                                "name": "SOL / USDC",
                            },
                            "relationships": {
                                "network": {"data": {"id": "solana", "type": "network"}},
                                "dex": {"data": {"id": "raydium", "type": "dex"}},
                            },
                        }
                    ]
                },
            )
        if path == "/api/v2/search/pools":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "polygon_pos_0xabc123",
                            "type": "pool",
                            "attributes": {
                                "address": "0xabc123",
                                "name": "WMATIC / USDC",
                            },
                            "relationships": {
                                "dex": {"data": {"id": "quickswap_v3", "type": "dex"}}
                            },
                        }
                    ],
                    "included": [
                        {
                            "id": "quickswap_v3",
                            "type": "dex",
                            "attributes": {"name": "QuickSwap V3"},
                        }
                    ],
                },
            )
        if path.startswith("/api/v2/networks/eth/pools/") and "/ohlcv/" in path:
            is_day = path.endswith("/day")
            step = 86400 if is_day else 60
            before = int(request.url.params["before_timestamp"])
            t0 = (before // step - 3) * step
            rows = [
                [t0 + i * step, 3000.0 + i, 3050.0, 2980.0, 3020.0 + i, 50000.0]
                for i in range(4)
                if t0 + i * step < before
            ]
            return httpx.Response(
                200,
                json={"data": {"attributes": {"ohlcv_list": list(reversed(rows))}}},
            )
        if path == "/api/v2/networks/eth/pools/0x88e6":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "eth_0x88e6",
                        "attributes": {
                            "address": "0x88e6",
                            "base_token_price_usd": "3125.5",
                            "price_change_percentage": {"h24": "3.4"},
                            "volume_usd": {"h24": "45000000"},
                        },
                    }
                },
            )
        if path == "/api/v2/networks/solana/pools/multi/poolA,poolB":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "attributes": {
                                "address": "poolA",
                                "base_token_price_usd": "180.0",
                                "price_change_percentage": {"h24": "-1.2"},
                                "volume_usd": {"h24": "1200000"},
                            }
                        },
                        {
                            "attributes": {
                                "address": "poolB",
                                "base_token_price_usd": "2.5",
                                "price_change_percentage": {"h24": "5.0"},
                                "h24_volume_usd": "900000",
                            }
                        },
                    ]
                },
            )
        return httpx.Response(404)

    return handler


def test_dex_symbols_search_ohlcv_and_quotes() -> None:
    calls: list[str] = []
    source = get_source("dex", mock_http(dex_handler(calls)))
    market = source.market("pools")
    assert "eth" in [g.id for g in source.groups(market)]

    trending = source.symbols(market)
    assert len(trending) == 1
    assert trending[0].symbol == "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
    assert "WETH / USDC 0.05%" in trending[0].name
    assert "Uniswap V3" in trending[0].name
    assert "Uniswap V3" in trending[0].exchange

    found = source.symbols(market, query="wmatic")
    assert found[0].symbol == "polygon_pos:0xabc123"
    assert found[0].exchange == "QuickSwap V3"

    sol_trending = source.symbols(market, group="solana")
    assert sol_trending[0].symbol == "solana:58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2"
    assert sol_trending[0].exchange == "raydium"

    # Invalid pool symbol fails clearly in plan()
    bad_req = DownloadRequest("dex", "pools", ["0x88e6"], "1d", NOW - timedelta(days=5), NOW)
    with pytest.raises(ConfigError, match="<network>:<pool_address>"):
        source.plan(bad_req)

    # Recent 1m bars (within 180-day limit) and forming-bar exclusion on 1d
    pool_sym = "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
    recent_end = NOW.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    req_1m = DownloadRequest(
        "dex",
        "pools",
        [pool_sym],
        "1m",
        recent_end - timedelta(hours=1),
        recent_end,
    )
    bars_1m = source.fetch(source.plan(req_1m)[0], req_1m)
    assert [b.end for b in bars_1m] == sorted(b.end for b in bars_1m)
    assert bars_1m[-1].end == recent_end
    assert any("/ohlcv/minute?" in c for c in calls)

    req_1d = DownloadRequest(
        "dex", "pools", [pool_sym], "1d", NOW - timedelta(days=3), NOW + timedelta(days=2)
    )
    bars_1d = source.fetch(source.plan(req_1d)[0], req_1d)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in bars_1d)
    assert any("/ohlcv/day?" in c for c in calls)

    q_single = source.quotes(market, ["eth:0x88e6"])
    assert len(q_single) == 1 and q_single[0].price == 3125.5 and q_single[0].change_pct == 3.4

    q_multi = source.quotes(market, ["solana:poolA", "solana:poolB"])
    assert {q.symbol: q.price for q in q_multi} == {"solana:poolA": 180.0, "solana:poolB": 2.5}


# ---- End-to-end download + OHLCV store integration -------------------------------------------


def test_bybit_download_writes_parquet_and_ingests_perp_suffix(settings: Settings) -> None:
    result = downloads.run_download(
        settings,
        {
            "source": "bybit",
            "market": "perp-usdt",
            "symbols": ["BTCUSDT"],
            "interval": "1d",
            "start": (NOW - timedelta(days=5)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "bybit_perp",
        },
        http=mock_http(bybit_handler()),
    )
    assert result["rows"] >= 1
    frame = pl.read_parquet(settings.data_dir / "bybit_perp.parquet")
    assert frame["symbol"].unique().to_list() == ["BTCUSDT"]
    series = {
        (s["source"], s["market"], s["instrument"]) for s in ohlcv.catalog(settings)["series"]
    }
    assert ("bybit", "perp-usdt", "BTCUSDT.PERP") in series


# ---- Review regression tests (case sensitivity, clipping, 180d clamp, 30-pool batch, 500 null)


def test_symbol_normalization_and_run_download_preserves_solana_and_hyperliquid_k_case(
    settings: Settings,
) -> None:
    sol_pool = "Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE"
    sol_id = f"solana:{sol_pool}"
    dex_paths: list[str] = []

    def dex_case_handler(request: httpx.Request) -> httpx.Response:
        dex_paths.append(request.url.path)
        if request.url.path == f"/api/v2/networks/solana/pools/{sol_pool}/ohlcv/day":
            start_day = int(
                (NOW - timedelta(days=3))
                .replace(hour=0, minute=0, second=0, microsecond=0)
                .timestamp()
            )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "attributes": {
                            "ohlcv_list": [
                                [start_day + k * 86400, 1.0, 2.0, 0.5, 1.5, 100.0] for k in range(2)
                            ]
                        }
                    }
                },
            )
        if request.url.path == f"/api/v2/networks/solana/pools/{sol_pool}":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "attributes": {
                            "address": sol_pool,
                            "base_token_price_usd": "199.5",
                            "price_change_percentage": {"h24": "2.0"},
                            "volume_usd": {"h24": "1000000"},
                        }
                    }
                },
            )
        return httpx.Response(404)

    dex_src = get_source("dex", mock_http(dex_case_handler))
    assert dex_src.normalize_symbol(f"Solana:{sol_pool}") == sol_id
    assert dex_src.normalize_symbol("ETH:0xAbCdEf") == "eth:0xAbCdEf"

    dex_res = downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": [f"SOLANA:{sol_pool}"],
            "interval": "1d",
            "start": (NOW - timedelta(days=4)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "sol_pool",
        },
        http=mock_http(dex_case_handler),
    )
    assert dex_res["symbols"] == [sol_id]
    assert f"/api/v2/networks/solana/pools/{sol_pool}/ohlcv/day" in dex_paths
    sol_frame = pl.read_parquet(settings.data_dir / "sol_pool.parquet")
    assert sol_frame["symbol"].unique().to_list() == [sol_id]
    sol_quotes = downloads.quotes(settings, "sol_pool", http=mock_http(dex_case_handler))
    assert sol_quotes[0]["symbol"] == sol_id and sol_quotes[0]["price"] == 199.5

    hl_coins_seen: list[str] = []

    def hl_case_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if body["type"] == "meta":
            return httpx.Response(
                200,
                json={"universe": [{"name": "BTC"}, {"name": "kPEPE"}, {"name": "kSHIB"}]},
            )
        if body["type"] == "candleSnapshot":
            coin = body["req"]["coin"]
            hl_coins_seen.append(coin)
            if coin != "kPEPE":
                return httpx.Response(500, text="null")
            t0 = int(body["req"]["startTime"])
            return httpx.Response(
                200,
                json=[
                    {
                        "t": t0,
                        "T": t0 + 86399999,
                        "o": "0.01",
                        "h": "0.02",
                        "l": "0.01",
                        "c": "0.015",
                        "v": "5000",
                    }
                ],
            )
        if body["type"] == "metaAndAssetCtxs":
            return httpx.Response(
                200,
                json=[
                    {"universe": [{"name": "kPEPE"}]},
                    [{"midPx": "0.015", "prevDayPx": "0.010", "dayNtlVlm": "100000"}],
                ],
            )
        return httpx.Response(404)

    hl_src = get_source("hyperliquid", mock_http(hl_case_handler))
    assert hl_src.normalize_symbol("kPEPE") == "kPEPE"
    assert hl_src.normalize_symbol("btc") == "BTC"
    assert hl_src.normalize_symbol("Btc") == "BTC"
    hl_src.symbols(hl_src.market("perp-usdc"))
    assert hl_src.normalize_symbol("kpepe") == "kPEPE"

    hl_res = downloads.run_download(
        settings,
        {
            "source": "hyperliquid",
            "market": "perp-usdc",
            "symbols": ["kPEPE"],
            "interval": "1d",
            "start": (NOW - timedelta(days=4)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "hl_kpepe",
        },
        http=mock_http(hl_case_handler),
    )
    assert hl_res["symbols"] == ["kPEPE"]
    assert hl_coins_seen == ["kPEPE"]
    hl_frame = pl.read_parquet(settings.data_dir / "hl_kpepe.parquet")
    assert hl_frame["symbol"].unique().to_list() == ["kPEPE"]
    hl_quotes = downloads.quotes(settings, "hl_kpepe", http=mock_http(hl_case_handler))
    assert hl_quotes[0]["symbol"] == "kPEPE" and hl_quotes[0]["price"] == 0.015


def test_okx_and_dex_clip_out_of_window_bars_and_okx_swap_uses_base_volume(
    settings: Settings,
) -> None:
    day_s = 86400

    def okx_full_limit(request: httpx.Request) -> httpx.Response:
        after_s = int(request.url.params["after"]) // 1000
        limit = int(request.url.params["limit"])
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    [
                        str((after_s - k * day_s) * 1000),
                        "1",
                        "2",
                        "0.5",
                        "1.5",
                        "1000",
                        "10",
                        "15",
                        "1",
                    ]
                    for k in range(1, limit + 1)
                ],
            },
        )

    downloads.run_download(
        settings,
        {
            "source": "okx",
            "market": "perp-usdt",
            "symbols": ["BTC-USDT-SWAP"],
            "interval": "1d",
            "start": "2024-01-01",
            "end": "2024-01-04",
            "dataset_id": "okx_clip",
        },
        http=mock_http(okx_full_limit),
    )
    okx_df = pl.read_parquet(settings.data_dir / "okx_clip.parquet")
    assert okx_df.height == 3
    assert okx_df["datetime"].min() == datetime(2024, 1, 2, tzinfo=UTC)
    assert okx_df["datetime"].max() == datetime(2024, 1, 4, tzinfo=UTC)
    assert okx_df["volume"].to_list() == [10.0, 10.0, 10.0]

    def dex_inclusive(request: httpx.Request) -> httpx.Response:
        before_s = int(request.url.params["before_timestamp"])
        newest = before_s // day_s * day_s
        return httpx.Response(
            200,
            json={
                "data": {
                    "attributes": {
                        "ohlcv_list": [[newest - k * day_s, 1, 2, 0.5, 1.5, 25] for k in range(180)]
                    }
                }
            },
        )

    end_day = (NOW - timedelta(days=5)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_day = end_day - timedelta(days=3)
    downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1d",
            "start": start_day.date().isoformat(),
            "end": end_day.date().isoformat(),
            "dataset_id": "dex_clip",
        },
        http=mock_http(dex_inclusive),
    )
    dex_df = pl.read_parquet(settings.data_dir / "dex_clip.parquet")
    assert dex_df.height == 3
    assert dex_df["datetime"].min() == start_day + timedelta(days=1)
    assert dex_df["datetime"].max() == end_day


def test_dex_minute_aligned_full_1000_bar_windows_preserve_all_bars(settings: Settings) -> None:
    def gecko_1m(request: httpx.Request) -> httpx.Response:
        before = int(request.url.params["before_timestamp"])
        limit = int(request.url.params["limit"])
        newest = before // 60 * 60
        return httpx.Response(
            200,
            json={
                "data": {
                    "attributes": {
                        "ohlcv_list": [[newest - k * 60, 1, 2, 0.5, 1.5, 10] for k in range(limit)]
                    }
                }
            },
        )

    end = NOW.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    start = end - timedelta(minutes=3000)  # 3 full minute-aligned 1000-bar windows
    downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1m",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "dataset_id": "dex_3000",
        },
        http=mock_http(gecko_1m),
    )
    got = set(pl.read_parquet(settings.data_dir / "dex_3000.parquet")["datetime"].to_list())
    want = {start + timedelta(minutes=i + 1) for i in range(3000)}
    assert got == want


def test_dex_clamps_365_day_requests_to_180_days(settings: Settings) -> None:
    floor_limit = int((NOW - timedelta(days=181)).timestamp())

    def dex_180d_handler(request: httpx.Request) -> httpx.Response:
        before_s = int(request.url.params["before_timestamp"])
        if before_s < floor_limit:
            return httpx.Response(
                401,
                json={"error": "You can only access data from the past 180 days with Public API."},
            )
        step = 60 if "/ohlcv/minute" in request.url.path else 86400
        open_s = (before_s // step - 1) * step
        return httpx.Response(
            200,
            json={"data": {"attributes": {"ohlcv_list": [[open_s, 10.0, 11.0, 9.0, 10.5, 50.0]]}}},
        )

    logs: list[str] = []
    source = get_source("dex", mock_http(dex_180d_handler))
    req_1m = DownloadRequest("dex", "pools", ["eth:0xabc"], "1m", NOW - timedelta(days=365), NOW)
    chunks = source.plan(req_1m)
    assert "clamped_start" in req_1m.extra
    assert chunks[0].start >= NOW - timedelta(days=181)

    res = downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1d",
            "start": (NOW - timedelta(days=365)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "dex_365d",
        },
        log=logs.append,
        http=mock_http(dex_180d_handler),
    )
    assert res["rows"] >= 1
    assert any("starting there" in msg for msg in logs)


def test_dex_quotes_batches_over_30_pools_per_network() -> None:
    batches_seen: list[int] = []

    def batch_handler(request: httpx.Request) -> httpx.Response:
        prefix = "/api/v2/networks/eth/pools/multi/"
        assert request.url.path.startswith(prefix)
        addrs = request.url.path[len(prefix) :].split(",")
        batches_seen.append(len(addrs))
        if len(addrs) > 30:
            return httpx.Response(400, json={"errors": [{"title": "maximum 30 addresses allowed"}]})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "attributes": {
                            "address": addr,
                            "base_token_price_usd": "1.25",
                            "price_change_percentage": {"h24": "0.5"},
                            "volume_usd": {"h24": "1000"},
                        }
                    }
                    for addr in addrs
                ]
            },
        )

    source = get_source("dex", mock_http(batch_handler))
    pools = [f"eth:0x{i:040x}" for i in range(35)]
    quotes = source.quotes(source.market("pools"), pools)
    assert batches_seen == [30, 5]
    assert len(quotes) == 35


def test_hyperliquid_unknown_coin_500_null_and_http_post_json() -> None:
    calls = {"candles": 0, "transient": 0, "post": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if body.get("type") == "candleSnapshot":
            if body["req"]["coin"] == "RETRYME":
                calls["transient"] += 1
                if calls["transient"] == 1:
                    return httpx.Response(500, json={"error": "temporary"})
                return httpx.Response(
                    200,
                    json=[
                        {
                            "t": int(body["req"]["startTime"]),
                            "o": "1",
                            "h": "2",
                            "l": "1",
                            "c": "1.5",
                            "v": "10",
                        }
                    ],
                )
            calls["candles"] += 1
            return httpx.Response(500, text="null")
        calls["post"] += 1
        if calls["post"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"ok": True})

    http = mock_http(handler)
    assert http.post_json("https://example.test/info", {"type": "ping"}) == {"ok": True}
    assert calls["post"] == 2

    source = get_source("hyperliquid", http)
    req = DownloadRequest(
        "hyperliquid", "perp-usdc", ["UNKNOWN"], "1d", NOW - timedelta(days=2), NOW
    )
    with pytest.raises(ConfigError, match="unknown or unsupported symbol"):
        source.fetch(source.plan(req)[0], req)
    assert calls["candles"] == 1  # HTTP 500 null is not retried as a rate limit

    retry_req = DownloadRequest(
        "hyperliquid", "perp-usdc", ["RETRYME"], "1d", NOW - timedelta(days=2), NOW
    )
    bars = source.fetch(source.plan(retry_req)[0], retry_req)
    assert len(bars) == 1 and calls["transient"] == 2  # non-null 500 still retries


def test_dex_download_spaces_requests_and_waits_out_the_vendor_rate_limit(
    settings: Settings,
) -> None:
    """``run_download`` gets a client with no delay of its own: the DEX source must ask for one."""
    slept: list[float] = []
    served = 0
    limited_at: float | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal served, limited_at
        if served == 3:  # the window is full until about a minute of waiting has passed
            if limited_at is None:
                limited_at = sum(slept)
            if sum(slept) - limited_at < 55.0:
                return httpx.Response(429, headers={"Retry-After": "0"})
            served = 0
        served += 1
        newest = int(request.url.params["before_timestamp"]) // 60 * 60
        return httpx.Response(
            200,
            json={"data": {"attributes": {"ohlcv_list": [[newest, 1, 2, 0.5, 1.5, 10]]}}},
        )

    end = NOW.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    result = downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1m",
            "start": (end - timedelta(minutes=6000)).isoformat(),
            "end": end.isoformat(),
            "dataset_id": "dex_limited",
        },
        http=Http(httpx.MockTransport(handler), sleep=slept.append),
    )
    assert result["rows"] == 6
    assert len([s for s in slept if 1.5 < s <= 2.1]) >= 5  # every request after the first


def test_hyperliquid_1m_download_starts_at_the_retained_candles(settings: Settings) -> None:
    starts: list[tuple[str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["type"] == "candleSnapshot"
        req = body["req"]
        starts.append((req["coin"], int(req["startTime"])))
        open_ms = (int(req["startTime"]) // 60_000 + 1) * 60_000
        row = {"t": open_ms, "o": "1", "h": "2", "l": "1", "c": "1.5", "v": "10"}
        return httpx.Response(200, json=[row])

    logs: list[str] = []
    downloads.run_download(  # no start: the default is a year back
        settings,
        {
            "source": "hyperliquid",
            "market": "perp-usdc",
            "symbols": ["BTC", "ETH"],
            "interval": "1m",
            "dataset_id": "hl_1m",
        },
        log=logs.append,
        http=mock_http(handler),
    )
    assert [coin for coin, _ in starts] == ["BTC", "ETH"]
    oldest = datetime.now(UTC) - timedelta(minutes=5001)
    assert all(start >= oldest.timestamp() * 1000 for _, start in starts)
    assert any("starting there" in message for message in logs)


def test_dex_volume_is_the_base_token_amount() -> None:
    open_s = int(datetime(2024, 1, 1, tzinfo=UTC).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [[open_s, 1400.0, 1600.0, 1300.0, 1500.0, 3000.0]]  # volume in USD
        return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": rows}}})

    source = get_source("dex", mock_http(handler))
    request = DownloadRequest(
        "dex",
        "pools",
        ["eth:0xabc"],
        "1d",
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 2, tzinfo=UTC),
    )
    [bar] = source.fetch(Chunk("eth:0xabc", request.start, request.end), request)
    assert bar.volume == pytest.approx(2.0)  # 3000 USD at a close of 1500 USD
    assert any("volume" in note.lower() for note in source.notes)


@pytest.mark.parametrize(
    "symbol",
    [
        "eth:a/../..",
        "eth:..",
        "eth:.",
        "eth:0xabc?x=1",
        "eth:0xabc#frag",
        "eth:aaa,bbb",
        "eth:%2e%2e",
        "eth:0x abc",
        "../../tokens:abc",
        "eth/pools:abc",
    ],
)
def test_dex_refuses_an_id_that_would_rewrite_the_url(symbol: str) -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        return httpx.Response(200, json={"data": []})

    source = get_source("dex", mock_http(handler))
    request = DownloadRequest("dex", "pools", [symbol], "1d", NOW - timedelta(days=3), NOW)
    with pytest.raises(ConfigError):
        source.plan(request)
    with pytest.raises(ConfigError):
        source.fetch(Chunk(symbol, request.start, request.end), request)
    with pytest.raises(ConfigError):
        source.quotes(source.market("pools"), [symbol])
    assert sent == []


def test_dex_refuses_a_group_that_would_rewrite_the_url_and_keeps_real_ids() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"data": []})

    source = get_source("dex", mock_http(handler))
    market = source.market("pools")
    for query in (None, "weth"):
        with pytest.raises(ConfigError):
            source.symbols(market, group="../../search/pools?query=zz#", query=query)
    assert paths == []

    source.symbols(market, group="sui-network")
    assert paths == ["/api/v2/networks/sui-network/trending_pools"]
    for symbol in (
        "ton:EQAJ_seDWXCvKh7zObjzByO4quyDzAcaZjRgsmTnyMumXR1H-",
        "sui-network:0xabc::pool_v3.Pool",
        "polygon_pos:0xabc123",
    ):
        paths.clear()
        source.quotes(market, [symbol])
        network, pool = symbol.split(":", 1)
        assert paths == [f"/api/v2/networks/{network}/pools/{pool}"]
