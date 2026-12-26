"""The scheduler across processes and its stop path (Spec 32 sections 8.2, 8.4 and 8.9).

Two independent Python processes call :func:`run_due` on one home at the same fixed instant: the
single-instance lock must let exactly one of them fire each due schedule while the other reports
``busy``. The second case starts :class:`SchedulerThread` and requires :meth:`SchedulerThread.stop`
to release the lock well within :data:`STOP_TIMEOUT_SECONDS`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots._lock import is_locked
from vector_trading.services.bots.paths import (
    bots_root,
    lock_path,
    scheduler_file,
)
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.scheduler import STOP_TIMEOUT_SECONDS, SchedulerThread, run_due
from vector_trading.services.bots.triggers import TriggerInput

NOW = "2026-11-22T05:30:00Z"
BASE = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)

_CHILD_SCRIPT = """
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.schedule_model import Claim, RunBusy
from vector_trading.services.bots.scheduler import run_due

FIXED = datetime.strptime(sys.argv[2], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
OUTPUT = Path(sys.argv[3])
RESULT = Path(sys.argv[4])
DELAY = float(sys.argv[5])
LOCKS = Path(sys.argv[6])


def append(record):
    with open(OUTPUT, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\\n")
        handle.flush()


def info(request, status):
    return {
        "run_id": request.schedule_id + ".20261122T053000Z",
        "bot_id": request.bot_id,
        "schedule_id": request.schedule_id,
        "status": status,
    }


class FakeExecutor:
    def repair(self):
        return 0

    def claim(self, bot_id, max_slots):
        bot_lock = FileLock(LOCKS / ("run-" + bot_id + ".lock"))
        if not bot_lock.try_acquire():
            raise RunBusy("overlap")
        slot_lock = FileLock(LOCKS / "slot-0.lock")
        if not slot_lock.try_acquire():
            bot_lock.release()
            raise RunBusy("capacity")
        return Claim(bot_lock=bot_lock, slot_lock=slot_lock)

    def start(self, request, claim):
        append({"kind": "running", "bot_id": request.bot_id,
                "schedule_id": request.schedule_id})
        return info(request, "running")

    def finish(self, request, claim, started):
        time.sleep(DELAY)
        append({"kind": "final", "bot_id": request.bot_id,
                "schedule_id": request.schedule_id, "status": "ok"})
        claim.bot_lock.release()
        claim.slot_lock.release()
        return info(request, "ok")

    def skip(self, request, reason):
        append({"kind": "skipped", "bot_id": request.bot_id,
                "schedule_id": request.schedule_id, "reason": reason})
        return info(request, "skipped")


result = run_due(Path(sys.argv[1]), lambda: FIXED, FakeExecutor())
RESULT.write_text(json.dumps(result), encoding="utf-8")
"""


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    repo = str(_repo_root())
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = repo if not existing else repo + os.pathsep + existing
    return env


def _make_bot(root: Path, bot_id: str) -> None:
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "vt.bot.v1",
        "id": bot_id,
        "name": bot_id.capitalize(),
        "description": "",
        "kind": "bot",
        "enabled": True,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }
    (directory / "bot.json").write_text(json.dumps(payload), encoding="utf-8")


def _seed(home: Path) -> ScheduleStore:
    _make_bot(bots_root(home), "analyst")
    store = ScheduleStore(home, lambda: BASE)
    store.add(
        "analyst",
        "daily",
        prompt="Write the report.",
        trigger=TriggerInput(every="30m"),
    )
    return store


def _start(home: Path, runner: Path, name: str, *, delay: float) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            sys.executable,
            "-c",
            _CHILD_SCRIPT,
            str(home),
            NOW,
            str(runner / "runs.jsonl"),
            str(runner / f"{name}.json"),
            str(delay),
            str(runner),
        ],
        env=_child_env(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _wait_for_running(path: Path, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if path.exists() and '"running"' in path.read_text(encoding="utf-8"):
            return
        if process.poll() is not None:
            stderr = process.stderr.read().decode("utf-8", "replace") if process.stderr else ""
            raise AssertionError(f"the first process exited early: {stderr}")
        time.sleep(0.02)
    raise AssertionError("the first process did not start a run in time")


def _finish(process: subprocess.Popen[bytes]) -> None:
    _stdout, stderr = process.communicate(timeout=30)
    if process.returncode != 0:
        raise AssertionError(
            f"the child failed with {process.returncode}: {stderr.decode('utf-8', 'replace')}"
        )


def test_two_processes_fire_each_due_schedule_once(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    store = _seed(home)
    runner = tmp_path / "runner"
    runner.mkdir()

    first = _start(home, runner, "first", delay=1.5)
    try:
        _wait_for_running(runner / "runs.jsonl", first)
        second = _start(home, runner, "second", delay=0.0)
        _finish(first)
        _finish(second)
    finally:
        if first.poll() is None:
            first.kill()
            first.wait(timeout=10)

    first_result = json.loads((runner / "first.json").read_text(encoding="utf-8"))
    lines = [
        json.loads(line)
        for line in (runner / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert first_result["status"] == "done"
    assert [item["status"] for item in first_result["started"]] == ["ok"]
    assert [item["kind"] for item in lines] == ["running", "final"]
    assert lines[0]["schedule_id"] == "daily"
    assert lines[1]["status"] == "ok"
    assert store.get("analyst", "daily")["state"]["next_run_at"] == "2026-11-22T06:00:00Z"
    assert not scheduler_file(bots_root(home)).exists()
    assert is_locked(lock_path(bots_root(home), "scheduler")) is False


def test_the_second_process_returns_busy(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _seed(home)
    runner = tmp_path / "runner"
    runner.mkdir()

    first = _start(home, runner, "first", delay=2.0)
    second_result: dict[str, Any] = {}
    try:
        _wait_for_running(runner / "runs.jsonl", first)
        second = _start(home, runner, "second", delay=0.0)
        _finish(second)
        second_result = json.loads((runner / "second.json").read_text(encoding="utf-8"))
        _finish(first)
    finally:
        if first.poll() is None:
            first.kill()
            first.wait(timeout=10)

    assert second_result == {
        "status": "busy",
        "now": NOW,
        "started": [],
        "skipped": [],
        "waiting": 0,
        "repaired": 0,
    }


_STOPPED_SCRIPT = """
import os
import sys
from datetime import datetime
from pathlib import Path

from vector_trading.services.bots import schedule_runner, scheduler

home, moment, stops_at = Path(sys.argv[1]), datetime.fromisoformat(sys.argv[2]), sys.argv[3]


def spawn(*_):
    raise AssertionError("a turn began")


class Pool(scheduler.ThreadPoolExecutor):
    def submit(self, *_):
        os._exit(9)


class Runner(schedule_runner.Runner):
    def start(self, request, claim):
        started = super().start(request, claim)
        if stops_at == "before":
            os._exit(9)
        return started


scheduler.ThreadPoolExecutor = Pool
scheduler.run_due(home, lambda: moment, Runner(home, lambda: moment, spawn=spawn))
"""


@pytest.mark.parametrize(
    ("stops_at", "turns", "next_run_at"),
    [("before", 1, "2026-11-22T05:30:00Z"), ("after", 0, "2026-11-22T06:00:00Z")],
)
def test_a_process_that_stops_beside_the_write_of_the_due_time_gives_no_second_turn(
    tmp_path: Path, stops_at: str, turns: int, next_run_at: str
) -> None:
    """Before it the due time is still there and starts once; after it the turn is lost, not doubled."""
    store = _seed(tmp_path)
    command = [sys.executable, "-c", _STOPPED_SCRIPT, str(tmp_path), NOW, stops_at]
    assert subprocess.run(command, env=_child_env(), check=False).returncode == 9
    assert store.get("analyst", "daily")["state"]["next_run_at"] == next_run_at

    begun: list[str] = []

    def spawn(*_: Any) -> Any:
        begun.append("a turn")
        raise OSError("no harness")

    for minutes in (30, 31, 32):
        moment = BASE + timedelta(minutes=minutes)
        run_due(tmp_path, lambda at=moment: at, Runner(tmp_path, lambda at=moment: at, spawn=spawn))
    assert len(begun) == turns
    codes = [run["error"]["code"] for run in store.runs("analyst")]
    assert codes == ["SCHEDULE_FAILED"] * turns + ["SCHEDULE_INTERRUPTED"]


class _IdleExecutor:
    """An executor that must not be called: the home has no schedules."""

    def repair(self) -> int:
        return 0

    def claim(self, bot_id: str, max_slots: int) -> Any:
        raise AssertionError("the idle home has no due schedule")

    def start(self, request: Any, claim: Any) -> dict[str, Any]:
        raise AssertionError("the idle home has no due schedule")

    def finish(self, request: Any, claim: Any, started: Any) -> dict[str, Any]:
        raise AssertionError("the idle home has no due schedule")

    def skip(self, request: Any, reason: str) -> dict[str, Any]:
        raise AssertionError("the idle home has no due schedule")


def test_the_scheduler_thread_stops_within_the_timeout(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _make_bot(bots_root(home), "analyst")
    thread = SchedulerThread(home, host="daemon", clock=lambda: BASE, executor=_IdleExecutor())
    thread.start()
    try:
        deadline = time.monotonic() + 10.0
        while not scheduler_file(bots_root(home)).exists():
            if time.monotonic() >= deadline:
                raise AssertionError("the scheduler thread did not take the lock in time")
            time.sleep(0.02)
        assert is_locked(lock_path(bots_root(home), "scheduler")) is True

        started = time.monotonic()
        thread.stop()
        elapsed = time.monotonic() - started
    finally:
        thread.stop()

    assert elapsed < STOP_TIMEOUT_SECONDS
    assert not scheduler_file(bots_root(home)).exists()
    assert is_locked(lock_path(bots_root(home), "scheduler")) is False
