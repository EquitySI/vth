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


# ---- Markets ---------------------------------------------------------------------------------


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


# ---- named hosts and pacing (Spec 41 section 5.2) -----------------------------------------


def test_every_core_source_names_the_hosts_its_addresses_reach() -> None:
    from vector_trading.services.sources import binance, dnse, tradingview, yahoo

    reached = {
        "binance": (binance.BASE, binance.FUTURES),
        "dnse": (dnse.CHART, dnse.FEED),
        "yahoo": (yahoo.CHART, yahoo.SEARCH),
        "tradingview": (tradingview.SCAN,),
        "synthetic": (),
    }
    for source_id, addresses in reached.items():
        hosts = SOURCES[source_id].hosts
        assert hosts is not None and sorted(hosts) == sorted(
            {httpx.URL(a).host for a in addresses}
        ), source_id
        assert get_source(source_id).http.hosts == frozenset(hosts)


def test_a_core_source_refuses_a_host_it_does_not_name_before_sending() -> None:
    sent: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.url)
        return httpx.Response(200, json={})

    for source_id in ("binance", "dnse", "yahoo", "tradingview", "synthetic"):
        source = get_source(source_id, mock_http(handler))
        with pytest.raises(DataError, match=f"source '{source_id}' asked for example.test"):
            source.http.get_json("https://example.test/x")
    assert sent == []


def test_a_core_source_follows_a_redirect_only_to_a_host_it_names() -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        hops = {
            "/named": "https://fapi.binance.com/landed",
            "/other": "https://example.test/landed",
        }
        if request.url.path in hops:
            return httpx.Response(302, headers={"Location": hops[request.url.path]})
        return httpx.Response(200, json={"at": request.url.host})

    source = get_source("binance", mock_http(handler))
    assert source.http.get_json("https://data-api.binance.vision/named") == {
        "at": "fapi.binance.com"
    }
    with pytest.raises(DataError, match=r"asked for example\.test"):
        source.http.get_json("https://data-api.binance.vision/other")
    assert sent == [
        "https://data-api.binance.vision/named",
        "https://fapi.binance.com/landed",
        "https://data-api.binance.vision/other",
    ]


def test_sources_on_one_client_keep_their_own_pace(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.services.sources import http as http_module

    now = [1000.0]
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(round(seconds, 6))
        now[0] += seconds

    monkeypatch.setattr(http_module, "time", type("Clock", (), {"monotonic": lambda: now[0]}))
    shared = Http(httpx.MockTransport(lambda r: httpx.Response(200, json={})), sleep=sleep)
    yahoo, binance = get_source("yahoo", shared), get_source("binance", shared)
    yahoo.http.get_json("https://query1.finance.yahoo.com/a")
    binance.http.get_json("https://data-api.binance.vision/a")  # its own clock: no wait
    now[0] += 0.1
    yahoo.http.get_json("https://query1.finance.yahoo.com/b")
    binance.http.get_json("https://data-api.binance.vision/b")
    assert waits == [0.3]  # yahoo waits out its 0.4 s; binance's 0.12 s passed while it waited
    assert shared.hosts is None  # the shared client itself names no host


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
            {"source": "binance", "market": "spot-usdt", "symbols": ["BTCUSDT"], "interval": "1d",
             "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "x"},
            http=mock_http(lambda request: httpx.Response(200, json=[])),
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
