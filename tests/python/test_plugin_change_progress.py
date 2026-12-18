"""The progress of a click change (Spec 41 section 16 as changed by CCR-41-13): the job carries a
percent, the last 200 log lines and a cancel that stops it at its next stage until it installs.

The JS plugin cases use ``test_plugin_changes``'s world (a real ``file://`` git repository and a
fake raw host); the package case uses ``test_plugin_manager``'s fake processes; the pip lines come
from a real ``python -m pip --version``. No network.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_plugin_changes import (
    UI,
    Held,
    World,
    _apply,
    _audit,
    _confirm,
    _current,
    _job,
    _refused,
    _service,
    host_validator,
    ui,  # noqa: F401
    world,  # noqa: F401
)
from test_plugin_manager import URL, _NoPopen, git_home  # noqa: F401
from test_plugin_manager import World as Processes
from test_plugin_sources import clock, community, raw, source, store  # noqa: F401

from vector_trading.errors import CancelledError
from vector_trading.services import plugin_lines
from vector_trading.services import plugin_manager as pm
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.plugin_change_rules import LINE_CHARS, LOG_LINES, Job, Plan
from vector_trading.services.plugin_sources.raw_source import RawSource

JOBS = "/api/v1/plugins/changes/jobs"


def _plan(kind: str = "js", action: str = "install") -> Plan:
    return Plan(
        confirm_id="c" * 24, session="s", action=action, plugin_id="equitysi/demo",
        from_version=None, to_version="1.0.0", commit=None, content_id=None, source_url=None,
        allow_yanked=False, expires=0.0, review={}, kind=kind,
    )  # fmt: skip


def _valid(job: Job) -> dict[str, Any]:
    document = job.document()
    assert host_validator("changeJob").is_valid(document), document
    return document


def _cancel(client: TestClient, job_id: str, body: str = "{}", **headers: str) -> Any:
    return client.post(f"{JOBS}/{job_id}/cancel", content=body, headers={**UI, **headers})


# ------------------------------------------------------------------ the job record


def test_the_log_keeps_the_last_lines_each_cut_and_cleaned() -> None:
    job = Job("job-1", "s", _plan())
    for number in range(LOG_LINES + 50):
        job.note(f"line {number}")
    job.note("x" * (LINE_CHARS + 100))
    job.note("bell\x07 https://user:secret@host.example/repo")
    job.note("   ")
    document = _valid(job)
    assert len(document["log"]) == LOG_LINES
    assert document["log"][0] == "line 52"
    assert document["log"][-2] == "x" * LINE_CHARS
    assert "secret" not in document["log"][-1] and "\x07" not in document["log"][-1]


def test_the_percent_only_rises_and_reaches_100_only_on_success() -> None:
    job = Job("job-1", "s", _plan())
    assert (_valid(job)["percent"], _valid(job)["stage"]) == (None, None)
    job.step("resolve", 5.0, "reading the catalog")
    job.step("inspect", 15.0, "reading the source")
    job.step("inspect", 10.0, "reading the source")
    job.step("verify", 120.0)
    document = _valid(job)
    assert (document["stage"], document["percent"]) == ("verify", 99.0)
    assert document["log"] == ["resolve: reading the catalog", "inspect: reading the source"]
    job.end("succeeded")
    assert (_valid(job)["percent"], _valid(job)["cancel"]) == (100.0, "closed")


def test_a_cancel_stops_the_job_at_its_next_stage() -> None:
    job = Job("job-1", "s", _plan("execution"))
    job.step("stage", 30.0, "building into a stage")
    assert _valid(job)["cancel"] == "open"
    assert job.request_cancel() is None
    assert _valid(job)["cancel"] == "requested"
    with pytest.raises(CancelledError):
        job.step("check", 55.0, "checking the stage in a new process")
    assert _valid(job)["stage"] == "stage", "the stage it did not start is not shown"


def test_a_job_that_installs_or_ended_cannot_be_cancelled() -> None:
    job = Job("job-1", "s", _plan("execution"))
    job.step("install", 70.0, "installing")
    assert _valid(job)["cancel"] == "closed"
    refusal = job.request_cancel()
    assert refusal is not None and (refusal.code, refusal.reason) == ("BUSY", "too_late")
    job.step("verify", 90.0, "checking the install in a new process")
    job.end("succeeded")
    refusal = job.request_cancel()
    assert refusal is not None and refusal.reason == "job_done"


def test_a_dataset_download_stays_cancellable() -> None:
    job = Job("job-1", "s", _plan("dataset"))
    job.step("install", 20.0, "downloading")
    job.step("install", 50.0, "AAAUSDT 2026-01-01")
    assert _valid(job)["cancel"] == "open"
    assert job.request_cancel() is None
    assert job.token.cancelled, "the download job reads this token between its requests"
    with pytest.raises(CancelledError):
        job.step("install", 70.0, "BBBUSDT 2026-01-01")
    removal = Job("job-2", "s", _plan("dataset", "remove"))
    removal.step("install", 50.0, "removing")
    assert _valid(removal)["cancel"] == "closed", "a removal has no download to stop"


def test_the_new_fields_are_optional_for_a_job_of_an_older_server() -> None:
    assert host_validator("changeJob").is_valid(
        {"state": "running", "stage": None, "result": None, "error": None}
    )
    for bad in ({"percent": 101}, {"cancel": "maybe"}, {"log": ["x"] * (LOG_LINES + 1)}):
        document = {"state": "running", "stage": None, "result": None, "error": None, **bad}
        assert not host_validator("changeJob").is_valid(document), bad


# ------------------------------------------------------------------ the routes (a JS plugin)


def test_a_finished_job_shows_its_percent_and_log(
    ui: TestClient,  # noqa: F811
    store: Path,  # noqa: F811
) -> None:
    job = _job(ui, _apply(ui, _confirm(ui)).json()["job_id"])
    assert (job["state"], job["percent"], job["cancel"]) == ("succeeded", 100.0, "closed")
    assert job["log"][0] == "resolve: reading the catalog"
    assert any(line.startswith("install: ") for line in job["log"]), job["log"]
    assert _current(store) is not None


def test_a_cancel_stops_a_job_before_it_installs(
    ui: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    source: RawSource,  # noqa: F811
    store: Path,  # noqa: F811
) -> None:
    held = Held()
    world.app.state.plugin_changes = _service(world.clock, source, held)
    job_id = _apply(ui, _confirm(ui)).json()["job_id"]
    running = _job(ui, job_id)
    assert (running["state"], running["cancel"], running["percent"]) == ("running", "open", None)
    answer = _cancel(ui, job_id)
    assert answer.status_code == 200, answer.text
    assert host_validator("changeJob").is_valid(answer.json())
    assert (answer.json()["state"], answer.json()["cancel"]) == ("running", "requested")
    held.run()
    ended = _job(ui, job_id)
    assert (ended["state"], ended["cancel"], ended["result"]) == ("cancelled", "closed", None)
    assert ended["error"] == "the change was cancelled; nothing was installed"
    assert _current(store) is None
    assert not [path for path in store.rglob("*") if path.name.startswith(".stage-")]
    applied = [line for line in _audit() if line["step"] == "apply"]
    assert [(line["result"], line["reason"]) for line in applied] == [("failed", "cancelled")]
    _refused(_cancel(ui, job_id), "job_done", "BUSY")


def test_only_the_jobs_page_may_cancel_it(
    ui: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    source: RawSource,  # noqa: F811
) -> None:
    held = Held()
    world.app.state.plugin_changes = _service(world.clock, source, held)
    job_id = _apply(ui, _confirm(ui)).json()["job_id"]
    with world.client() as other:
        _refused(_cancel(other, job_id), "unknown_job", "NOT_FOUND")
    _refused(_cancel(ui, job_id, body='{"why": 1}'), "bad_request", "INVALID")
    _refused(_cancel(ui, job_id, Origin="http://127.0.0.1:5173"), "bad_origin")
    _refused(_cancel(ui, job_id, **{"Sec-Fetch-Site": "cross-site"}), "bad_fetch_site")
    with world.client("192.168.1.20") as lan:
        _refused(_cancel(lan, job_id), "not_local")
    held.run()
    assert _job(ui, job_id)["state"] == "succeeded", "a refused cancel changes nothing"


# ------------------------------------------------------------------ a package: the stage goes


def test_a_cancelled_package_never_reaches_pip_install_and_leaves_no_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = Processes(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(subprocess, "Popen", _NoPopen)
    monkeypatch.setattr(pm, "_distribution", lambda _name: fake.dist)
    monkeypatch.setattr(pm, "_install_mode", lambda: fake.mode)
    job = Job("job-1", "s", _plan("execution"))

    def staged(argv: list[str]) -> tuple[int, str, str]:
        fake.make_stage(Path(argv[argv.index("--target") + 1]), argv[-1])
        assert job.request_cancel() is None  # the person clicks Cancel while pip builds
        return 0, "", ""

    fake.answers["stage"] = staged
    with pytest.raises(CancelledError):
        pm.install(
            "vector-trading-exec", url=URL, commit=None, path=None, notice=job.note,
            progress=job.step,
        )  # fmt: skip
    assert fake.stage_dir is not None and not fake.stage_dir.exists()
    assert "check-staged" not in fake.kinds() and "install" not in fake.kinds()
    assert fake.dist is None
    lock = FileLock(pm._lock_path())
    assert lock.try_acquire(), "the change lock was let go"
    lock.release()
    assert _valid(job)["stage"] == "stage"


# ------------------------------------------------------------------ the lines of pip


def test_pip_lines_reach_the_sink_of_the_job() -> None:
    seen: list[str] = []
    with plugin_lines.lines_to(seen.append):
        done = pm._run([sys.executable, "-m", "pip", "--version"], timeout=120)
    assert done.returncode == 0, done.stderr
    assert seen == [done.stdout.strip()] and seen[0].startswith("pip ")
    assert plugin_lines.sink() is None


def test_only_pip_is_streamed_and_a_terminal_change_stays_captured() -> None:
    seen: list[str] = []
    with plugin_lines.lines_to(seen.append):
        done = pm._run([sys.executable, "-c", "print('hello')"], timeout=60)
    assert (done.stdout, seen) == ("hello\n", [])
    done = pm._run([sys.executable, "-m", "pip", "--version"], timeout=120)
    assert done.stdout.startswith("pip ") and seen == []


def test_a_streamed_process_past_its_timeout_is_stopped() -> None:
    seen: list[str] = []
    script = (
        "import sys, time\n"
        "print('out', flush=True)\n"
        "print('err', file=sys.stderr, flush=True)\n"
        "time.sleep(120)\n"
    )
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        plugin_lines.run_streamed(
            [sys.executable, "-c", script], timeout=10, cwd=None, env=dict(os.environ),
            line=seen.append,
        )  # fmt: skip
    assert time.monotonic() - began < 60
    assert sorted(seen) == ["err", "out"]


def test_the_job_document_is_plain_json() -> None:
    job = Job("job-1", "s", _plan())
    job.step("resolve", 5.0, "checking git")
    assert json.loads(json.dumps(job.document()))["log"] == ["resolve: checking git"]
