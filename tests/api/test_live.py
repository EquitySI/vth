"""Realtime: latest prices, the closed-bar rule and the live feed that keeps a dataset current
(Spec 27 section 5.1). No network."""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from fake_vendor import Answers, PushingVendor, millis, serve
from fastapi.testclient import TestClient
from test_api import wait_job

from vector_trading import _core
from vector_trading.errors import CancelledError, DataError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import downloads, follows, ohlcv
from vector_trading.services.jobs import JobManager
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source
from vector_trading.services.sources.base import Bar, StreamBar, StreamError
from vector_trading.services.sources.synthetic import SyntheticSource


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


@pytest.fixture
def api(tmp_path: Path) -> Iterator[TestClient]:
    registry.clear()
    app = create_app(load_settings({"VT_HOME": str(tmp_path)}), web_dist=tmp_path / "none")
    with TestClient(app) as client:
        yield client
    registry.clear()


def synthetic(settings: Settings, dataset_id: str, days_ago: int, **over: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    body = {
        "source": "synthetic", "market": "random-walk", "symbols": ["ALPHA", "BRAVO"],
        "interval": "1d", "start": (now - timedelta(days=days_ago + 20)).isoformat(),
        "end": (now - timedelta(days=days_ago)).isoformat(), "dataset_id": dataset_id,
        **over,
    }  # fmt: skip
    return downloads.run_download(settings, body)


def test_a_bar_that_has_not_closed_is_never_stored(settings: Settings) -> None:
    now = datetime.now(UTC)
    body = {
        "source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"], "interval": "1d",
        "start": (now - timedelta(days=10)).isoformat(),
        "end": (now + timedelta(days=5)).isoformat(), "dataset_id": "closed",
    }  # fmt: skip
    downloads.run_download(settings, body)
    assert data_service.dataset_info(settings, "closed")["end"] <= now.strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def test_the_live_feed_adds_new_bars_and_reports_quotes(settings: Settings) -> None:
    synthetic(settings, "feed", days_ago=3, live=True)
    before = data_service.dataset_info(settings, "feed")
    events: list[tuple[str, dict[str, Any]]] = []
    result = downloads.run_live(
        settings, "feed", _core.CancelToken(), lambda n, d: events.append((n, d)),
        max_polls=2, sleep=lambda s: None,
    )  # fmt: skip
    assert result["polls"] == 2 and result["new_bars"] > 0
    bars = [d for n, d in events if n == "bar"]
    assert len(bars) == 1  # the second poll finds nothing new
    assert bars[0]["new_bars"] == len(bars[0]["bars"]) > 0
    quotes = [d for n, d in events if n == "quote"]
    assert len(quotes) == 2 and {q["symbol"] for q in quotes[0]["quotes"]} == {"ALPHA", "BRAVO"}
    after = data_service.dataset_info(settings, "feed")
    assert after["end"] > before["end"] and after["live"] is True


def test_a_live_feed_survives_a_failed_poll_but_not_five(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(monkeypatch)
    now = datetime.now(UTC)
    body = {
        "source": "vendor", "market": "spot-usdt", "symbols": ["BTCUSDT"], "interval": "1d",
        "start": (now - timedelta(days=900)).isoformat(), "end": now.isoformat(),
        "dataset_id": "vn", "live": True,
    }  # fmt: skip
    downloads.run_download(settings, body, http=Answers().http())
    down = Http(httpx.MockTransport(lambda r: httpx.Response(503)), sleep=lambda s: None)
    messages: list[str] = []
    told: list[str | None] = []
    with pytest.raises(DataError) as last:
        downloads.run_live(
            settings, "vn", _core.CancelToken(), lambda n, d: None, log=messages.append,
            http=down, max_polls=50, sleep=lambda s: None, answered=told.append,
        )  # fmt: skip
    assert sum("live update failed" in m for m in messages) == 5
    assert len(told) == 5 and told[-1] == str(last.value) != ""  # each poll, in the words of it


def test_a_feed_tells_after_each_poll_whether_its_source_answered(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the bars come and the question for the prices fails."""
    synthetic(settings, "feed", days_ago=3)
    told: list[str | None] = []
    real, polls = downloads.quotes, itertools.count(1)

    def quotes(*args: Any) -> Any:
        if next(polls) == 2:
            raise DataError("no prices now")
        return real(*args)

    monkeypatch.setattr(downloads, "quotes", quotes)
    downloads.run_live(
        settings, "feed", _core.CancelToken(), lambda n, d: None,
        max_polls=3, sleep=lambda s: None, answered=told.append,
    )  # fmt: skip
    assert told == [None, "no prices now", None]


def test_a_feed_waits_as_long_as_its_source_asks(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    synthetic(settings, "slow", days_ago=3)

    def waited() -> float:
        slept: list[float] = []
        downloads.run_live(
            settings, "slow", _core.CancelToken(), lambda n, d: None,
            max_polls=2, sleep=slept.append,
        )  # fmt: skip
        return sum(slept)

    assert waited() == 300.0  # core's own pace for daily bars
    monkeypatch.setattr(SyntheticSource, "poll_seconds", lambda self, interval: 40.0)
    assert waited() == 40.0
    monkeypatch.setattr(SyntheticSource, "poll_seconds", lambda self, interval: 0.0)
    assert waited() == 15.0  # a source cannot make core spin


def test_no_feed_starts_on_a_dataset_whose_source_only_loads_history(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    wait_job(api, download(api, live=False, dataset_id="past")["job_id"])
    monkeypatch.setattr(SyntheticSource, "modes", ("offline",))
    refused = api.post("/api/v1/datasets/past/live")
    assert refused.status_code == 422 and "only loads history" in refused.text
    assert api.get("/api/v1/datasets/past/live").json()["running"] is False


def test_a_server_starts_the_feed_of_a_followed_dataset_and_of_no_other(tmp_path: Path) -> None:
    registry.clear()
    home = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    synthetic(home, "wanted", days_ago=3)
    synthetic(home, "other", days_ago=3, live=True)  # its flag alone starts nothing
    follows.follow(home, "wanted")
    app = create_app(home, web_dist=tmp_path / "none", scheduler=False, checks=True)

    def live(name: str) -> bool:
        return bool(client.get(f"/api/v1/datasets/{name}/live").json()["running"])

    def until(check: Any) -> None:
        deadline = time.monotonic() + 30
        while not check():
            assert time.monotonic() < deadline
            time.sleep(0.05)

    with TestClient(app) as client:
        until(lambda: live("wanted"))
        assert not live("other")
        until(lambda: follows.listing(home)["items"][0]["state"] == "running")  # it answered
        # a person stops the feed: the supervisor does not start it again
        client.delete("/api/v1/datasets/wanted/live")
        until(lambda: follows.followed(home) == [])
        assert not live("wanted")
    assert follows.listing(home)["running"] is False
    registry.clear()


def test_live_needs_a_downloaded_dataset(settings: Settings) -> None:
    from vector_trading.errors import ConfigError

    with pytest.raises(ConfigError, match="not downloaded"):
        downloads.run_live(settings, "nothing", _core.CancelToken(), lambda n, d: None)


def test_a_dedicated_job_does_not_take_a_pool_worker() -> None:
    jobs = JobManager(max_jobs=1)
    stop = [jobs.submit("live", f"live {i}", lambda j: _wait(j), dedicated=True) for i in range(3)]
    quick = jobs.submit("x", "quick", lambda j: {"ok": True})
    deadline = time.monotonic() + 5
    while quick.state != "succeeded" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert quick.state == "succeeded"
    jobs.shutdown()
    assert all(j.cancel_token.cancelled for j in stop)


def test_a_cancelled_job_whose_work_fails_on_the_way_out_is_cancelled() -> None:
    """A feed whose dataset is deleted mid-poll raises something other than CancelledError."""
    jobs = JobManager(max_jobs=1)
    started = threading.Event()
    release = threading.Event()

    def work(job: Any) -> dict[str, Any]:
        started.set()
        release.wait(5)
        raise FileNotFoundError("the dataset is gone")

    job = jobs.submit("live", "live gone", work, dedicated=True)
    assert started.wait(5)
    jobs.cancel(job.id)
    release.set()
    jobs.shutdown()
    assert job.state == "cancelled" and job.error is None


def test_a_job_that_fails_without_being_cancelled_still_fails() -> None:
    jobs = JobManager(max_jobs=1)

    def work(job: Any) -> dict[str, Any]:
        raise FileNotFoundError("the dataset is gone")

    job = jobs.submit("live", "live gone", work, dedicated=True)
    list(job.events(timeout=5))  # until the job ends
    jobs.shutdown()
    assert job.state == "failed" and job.error is not None


def test_shutdown_waits_for_the_dedicated_jobs_to_end() -> None:
    jobs = JobManager(max_jobs=1)
    feed = jobs.submit("live", "live x", lambda j: _wait(j), dedicated=True)
    jobs.shutdown()
    assert feed.state == "cancelled"
    assert not [t for t in threading.enumerate() if t.name == f"vt-{feed.id}"]


def _wait(job: Any) -> dict[str, Any]:
    while True:
        job.cancel_token.check()
        time.sleep(0.01)


def download(api: TestClient, **over: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    body = {
        "source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"], "interval": "1d",
        "start": (now - timedelta(days=40)).isoformat(),
        "end": (now - timedelta(days=2)).isoformat(), "dataset_id": "lv", **over,
    }  # fmt: skip
    r = api.post("/api/v1/downloads", json=body)
    assert r.status_code == 202, r.text
    return r.json()


def test_a_download_is_live_by_default_and_the_feed_can_be_stopped(api: TestClient) -> None:
    job = wait_job(api, download(api)["job_id"])
    assert job["state"] == "succeeded" and job["result"]["live"] is True
    live_id = job["result"]["live_job_id"]
    status = api.get("/api/v1/datasets/lv/live").json()
    assert status == {"dataset_id": "lv", "running": True, "job_id": live_id}
    again = api.post("/api/v1/datasets/lv/live").json()
    assert again["job_id"] == live_id  # one feed per dataset
    assert api.get("/api/v1/datasets").json()[0]["live"] is True
    assert api.get("/api/v1/jobs").json()[0]["kind"] in ("live", "download")
    stopped = api.delete("/api/v1/datasets/lv/live").json()
    assert stopped["running"] is False
    assert wait_job(api, live_id)["state"] == "cancelled"
    assert api.get("/api/v1/datasets/lv/live").json()["running"] is False


def test_live_can_be_turned_off_and_quotes_need_a_source(api: TestClient) -> None:
    job = wait_job(api, download(api, live=False, dataset_id="off")["job_id"])
    assert job["result"]["live"] is False and "live_job_id" not in job["result"]
    assert api.get("/api/v1/datasets/off/live").json()["running"] is False
    quotes = api.get("/api/v1/datasets/off/quotes").json()
    assert [q["symbol"] for q in quotes] == ["ALPHA"] and quotes[0]["price"] > 0
    api.post("/api/v1/datasets/sample", json={})
    assert api.post("/api/v1/datasets/sample_panel/live").status_code == 422
    assert api.get("/api/v1/datasets/sample_panel/quotes").status_code == 422


def test_deleting_a_dataset_stops_its_feed(api: TestClient) -> None:
    job = wait_job(api, download(api, dataset_id="gone")["job_id"])
    live_id = job["result"]["live_job_id"]
    assert api.delete("/api/v1/datasets/gone").status_code == 204
    assert wait_job(api, live_id)["state"] == "cancelled"


def test_deleting_a_dataset_in_the_middle_of_a_poll_still_cancels_its_feed(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delete lands while the feed is inside a poll, not between two polls (what a loaded
    host makes the usual order)."""
    entered, release = threading.Event(), threading.Event()
    real = downloads.run_download

    def gated(*args: Any, **kwargs: Any) -> dict[str, Any]:
        if threading.current_thread().name.startswith("vt-j_"):  # the feed, not the download
            entered.set()
            assert release.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(downloads, "run_download", gated)
    job = wait_job(api, download(api, dataset_id="mid")["job_id"])
    live_id = job["result"]["live_job_id"]
    assert entered.wait(30)
    assert api.delete("/api/v1/datasets/mid").status_code == 204
    release.set()
    assert wait_job(api, live_id)["state"] == "cancelled"


# ---- a source that pushes ---------------------------------------------------------------------

OPENED = datetime(2026, 11, 16, 2, 15, tzinfo=UTC)  # 09:15 in Hanoi


class Cancel:
    def __init__(self, after: int) -> None:
        self.left = after

    def check(self) -> None:
        self.left -= 1
        if self.left < 0:
            raise CancelledError("stopped")


def three_minutes(symbol: str, interval: str, first: int, last: int) -> list[list[float]]:
    return [
        [millis(OPENED + timedelta(minutes=n)), 50000.0, 51000.0, 49000.0, 50500.0, 1000.0]
        for n in range(3)
    ]


@pytest.fixture
def pushing(monkeypatch: pytest.MonkeyPatch) -> type[PushingVendor]:
    """The source of ``dnse`` is one that pushes; its history is three minutes of a day."""
    return serve(monkeypatch, "dnse", base=PushingVendor)["dnse"]  # type: ignore[return-value]


def minutes(settings: Settings, dataset_id: str, *symbols: str) -> dict[str, Any]:
    now = datetime.now(UTC)
    body = {
        "source": "dnse", "market": "hose", "symbols": [*symbols], "interval": "1m",
        "start": (now - timedelta(days=5)).isoformat(), "dataset_id": dataset_id,
    }  # fmt: skip
    return downloads.run_download(settings, body, http=Answers(bars=three_minutes).http())


def update(symbol: str, minute: int, close: float, volume: float = 10.0) -> StreamBar:
    end = OPENED + timedelta(minutes=minute)
    return StreamBar(symbol, "1m", Bar(end, 50000.0, close + 100, 49900.0, close, volume))


def test_a_minute_download_fills_the_1m_store(
    settings: Settings, pushing: type[PushingVendor]
) -> None:
    out = minutes(settings, "vn30_1m", "FPT", "VNM")
    assert out["rows"] == 6
    catalog = ohlcv.catalog(settings)
    assert {i["value"]: i["rows"] for i in catalog["intervals"]} == {"1m": 6}
    assert (settings.data_dir / "store" / "1m").is_dir()


def test_the_live_stream_stores_closed_bars_once_and_never_a_forming_bar(
    settings: Settings, pushing: type[PushingVendor], monkeypatch: pytest.MonkeyPatch
) -> None:
    minutes(settings, "live1m", "FPT")
    clock = datetime(2026, 11, 16, 2, 20, 30, tzinfo=UTC)  # bars ending 02:16 .. 02:20 are closed
    batches = [
        [update("FPT", 5, 50400.0)],  # ends 02:20: closed
        [update("FPT", 6, 50500.0)],  # ends 02:21: still forming
        [update("FPT", 6, 50600.0, 30.0)],  # the forming bar is re-sent
    ]
    monkeypatch.setattr(pushing, "batches", batches)
    events: list[tuple[str, dict[str, Any]]] = []
    out = downloads.run_stream(
        settings, "live1m", downloads.read_meta(settings, "live1m") or {}, get_source("dnse"),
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
    settings: Settings, pushing: type[PushingVendor], monkeypatch: pytest.MonkeyPatch
) -> None:
    minutes(settings, "live2m", "FPT")
    clock = datetime(2026, 11, 16, 2, 30, tzinfo=UTC)
    meta = downloads.read_meta(settings, "live2m") or {}

    def run(batch: list[StreamBar]) -> None:
        monkeypatch.setattr(pushing, "batches", [batch])
        downloads.run_stream(
            settings, "live2m", meta, get_source("dnse"),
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
    settings: Settings, pushing: type[PushingVendor], monkeypatch: pytest.MonkeyPatch
) -> None:
    minutes(settings, "gap1m", "FPT")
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
    monkeypatch.setattr(pushing, "stream", broken)
    slept: list[float] = []
    told: list[str | None] = []
    before = ohlcv.catalog(settings)["rows"]
    with pytest.raises(StreamError):
        downloads.run_live(
            settings, "gap1m", Cancel(10_000), lambda kind, payload: None,
            http=Answers(bars=three_minutes).http(), sleep=slept.append, answered=told.append,
        )  # fmt: skip
    assert told == [None] * 5  # each load was answered, whatever the link did after it
    assert order == ["load", "connect"] * 5
    assert sum(slept) >= 4 * 14  # history is asked for no faster than a poll
    assert ohlcv.catalog(settings)["rows"] == before  # the same bars again add nothing


def test_a_pushed_feed_whose_load_fails_says_so(
    settings: Settings, pushing: type[PushingVendor], monkeypatch: pytest.MonkeyPatch
) -> None:
    minutes(settings, "gap1m", "FPT")

    def down(*args: Any, **kwargs: Any) -> Any:
        raise DataError("no route to the vendor")

    monkeypatch.setattr(downloads, "run_download", down)
    told: list[str | None] = []
    with pytest.raises(DataError):
        downloads.run_live(
            settings, "gap1m", Cancel(10_000), lambda kind, payload: None,
            sleep=lambda s: None, answered=told.append,
        )  # fmt: skip
    assert told == ["no route to the vendor"] * 5
