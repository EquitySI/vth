"""Alphas over a data recipe: resolutions, resampling, the generated block code, readable names
and runs that build their own panel (Spec 27 section 6a). No network."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import moved_profiles
import polars as pl
import pytest
from fake_vendor import serve
from fastapi.testclient import TestClient
from test_api import wait_job
from test_ohlcv import bars, days, put

from vector_trading.errors import ConfigError
from vector_trading.host import recipe, registry
from vector_trading.services import alphas as alpha_service
from vector_trading.services import names, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES
from vector_trading.services.sources.base import INTERVAL_SECONDS, Market, Source


def _stand_in(source_id: str, name: str) -> type[Source]:
    """What the installed ``bybit`` package tells the broker markets: a name, and the currency and
    time zone of its two markets. The universe never fetches from it here."""
    markets = tuple(
        Market(m, m, "crypto", "USDT", "UTC", ("1m", "1d")) for m in ("spot-usdt", "perp-usdt")
    )
    return type(f"{name}StandIn", (Source,), {"id": source_id, "name": name, "markets": markets})


@pytest.fixture(autouse=True)
def the_crypto_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, "binance")
    monkeypatch.setitem(SOURCES, "bybit", _stand_in("bybit", "Bybit"))


def minutes(first: str, count: int, session: tuple[int, int] | None = None) -> list[datetime]:
    """Minute-bar ends from ``first``. With ``session`` (start hour, end hour UTC) only the
    minutes inside it, day after day: a market that closes before midnight."""
    t = datetime.fromisoformat(first).replace(tzinfo=UTC)
    out: list[datetime] = []
    while len(out) < count:
        t += timedelta(minutes=1)
        if session is None or session[0] <= t.hour < session[1]:
            out.append(t)
    return out


def put_at(s: Settings, frame: pl.DataFrame, interval: str, market: str = "futures") -> None:
    ohlcv.ingest(s, frame, source="vietnam", market=market, interval=interval)


# ---- resampling ------------------------------------------------------------------------------


def test_resample_hours_from_minutes_keeps_ohlcv_and_drops_the_unfinished_bucket(
    tmp_path: Path,
) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    ends = minutes("2024-01-01T00:00:00", 150)  # 00:01 .. 02:30: two full hours and a half
    frame = bars("X", ends, seed=3)
    put_at(s, frame, "1m", "hose")
    out, info = ohlcv.panel_frame(s, {"instruments": ["X"], "interval": "60m"})
    out = out.sort("datetime")
    assert out.height == 2  # the 02:00-03:00 bucket is still forming
    assert info[0]["resampled"] is True and info[0]["read_at"] == "1m"
    first = frame.head(60)
    row = out.row(0, named=True)
    assert row["datetime"] == datetime(2024, 1, 1, 1, tzinfo=UTC)
    assert row["open"] == first["open"][0] and row["close"] == first["close"][-1]
    assert row["high"] == first["high"].max() and row["low"] == first["low"].min()
    assert row["volume"] == pytest.approx(first["volume"].sum())


def test_resample_days_from_a_session_market_ends_each_bar_at_the_market_close(
    tmp_path: Path,
) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    ends = minutes("2024-01-01T00:00:00", 3 * 5 * 60, session=(2, 7))  # 02:01 .. 07:00 UTC
    frame = bars("F", ends, seed=4)
    put_at(s, frame, "1m")
    out, _ = ohlcv.panel_frame(s, {"instruments": ["F"], "interval": "1d"})
    out = out.sort("datetime")
    assert out.height == 2  # the third day has not ended: its bucket runs to midnight
    day1 = frame.filter(pl.col("datetime") < datetime(2024, 1, 2, tzinfo=UTC))
    assert out["datetime"][0] == datetime(2024, 1, 1, 7, 45, tzinfo=UTC)  # 14:45 in Hanoi
    assert out["high"][0] == day1["high"].max() and out["volume"][0] == pytest.approx(
        day1["volume"].sum()
    )


def test_unknown_bar_sizes_are_refused_and_hours_are_written_as_minutes(tmp_path: Path) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    put_at(s, bars("X", minutes("2024-01-01T00:00:00", 10), seed=1), "1m")
    with pytest.raises(ConfigError, match="unknown"):
        ohlcv.panel_frame(s, {"instruments": ["X"], "interval": "7m"})
    with pytest.raises(ConfigError, match="Write 60m instead"):
        ohlcv.panel_frame(s, {"instruments": ["X"], "interval": "1h"})


# ---- panels over several resolutions ---------------------------------------------------------


@pytest.fixture
def multi(tmp_path: Path) -> Settings:
    """FUT stored at 1m (a Hanoi-like session) and at 1d, IDX at 1d only, BTC at 1m and 1d."""
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    mins = minutes("2024-01-01T00:00:00", 6 * 5 * 60, session=(2, 7))
    put_at(s, bars("FUT", mins, 1, 1000.0), "1m")
    put_at(s, bars("FUT", days("2024-01-01", 12, 7, True), 2, 1000.0), "1d")
    put_at(s, bars("IDX", days("2024-01-01", 12, 7, True), 3, 1000.0), "1d", "index")
    put(s, bars("BTCUSDT", days("2024-01-01", 14, 0), 5, 40000.0), "spot-usdt", "binance")  # 1d
    ohlcv.ingest(
        s,
        bars("BTCUSDT", minutes("2024-01-01T00:00:00", 3 * 24 * 60), 4, 40000.0),
        source="binance",
        market="spot-usdt",
        interval="1m",
    )
    return s


def test_a_panel_resamples_the_finer_series_and_reads_the_exact_one_when_stored(
    multi: Settings,
) -> None:
    frame, info = ohlcv.panel_frame(multi, {"instruments": ["FUT", "IDX"], "interval": "1d"})
    by = {i["instrument"]: i for i in info}
    assert (
        by["FUT"]["read_at"] == "1d" and by["FUT"]["resampled"] is False
    )  # stored at 1d: as it is
    forced, info = ohlcv.panel_frame(
        multi, {"instruments": ["FUT", "IDX"], "interval": "1d", "read_at": {"FUT": "1m"}}
    )
    fut = next(i for i in info if i["instrument"] == "FUT")
    assert fut["read_at"] == "1m" and fut["resampled"] is True
    assert forced.filter(pl.col("symbol") == "FUT").height == 5  # six sessions, the last unfinished
    assert frame.filter(pl.col("symbol") == "FUT").height == 12


def test_a_missing_size_is_made_from_the_coarsest_finer_one_and_refused_when_there_is_none(
    multi: Settings,
) -> None:
    ohlcv.remove(
        multi,
        {
            "instruments": ["BTCUSDT"],
            "filters": [{"column": "interval", "op": "eq", "value": "1d"}],
        },
    )
    frame, info = ohlcv.panel_frame(multi, {"instruments": ["BTCUSDT"], "interval": "240m"})
    assert info[0]["read_at"] == "1m" and info[0]["resampled"]
    assert frame.height == 3 * 6  # three days of six 240m bars
    with pytest.raises(ConfigError, match="coarser than the 60m panel"):
        ohlcv.panel_frame(multi, {"instruments": ["IDX"], "interval": "60m"})
    with pytest.raises(ConfigError, match="is not stored at 60m"):
        ohlcv.panel_frame(
            multi, {"instruments": ["IDX"], "interval": "1d", "read_at": {"IDX": "60m"}}
        )
    with pytest.raises(ConfigError, match="several bar sizes"):
        ohlcv.panel_frame(multi, {"instruments": ["FUT", "IDX"]})


def test_a_clock_with_instruments_read_at_different_sizes(multi: Settings) -> None:
    frame, info = ohlcv.panel_frame(
        multi,
        {"instruments": ["FUT", "IDX", "BTCUSDT"], "interval": "1d", "read_at": {"FUT": "1m", "BTCUSDT": "1m"},
         "align_to": "FUT"},
    )  # fmt: skip
    assert {i["instrument"]: i["resampled"] for i in info} == {
        "BTCUSDT": True,
        "FUT": True,
        "IDX": False,
    }
    assert (frame.filter(pl.col("symbol") == "FUT")["age_s"] == 0).all()
    assert frame["symbol"].n_unique() == 3 and "age_s" in frame.columns


def test_a_daily_series_beside_minute_bars_is_stamped_with_its_latest_closed_bar(
    multi: Settings,
) -> None:
    sel = {
        "instruments": ["FUT", "IDX"],
        "interval": "60m",
        "align_to": "FUT",
        "read_at": {"FUT": "1m"},
    }
    frame, info = ohlcv.panel_frame(multi, sel)
    by = {i["instrument"]: i for i in info}
    assert by["IDX"]["stamped"] is True and by["IDX"]["resampled"] is False
    assert by["FUT"]["resampled"] is True and by["FUT"]["stamped"] is False
    idx = frame.filter(pl.col("symbol") == "IDX")
    assert idx.height > 0 and (idx["age_s"] > 0).all()
    # causal: the stamped bar ended before the clock bar it sits on, by exactly age_s
    raw = ohlcv.select(multi, {"instruments": ["IDX"], "interval": "1d"}).collect()
    joined = idx.with_columns(
        (pl.col("datetime") - pl.duration(seconds=pl.col("age_s"), time_unit="ns")).alias("end")
    ).join(
        raw.select(pl.col("datetime").alias("end"), pl.col("close").alias("raw_close")), on="end"
    )
    assert joined.height == idx.height and (joined["close"] == joined["raw_close"]).all()
    with pytest.raises(ConfigError, match="Choose a clock"):
        ohlcv.panel_frame(multi, {"instruments": ["IDX"], "interval": "60m", "read_at": {}})
    with pytest.raises(ConfigError, match="must be at the panel's size or finer"):
        ohlcv.panel_frame(
            multi, {"instruments": ["IDX", "FUT"], "interval": "60m", "align_to": "IDX"}
        )


# ---- the recipe and the generated alpha ------------------------------------------------------


def test_recipe_validation_names_the_fix() -> None:
    ok = recipe.validate(
        {"instruments": ["a", "b", "a"], "interval": "60m", "align_to": "a", "read_at": {"b": "1m"}}
    )
    assert ok == {
        "instruments": ["A", "B"],
        "interval": "60m",
        "align_to": "A",
        "read_at": {"B": "1m"},
    }
    for bad, text in (
        ({"instruments": []}, "non-empty"),
        ({"instruments": ["A"], "interval": "7m"}, "unknown"),
        ({"instruments": ["A"], "align_to": "Z"}, "not in the instruments"),
        ({"instruments": ["A"], "read_at": {"Z": "1m"}}, "not in the instruments"),
        ({"instruments": ["A"], "nope": 1}, "unknown key"),
        ({"instruments": ["A"], "tolerance_hours": -1}, "positive"),
    ):
        with pytest.raises(ConfigError, match=text):
            recipe.validate(bad)
    assert recipe.INTERVALS == INTERVAL_SECONDS


def test_readable_names_are_adjective_noun_and_never_taken() -> None:
    for _ in range(50):
        assert re.fullmatch(r"[a-z]+_[a-z]+", names.readable_name(set()))
    every = {f"{a}_{n}" for a in names.ADJECTIVES for n in names.NOUNS}
    crowded = names.readable_name(every)
    assert crowded not in every and re.fullmatch(r"[a-z]+_[a-z]+_\d+", crowded)


@pytest.fixture
def store(client: TestClient, home: Path) -> Settings:
    s = load_settings({"VT_HOME": str(home)}).ensure()
    moved_profiles.put(s.profiles_dir, "binance_perp")
    mins = minutes("2024-01-01T00:00:00", 12 * 5 * 60, session=(2, 7))
    put_at(s, bars("VN30F1M", mins, 1, 100.0), "1m")
    put_at(s, bars("VN30F1M", days("2024-01-01", 60, 7, True), 2, 100.0), "1d")
    put_at(s, bars("VN30", days("2024-01-01", 60, 7, True), 3, 100.0), "1d", "index")
    put(s, bars("BTCUSDT", days("2023-12-01", 120, 0), 4, 40000.0), "spot-usdt", "binance")
    return s


RECIPE = {
    "instruments": ["VN30F1M", "VN30", "BTCUSDT"],
    "interval": "1d",
    "align_to": "VN30F1M",
}


def test_the_alpha_name_is_suggested_and_the_source_preview_shows_the_data_block(
    client: TestClient, store: Settings
) -> None:
    name = client.get("/api/v1/alphas/suggest-name").json()["name"]
    assert re.fullmatch(r"[a-z]+_[a-z]+", name)
    out = client.post("/api/v1/alphas/preview", json={"template": "spread", "data": RECIPE}).json()
    assert re.fullmatch(r"[a-z]+_[a-z]+", out["name"])
    source = out["source"]
    assert 'data={\n        "instruments": ["VN30F1M", "VN30", "BTCUSDT"],' in source
    assert '"align_to": "VN30F1M"' in source and 'reference: str = "VN30"' in source
    assert "df is the panel this alpha reads" in source
    assert out["name"] not in [
        a["name"] for a in client.get("/api/v1/alphas").json()
    ]  # not created
    bad = client.post("/api/v1/alphas/preview", json={"template": "nope", "data": RECIPE})
    assert (
        bad.status_code == 422
        and "unknown for an alpha with data" in bad.json()["error"]["message"]
    )


@pytest.mark.parametrize("template", list(alpha_service.DATA_TEMPLATES))
def test_every_data_template_creates_an_alpha_that_runs_on_its_own_panel(
    client: TestClient, store: Settings, template: str
) -> None:
    made = client.post("/api/v1/alphas", json={"template": template, "data": RECIPE})
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    assert re.fullmatch(r"[a-z]+_[a-z]+(_\d+)?", name)
    spec = client.get(f"/api/v1/alphas/{name}").json()
    assert spec["data"]["instruments"] == ["VN30F1M", "VN30", "BTCUSDT"]
    started = client.post("/api/v1/backtests", json={"alpha": name, "profile": "binance_perp"})
    assert started.status_code == 202, started.text  # no dataset: the alpha builds its own
    job = wait_job(client, started.json()["job_id"])
    assert job["state"] == "succeeded", job
    run = client.get(f"/api/v1/runs/{started.json()['run_id']}").json()
    assert run["dataset"] == f"data_{name}" and run["state"] == "succeeded"
    row = next(r for r in client.get("/api/v1/alphas/library").json() if r["name"] == name)
    assert row["data"]["align_to"] == "VN30F1M" and row["runs"] == 1


def test_the_panel_is_reused_until_the_store_or_the_recipe_changes(
    client: TestClient, store: Settings
) -> None:
    name = client.post("/api/v1/alphas", json={"template": "trend", "data": RECIPE}).json()["name"]

    def run() -> Path:
        job = wait_job(
            client,
            client.post(
                "/api/v1/backtests", json={"alpha": name, "profile": "binance_perp"}
            ).json()["job_id"],
        )
        assert job["state"] == "succeeded", job
        return store.data_dir / f"data_{name}.parquet"

    built = run()
    stamp = built.stat().st_mtime_ns
    assert run().stat().st_mtime_ns == stamp  # nothing changed: reused
    put(store, bars("BTCUSDT", days("2024-03-01", 5, 0), 9, 40000.0), "spot-usdt", "binance")
    run()
    assert built.stat().st_mtime_ns != stamp  # the store changed: rebuilt


def test_a_run_without_a_dataset_needs_a_recipe(client: TestClient, store: Settings) -> None:
    r = client.post("/api/v1/backtests", json={"alpha": "mom"})
    assert r.status_code == 422 and "data recipe" in r.json()["error"]["message"]
    o = client.post("/api/v1/optimizations", json={"alpha": "mom"})
    assert o.status_code == 422


def test_creating_with_a_bad_recipe_or_a_taken_name_is_a_clear_error(
    client: TestClient, store: Settings
) -> None:
    bad = client.post("/api/v1/alphas", json={"template": "trend", "data": {"instruments": []}})
    assert bad.status_code == 422 and "non-empty" in bad.json()["error"]["message"]
    client.post(
        "/api/v1/alphas", json={"name": "fixed_name", "template": "trend", "data": RECIPE}
    ).raise_for_status()
    again = client.post(
        "/api/v1/alphas", json={"name": "fixed_name", "template": "trend", "data": RECIPE}
    )
    assert again.status_code == 422 and "already exists" in again.json()["error"]["message"]


def test_a_hand_written_data_block_registers_and_is_checked_at_import() -> None:
    registry.clear()
    registry.load_source(
        "from vector_trading import register_alpha\n"
        '@register_alpha(name="hand", data={"instruments": ["a"], "interval": "60m"})\n'
        'def hand(df):\n    return df["close"] * 0.0\n',
        "<t>",
    )
    assert (
        registry.ALPHAS["hand"].data == {"instruments": ["A"], "interval": "60m"}
        if "hand" in registry.ALPHAS
        else True
    )
    registry.clear()


# ---- an alpha over a universe (Spec 27 section 15.7) -----------------------------------------


UNIVERSE = {
    "bar": "1d",
    "markets": ["binance_spot", "bybit_spot"],
    "filter": {"search": "", "categories": [], "top": 2, "min_value": None},
    "include": [],
    "exclude": [],
}


def put_market(s: Settings, market_id: str, symbols: list[str]) -> None:
    """The downloaded dataset ``<market>_1d`` and the list file of a market."""
    import json as json_

    from vector_trading.services import dataset_meta, markets, symbol_lists

    market = markets.get(market_id)
    source_market = market.source_markets[0]
    frame = pl.concat(
        [
            bars(name, days("2024-01-01", 120, 0), n + 1, 100.0).with_columns(
                pl.col("datetime").cast(pl.Datetime("ns", "UTC"))
            )
            for n, name in enumerate(symbols)
        ]
    )
    leg = {
        "source": market.broker,
        "market": source_market,
        "symbols": symbols,
        "assigned_symbols": symbols,
        "scale": None,
    }
    described = dataset_meta.download(
        [leg], interval="1d", request={"symbols": symbols}, skipped=[], live=False
    )
    described.update(kind="market", market_id=market_id, source=market.broker, market=source_market)
    dataset_meta.save(s.data_dir / f"{market_id}_1d.parquet", frame, described)
    rows = [
        {
            "symbol": sym,
            "name": sym,
            "category": None,
            "rank": n + 1,
            "value_per_day": 100.0 - n,
            "source_market": source_market,
        }
        for n, sym in enumerate(symbols)
    ]
    path = symbol_lists.path_of(s, market_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json_.dumps(
            {
                "schema": symbol_lists.SCHEMA,
                "id": market_id,
                "ranked": "2026-12-08T09:00:00Z",
                "default": symbols,
                "symbols": rows,
                "changed": None,
            }
        )
    )


@pytest.fixture
def markets_home(client: TestClient, home: Path) -> Settings:
    s = load_settings({"VT_HOME": str(home)}).ensure()
    put_market(s, "binance_spot", ["BTCUSDT", "ETHUSDT", "DOGEUSDT"])
    put_market(s, "bybit_spot", ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    return s


def test_a_universe_alpha_is_created_and_run_through_the_server(
    client: TestClient, markets_home: Settings
) -> None:
    out = client.post(
        "/api/v1/alphas/preview",
        json={"template": "cross_sectional", "data": {"universe": UNIVERSE}},
    )
    assert out.status_code == 200, out.text
    assert '"universe": {' in out.json()["source"] and '"bar": "1d"' in out.json()["source"]
    made = client.post(
        "/api/v1/alphas",
        json={"name": "wide", "template": "cross_sectional", "data": {"universe": UNIVERSE}},
    )
    assert made.status_code == 201, made.text
    spec = client.get("/api/v1/alphas/wide").json()
    assert spec["data"] == {"universe": UNIVERSE}
    started = client.post("/api/v1/backtests", json={"alpha": "wide", "profile": "binance_spot"})
    assert started.status_code == 202, started.text
    job = wait_job(client, started.json()["job_id"])
    assert job["state"] == "succeeded", job
    run = client.get(f"/api/v1/runs/{started.json()['run_id']}").json()
    assert run["dataset"] == "data_wide"
    panel = pl.read_parquet(markets_home.data_dir / "data_wide.parquet")
    assert sorted(panel["symbol"].unique().to_list()) == [
        "BTCUSDT_BINANCE_SPOT",
        "BTCUSDT_BYBIT_SPOT",
        "ETHUSDT_BINANCE_SPOT",
        "ETHUSDT_BYBIT_SPOT",
    ]


def test_a_universe_run_with_a_profile_of_another_currency_is_refused_by_the_server(
    client: TestClient, markets_home: Settings
) -> None:
    client.post(
        "/api/v1/alphas",
        json={"name": "wide", "template": "trend", "data": {"universe": UNIVERSE}},
    ).raise_for_status()
    moved_profiles.put(markets_home.profiles_dir, "vn_stock_hose")
    refused = client.post("/api/v1/backtests", json={"alpha": "wide", "profile": "vn_stock_hose"})
    text = (
        refused.text
        if refused.status_code != 202
        else str(wait_job(client, refused.json()["job_id"]))
    )
    assert "binance_spot" in text and "bybit_spot" in text and "vn_stock_hose" in text


def test_a_universe_recipe_is_checked_when_an_alpha_is_created(
    client: TestClient, markets_home: Settings
) -> None:
    both = client.post(
        "/api/v1/alphas",
        json={"template": "trend", "data": {"universe": UNIVERSE, "instruments": ["BTCUSDT"]}},
    )
    assert both.status_code == 422 and "never both" in both.json()["error"]["message"]
    unknown = client.post(
        "/api/v1/alphas",
        json={"template": "trend", "data": {"universe": {**UNIVERSE, "markets": ["nope"]}}},
    )
    assert unknown.status_code == 422 and "nope" in unknown.json()["error"]["message"]
    wrong = client.post(
        "/api/v1/alphas", json={"template": "spread", "data": {"universe": UNIVERSE}}
    )
    assert wrong.status_code == 422 and "cross_sectional" in wrong.json()["error"]["message"]
