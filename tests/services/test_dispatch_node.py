"""The worker's jobs and its bounded spool (DIST-04), with a stand-in for the job child."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from tests.services.two_homes import fake_python
from vector_trading.services.dispatch import node_server
from vector_trading.services.dispatch.node_server import NodeJobs, NodeRefused

SPEC = {"kind": "backtest", "argv": ["backtest", "--alpha", "a"], "files": {"a.py": "x = 1\n"}}
JOB_A, JOB_B = "jb_0000000000aa", "jb_0000000000bb"


def _wait(jobs: NodeJobs, job_id: str, device: str = "dev1", seconds: float = 30) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        view = jobs.view(job_id, device)
        if view["state"] in node_server.TERMINAL:
            return view
        time.sleep(0.05)
    raise AssertionError(f"{job_id} did not end")


@pytest.fixture
def jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> NodeJobs:
    monkeypatch.setenv("FAKE_SECONDS", "0.2")
    return NodeJobs(tmp_path / "home", python=fake_python(tmp_path))


def test_a_job_runs_its_files_and_ends_with_its_envelope(
    jobs: NodeJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_CONNECTORS_KEY", "SECRET-ENV-KEY")
    monkeypatch.setenv("VT_HOME", "/elsewhere")
    started = jobs.submit(JOB_A, SPEC, "dev1")
    assert started["state"] == "running" and "device_id" not in started
    assert jobs.submit(JOB_A, SPEC, "dev1")["job_id"] == JOB_A  # the same id is not run twice
    view = _wait(jobs, JOB_A)
    assert (view["state"], view["progress"]) == ("succeeded", 100.0)
    assert view["envelope"]["ok"] is True
    folder = jobs.folder / JOB_A
    assert (folder / "alphas" / "a.py").read_text() == "x = 1\n"
    child_env = json.loads((folder / "env.json").read_text())
    assert "VT_CONNECTORS_KEY" not in child_env
    assert {"VT_HOME", "VT_ALPHAS_DIR"} <= set(child_env)


def test_a_job_belongs_to_the_main_that_sent_it(jobs: NodeJobs) -> None:
    jobs.submit(JOB_A, SPEC, "dev1")
    for call in (
        lambda: jobs.view(JOB_A, "dev2"),
        lambda: jobs.cancel(JOB_A, "dev2"),
        lambda: jobs.read_result(JOB_A, "dev2", 0, 10),
        lambda: jobs.acknowledge(JOB_A, "dev2"),
    ):
        with pytest.raises(NodeRefused, match="no job"):
            call()
    with pytest.raises(NodeRefused, match="belongs to another main"):
        jobs.submit(JOB_A, SPEC, "dev2")
    _wait(jobs, JOB_A)


def test_one_job_at_a_time_and_a_full_spool_refuses_new_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SECONDS", "0.5")
    jobs = NodeJobs(tmp_path / "home", python=fake_python(tmp_path), spool_jobs=1)
    jobs.submit(JOB_A, SPEC, "dev1")
    with pytest.raises(NodeRefused, match="runs another job") as busy:
        jobs.submit(JOB_B, SPEC, "dev1")
    assert busy.value.kind == "BUSY"
    _wait(jobs, JOB_A)
    with pytest.raises(NodeRefused, match="wait in the worker's spool") as full:
        jobs.submit(JOB_B, SPEC, "dev1")
    assert (full.value.kind, full.value.status) == ("SPOOL_FULL", 507)
    jobs.acknowledge(JOB_A, "dev1")
    assert not (jobs.folder / JOB_A).exists()
    jobs.submit(JOB_B, SPEC, "dev1")
    _wait(jobs, JOB_B)


def test_old_results_expire_from_the_spool(jobs: NodeJobs, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs.submit(JOB_A, SPEC, "dev1")
    _wait(jobs, JOB_A)
    assert jobs.prune() == 0
    later = time.time() + node_server.KEEP_SECONDS + 1
    monkeypatch.setattr(jobs, "clock", lambda: later)
    assert jobs.prune() == 1 and not (jobs.folder / JOB_A).exists()


def test_a_cancel_stops_the_child(jobs: NodeJobs, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SECONDS", "60")
    jobs.submit(JOB_A, SPEC, "dev1")
    time.sleep(0.3)
    jobs.cancel(JOB_A, "dev1")
    view = _wait(jobs, JOB_A)
    assert (view["state"], view["error"]["code"]) == ("cancelled", "CANCELLED")


def test_a_job_past_its_time_is_stopped_then_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SECONDS", "60")
    monkeypatch.setenv("FAKE_IGNORE_TERM", "1")
    monkeypatch.setattr(node_server, "GRACE_SECONDS", 0.3)
    jobs = NodeJobs(tmp_path / "home", python=fake_python(tmp_path), seconds=0.5)
    jobs.submit(JOB_A, SPEC, "dev1")
    view = _wait(jobs, JOB_A)
    assert (view["state"], view["error"]["code"]) == ("failed", "TIME_LIMIT")


def test_a_job_running_when_the_worker_stopped_is_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SECONDS", "60")
    home = tmp_path / "home"
    jobs = NodeJobs(home, python=fake_python(tmp_path))
    jobs.submit(JOB_A, SPEC, "dev1")
    state = jobs.folder / JOB_A / "state.json"
    saved = json.loads(state.read_text())
    jobs.cancel(JOB_A, "dev1")
    _wait(jobs, JOB_A)
    state.write_text(json.dumps(saved))  # as if the worker had stopped mid-job
    again = NodeJobs(home, python=fake_python(tmp_path))
    view = again.view(JOB_A, "dev1")
    assert (view["state"], view["error"]["code"]) == ("lost", "LOST")


def test_a_result_is_read_in_pieces(jobs: NodeJobs) -> None:
    jobs.submit(JOB_A, SPEC, "dev1")
    _wait(jobs, JOB_A)
    with pytest.raises(NodeRefused, match="no result"):
        jobs.read_result(JOB_A, "dev1", 0, 10)
    folder = jobs.folder / JOB_A
    (folder / "result.tar").write_bytes(b"0123456789")
    jobs._jobs[JOB_A]["bundle"] = {"sha256": "x", "size": 10}
    assert jobs.read_result(JOB_A, "dev1", 4, 3) == b"456"
    assert jobs.used_bytes() == 10
    with pytest.raises(NodeRefused, match="is not a job id"):
        jobs.view("../etc", "dev1")
