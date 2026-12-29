"""Download jobs and dataset tools through the HTTP API (Spec 27)."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Iterator
from typing import Any

import pytest
from fake_vendor import Answers, serve
from fastapi.testclient import TestClient
from test_api import wait_job

from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings
from vector_trading.services.sources import describe_sources


@pytest.fixture
def api(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    registry.clear()
    serve(monkeypatch, "vendor", "dnse")
    vendor = Answers(
        {"spot-usdt": ["BTCUSDT", {"symbol": "OLDUSDT", "halted": True}]}, refused=["BAD"]
    )
    app = create_app(
        load_settings({"VT_HOME": str(tmp_path)}),
        web_dist=tmp_path / "none",
        http_factory=vendor.http,
    )
    with TestClient(app) as client:
        yield client
    registry.clear()


def download(client: TestClient, **over: Any) -> dict[str, Any]:
    body = {"source": "synthetic", "market": "random-walk", "symbols": ["ALPHA", "BRAVO"], "interval": "1d",
            "start": "2024-01-01", "end": "2024-04-01", "dataset_id": "syn", "live": False, **over}  # fmt: skip
    r = client.post("/api/v1/downloads", json=body)
    assert r.status_code == 202, r.text
    return r.json()


def test_sources_list_the_core_first_and_have_tradable_flags(api: TestClient) -> None:
    sources = api.get("/api/v1/sources").json()
    assert sources[0]["id"] == "synthetic"  # the core's own, then the installed ones
    markets = {
        m["id"]: m for source in sources if source["id"] == "dnse" for m in source["markets"]
    }
    assert {"hose", "hnx", "upcom", "futures", "index"} == set(markets)
    assert markets["index"]["tradable"] is False and markets["hose"]["domestic"] is True
    assert {s["id"] for s in sources} >= {"dnse", "vendor", "synthetic"}


def test_a_source_says_whether_a_download_may_need_a_login(api: TestClient) -> None:
    said = {source["id"]: source["needs_login"] for source in api.get("/api/v1/sources").json()}
    assert said == {row["id"]: row["needs_login"] for row in describe_sources()}
    assert said["synthetic"] is False


def test_symbol_search_and_groups(api: TestClient) -> None:
    out = api.get("/api/v1/sources/vendor/symbols", params={"market": "spot-usdt"}).json()
    assert [s["symbol"] for s in out] == ["BTCUSDT"]
    q = api.get("/api/v1/sources/vendor/symbols", params={"market": "spot-usdt", "q": "btc"}).json()
    assert [s["symbol"] for s in q] == ["BTCUSDT"]
    bad = api.get("/api/v1/sources/vendor/symbols", params={"market": "nope"})
    assert bad.status_code == 422 and "no market" in bad.json()["error"]["message"]


def test_download_job_streams_percent_and_lists_the_dataset(api: TestClient) -> None:
    started = download(api)
    with api.stream("GET", f"/api/v1/jobs/{started['job_id']}/events") as response:
        text = "".join(response.iter_text())
    events = [
        (line[7:], json.loads(text.splitlines()[i + 1][6:]))
        for i, line in enumerate(text.splitlines())
        if line.startswith("event: ")
    ]
    progress = [d for n, d in events if n == "progress"]
    percents = [d["percent"] for d in progress]
    assert percents == sorted(percents) and percents[-1] == 100.0
    assert {"chunks_done", "chunks_total", "rows", "label"} <= set(progress[0])
    result = next(d for n, d in events if n == "result")
    assert result["dataset_id"] == "syn" and result["rows"] == 2 * 91
    listed = api.get("/api/v1/datasets").json()
    assert [d["id"] for d in listed] == ["syn"] and listed[0]["interval"] == "1d"
    meta = api.get("/api/v1/datasets/syn/meta").json()
    assert meta["source"] == "synthetic" and meta["symbols"] == ["ALPHA", "BRAVO"]


def test_download_through_the_api_gives_the_vendors_prices(api: TestClient) -> None:
    started = download(
        api, source="vendor", market="spot-usdt", symbols=["BTCUSDT"], dataset_id="btc"
    )
    assert wait_job(api, started["job_id"])["state"] == "succeeded"
    rows = api.post(
        "/api/v1/datasets/btc/query",
        json={"symbols": ["BTCUSDT"], "columns": ["symbol", "close"], "limit": 3},
    ).json()
    assert [r[1] for r in rows["rows"]] == [100.5, 100.5, 100.5]


def test_failed_download_reports_the_reason(api: TestClient) -> None:
    started = download(api, source="vendor", market="spot-usdt", symbols=["BAD"], dataset_id="x")
    job = wait_job(api, started["job_id"])
    assert job["state"] == "failed" and "400" in job["error"]["message"]
    assert api.get("/api/v1/datasets").json() == []


def test_request_validation_is_a_422_with_the_one_error_shape(api: TestClient) -> None:
    r = api.post(
        "/api/v1/downloads",
        json={"source": "vendor", "market": "spot-usdt", "symbols": [], "dataset_id": "a"},
    )
    assert r.status_code == 422 and r.json()["error"]["problems"]
    started = download(api, interval="7m")
    job = wait_job(api, started["job_id"])
    assert job["state"] == "failed" and "interval" in job["error"]["message"]


def test_query_stats_values_and_merge_endpoints(api: TestClient) -> None:
    for name, symbols in (("a", ["ALPHA", "BRAVO"]), ("b", ["BRAVO", "CHARLIE"])):
        assert (
            wait_job(api, download(api, dataset_id=name, symbols=symbols)["job_id"])["state"]
            == "succeeded"
        )
    q = api.post("/api/v1/datasets/a/query", json={
        "filters": [{"column": "close", "op": "gt", "value": 0}], "sort": "close", "descending": True,
        "limit": 5, "symbols": ["ALPHA"]})  # fmt: skip
    body = q.json()
    assert q.status_code == 200 and body["total"] == 91 and len(body["rows"]) == 5
    bad = api.post(
        "/api/v1/datasets/a/query", json={"filters": [{"column": "nope", "op": "eq", "value": 1}]}
    )
    assert bad.status_code == 422 and "unknown column" in bad.json()["error"]["message"]
    stats = api.get("/api/v1/datasets/a/stats", params={"symbols": ["ALPHA"]}).json()
    assert stats["symbols"] == 1 and stats["per_symbol"][0]["symbol"] == "ALPHA"
    values = api.get("/api/v1/datasets/a/values", params={"column": "symbol"}).json()
    assert {v["value"] for v in values} == {"ALPHA", "BRAVO"}
    merged = api.post(
        "/api/v1/datasets/merge", json={"datasets": ["a", "b"], "save_as": "ab", "limit": 3}
    ).json()
    assert merged["total"] == 3 * 91 and merged["conflicts"] == 91 and merged["saved"]["id"] == "ab"
    assert len(merged["rows"]) == 3
    joined = api.post(
        "/api/v1/datasets/merge", json={"datasets": ["a", "b"], "mode": "join", "how": "left"}
    ).json()
    assert "close_b" in joined["columns"] and joined["saved"] is None


def test_refresh_is_a_job_and_needs_a_provenance_record(
    api: TestClient, tmp_path: pathlib.Path
) -> None:
    assert wait_job(api, download(api, dataset_id="r")["job_id"])["state"] == "succeeded"
    started = api.post("/api/v1/datasets/r/refresh")
    assert started.status_code == 202
    assert wait_job(api, started.json()["job_id"])["state"] == "succeeded"
    (tmp_path / "data" / "plain.parquet").write_bytes(
        (tmp_path / "data" / "r.parquet").read_bytes()
    )
    assert api.post("/api/v1/datasets/plain/refresh").status_code == 422
    assert api.get("/api/v1/datasets/plain/meta").status_code == 404


def test_cancelling_a_download_discards_it(api: TestClient) -> None:
    started = download(
        api,
        symbols=["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT"],
        interval="1m",
        start="2024-01-01",
        end="2024-03-01",
        dataset_id="big",
    )
    api.post(f"/api/v1/jobs/{started['job_id']}/cancel")
    job = wait_job(api, started["job_id"], timeout=60)
    assert job["state"] in ("cancelled", "succeeded")
    if job["state"] == "cancelled":
        assert api.get("/api/v1/datasets").json() == []


def test_bars_say_what_each_bucket_holds_and_preview_pages_through_the_cli(
    api: TestClient,
) -> None:
    assert wait_job(api, download(api, dataset_id="syn")["job_id"])["state"] == "succeeded"
    every = api.get("/api/v1/datasets/syn/bars", params={"symbol": "ALPHA"}).json()
    thinned = api.get(
        "/api/v1/datasets/syn/bars", params={"symbol": "ALPHA", "max_points": 10}
    ).json()
    assert set(every["count"]) == {1} and every["first"] == every["last"] == every["datetime"]
    assert len(thinned["count"]) == 10 and sum(thinned["count"]) == len(every["datetime"]) == 91
    at = 0
    for first, last, count in zip(thinned["first"], thinned["last"], thinned["count"], strict=True):
        assert (first, last) == (every["datetime"][at], every["datetime"][at + count - 1])
        at += count
    assert thinned["last"] == thinned["datetime"]

    def preview(*extra: str) -> dict[str, Any]:
        argv = ["data", "preview", "syn", "--symbol", "ALPHA", *extra, "--json"]
        body: dict[str, Any] = api.post("/api/v1/cli", json={"argv": argv}).json()
        assert body["ok"] is True, body
        return dict(body["data"])

    whole = preview("--limit", "91")
    page = preview("--limit", "4", "--offset", "87")
    assert page["rows"] == whole["rows"][87:] and len(page["rows"]) == 4
    assert (page["offset"], page["total"]) == (87, 91)
    assert preview("--offset", "91")["rows"] == []
