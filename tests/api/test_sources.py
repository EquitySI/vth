"""Data sources and download jobs against mocked vendors (Spec 27). No network."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from vector_trading import _core
from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.services import dataset_query, downloads
from vector_trading.services.profiles import get_profile
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, Http, get_source
from vector_trading.services.sources.base import DownloadRequest

NOW = datetime.now(UTC)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


def ts(day: str, hour: int = 0) -> int:
    return int(datetime.fromisoformat(f"{day}T{hour:02d}:00:00+00:00").timestamp())


# ---- Vietnam -------------------------------------------------------------------------------


def vietnam_handler(calls: list[httpx.Request] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        url = str(request.url)
        if "charts/history" in url:
            symbol = request.url.params["symbol"]
            if symbol == "NOPE":
                return httpx.Response(
                    200, json={"code": "SUCCESS", "data": {"t": None, "s": "no_data"}}
                )
            res = request.url.params["resolution"]
            start = ts("2024-03-04")
            step = 86400 if res == "1D" else 3600
            n = 3
            base = 20.0 if symbol in ("FPT", "ACB") else 1800.0
            return httpx.Response(
                200,
                json={
                    "code": "SUCCESS",
                    "data": {
                        "t": [start + i * step for i in range(n)],
                        "o": [base + i for i in range(n)],
                        "h": [base + i + 1 for i in range(n)],
                        "l": [base + i - 1 for i in range(n)],
                        "c": [base + i + 0.5 for i in range(n)],
                        "v": [1000 * (i + 1) for i in range(n)],
                    },
                },
            )
        if "/stock/exchange/hose" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "stockSymbol": "FPT",
                            "exchange": "hose",
                            "stockType": "s",
                            "companyNameVi": "FPT Corp",
                        },
                        {
                            "stockSymbol": "CFPT2301",
                            "exchange": "hose",
                            "stockType": "w",
                            "companyNameVi": "CW",
                        },
                        {
                            "stockSymbol": "ACB",
                            "exchange": "hose",
                            "stockType": "s",
                            "companyNameVi": "ACB Bank",
                        },
                    ]
                },
            )
        if "/stock/group/VN30" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "stockSymbol": "ACB",
                            "exchange": "hose",
                            "stockType": "s",
                            "companyNameVi": "ACB",
                        },
                    ]
                },
            )
        if url.endswith("/stock/FPT"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "stockSymbol": "FPT",
                        "matchedPrice": 50100,
                        "priceChangePercent": 1.11,
                        "stockVol": 14372200,
                        "exchangeSession": "LO",
                    }
                },
            )
        if url.endswith("/exchange-index/VNINDEX"):
            return httpx.Response(
                200, json={"data": {"indexValue": 1734.93, "changePercent": 0.01, "allQty": 6.5e8}}
            )
        return httpx.Response(404)

    return handler


def test_vietnam_prices_are_converted_from_thousand_vnd_and_daily_bars_end_at_the_close() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    request = DownloadRequest("vietnam", "hose", ["FPT"], "1d", NOW - timedelta(days=900), NOW)
    bars = source.fetch(source.plan(request)[0], request)
    assert [b.close for b in bars] == [20500.0, 21500.0, 22500.0]
    assert bars[0].end == datetime(2024, 3, 4, 7, 45, tzinfo=UTC), "14:45 Asia/Ho_Chi_Minh"


def test_vietnam_intraday_bar_end_is_start_plus_resolution_and_the_period_is_clamped() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    request = DownloadRequest("vietnam", "hose", ["FPT"], "1m", NOW - timedelta(days=400), NOW)
    chunks = source.plan(request)
    assert "clamped_start" in request.extra
    assert chunks[0].start >= NOW - timedelta(days=32)
    bars = source.fetch(chunks[0], request)
    assert bars[0].end == datetime(2024, 3, 4, 0, 1, tzinfo=UTC)


def test_vietnam_symbol_lists_exclude_warrants_and_support_groups_and_search() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    hose = source.market("hose")
    assert [s.symbol for s in source.symbols(hose)] == ["ACB", "FPT"]
    assert [s.symbol for s in source.symbols(hose, group="VN30")] == ["ACB"]
    assert [s.symbol for s in source.symbols(hose, query="fpt")] == ["FPT"]
    assert "VN30" in [g.id for g in source.groups(hose)]
    futures = source.symbols(source.market("futures"))
    assert {s.symbol for s in futures} >= {"VN30F1M", "VN30F2M"}


def test_vietnam_markets_are_flagged_and_indices_are_not_tradable() -> None:
    markets = {m.id: m for m in get_source("vietnam", mock_http(vietnam_handler())).markets}
    assert all(m.domestic for m in markets.values())
    assert markets["index"].tradable is False and markets["hose"].tradable is True
    assert markets["futures"].default_scale == 100_000.0
    assert markets["hose"].profile == "vn_stock_hose"


def test_vietnam_download_writes_vnd_prices_and_a_provenance_sidecar(settings: Settings) -> None:
    result = downloads.run_download(
        settings,
        {"source": "vietnam", "market": "hose", "symbols": ["fpt", "ACB", "NOPE"], "interval": "1d",
         "start": "2024-01-01", "end": "2024-12-31", "dataset_id": "vn_test"},
        http=mock_http(vietnam_handler()),
    )  # fmt: skip
    assert (
        result["rows"] == 6
        and result["skipped"] == ["NOPE"]
        and result["symbols"] == ["ACB", "FPT"]
    )
    frame = pl.read_parquet(settings.data_dir / "vn_test.parquet")
    assert frame.columns == ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    assert frame.filter(pl.col("symbol") == "FPT")["close"].to_list() == [20500.0, 21500.0, 22500.0]
    meta = downloads.read_meta(settings, "vn_test")
    assert meta["source"] == "vietnam" and meta["market"] == "hose" and meta["skipped"] == ["NOPE"]


def test_futures_are_scaled_by_the_contract_multiplier(settings: Settings) -> None:
    downloads.run_download(
        settings,
        {"source": "vietnam", "market": "futures", "symbols": ["VN30F1M"], "interval": "1d",
         "start": "2024-01-01", "end": "2024-12-31", "dataset_id": "vn30f"},
        http=mock_http(vietnam_handler()),
    )  # fmt: skip
    close = pl.read_parquet(settings.data_dir / "vn30f.parquet")["close"].to_list()
    assert close[0] == pytest.approx(1800.5 * 100_000)
    assert downloads.read_meta(settings, "vn30f")["scale"] == 100_000.0


def test_every_market_with_a_profile_closes_when_its_last_session_ends(
    settings: Settings,
) -> None:
    markets = [m for source in SOURCES.values() for m in source.markets if m.profile]
    assert markets
    for market in markets:
        profile = get_profile(settings, market.profile)
        assert market.timezone == profile.timezone, market.id
        assert market.close == profile.trading_sessions[-1].split("-")[1], market.id


def test_a_market_without_a_profile_states_its_close() -> None:
    closes = {
        (source.id, m.id): (m.timezone, m.close)
        for source in SOURCES.values()
        for m in source.markets
        if not m.profile
    }
    assert closes[("dnse", "index")] == ("Asia/Ho_Chi_Minh", "14:45")
    assert closes[("vietnam", "index")] == ("Asia/Ho_Chi_Minh", "14:45")
    others = {v for (source, _), v in closes.items() if source not in ("dnse", "vietnam")}
    assert others == {("UTC", "24:00")}


# ---- Binance ---------------------------------------------------------------------------------


def binance_handler(calls: list[int] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if "exchangeInfo" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "symbols": [
                        {
                            "symbol": "BTCUSDT",
                            "status": "TRADING",
                            "quoteAsset": "USDT",
                            "baseAsset": "BTC",
                            "isSpotTradingAllowed": True,
                        },
                        {
                            "symbol": "BTCEUR",
                            "status": "TRADING",
                            "quoteAsset": "EUR",
                            "baseAsset": "BTC",
                            "isSpotTradingAllowed": True,
                        },
                        {
                            "symbol": "OLDUSDT",
                            "status": "BREAK",
                            "quoteAsset": "USDT",
                            "baseAsset": "OLD",
                            "isSpotTradingAllowed": True,
                        },
                    ]
                },
            )
        p = request.url.params
        if p["symbol"] == "BAD":
            return httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."})
        a, b = int(p["startTime"]), int(p["endTime"])
        step = {"1m": 60_000, "1d": 86_400_000}[p["interval"]]
        if calls is not None:
            calls.append(a)
        rows = []
        t = (a + step - 1) // step * step
        while t <= b and len(rows) < int(p["limit"]):
            rows.append([t, "100", "101", "99", "100.5", "10", t + step - 1, "0", 1, "0", "0", "0"])
            t += step
        return httpx.Response(200, json=rows)

    return handler


def test_binance_paginates_in_windows_of_1000_bars_and_bar_end_is_open_plus_interval() -> None:
    calls: list[int] = []
    source = get_source("binance", mock_http(binance_handler(calls)))
    request = DownloadRequest(
        "binance",
        "spot-usdt",
        ["BTCUSDT"],
        "1m",
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 2, tzinfo=UTC),
    )
    chunks = source.plan(request)
    assert len(chunks) == 2, "1,440 minute bars need two requests"
    bars = [b for c in chunks for b in source.fetch(c, request)]
    assert len(bars) == 1440 and len({b.end for b in bars}) == 1440
    assert bars[0].end == datetime(2024, 1, 1, 0, 1, tzinfo=UTC)


def test_binance_symbols_only_trading_usdt_pairs_and_unknown_symbol_is_a_clear_error() -> None:
    source = get_source("binance", mock_http(binance_handler()))
    assert [s.symbol for s in source.symbols(source.market("spot-usdt"))] == ["BTCUSDT"]
    request = DownloadRequest("binance", "spot-usdt", ["BAD"], "1d", NOW - timedelta(days=3), NOW)
    with pytest.raises(DataError, match="400"):
        source.fetch(source.plan(request)[0], request)


# ---- Yahoo -----------------------------------------------------------------------------------


def test_yahoo_daily_bars_end_at_midnight_utc_of_the_next_day() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {"gmtoffset": -18000},
                            "timestamp": [ts("2024-03-04", 14), ts("2024-03-05", 14)],
                            "indicators": {
                                "quote": [
                                    {
                                        "open": [10, None],
                                        "high": [11, 12],
                                        "low": [9, 9],
                                        "close": [10.5, 11],
                                        "volume": [100, 200],
                                    }
                                ]
                            },
                        }
                    ]
                }
            },
        )

    source = get_source("yahoo", mock_http(handler))
    request = DownloadRequest("yahoo", "global", ["AAPL"], "1d", NOW - timedelta(days=30), NOW)
    bars = source.fetch(source.plan(request)[0], request)
    assert len(bars) == 1, "a bar with a missing price is skipped"
    assert bars[0].end == datetime(2024, 3, 5, tzinfo=UTC)


# ---- HTTP layer, progress, cancel ------------------------------------------------------------


def test_http_retries_429_then_succeeds_and_logs() -> None:
    sent = {"n": 0}
    logs: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent["n"] += 1
        if sent["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"ok": True})

    http = mock_http(handler, log=logs.append)
    assert http.get_json("https://example.test/x") == {"ok": True}
    assert sent["n"] == 2 and "HTTP 429" in logs[0]


def test_http_gives_up_after_repeated_server_errors() -> None:
    http = mock_http(lambda r: httpx.Response(503))
    with pytest.raises(DataError, match="503"):
        http.get_json("https://example.test/x")


def test_percent_is_monotonic_and_ends_at_100(settings: Settings) -> None:
    seen: list[float] = []
    downloads.run_download(
        settings,
        {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA", "BRAVO", "CHARLIE"],
         "interval": "1d", "start": "2024-01-01", "end": "2024-06-01", "dataset_id": "syn"},
        progress=lambda percent, label, info: seen.append(percent),
    )  # fmt: skip
    assert seen == sorted(seen) and seen[0] == 0.0 and seen[-1] == 100.0


def test_cancel_stops_between_requests_and_writes_nothing(settings: Settings) -> None:
    token = _core.CancelToken()
    count = {"n": 0}

    def progress(percent: float, label: str, info: dict[str, Any]) -> None:
        count["n"] += 1
        if count["n"] == 2:
            token.cancel()

    with pytest.raises(CancelledError):
        downloads.run_download(
            settings,
            {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA", "BRAVO", "CHARLIE"],
             "interval": "1d", "start": "2024-01-01", "end": "2024-06-01", "dataset_id": "never"},
            cancel=token,
            progress=progress,
        )  # fmt: skip
    assert not (settings.data_dir / "never.parquet").exists()


def test_no_data_at_all_is_an_error_with_advice(settings: Settings) -> None:
    with pytest.raises(DataError, match="returned no bars"):
        downloads.run_download(
            settings,
            {"source": "vietnam", "market": "hose", "symbols": ["NOPE"], "interval": "1d",
             "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "x"},
            http=mock_http(vietnam_handler()),
        )  # fmt: skip


def test_requests_are_validated(settings: Settings) -> None:
    base = {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"], "interval": "1d",
            "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "ok"}  # fmt: skip
    for bad, match in (
        ({"interval": "7m"}, "interval"),
        ({"dataset_id": "../x"}, "invalid"),
        ({"source": "nope"}, "unknown data source"),
        ({"symbols": []}, "at least one symbol"),
        ({"start": "2024-03-01"}, "before the end"),
        ({"mode": "append"}, "mode"),
        ({"scale": -1}, "scale"),
    ):
        with pytest.raises(ConfigError, match=match):
            downloads.run_download(settings, {**base, **bad})


def test_merge_mode_upserts_and_refresh_continues_from_the_last_bar(settings: Settings) -> None:
    body = {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"], "interval": "1d",
            "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "grow"}  # fmt: skip
    first = downloads.run_download(settings, body)
    second = downloads.run_download(settings, {**body, "end": "2024-03-01", "mode": "merge"})
    assert second["rows"] > first["rows"]
    frame = pl.read_parquet(settings.data_dir / "grow.parquet")
    assert frame.height == frame.select(["symbol", "datetime"]).n_unique(), "no duplicate bars"
    refresh = downloads.refresh_body(settings, "grow")
    assert refresh["mode"] == "merge" and refresh["symbols"] == ["ALPHA"]
    (settings.data_dir / "plain.parquet").write_bytes(
        (settings.data_dir / "grow.parquet").read_bytes()
    )
    with pytest.raises(ConfigError, match="not downloaded"):
        downloads.refresh_body(settings, "plain")


# ---- dataset tools ---------------------------------------------------------------------------


@pytest.fixture
def two(settings: Settings) -> Settings:
    for name, symbols in (("a", ["ALPHA", "BRAVO"]), ("b", ["BRAVO", "CHARLIE"])):
        downloads.run_download(
            settings,
            {"source": "synthetic", "market": "random-walk", "symbols": symbols, "interval": "1d",
             "start": "2024-01-01", "end": "2024-03-01", "dataset_id": name},
        )  # fmt: skip
    return settings


def test_query_filters_sorts_pages_and_counts(two: Settings) -> None:
    all_rows = dataset_query.query(two, "a", limit=1000)
    assert all_rows["total"] == 2 * 60 - 2 * 0 and all_rows["columns"][0] == "datetime"
    only = dataset_query.query(two, "a", symbols=["BRAVO"], limit=5)
    assert only["total"] == all_rows["total"] // 2 and len(only["rows"]) == 5
    assert only["rows"][0][0].endswith("Z")
    hi = dataset_query.query(
        two,
        "a",
        filters=[
            {"column": "close", "op": "gt", "value": 0},
            {"column": "symbol", "op": "in", "value": ["ALPHA"]},
        ],
        sort="close",
        descending=True,
        limit=3,
    )
    closes = [r[hi["columns"].index("close")] for r in hi["rows"]]
    assert closes == sorted(closes, reverse=True) and {r[1] for r in hi["rows"]} == {"ALPHA"}
    mid = dataset_query.query(two, "a", start="2024-02-01", end="2024-02-10", limit=1000)
    assert mid["total"] == 2 * 10
    between = dataset_query.query(
        two, "a", filters=[{"column": "volume", "op": "between", "value": [0, 1e9]}]
    )
    assert between["total"] == all_rows["total"]
    text = dataset_query.query(
        two, "a", filters=[{"column": "symbol", "op": "starts_with", "value": "AL"}]
    )
    assert text["total"] == all_rows["total"] // 2


def test_query_rejects_unknown_columns_operators_and_bad_values(two: Settings) -> None:
    for spec, match in (
        ({"column": "nope", "op": "eq", "value": 1}, "unknown column"),
        ({"column": "close", "op": "like", "value": 1}, "operator"),
        ({"column": "close", "op": "gt", "value": "abc"}, "does not fit"),
        ({"column": "close", "op": "gt"}, "needs a value"),
        ({"column": "close", "op": "between", "value": [1]}, "two values"),
    ):
        with pytest.raises(ConfigError, match=match):
            dataset_query.query(two, "a", filters=[spec])
    with pytest.raises(ConfigError, match="unknown column"):
        dataset_query.query(two, "a", sort="zzz")


def test_values_lists_distinct_with_counts(two: Settings) -> None:
    out = dataset_query.values(two, "b", "symbol")
    assert {v["value"] for v in out} == {"BRAVO", "CHARLIE"} and all(v["count"] == 60 for v in out)
    assert [v["value"] for v in dataset_query.values(two, "b", "symbol", q="CHA")] == ["CHARLIE"]


def test_stats_describe_symbols_and_check_quality(two: Settings) -> None:
    s = dataset_query.stats(two, "a")
    assert s["rows"] == 120 and s["symbols"] == 2 and s["interval"] == "1d"
    row = s["per_symbol"][0]
    assert row["symbol"] == "ALPHA" and row["rows"] == 60
    assert row["total_return"] == pytest.approx(row["last_close"] / row["first_close"] - 1)
    assert row["max_drawdown"] <= 0 and row["gaps"] == 0 and row["volatility_per_bar"] > 0
    assert s["quality"]["issues"] == [] and s["quality"]["duplicates"] == 0
    assert {c["name"] for c in s["columns"]} >= {"close", "symbol", "datetime"}
    assert s["meta"]["source"] == "synthetic"


def test_stats_flags_bad_data(settings: Settings) -> None:
    frame = pl.DataFrame({
        "datetime": [datetime(2024, 1, i + 1, tzinfo=UTC) for i in range(3)] + [datetime(2024, 1, 3, tzinfo=UTC)],
        "symbol": ["X"] * 4,
        "open": [1.0, 2.0, 3.0, 3.0], "high": [2.0, 3.0, 1.0, 4.0], "low": [0.5, 1.5, 2.5, 2.0],
        "close": [1.5, 2.5, 2.7, 3.0], "volume": [10.0, 0.0, 5.0, 5.0],
    })  # fmt: skip
    frame.write_parquet(settings.data_dir / "bad.parquet")
    q = dataset_query.stats(settings, "bad")["quality"]
    assert q["duplicates"] == 1 and q["high_below_low"] == 1 and q["zero_volume_bars"] == 1
    assert q["issues"]


def test_merge_union_dedupes_and_prefers_the_last(two: Settings) -> None:
    out = dataset_query.merge(two, {"datasets": ["a", "b"], "mode": "union", "limit": 5})
    assert out["total"] == 3 * 60 and out["conflicts"] == 60
    assert out["summary"]["symbols"] == ["ALPHA", "BRAVO", "CHARLIE"]
    last = dataset_query.merge(
        two, {"datasets": ["a", "b"], "prefer": "last", "symbols": ["BRAVO"], "limit": 1}
    )
    first = dataset_query.merge(
        two, {"datasets": ["a", "b"], "prefer": "first", "symbols": ["BRAVO"], "limit": 1}
    )
    assert (
        last["rows"][0][2:]
        == dataset_query.query(two, "b", symbols=["BRAVO"], limit=1)["rows"][0][2:]
    )
    assert (
        first["rows"][0][2:]
        == dataset_query.query(two, "a", symbols=["BRAVO"], limit=1)["rows"][0][2:]
    )


def test_merge_join_adds_columns_and_save_as_writes_a_dataset(two: Settings) -> None:
    out = dataset_query.merge(
        two,
        {"datasets": ["a", "b"], "mode": "join", "how": "inner", "save_as": "joined", "limit": 3},
    )
    assert out["total"] == 60, "only BRAVO is in both"
    assert "close_b" in out["columns"] and "close" in out["columns"]
    assert out["saved"]["id"] == "joined" and (two.data_dir / "joined.parquet").is_file()
    origin = json.loads((two.data_dir / "joined.meta.json").read_text())["origin"]
    assert origin["inputs"] == ["a", "b"] and origin["mode"] == "join"
    saved = dataset_query.merge(two, {"datasets": ["a", "b"], "save_as": "union", "limit": 1})
    assert saved["saved"]["rows"] == 180 and saved["saved"]["valid"] is True
    with pytest.raises(ConfigError, match="at least two"):
        dataset_query.merge(two, {"datasets": ["a"]})


def test_a_bar_returned_by_two_adjacent_windows_is_stored_once(settings: Settings) -> None:
    """Found against the real vendor: the Vietnam source returns the boundary day in both windows of a long
    daily request (it showed up as a duplicate (symbol, datetime) in the panel validator)."""
    result = downloads.run_download(
        settings,
        {"source": "vietnam", "market": "hose", "symbols": ["FPT"], "interval": "1d",
         "start": "2016-01-01", "end": "2024-12-31", "dataset_id": "long"},
        http=mock_http(vietnam_handler()),
    )  # fmt: skip
    assert (
        len(
            get_source("vietnam").plan(
                DownloadRequest(
                    "vietnam", "hose", ["FPT"], "1d", datetime(2016, 1, 1, tzinfo=UTC), NOW
                )
            )
        )
        > 1
    )
    assert result["rows"] == 3
