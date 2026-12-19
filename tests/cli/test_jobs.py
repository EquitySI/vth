"""``vth jobs`` and the job rows of the gateway (Spec 28 section 3.1, DIST-01)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.settings import load_settings


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    data = out.json()
    assert data["ok"] is True
    return data["data"]


def _client(home: Path, remote: bool = False) -> tuple[TestClient, Any]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765) if remote else None
    app = create_app(settings, remote=cfg) if remote else create_app(settings)
    return TestClient(app), app


def _lines(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_jobs_list_is_empty_on_a_new_home(pbt: Callable[..., Out]) -> None:
    assert ok(pbt("jobs", "list", "--json")) == {"items": []}
    assert pbt("jobs", "list").stdout.strip() == "No jobs."
    out = pbt("jobs", "show", "jb_000000000000", "--json")
    assert out.code == 1
    assert "not found" in out.json()["error"]["message"]
    bad = pbt("jobs", "show", "nope", "--json")
    assert "not a job id" in bad.json()["error"]["message"]
    assert pbt("jobs", "list", "--limit", "0", "--json").code == 1


def test_a_stream_writes_a_job_the_cli_lists(home: Path, pbt: Callable[..., Out]) -> None:
    client, _ = _client(home)
    with client:
        resp = client.post("/api/v1/cli/stream", json={"argv": ["version"]})
    events = _lines(resp.text)
    start = events[0]
    assert start["event"] == "start" and start["job_id"].startswith("jb_")
    assert '"seq"' not in resp.text  # not durable: unnumbered, as before
    items = ok(pbt("jobs", "list", "--json"))["items"]
    assert [j["id"] for j in items] == [start["job_id"]]
    job = items[0]
    assert (job["command"], job["state"], job["kind"], job["caller"]) == (
        "version",
        "succeeded",
        "stream",
        "local",
    )
    assert job["argv"] == ["version"]
    shown = ok(pbt("jobs", "show", job["id"], "--result", "--json"))
    assert shown["envelope"]["schema"] == "vt.version.v1"
    text = pbt("jobs", "show", job["id"]).stdout
    assert "Command" in text and "succeeded" in text


def test_a_plain_call_without_a_request_id_writes_no_job(home: Path) -> None:
    client, app = _client(home)
    with client:
        assert client.post("/api/v1/cli", json={"argv": ["version"]}).json()["ok"] is True
        assert app.state.job_registry.list_jobs() == []


def test_a_request_id_replays_the_first_result(home: Path) -> None:
    client, app = _client(home)
    body = {"argv": ["alphas", "new", "demo", "--template", "momentum"], "request_id": "req-00001"}
    with client:
        first = client.post("/api/v1/cli", json=body).json()
        second = client.post("/api/v1/cli", json=body).json()
        # Run again without the id, the command refuses: the replay did not run it twice.
        third = client.post("/api/v1/cli", json={"argv": body["argv"]}).json()
        jobs = app.state.job_registry.list_jobs()
        other = client.post(
            "/api/v1/cli", json={"argv": ["version"], "request_id": "req-00001"}
        ).json()
    assert first["ok"] is True
    assert second == first
    assert third["ok"] is False
    assert len(jobs) == 1 and jobs[0]["request_id"] == "req-00001"
    assert other["ok"] is False
    assert other["error"]["code"] == "REQUEST_ID_REUSED"
    assert other["error"]["details"] == {"job_id": jobs[0]["id"]}


def test_a_stream_request_id_replays_the_first_job(home: Path) -> None:
    client, _ = _client(home)
    body = {"argv": ["version"], "request_id": "stream-0001"}
    with client:
        first = _lines(client.post("/api/v1/cli/stream", json=body).text)
        again = _lines(client.post("/api/v1/cli/stream", json=body).text)
        clash = client.post(
            "/api/v1/cli/stream", json={"argv": ["doctor"], "request_id": "stream-0001"}
        )
    assert again[0]["event"] == "attached" and again[0]["replayed"] is True
    assert again[0]["job_id"] == first[0]["job_id"]
    assert again[-1]["event"] == "result"
    assert again[-1]["data"] == first[-1]["data"]
    assert clash.status_code == 409
    assert clash.json()["error"]["kind"] == "REQUEST_ID_REUSED"


def test_a_durable_job_is_numbered_kept_and_attached_again(home: Path) -> None:
    client, app = _client(home)
    with client:
        resp = client.post("/api/v1/cli/stream", json={"argv": ["version"], "durable": True})
        events = _lines(resp.text)
        job_id = events[0]["job_id"]
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        attached = _lines(
            client.post("/api/v1/cli/stream", json={"attach": job_id, "after": 1}).text
        )
        missing = client.post("/api/v1/cli/stream", json={"attach": "jb_000000000000"})
        both = client.post("/api/v1/cli/stream", json={"attach": job_id, "argv": ["version"]})
    assert attached[0] == {
        "event": "attached",
        "job_id": job_id,
        "command": "version",
        "running": False,
    }
    assert attached[1:] == events[1:]
    assert missing.status_code == 404
    assert missing.json()["error"]["kind"] == "JOB_NOT_FOUND"
    assert both.status_code == 422
    registry: JobRegistry = app.state.job_registry
    assert registry.event_path(job_id).is_file()
    assert registry.get(job_id)["durable"] is True  # type: ignore[index]


def test_remote_mode_has_no_durable_jobs_and_keeps_no_arguments(home: Path) -> None:
    client, app = _client(home, remote=True)
    state: RemoteState = app.state.remote
    with client:
        code = state.store.create_code(ttl_seconds=300)
        pair = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Phone", "platform": "ios"},
        ).json()
        headers = {"Authorization": f"Bearer {pair['token']}"}
        durable = client.post(
            "/api/v1/cli/stream", headers=headers, json={"argv": ["version"], "durable": True}
        )
        job_attach = client.post(
            "/api/v1/cli/stream", headers=headers, json={"attach": "jb_000000000000"}
        )
        streamed = _lines(
            client.post("/api/v1/cli/stream", headers=headers, json={"argv": ["version"]}).text
        )
        replay_body = {"argv": ["version"], "request_id": "phone-0001"}
        first = client.post("/api/v1/cli", headers=headers, json=replay_body).json()
        second = client.post("/api/v1/cli", headers=headers, json=replay_body).json()
        jobs = app.state.job_registry.list_jobs()
    assert durable.status_code == 422
    assert job_attach.status_code == 422
    assert "job_id" not in streamed[0]
    assert second == first
    assert {j["origin"] for j in jobs} == {"remote"}
    assert all(j["argv"] is None for j in jobs)
    assert {j["caller"] for j in jobs} == {f"device:{pair['device_id']}"}


def test_retry_runs_a_failed_compute_job_again(home: Path, pbt: Callable[..., Out]) -> None:
    client, _ = _client(home)
    with client:
        events = _lines(
            client.post(
                "/api/v1/cli/stream", json={"argv": ["backtest", "-a", "nope", "-d", "nope"]}
            ).text
        )
    job_id = events[0]["job_id"]
    assert events[-1]["event"] == "error"
    out = pbt("jobs", "retry", job_id, "--json")
    envelope = out.json()
    assert envelope["ok"] is True, out.stdout
    data = envelope["data"]
    assert out.code == 1  # the retry ran and failed again
    assert data["retry_of"] == job_id
    assert data["job"]["retry_of"] == job_id
    assert data["job"]["attempts"] == 2
    assert data["job"]["state"] == "failed"
    assert data["result"]["ok"] is False
    listed = ok(pbt("jobs", "list", "--command", "backtest", "--json"))["items"]
    assert [j["id"] for j in listed][1] == job_id


def test_retry_refuses_what_it_must_not_run(home: Path, pbt: Callable[..., Out]) -> None:
    registry = JobRegistry(home / "data")
    done, _ = registry.open(
        command="version", argv=["version"], stdin=None, kind="call", caller="local"
    )
    registry.start(done)
    registry.finish(done, {"ok": False, "schema": "vt.error.v1", "error": {"code": "X"}})
    out = pbt("jobs", "retry", done, "--json")
    assert out.code == 1
    assert "is not retried" in out.json()["error"]["message"]

    remote, _ = registry.open(
        command="backtest", argv=["backtest"], stdin=None, kind="stream", caller="device:d_1"
    )
    registry.start(remote)
    registry.finish(remote, {"ok": False, "schema": "vt.error.v1", "error": {"code": "X"}})
    assert "paired device" in pbt("jobs", "retry", remote, "--json").json()["error"]["message"]

    running, _ = registry.open(
        command="backtest", argv=["backtest"], stdin=None, kind="stream", caller="local"
    )
    registry.start(running)
    message = pbt("jobs", "retry", running, "--json").json()["error"]["message"]
    assert "only a failed, cancelled or lost job" in message


def test_cancel_asks_a_running_job_and_reports_an_ended_one(
    home: Path, pbt: Callable[..., Out]
) -> None:
    registry = JobRegistry(home / "data")
    job_id, _ = registry.open(
        command="backtest", argv=["backtest"], stdin=None, kind="stream", caller="local"
    )
    registry.start(job_id)
    asked = ok(pbt("jobs", "cancel", job_id, "--json"))
    assert asked == {"job_id": job_id, "cancel_requested": True, "state": "running"}
    registry.finish(job_id, {"ok": False, "schema": "vt.error.v1", "error": {"code": "CANCELLED"}})
    ended = pbt("jobs", "cancel", job_id)
    assert ended.code == 0
    assert "already ended: cancelled" in ended.stdout


# -- the job page's data (UX11-03) -----------------------------------------------------------------


def test_a_main_job_shows_its_log_from_its_events(home: Path, pbt: Callable[..., Out]) -> None:
    ok(pbt("data", "sample", "--bars", "300", "--json"))
    shutil.copy(
        Path(__file__).resolve().parents[2] / "alphas" / "sample_momentum.py", home / "alphas"
    )
    client, _ = _client(home)
    argv = ["backtest", "-a", "sample_momentum", "-d", "sample_panel"]
    with client:
        resp = client.post("/api/v1/cli/stream", json={"argv": argv, "durable": True})
    job_id = _lines(resp.text)[0]["job_id"]
    shown = ok(pbt("jobs", "show", job_id, "--log", "--json"))
    assert shown["state"] == "succeeded" and shown["worker_id"] is None
    assert (shown["starts"], shown["failed_starts"]) == (1, 0)
    assert (shown["result_sha256"], shown["imported_at"]) == (None, None)
    log = shown["log"]
    assert log, "a backtest reports its stages"
    assert all(x["at"] == shown["finished"] and x["error"] is False for x in log)
    assert len({x["text"] for x in log}) == len(log)  # one line per stage, not per percent
    assert "log" not in ok(pbt("jobs", "show", job_id, "--json"))
    text = pbt("jobs", "show", job_id, "--log").stdout
    assert "Starts" in text and log[0]["text"] in text

    listed = ok(pbt("jobs", "list", "--worker", "main", "--kind", "backtest", "--json"))
    assert [j["id"] for j in listed["items"]] == [job_id]
    assert listed["items"][0]["starts"] == 1
    assert ok(pbt("jobs", "list", "--kind", "alpha_check", "--json"))["items"] == []


def test_jobs_list_refuses_an_unknown_worker_or_kind(pbt: Callable[..., Out]) -> None:
    worker = pbt("jobs", "list", "--worker", "nope", "--json")
    assert worker.code == 1 and "no worker 'nope'" in worker.json()["error"]["message"]
    kind = pbt("jobs", "list", "--kind", "live", "--json")
    assert kind.code == 1 and "--kind must be one of" in kind.json()["error"]["message"]
    both = pbt("jobs", "list", "--kind", "optimize", "--command", "backtest", "--json")
    assert both.code == 1 and "different commands" in both.json()["error"]["message"]
