"""Failure handling of dispatched jobs with two local nodes (DIST-08).

A main home and worker homes on one machine, each worker served by its own process
(``chaos.WorkerProcess``), some behind a link that can be dropped (``chaos.Link``): the worker is
killed mid-job, the link drops mid-job and mid-result, the main goes away while a job runs, a stop
is not confirmed, a worker is revoked or replaced, and the two sides speak other protocols. Offline
is never proof of stopped: a silent worker's job is unverifiable, then lost only after the window
and a failed stop check; only compute jobs are retried. Run these under a hard memory cap:
``systemd-run --user --scope -p MemoryMax=2G -p MemorySwapMax=0 pytest ...``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.services.chaos import Link, WorkerProcess, free_port
from tests.services.two_homes import ALPHAS, clean_env, cli, fake_python, ok
from vector_trading.services.dispatch import client, dispatcher, readiness, recovery, rules
from vector_trading.services.dispatch.facts import Facts
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import node_client, nodes, pairing, remote_dir
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

ARGV = ["backtest", "--alpha", "sample_momentum", "--dataset", "sample_panel"]


def _dead_pid() -> int:
    """The id of a process that has ended: the main that placed a job and went away."""
    proc = subprocess.Popen(["true"])  # noqa: S607 - a fixed command
    proc.wait()
    return proc.pid


def _until(what: Callable[[], Any], seconds: float = 120.0) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = what()
        if found:
            return found
        time.sleep(0.1)
    raise AssertionError("timed out")


class Cluster:
    """A main home with the sample alpha and dataset, and the workers a test starts."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        clean_env(monkeypatch, tmp_path)
        self.tmp = tmp_path
        self.main_home = tmp_path / "main"
        (self.main_home / "alphas").mkdir(parents=True)
        shutil.copy(ALPHAS / "sample_momentum.py", self.main_home / "alphas")
        self.main = cli(self.main_home)
        ok(self.main("data", "sample", "--bars", "300", "--json"))
        self.settings = load_settings({"VT_HOME": str(self.main_home)}).ensure()
        self.procs: list[WorkerProcess] = []
        self.links: list[Link] = []

    def worker(
        self, name: str, *, fake: float | None = None, link: bool = False, port: int = 0
    ) -> tuple[WorkerProcess, dict[str, Any], Link | None]:
        """Start a worker process and pair the main with it (through a link when asked)."""
        home = self.tmp / name
        (home / "alphas").mkdir(parents=True, exist_ok=True)
        python = fake_python(self.tmp) if fake is not None else ""
        env = {"FAKE_SECONDS": str(fake)} if fake is not None else {}
        proc = WorkerProcess(home, port or free_port(), name, python, env)
        proc.start()
        self.procs.append(proc)
        found = Link(proc.port) if link else None
        if found is not None:
            self.links.append(found)
        url = found.url if found is not None else f"http://127.0.0.1:{proc.port}"
        code = RemoteStore(remote_dir(home) / "remote.sqlite3").create_code(
            ttl_seconds=300, label="main", scope="worker"
        )
        node = node_client.add(self.main_home, url, pairing.format_code(code.code), None)
        return proc, node, found

    def recovery(self, lost_after: float = 60.0) -> recovery.Main:
        store = Store(self.settings.db_path)
        return recovery.Main(
            self.main_home,
            self.settings,
            store,
            JobRegistry(self.settings.data_dir),
            lost_after=lost_after,
        )

    def submit(self, node: dict[str, Any], argv: list[str] = ARGV) -> str:
        """Place and submit a backtest as ``backtest --on`` does, from a main that then went
        away: its row's owner has ended and nothing follows the job."""
        registry = JobRegistry(self.settings.data_dir, pid=_dead_pid())
        spec = rules.job_spec(self.settings, "backtest", argv)
        job_id, _ = registry.open(
            command="backtest", argv=argv, stdin=None, kind="stream", caller="local"
        )
        registry.place(job_id, node["id"], f"named by you: {node['name']}")
        Facts(self.settings.data_dir).expect(job_id, None)
        for item in spec["datasets"]:
            readiness.send_dataset(self.main_home, node, self.settings, item)
        client.submit(self.main_home, node, job_id, spec)
        registry.remote_beat(job_id, True, 0.0)
        return job_id

    def job(self, job_id: str) -> dict[str, Any]:
        found = JobRegistry(self.settings.data_dir).get(job_id)
        assert found is not None
        return found

    def facts(self, job_id: str) -> dict[str, Any]:
        return Facts(self.settings.data_dir).get(job_id) or {}

    def worker_state(self, node: dict[str, Any], job_id: str) -> str:
        return str(client.status(self.main_home, node, job_id)["state"])

    def close(self) -> None:
        for link in self.links:
            link.close()
        for proc in self.procs:
            proc.stop()


@pytest.fixture
def cluster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Cluster]:
    made = Cluster(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.close()


def _runs(home: Path) -> list[str]:
    store = Store(load_settings({"VT_HOME": str(home)}).ensure().db_path)
    try:
        return [r["id"] for r in store.list_runs()[1]]
    finally:
        store.close()


# -- worker lost --------------------------------------------------------------------------------


def test_a_killed_worker_is_unverifiable_then_lost_and_the_retry_runs_on_another(
    cluster: Cluster,
) -> None:
    box1, node1, _ = cluster.worker("box-1", fake=60)
    _box2, node2, _ = cluster.worker("box-2", fake=0.2)
    job_id = cluster.submit(node1)
    _until(lambda: cluster.worker_state(node1, job_id) == "running")
    box1.kill()  # the worker dies mid-job: no word to the main

    first = recovery.check(cluster.recovery(lost_after=60), job_id)
    assert first.answer == "unverifiable", first
    assert "may still run there" in first.message
    job = cluster.job(job_id)
    assert job["state"] == "running"  # never stopped because the worker is silent
    assert cluster.facts(job_id)["unverifiable_since"] is not None
    assert cluster.facts(job_id)["missed"] == 1

    shown = ok(cluster.main("jobs", "show", job_id, "--json"))
    assert shown["dispatch"]["unverifiable_since"] is not None

    lost = recovery.check(cluster.recovery(lost_after=0), job_id)  # past the window
    assert lost.answer == "lost"
    job = cluster.job(job_id)
    assert (job["state"], job["error"]["code"]) == ("lost", "LOST")
    assert "could not be asked to stop" in job["error"]["message"]

    retried = ok(cluster.main("jobs", "retry", job_id, "--on", node2["id"], "--json"))
    new = retried["job"]
    assert (new["state"], new["worker_id"], new["retry_of"], new["attempts"]) == (
        "succeeded",
        node2["id"],
        job_id,
        2,
    )
    assert new["placement"] == "named by you: box-2"
    assert retried["result"]["data"]["dispatch"]["worker_id"] == node2["id"]
    rows = [r for r in JobRegistry(cluster.settings.data_dir).list_jobs() if r["retry_of"]]
    assert len(rows) == 1  # one row per attempt


def test_a_worker_restarted_mid_job_says_the_job_is_lost_there(cluster: Cluster) -> None:
    box, node, _ = cluster.worker("box-1", fake=60)
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "running")
    box.kill()
    box.start()  # the same home and port: its spool says the job was running when it stopped
    answer = recovery.check(cluster.recovery(), job_id)
    assert answer.answer == "lost"
    job = cluster.job(job_id)
    assert job["state"] == "lost" and "stopped while the job ran" in job["error"]["message"]


# -- the main away and the spool ----------------------------------------------------------------


def test_spool_replay_imports_what_the_worker_kept_while_the_main_was_away(
    cluster: Cluster,
) -> None:
    _box, node, _ = cluster.worker("box-1")  # a real job child: a real run and its bundle
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "succeeded")
    report = node_client.call(cluster.main_home, node, ["nodes", "ready"])["data"]
    spool = report["spool"]
    assert (spool["waiting"], spool["running"], spool["full"]) == (1, 0, False)
    assert 0 < spool["bytes"] < spool["cap_bytes"]
    assert _runs(cluster.main_home) == []

    main = cluster.recovery()
    assert [j["id"] for j in recovery.open_jobs(main)] == [job_id]
    answers = recovery.replay(main)  # the main is back: `vth serve` does this every 15 s
    assert [a.answer for a in answers] == ["imported"], answers
    job = cluster.job(job_id)
    assert job["state"] == "succeeded" and job["result_ref"] in _runs(cluster.main_home)
    assert cluster.facts(job_id)["result_state"] is None
    report = node_client.call(cluster.main_home, node, ["nodes", "ready"])["data"]
    assert report["spool"]["waiting"] == 0  # acknowledged: the worker freed it
    assert recovery.replay(main) == []


def test_a_link_that_drops_while_the_result_is_taken_leaves_it_waiting(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    _box, node, link = cluster.worker("box-1", link=True)
    assert link is not None
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "succeeded")
    fetch = client.fetch_result

    def cut(*args: Any, **kwargs: Any) -> Any:
        link.drop()  # the cable is cut as the download starts
        return fetch(*args, **kwargs)

    monkeypatch.setattr(client, "fetch_result", cut)
    answer = recovery.check(cluster.recovery(), job_id)
    assert answer.answer == "waiting", answer
    facts = cluster.facts(job_id)
    assert facts["result_state"] == "waiting" and facts["spooled"]["bytes"] > 0
    assert cluster.job(job_id)["state"] == "running"
    assert ok(cluster.main("jobs", "show", job_id, "--json"))["dispatch"]["result_state"] == (
        "waiting"
    )

    monkeypatch.setattr(client, "fetch_result", fetch)
    # A silent worker's job is lost once its last heartbeat is 90 s old. On a busy machine the job
    # alone can take that long, so the heartbeat is made new: this is about the time before that.
    JobRegistry(cluster.settings.data_dir).remote_beat(job_id, True, None)
    silent = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert silent["answer"] == "unverifiable"  # still cut: nothing is settled
    link.restore()
    data = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert data["answer"] == "imported"
    assert data["job"]["state"] == "succeeded"
    assert data["job"]["dispatch"]["result_state"] is None


def test_a_hash_failure_keeps_the_result_there_and_jobs_import_retries_it(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    _box, node, _ = cluster.worker("box-1")
    ok(cluster.main(*ARGV, "--on", node["id"], "--json"))  # the dataset is on the worker now
    before = _runs(cluster.main_home)
    monkeypatch.setattr(dispatcher.data_fingerprint, "content_sha256", lambda path: "0" * 64)
    out = cluster.main(*ARGV, "--rerun", "--on", node["id"], "--json")
    assert out.code == 1
    error = out.json()["error"]
    assert error["code"] == "IMPORT_FAILED" and "does not match the hash" in error["message"]
    job_id = error["details"]["job_id"]
    job = cluster.job(job_id)
    assert (job["state"], job["error"]["code"]) == ("failed", "IMPORT_FAILED")
    failure = cluster.facts(job_id)["import_failure"]
    assert failure["got"] == "0" * 64 and failure["expected"] != failure["got"]
    assert _runs(cluster.main_home) == before
    monkeypatch.undo()
    clean_env(monkeypatch, cluster.tmp)
    data = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert data["answer"] == "imported"
    assert data["job"]["state"] == "succeeded"
    assert data["job"]["dispatch"]["result_state"] is None
    assert data["job"]["result_ref"] in _runs(cluster.main_home)
    assert len(_runs(cluster.main_home)) == len(before) + 1


# -- stop unknown -------------------------------------------------------------------------------


def test_a_stop_the_worker_cannot_confirm_is_stop_unknown_until_it_answers(
    cluster: Cluster,
) -> None:
    _box, node, link = cluster.worker("box-1", fake=60, link=True)
    assert link is not None
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "running")
    link.drop()
    data = ok(cluster.main("jobs", "cancel", job_id, "--json"))
    assert (data["stop"], data["worker_confirmed"], data["state"]) == (
        "stop_unknown",
        False,
        "running",
    )
    shown = ok(cluster.main("jobs", "show", job_id, "--json"))
    assert shown["state"] == "running" and shown["dispatch"]["stop"] == "stop_unknown"
    assert "stop_unknown" in cluster.main("jobs", "list").stdout

    link.restore()
    again = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert again["answer"] == "stop_sent"  # the stop is sent again and confirmed
    assert cluster.facts(job_id)["stop"] == "sent"
    _until(lambda: cluster.worker_state(node, job_id) == "cancelled")
    ended = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert ended["answer"] == "cancelled" and ended["job"]["state"] == "cancelled"


def test_mark_lost_stops_waiting_and_a_later_result_is_not_imported(cluster: Cluster) -> None:
    _box, node, link = cluster.worker("box-1", fake=3, link=True)
    assert link is not None
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "running")
    refused = cluster.main("jobs", "cancel", job_id, "--mark-lost", "--json")
    assert refused.code == 1  # the worker answers: cancel it instead
    assert "not waiting for an unconfirmed stop" in refused.json()["error"]["message"]

    link.drop()
    assert ok(cluster.main("jobs", "cancel", job_id, "--json"))["stop"] == "stop_unknown"
    marked = ok(cluster.main("jobs", "cancel", job_id, "--mark-lost", "--json"))
    assert marked == {"job_id": job_id, "state": "lost", "marked_lost": True}
    job = cluster.job(job_id)
    assert (job["state"], job["error"]["code"]) == ("lost", "MARKED_LOST")

    link.restore()
    _until(lambda: cluster.worker_state(node, job_id) in ("succeeded", "cancelled"))
    data = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert data["answer"] == "ended" and data["job"]["state"] == "lost"


# -- revoked, replaced and skewed nodes ----------------------------------------------------------


def test_revoking_a_worker_stops_the_mains_jobs_there_and_the_job_is_lost(
    cluster: Cluster,
) -> None:
    box, node, _ = cluster.worker("box-1", fake=60)
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "running")
    revoked = ok(cluster.main("nodes", "revoke", node["id"], "--json"))
    assert revoked["worker_confirmed"] is True
    state = box.home / "node" / "spool" / job_id / "state.json"
    _until(lambda: not state.exists() or json.loads(state.read_text())["state"] != "running")
    data = ok(cluster.main("jobs", "import", job_id, "--json"))
    assert data["answer"] == "lost"
    assert data["job"]["error"]["code"] == "WORKER_REVOKED"
    out = cluster.main("jobs", "retry", job_id, "--on", node["id"], "--json")
    assert out.code == 1  # a named worker is never swapped: the retry is refused, not moved
    assert "is revoked" in out.json()["data"]["result"]["error"]["message"]


def test_another_home_at_the_workers_address_makes_the_job_lost_not_stopped(
    cluster: Cluster,
) -> None:
    box, node, _ = cluster.worker("box-1", fake=60)
    job_id = cluster.submit(node)
    _until(lambda: cluster.worker_state(node, job_id) == "running")
    box.kill()
    other = WorkerProcess(cluster.tmp / "box-new", box.port, "box-new")
    (other.home / "alphas").mkdir(parents=True)
    other.start()  # a reinstalled computer at the same address: it never paired with this main
    cluster.procs.append(other)
    answer = recovery.check(cluster.recovery(), job_id)
    assert answer.answer == "lost"
    job = cluster.job(job_id)
    assert job["error"]["code"] == "WORKER_REVOKED"
    assert "whether the job still runs there is unverifiable" in job["error"]["message"]
    status = ok(cluster.main("nodes", "status", node["id"], "--json"))["items"][0]
    assert status["state"] == "revoked"


def test_a_main_of_another_node_protocol_is_refused_with_the_side_to_update(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    box, node, _ = cluster.worker("box-1", fake=60)
    job_id = cluster.submit(node)
    monkeypatch.setattr(nodes, "PROTOCOL", nodes.MAX_PROTOCOL + 1)  # this main is newer
    with pytest.raises(nodes.VersionRefused, match="update the worker"):
        client.status(cluster.main_home, node, job_id)
    token = nodes.node_store(cluster.main_home).token(node["id"])
    answer = httpx.get(
        f"http://127.0.0.1:{box.port}/api/v1/node/jobs/{job_id}",
        headers={"Authorization": f"Bearer {token}", client.PROTOCOL_HEADER: "0"},
        timeout=10,
    )
    assert answer.status_code == 409
    error = answer.json()["error"]
    assert error["kind"] == "VERSION_MISMATCH" and "update the main" in error["message"]
    assert cluster.job(job_id)["state"] == "running"  # a refusal settles nothing


# -- what is never touched ----------------------------------------------------------------------


def test_jobs_of_the_main_are_never_recovered_or_placed_by_a_retry(cluster: Cluster) -> None:
    registry = JobRegistry(cluster.settings.data_dir, pid=_dead_pid())
    paper, _ = registry.open(
        command="paper start", argv=["paper", "start"], stdin=None, kind="stream", caller="local"
    )
    registry.start(paper)
    check, _ = registry.open(
        command="check", argv=["check", "sample_momentum"], stdin=None, kind="call", caller="local"
    )
    registry.settle(check, "failed", "ERROR", "failed")
    main = cluster.recovery()
    assert recovery.open_jobs(main) == []
    with pytest.raises(Exception, match="ran on the main"):
        recovery.check(main, paper)
    out = cluster.main("jobs", "import", paper, "--json")
    assert out.code == 1 and "ran on the main" in out.json()["error"]["message"]
    out = cluster.main("jobs", "retry", check, "--on", "auto", "--json")
    assert out.code == 1 and "runs on the main only" in out.json()["error"]["message"]
    out = cluster.main("jobs", "cancel", paper, "--mark-lost", "--json")
    assert out.code == 1 and "ran on the main" in out.json()["error"]["message"]


def test_a_followed_job_is_left_to_its_follower(cluster: Cluster) -> None:
    _box, node, _ = cluster.worker("box-1", fake=60)
    job_id = cluster.submit(node)
    Facts(cluster.settings.data_dir).follow(job_id, os.getpid())
    main = cluster.recovery()
    assert recovery.open_jobs(main) == []
    assert recovery.check(main, job_id).answer == "followed"
    Facts(cluster.settings.data_dir).unfollow(job_id)
    assert [j["id"] for j in recovery.open_jobs(main)] == [job_id]


def test_a_workers_job_outlives_the_process_that_followed_it(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    now = [datetime(2026, 12, 19, tzinfo=UTC)]
    registry = JobRegistry(tmp_path, clock=lambda: now[0], alive=lambda pid: False)
    on_worker, _ = registry.open(
        command="backtest", argv=ARGV, stdin=None, kind="stream", caller="local"
    )
    registry.place(on_worker, "n_0000000000000000", "named by you: box")
    registry.remote_beat(on_worker, True, 10.0)
    on_main, _ = registry.open(
        command="paper start", argv=["paper", "start"], stdin=None, kind="stream", caller="local"
    )
    registry.start(on_main)
    now[0] += timedelta(minutes=10)  # both owners are gone and no heartbeat came
    worker_job = registry.get(on_worker)
    assert worker_job is not None
    assert (worker_job["state"], worker_job["health"]) == ("running", "unverifiable")
    main_job = registry.get(on_main)
    assert main_job is not None and main_job["state"] == "lost"  # its own process is the proof
