"""The job registry of the main and its event files (Spec 28 section 3.1, DIST-01)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli.runner import dumps
from vector_trading.errors import ConfigError
from vector_trading.services.job_events import EventFile, follow, wait
from vector_trading.services.job_registry import (
    JOB_ID_RE,
    JobRegistry,
    check_job_id,
    check_request_id,
    kept_result,
    public,
)

OK = {"ok": True, "schema": "vt.backtest.v1", "data": {"run_id": "0123456789abcdef"}}
FAILED = {"ok": False, "schema": "vt.error.v1", "error": {"code": "CONFIG_ERROR", "message": "bad"}}
CANCELLED = {"ok": False, "schema": "vt.error.v1", "error": {"code": "CANCELLED", "message": "x"}}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class Token:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


def _open(registry: JobRegistry, **kw: Any) -> str:
    args: dict[str, Any] = {
        "command": "backtest",
        "argv": ["backtest", "-a", "x"],
        "stdin": None,
        "kind": "stream",
        "caller": "local",
    }
    args.update(kw)
    job_id, existing = registry.open(**args)
    assert existing is None
    return job_id


def test_a_job_goes_from_queued_to_its_end(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    assert JOB_ID_RE.fullmatch(job_id)
    assert registry.get(job_id)["state"] == "queued"  # type: ignore[index]
    registry.start(job_id, Token())
    job = registry.get(job_id)
    assert job is not None
    assert job["state"] == "running"
    assert job["health"] == "ok"
    assert job["target"] == "main"
    assert job["placement"] == "main: gateway call"
    assert registry.finish(job_id, OK, events=3) == "succeeded"
    done = registry.get(job_id)
    assert done is not None
    assert done["state"] == "succeeded"
    assert done["result_ref"] == "0123456789abcdef"
    assert done["events"] == 3
    assert done["health"] is None
    assert kept_result(done) == OK
    assert "_result" not in public(done)
    assert (tmp_path / "jobs.sqlite3").is_file()


@pytest.mark.parametrize(("envelope", "state"), [(FAILED, "failed"), (CANCELLED, "cancelled")])
def test_the_state_comes_from_the_envelope(tmp_path: Path, envelope: Any, state: str) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    registry.start(job_id)
    assert registry.finish(job_id, envelope) == state
    job = registry.get(job_id)
    assert job is not None
    assert job["error"]["code"] == envelope["error"]["code"]
    assert job["result_ref"] is None


def test_a_request_id_returns_the_first_job_of_its_caller(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    first = _open(registry, request_id="req-0001")
    again, existing = registry.open(
        command="backtest", argv=["backtest"], stdin=None, kind="call", caller="local",
        request_id="req-0001",
    )  # fmt: skip
    assert again == first
    assert existing is not None and existing["id"] == first
    # Another caller may use the same request id: it is its own job.
    other = _open(registry, request_id="req-0001", caller="device:d_0123456789")
    assert other != first
    assert len(registry.list_jobs()) == 2


def test_a_remote_job_keeps_no_argv_stdin_envelope_or_message(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(
        registry, caller="device:d_0123456789", argv=["runs", "list", "--alpha", "secret"],
        stdin="secret stdin", command="runs list",
    )  # fmt: skip
    registry.start(job_id)
    registry.finish(job_id, {**FAILED, "error": {"code": "X", "message": "secret message"}})
    job = registry.get(job_id)
    assert job is not None
    assert job["origin"] == "remote"
    assert job["argv"] is None
    assert job["error"] == {"code": "X", "message": None}
    raw = (tmp_path / "jobs.sqlite3").read_bytes()
    for wal in tmp_path.glob("jobs.sqlite3-*"):
        raw += wal.read_bytes()
    assert b"secret" not in raw
    # Its envelope is kept in memory only, for a replay of its request id.
    assert registry.remembered(job_id) is not None
    assert JobRegistry(tmp_path).remembered(job_id) is None


def test_a_stale_job_of_a_gone_process_is_lost(tmp_path: Path) -> None:
    clock = Clock()
    owner = JobRegistry(tmp_path, clock=clock, pid=4242)
    job_id = _open(owner)
    owner.start(job_id)
    clock.now += timedelta(seconds=31)
    alive = JobRegistry(tmp_path, clock=clock, alive=lambda pid: True)
    job = alive.get(job_id)
    assert job is not None
    assert (job["state"], job["health"]) == ("running", "unverifiable")
    gone = JobRegistry(tmp_path, clock=clock, alive=lambda pid: False)
    lost = gone.get(job_id)
    assert lost is not None
    assert lost["state"] == "lost"
    assert lost["error"]["code"] == "LOST"
    # Settled once: the row now says lost to every reader.
    assert alive.get(job_id)["state"] == "lost"  # type: ignore[index]


def test_a_fresh_heartbeat_keeps_the_job_running(tmp_path: Path) -> None:
    clock = Clock()
    owner = JobRegistry(tmp_path, clock=clock)
    job_id = _open(owner)
    owner.start(job_id, Token())
    clock.now += timedelta(seconds=25)
    owner.beat()
    clock.now += timedelta(seconds=25)
    job = JobRegistry(tmp_path, clock=clock, alive=lambda pid: False).get(job_id)
    assert job is not None
    assert (job["state"], job["health"]) == ("running", "ok")


def test_a_cancel_from_another_process_reaches_the_owner(tmp_path: Path) -> None:
    owner = JobRegistry(tmp_path)
    token = Token()
    job_id = _open(owner)
    owner.start(job_id, token)
    other = JobRegistry(tmp_path)
    assert other.request_cancel(job_id) == {
        "job_id": job_id,
        "cancel_requested": True,
        "state": "running",
    }
    assert not token.cancelled
    assert owner.beat() == [job_id]
    assert token.cancelled


def test_a_cancel_in_the_owner_stops_it_at_once(tmp_path: Path) -> None:
    owner = JobRegistry(tmp_path)
    token = Token()
    job_id = _open(owner)
    owner.start(job_id, token)
    owner.request_cancel(job_id)
    assert token.cancelled
    owner.finish(job_id, CANCELLED)
    assert owner.request_cancel(job_id)["cancel_requested"] is False
    with pytest.raises(ConfigError, match="not found"):
        owner.request_cancel("jb_000000000000")


def test_jobs_placed_on_a_revoked_worker_are_cancelled(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as conn:
        conn.execute("UPDATE jobs SET worker_id = 'n_0123456789abcdef', state = 'placed'")
    assert registry.cancel_placed("n_0123456789abcdef") == 1
    job = registry.get(job_id)
    assert job is not None
    assert (job["state"], job["error"]["code"]) == ("cancelled", "WORKER_REVOKED")


def test_list_filters_and_prune_keeps_the_newest(tmp_path: Path) -> None:
    clock = Clock()
    registry = JobRegistry(tmp_path, clock=clock)
    ids = []
    for n in range(5):
        clock.now += timedelta(seconds=1)
        job_id = _open(registry, command="optimize" if n % 2 else "backtest")
        registry.start(job_id)
        registry.finish(job_id, OK)
        registry.event_path(job_id).parent.mkdir(exist_ok=True)
        registry.event_path(job_id).write_text("")
        ids.append(job_id)
    assert [j["id"] for j in registry.list_jobs()] == ids[::-1]
    assert [j["id"] for j in registry.list_jobs(command="optimize")] == [ids[3], ids[1]]
    assert registry.list_jobs(state="failed") == []
    assert len(registry.list_jobs(limit=2)) == 2
    with pytest.raises(ConfigError, match="--state"):
        registry.list_jobs(state="nope")
    assert registry.prune(keep=2) == 3
    assert [j["id"] for j in registry.list_jobs()] == ids[:2:-1]
    assert not registry.event_path(ids[0]).exists()


def test_only_a_retryable_job_keeps_its_standard_input(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    secret = _open(
        registry, command="connectors add", argv=["connectors", "add", "--fields-file", "-"],
        stdin='{"api_secret": "secret-key"}', kind="call",
    )  # fmt: skip
    kept = _open(registry, stdin="spec text")
    assert registry.get(secret)["_stdin"] is None  # type: ignore[index]
    assert registry.get(kept)["_stdin"] == "spec text"  # type: ignore[index]
    raw = (tmp_path / "jobs.sqlite3").read_bytes()
    for wal in tmp_path.glob("jobs.sqlite3-*"):
        raw += wal.read_bytes()
    assert b"secret-key" not in raw


def test_a_large_envelope_or_stdin_is_not_kept(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry, stdin="x" * (2 << 20))
    registry.start(job_id)
    registry.finish(job_id, {**OK, "data": {"blob": "y" * (2 << 20)}})
    job = registry.get(job_id)
    assert job is not None
    assert job["result_kept"] is False
    assert job["_stdin"] is None


def test_ids_are_checked() -> None:
    assert check_job_id("jb_0123456789ab") == "jb_0123456789ab"
    with pytest.raises(ConfigError):
        check_job_id("j_01234567")
    assert check_request_id("web:1734512345-1") == "web:1734512345-1"
    for bad in ("short", "has space in it", "x" * 129):
        with pytest.raises(ConfigError):
            check_request_id(bad)


# -- event files and attach ----------------------------------------------------------------------


def test_events_are_numbered_and_the_final_one_is_always_kept(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry, durable=True)
    events = EventFile(registry.event_path(job_id), dumps, max_events=3)
    registry.start(job_id)
    numbered = [events.append({"event": "progress", "n": n}) for n in range(6)]
    assert [e["seq"] for e in numbered] == [1, 2, 3, 4, 5, 6]
    events.append({"event": "result", **OK})
    events.close()
    registry.finish(job_id, OK, events=events.seq)
    lines = [json.loads(x) for x in registry.event_path(job_id).read_text().splitlines()]
    assert [e["seq"] for e in lines] == [1, 2, 3, 7]
    replay = list(follow(registry, job_id, 0))
    assert replay[0] == {
        "event": "attached",
        "job_id": job_id,
        "command": "backtest",
        "running": False,
    }
    assert replay[1:4] == lines[:3]
    assert replay[4] == {"event": "gap", "from": 4, "to": 6}
    assert replay[5]["event"] == "result" and replay[5]["seq"] == 7
    after = list(follow(registry, job_id, 2))
    assert [e.get("seq") for e in after[1:]] == [3, None, 7]


def test_follow_ends_a_job_without_events_with_its_envelope(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    registry.start(job_id)
    registry.finish(job_id, OK)
    assert list(follow(registry, job_id))[-1] == {"event": "result", **OK}
    assert wait(registry, job_id) == OK


def test_follow_of_a_lost_job_ends_with_lost(tmp_path: Path) -> None:
    clock = Clock()
    registry = JobRegistry(tmp_path, clock=clock, alive=lambda pid: False)
    job_id = _open(registry)
    registry.start(job_id)
    clock.now += timedelta(minutes=5)
    end = list(follow(registry, job_id))[-1]
    assert end["event"] == "error"
    assert end["error"]["code"] == "LOST"


def test_follow_waits_for_a_running_job_and_stops_when_the_reader_goes(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry, durable=True)
    events = EventFile(registry.event_path(job_id), dumps)
    registry.start(job_id, Token())
    events.append({"event": "start", "command": "backtest"})
    reads = iter([False, True])
    seen = list(follow(registry, job_id, gone=lambda: next(reads), poll=0.01))
    assert [e["event"] for e in seen] == ["attached", "start"]
    assert seen[0]["running"] is True
    assert wait(registry, job_id, gone=lambda: True) is None
    events.close()


def test_progress_is_written_with_the_heartbeat_and_ends_at_100(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    registry.start(job_id, Token())
    registry.note_progress(job_id, 37.5)
    registry.note_progress(job_id, "not a number")
    assert registry.get(job_id)["progress"] == 0  # type: ignore[index]
    registry.beat()
    assert registry.get(job_id)["progress"] == 37.5  # type: ignore[index]
    registry.finish(job_id, OK)
    assert registry.get(job_id)["progress"] == 100  # type: ignore[index]
