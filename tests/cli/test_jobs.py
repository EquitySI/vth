"""``vth jobs`` and the job rows of the gateway (Spec 28 section 3.1, DIST-01)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services import data_fingerprint, sources
from vector_trading.services.dispatch import rules
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import node_client, nodes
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


# -- where a job may run, asked before it is started (jobs places) ---------------------------------

PLACE = ("jobs", "places", "setup", "--alpha", "sample_momentum", "--dataset", "sample_panel")
WORKER_URL = "https://10.77.1.9:8799"
PIN = "aa" * 32
#: What the main knows of a worker, or the worker of itself, that a paired laptop must not read.
KEPT_BACK = (
    "10.77.1.9",
    "8799",
    PIN,
    "tok-",
    "PUBLIC-KEY",
    "other_panel",
    "vth-src-other",
    ".parquet",
    "data_dir",
)


@pytest.fixture
def main_home(home: Path, pbt: Callable[..., Out]) -> Path:
    alpha = Path(__file__).resolve().parents[2] / "alphas" / "sample_momentum.py"
    shutil.copy(alpha, home / "alphas")
    ok(pbt("data", "sample", "--bars", "50", "--json"))
    return home


def _add_worker(home: Path, name: str) -> str:
    node_id = f"n_{name.encode().hex():0<16}"[:18]
    nodes.node_store(home).add(
        {
            "id": node_id,
            "name": name,
            "url": WORKER_URL,
            "fingerprint": PIN,
            "public_key": "PUBLIC-KEY",
            "device_id": f"d_{name}",
            "version": "1.0.0",
            "protocol": nodes.PROTOCOL,
        },
        f"tok-{name}",
    )
    return node_id


def _ready(home: Path, node_id: str, **extra: Any) -> dict[str, Any]:
    """The ``nodes ready`` report of a worker that has the main's dataset and more of its own."""
    held = data_fingerprint.datasets(load_settings({"VT_HOME": str(home)}).ensure())
    other = {"id": "other_panel", "fingerprint": "vt1:ff", "size_bytes": 1, "file": "o.parquet"}
    return {
        "node_id": node_id,
        "protocol": nodes.PROTOCOL,
        "version": "1.0.0",
        "reasons": [],
        "accepts": ["alphas setup", "backtest", "data download", "optimize"],
        "datasets": [*held, other],
        "plugins": [{"name": "vth-src-other", "version": "9.9.9"}],
        "spool": {"running": 1},
        "capacity": 2,
        "data_dir": str(home),
        **extra,
    }


def _answers(monkeypatch: pytest.MonkeyPatch, table: dict[str, Any]) -> list[tuple[str, ...]]:
    """Each worker answers ``table[id]``: a report, or the error its call ends in."""
    asked: list[tuple[str, ...]] = []

    def call(home: Path, node: dict[str, Any], argv: list[str]) -> dict[str, Any]:
        asked.append((node["id"], *argv))
        answer = table[node["id"]]
        if isinstance(answer, Exception):
            raise answer
        return {"ok": True, "data": answer}

    monkeypatch.setattr(node_client, "call", call)
    return asked


def test_places_says_what_a_job_needs_and_which_worker_lacks_it(
    main_home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = {n: _add_worker(main_home, n) for n in ("box-a", "box-b", "box-c", "box-d", "box-e")}
    gone = _add_worker(main_home, "box-gone")
    nodes.node_store(main_home).revoke(gone)
    silent = f"worker {WORKER_URL} did not answer (ConnectError)"
    asked = _answers(
        monkeypatch,
        {
            ids["box-a"]: _ready(main_home, ids["box-a"]),
            ids["box-b"]: _ready(main_home, ids["box-b"], datasets=[]),
            ids["box-c"]: node_client.NodeUnreachable(silent),
            ids["box-d"]: node_client.NodeRevoked("no longer accepts this main's token"),
            ids["box-e"]: _ready(main_home, ids["box-e"], datasets=[], max_dataset_bytes=1),
        },
    )
    out = pbt(*PLACE, "--json")
    data = ok(out)
    assert out.json()["schema"] == "vt.jobs.places.v1"
    assert data["main"] == {"id": nodes.identity(main_home).node_id, "name": nodes.node_name()}
    (needed,) = data["needs"]["datasets"]
    assert set(needed) == {"id", "fingerprint", "size_bytes"} and needed["id"] == "sample_panel"
    assert data["needs"] == {
        "kind": "alphas setup",
        "datasets": [needed],
        "plugins": [],
        "needs_login": False,
    }
    rows = {w["name"]: w for w in data["workers"]}
    # the one revoked here was not asked, and the one that says it is revoked takes no job
    assert list(rows) == ["box-e", "box-c", "box-b", "box-a"]  # newest first, as `nodes list`
    assert sorted(asked) == sorted((i, "nodes", "ready") for i in ids.values())
    fit = {
        "id": ids["box-a"],
        "name": "box-a",
        "state": "connected",
        "reason": None,
        "checked": True,
        "ok": True,
        "send": [],
        "reasons": [],
        "load": {"running": 1, "capacity": 2},
        "missing_dataset": None,
        "missing_plugin": None,
    }
    assert rows["box-a"] == fit
    assert rows["box-b"] == {
        **fit,
        "id": ids["box-b"],
        "name": "box-b",
        "send": ["sample_panel"],
        "missing_dataset": {**needed, "sent": True},
    }
    # not asked is not missing
    assert rows["box-c"] == {
        **fit,
        "id": ids["box-c"],
        "name": "box-c",
        "state": "unverifiable",
        "reason": "the worker gave no answer the main could check",
        "checked": False,
        "ok": None,
        "load": None,
    }
    assert rows["box-e"]["ok"] is False and rows["box-e"]["send"] == []
    assert rows["box-e"]["missing_dataset"] == {**needed, "sent": False}
    # the whole answer, as JSON and as text: nothing else of a worker or of this home
    text = pbt(*PLACE)
    assert text.code == 0, text.stderr
    for shown in (out.stdout, text.stdout):
        assert not [word for word in (*KEPT_BACK, str(main_home)) if word in shown]
    assert "box-c" in text.stdout and "not checked" in text.stdout
    # nothing was started and no worker's state was written
    assert ok(pbt("jobs", "list", "--json"))["items"] == []
    assert {n["state"] for n in nodes.node_store(main_home).list_nodes() if not n["revoked"]} == {
        "connected"
    }


def test_places_names_the_plugin_a_worker_lacks_and_the_version_it_has(
    main_home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    wanted = {"name": "vth-ta-extra", "version": "1.2.0"}
    monkeypatch.setattr(rules, "plugin_versions", lambda sources: [wanted])
    none, old = _add_worker(main_home, "box-none"), _add_worker(main_home, "box-old")
    has = [{"name": "vth-ta-extra", "version": "1.1.0"}, {"name": "vth-src-other", "version": "9"}]
    _answers(
        monkeypatch,
        {none: _ready(main_home, none), old: _ready(main_home, old, plugins=has)},
    )
    data = ok(pbt("jobs", "places", "optimize", *PLACE[3:], "--json"))
    assert data["needs"]["kind"] == "optimize" and data["needs"]["plugins"] == [wanted]
    assert {w["name"]: w["missing_plugin"] for w in data["workers"]} == {
        "box-none": {**wanted, "has": None},
        "box-old": {**wanted, "has": "1.1.0"},
    }
    assert all(w["ok"] is False and w["reasons"] for w in data["workers"])


def test_a_download_that_may_need_a_login_asks_no_worker(
    main_home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = _add_worker(main_home, "box-a")
    asked = _answers(monkeypatch, {worker: _ready(main_home, worker)})
    monkeypatch.setattr(sources, "needs_login", lambda name: name != "synthetic")
    # a broker market whose source is not free, and a dataset nobody knows the source of
    for dataset in ("binance_spot_1d", "nowhere"):
        data = ok(pbt("jobs", "places", "download", "--dataset", dataset, "--json"))
        assert data["workers"] == [] and data["needs"] == {
            "kind": "data download",
            "datasets": [],
            "plugins": [],
            "needs_login": True,
        }
    assert asked == []
    assert "runs on the main only" in pbt("jobs", "places", "download", "--dataset", "x").stdout


def test_a_download_of_a_free_source_may_run_on_a_worker(
    main_home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = _add_worker(main_home, "box-a")
    _answers(monkeypatch, {worker: _ready(main_home, worker, datasets=[])})
    monkeypatch.setattr(rules, "recorded_sources", lambda settings, dataset: ["synthetic"])
    data = ok(pbt("jobs", "places", "download", "--dataset", "demo", "--json"))
    assert data["needs"] == {
        "kind": "data download",
        "datasets": [],  # it writes the dataset, so no worker needs to have it
        "plugins": [],
        "needs_login": False,
    }
    assert [(w["ok"], w["missing_dataset"]) for w in data["workers"]] == [(True, None)]


def test_places_refuses_what_its_start_would_refuse(
    main_home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = _add_worker(main_home, "box-a")
    asked = _answers(monkeypatch, {worker: _ready(main_home, worker)})
    monkeypatch.setattr(sources, "needs_login", lambda name: False)

    def refusal(*args: str) -> str:
        out = pbt("jobs", "places", *args, "--json")
        assert out.code == 1, out.stdout
        return str(out.json()["error"]["message"])

    assert "KIND is one of setup, optimize, download" in refusal("backtest")
    assert "--dataset" in refusal("setup", "--alpha", "sample_momentum")
    assert "--dataset" in refusal("download")
    assert "leave out --alpha" in refusal("download", "--alpha", "x", "--dataset", "d")
    assert "nowhere" in refusal("optimize", "--alpha", "sample_momentum", "--dataset", "nowhere")
    # the main's own words: the same as the start gives with --on
    said = refusal("download", "--dataset", "binance_spot_1d")
    start = pbt("data", "download", "--id", "binance_spot_1d", "--on", "box-a", "--json")
    assert "broker market" in said and start.json()["error"]["message"] == said
    assert asked == []


def test_places_with_no_worker_says_so(main_home: Path, pbt: Callable[..., Out]) -> None:
    assert ok(pbt(*PLACE, "--json"))["workers"] == []
    assert "No workers: it runs on the main." in pbt(*PLACE).stdout
