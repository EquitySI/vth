"""Realtime: latest prices, the closed-bar rule and the live feed that keeps a dataset current
(Spec 27 section 5.1). No network."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from test_api import wait_job
from test_sources import binance_handler, mock_http

from vector_trading import _core
from vector_trading.errors import DataError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import downloads, follows
from vector_trading.services.jobs import JobManager
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http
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


def test_a_live_feed_survives_a_failed_poll_but_not_five(settings: Settings) -> None:
    now = datetime.now(UTC)
    body = {
        "source": "binance", "market": "spot-usdt", "symbols": ["BTCUSDT"], "interval": "1d",
        "start": (now - timedelta(days=900)).isoformat(), "end": now.isoformat(),
        "dataset_id": "vn", "live": True,
    }  # fmt: skip
    downloads.run_download(settings, body, http=mock_http(binance_handler()))
    down = Http(httpx.MockTransport(lambda r: httpx.Response(503)), sleep=lambda s: None)
    messages: list[str] = []
    with pytest.raises(DataError):
        downloads.run_live(
            settings, "vn", _core.CancelToken(), lambda n, d: None, log=messages.append,
            http=down, max_polls=50, sleep=lambda s: None,
        )  # fmt: skip
    assert sum("live update failed" in m for m in messages) == 5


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
        assert follows.listing(home)["items"][0]["state"] == "running"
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
