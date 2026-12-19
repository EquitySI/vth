"""Dispatch over loopback: a main and a worker home on one machine (DIST-04).

The worker serves its node routes with uvicorn on 127.0.0.1; the main pairs with it and runs
``backtest --on``. Run these with a hard memory cap: ``ulimit -v 4000000``.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.services.two_homes import TwoHomes, fake_python, job_rows, ok
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch import client, dispatcher
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import nodes
from vector_trading.services.store import Store

RUN = ("backtest", "-a", "sample_momentum", "-d", "sample_panel")
SECRETS = ("SECRET-KEY-BYTES-0001", "SECRET-ACCOUNT-0002", "SECRET-ENV-KEY-0003")


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TwoHomes]:
    made = TwoHomes(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.stop()


def _metrics(home: Path, run_id: str) -> dict[str, Any]:
    from vector_trading.services.settings import load_settings

    store = Store(load_settings({"VT_HOME": str(home)}).ensure().db_path)
    try:
        metrics: dict[str, Any] = store.get_run(run_id)["metrics"]
        return metrics
    finally:
        store.close()


def test_a_backtest_runs_on_the_worker_and_its_run_is_imported(homes: TwoHomes) -> None:
    data = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    where = data["dispatch"]
    assert where["worker_id"] == homes.node["id"]
    assert where["placement"] == "named by you: worker-box"
    assert where["imported"] == {"run_id": data["run_id"], "imported": True}
    # the main holds the run now, with the metrics the worker computed
    shown = ok(homes.main("runs", "show", data["run_id"], "--json"))
    assert shown["run"]["metrics"] == _metrics(homes.worker_home, data["run_id"])
    local = ok(homes.main(*RUN, "--rerun", "--json"))
    assert local["metrics"] == data["metrics"]
    # the dataset was sent with its fingerprint, the spool is empty, the job row tells the story
    sent = homes.worker_home / "data" / "sample_panel.parquet"
    main_file = homes.main_home / "data" / "sample_panel.parquet"
    assert data_fingerprint.fingerprint(sent) == data_fingerprint.fingerprint(main_file)
    assert homes.spool() == []
    (row,) = [r for r in job_rows(homes.main_home) if r["id"] == where["job_id"]]
    assert (row["state"], row["worker_id"], row["target"]) == (
        "succeeded",
        homes.node["id"],
        homes.node["id"],
    )
    assert (row["placement"], row["result_ref"], row["progress"]) == (
        "named by you: worker-box",
        data["run_id"],
        100.0,
    )


def test_a_second_import_of_the_same_run_changes_nothing(homes: TwoHomes) -> None:
    first = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    again = ok(homes.main(*RUN, "--on", "worker-box", "--json"))  # the worker reuses its run
    assert again["run_id"] == first["run_id"]
    assert again["dispatch"]["imported"] == {"run_id": first["run_id"], "imported": False}


def test_auto_takes_the_only_ready_worker_and_text_says_where(homes: TwoHomes) -> None:
    out = homes.main(*RUN, "--on", "auto")
    assert out.code == 0, out.stderr
    assert "placement: only ready worker: worker-box" in out.stderr
    assert f"ran on worker-box ({homes.node['id']})" in out.stdout


def test_no_credential_reaches_the_worker(homes: TwoHomes, monkeypatch: pytest.MonkeyPatch) -> None:
    connectors = homes.main_home / "connectors"
    connectors.mkdir()
    (connectors / "key").write_text(SECRETS[0])
    (connectors / "acme-main.enc").write_text(SECRETS[1])
    # Both homes share this test's process environment, so the env key is checked on the
    # child in test_dispatch_node; here the third secret sits in an account file.
    (connectors / "acme-paper.enc").write_text(SECRETS[2])
    token = nodes.node_store(homes.main_home).token(homes.node["id"])
    assert token is not None
    sent: list[str] = []
    submit = client.submit

    def spy(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        import json

        sent.append(json.dumps(spec))
        return submit(home, node, job_id, spec)

    monkeypatch.setattr(client, "submit", spy)
    ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    assert sent
    for text in sent:
        assert not any(secret in text for secret in SECRETS)
    for path in homes.worker_files():
        content = path.read_bytes()
        for secret in (*SECRETS, token):
            assert secret.encode() not in content, path
    assert not (homes.worker_home / "connectors").exists()


def test_a_cancel_from_another_process_reaches_the_worker(homes: TwoHomes, tmp_path: Path) -> None:
    homes.jobs.python = fake_python(tmp_path)
    registry = JobRegistry(homes.main_settings.data_dir)
    job_id, _ = registry.open(command="backtest", argv=[], stdin=None, kind="stream", caller="user")
    registry.place(job_id, homes.node["id"], "named by you: worker-box")
    spec = {"kind": "backtest", "argv": ["backtest", "--alpha", "x"], "files": {}}
    client.submit(homes.main_home, homes.node, job_id, spec)
    other = JobRegistry(homes.main_settings.data_dir)  # as `vth jobs cancel` in another process
    seen: list[str] = []

    class Hooks(dispatcher.Hooks):
        def sleep(self, seconds: float) -> None:
            job = registry.get(job_id)
            seen.append(str(job and job["state"]))
            if len(seen) == 3:
                other.request_cancel(job_id)
            time.sleep(seconds)

    view = dispatcher.follow(homes.main_home, homes.node, registry, job_id, Hooks(poll=0.1))
    assert view["state"] == "cancelled" and view["error"]["code"] == "CANCELLED"
    assert "running" in seen


def test_a_silent_worker_is_unverifiable_then_lost(homes: TwoHomes, tmp_path: Path) -> None:
    homes.jobs.python = fake_python(tmp_path)
    registry = JobRegistry(homes.main_settings.data_dir, stale=0.3)
    job_id, _ = registry.open(command="backtest", argv=[], stdin=None, kind="stream", caller="user")
    registry.place(job_id, homes.node["id"], "named by you: worker-box")
    spec = {"kind": "backtest", "argv": ["backtest", "--alpha", "x"], "files": {}}
    client.submit(homes.main_home, homes.node, job_id, spec)
    health: list[str | None] = []

    class Hooks(dispatcher.Hooks):
        def sleep(self, seconds: float) -> None:
            job = registry.get(job_id)
            health.append(job and job["health"])
            if len(health) == 2:
                homes.stop()  # the worker goes away mid-job
            time.sleep(seconds)

    with pytest.raises(dispatcher.JobLost, match="unverifiable"):
        dispatcher.follow(
            homes.main_home, homes.node, registry, job_id, Hooks(poll=0.2, lost_after=1.5)
        )
    assert "unverifiable" in health  # first unverifiable, never "stopped"
    job = registry.get(job_id)
    assert job is not None and (job["state"], job["error"]["code"]) == ("lost", "LOST")


def test_a_result_that_fails_its_hash_is_not_imported_and_stays_in_the_spool(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok(homes.main(*RUN, "--on", "worker-box", "--json"))  # the dataset is on the worker now
    monkeypatch.setattr(dispatcher.data_fingerprint, "content_sha256", lambda path: "0" * 64)
    out = homes.main(*RUN, "--rerun", "--on", "worker-box", "--json")
    assert out.code == 1
    assert "does not match the hash" in out.json()["error"]["message"]
    assert len(homes.spool()) == 1
    failed = [r for r in job_rows(homes.main_home) if r["state"] == "failed"]
    assert len(failed) == 1 and failed[0]["worker_id"] == homes.node["id"]


def test_a_named_worker_that_does_not_answer_is_refused_not_swapped(homes: TwoHomes) -> None:
    homes.stop()
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1
    message = out.json()["error"]["message"]
    assert "cannot take this backtest: unverifiable" in message
    assert "it was not checked, so nothing is known missing there" in message
    assert job_rows(homes.main_home) == []  # nothing was placed


# -- the job page's data: log tail, result hash, starts (UX11-03) ----------------------------------


def test_jobs_show_has_the_workers_log_and_the_imported_hash(homes: TwoHomes) -> None:
    data = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    job_id = data["dispatch"]["job_id"]
    shown = ok(homes.main("jobs", "show", job_id, "--log", "--json"))
    assert (shown["starts"], shown["failed_starts"], shown["start_error"]) == (1, 0, None)
    assert shown["result_sha256"] is not None and len(shown["result_sha256"]) == 64
    assert shown["imported_at"] is not None
    log = shown["log"]
    assert log and all(set(x) == {"at", "text", "error"} for x in log)
    assert len(log) <= 200
    assert not any(x["error"] for x in log)
    plain = ok(homes.main("jobs", "show", job_id, "--json"))
    assert "log" not in plain and plain["result_sha256"] == shown["result_sha256"]
    text = homes.main("jobs", "show", job_id, "--log").stdout
    assert shown["result_sha256"] in text and log[-1]["text"] in text
    listed = ok(
        homes.main("jobs", "list", "--worker", "worker-box", "--kind", "backtest", "--json")
    )
    assert [j["id"] for j in listed["items"]] == [job_id]
    assert ok(homes.main("jobs", "list", "--worker", "main", "--json"))["items"] == []
    assert ok(homes.main("jobs", "list", "--kind", "optimize", "--json"))["items"] == []


def test_a_start_the_worker_does_not_take_is_sent_again(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.remote import node_client

    monkeypatch.setattr(dispatcher.Hooks, "start_wait", 0.0)
    submit = client.submit
    tries: list[str] = []

    def flaky(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        tries.append(job_id)
        if len(tries) == 1:
            raise node_client.NodeUnreachable("worker did not answer (ConnectError)")
        if len(tries) == 2:
            raise client.WorkerRefused("BUSY", "the worker runs another job", 409)
        return submit(home, node, job_id, spec)

    monkeypatch.setattr(client, "submit", flaky)
    data = ok(homes.main(*RUN, "--on", "worker-box", "--json"))
    job_id = data["dispatch"]["job_id"]
    shown = ok(homes.main("jobs", "show", job_id, "--json"))
    assert (shown["state"], shown["starts"], shown["failed_starts"]) == ("succeeded", 3, 2)
    assert shown["start_error"]["code"] == "BUSY"
    assert tries == [job_id] * 3


def test_a_job_that_fails_three_starts_fails(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services.remote import node_client

    monkeypatch.setattr(dispatcher.Hooks, "start_wait", 0.0)

    def down(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        raise node_client.NodeUnreachable("worker did not answer (ConnectError)")

    monkeypatch.setattr(client, "submit", down)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1
    assert "did not take job" in out.json()["error"]["message"]
    (row,) = job_rows(homes.main_home)
    shown = ok(homes.main("jobs", "show", row["id"], "--json"))
    assert (shown["state"], shown["error"]["code"]) == ("failed", "START_FAILED")
    assert (shown["starts"], shown["failed_starts"]) == (3, 3)


def test_a_refusal_a_new_start_would_get_too_is_not_sent_again(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def full(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        calls.append(job_id)
        raise client.WorkerRefused("SPOOL_FULL", "results wait in the worker's spool", 507)

    monkeypatch.setattr(client, "submit", full)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1 and len(calls) == 1
    shown = ok(homes.main("jobs", "show", calls[0], "--json"))
    assert (shown["starts"], shown["failed_starts"]) == (1, 1)
