"""``pbt bots schedules run``, ``runs``, ``run-due`` and ``daemon`` (Spec 32 sections 10.10 and
10.12).

Every run goes through the real run executor and a fake ``claude`` harness, so the tests cover the
child ``pbt chat send`` process, the schedule-owned session, the recorded run lines and the exit
codes of section 10.10. The scheduler drills use the ``--now`` clock of section 10.12.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness
from tests.cli.test_worker import signal_another_thread, wait_until
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli import runner
from vector_trading.cli.main import app, root_command
from vector_trading.services.bots._lock import FileLock, bots_lock
from vector_trading.services.bots.errors import BotBusy
from vector_trading.services.bots.paths import (
    bots_root,
    lock_path,
    runs_file,
    schedule_file,
    scheduler_file,
)
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE = "2026-11-22T16:00:00Z"
NOW = "2026-11-22T16:00:10Z"

FAKE_CLAUDE = '''#!@PYTHON@
"""Fake ``claude`` harness: records the turn environment and answers (or fails on FAIL)."""

import json
import os
import pathlib
import sys
import time

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake claude)")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    index = args.index("-p")
    if index + 1 < len(args):
        prompt = args[index + 1]

record = {
    "prompt": prompt,
    "argv": list(args),
    "env": {
        name: os.environ.get(name)
        for name in ("VT_HOME", "VT_BOT_ID", "VT_BOT_ORIGIN", "VT_BOT_DIR")
    },
}
record_path = pathlib.Path(@RECORD@)
record_path.write_text(json.dumps(record), encoding="utf-8")

if "BLOCK" in prompt:
    record_path.with_suffix(".started").write_text("started", encoding="utf-8")
    go = record_path.with_suffix(".go")
    for _ in range(400):
        if go.exists():
            break
        time.sleep(0.05)

if "FAIL" in prompt:
    sys.stderr.write("the fake harness exploded\\n")
    raise SystemExit(1)

print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-1"}), flush=True)
print(
    json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "done",
            "session_id": "conv-1",
        }
    ),
    flush=True,
)
'''


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run children with the repository importable and without a bot scope of the test runner."""
    existing = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv(
        "PYTHONPATH", os.pathsep.join([str(REPO_ROOT), *([existing] if existing else [])])
    )
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.delenv("VT_BOT_ORIGIN", raising=False)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)


def ok(out: Out) -> dict[str, Any]:
    """The ``data`` of a successful ``--json`` envelope."""
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


def error(out: Out) -> dict[str, Any]:
    """The ``error`` object of a failed ``--json`` envelope."""
    assert out.code == 1, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is False
    assert envelope["schema"] == "vt.error.v1"
    return envelope["error"]


def _write_fake_claude(tmp_path: Path) -> tuple[Path, Path]:
    """Write the fake ``claude`` executable and return it with its record file."""
    record = tmp_path / "claude_record.json"
    script = tmp_path / "fake_claude.py"
    script.write_text(
        FAKE_CLAUDE.replace("@PYTHON@", sys.executable).replace(
            "@RECORD@", json.dumps(str(record))
        ),
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script, record


def _setup(pbt: Callable[..., Out], tmp_path: Path, bot_id: str = "analyst") -> tuple[Path, Path]:
    """Configure the fake harness and create one bot; return the harness record and the bot."""
    script, record = _write_fake_claude(tmp_path)
    seed_harness(tmp_path, "claude", script)
    ok(pbt("bots", "create", bot_id, "--harness", "claude", "--json"))
    return script, record


def _add(
    pbt: Callable[..., Out],
    schedule_id: str,
    *options: str,
    bot_id: str = "analyst",
    prompt: str = "Write the report.",
) -> dict[str, Any]:
    """Add one schedule whose prompt comes from standard input."""
    return ok(
        pbt(
            "bots",
            "schedules",
            "add",
            bot_id,
            schedule_id,
            "-",
            *options,
            "--json",
            input=prompt,
        )
    )


def _state(home: Path, schedule_id: str, *, bot_id: str = "analyst", **fields: Any) -> None:
    """Change the stored state of one schedule, as a previous tick would have."""
    path = schedule_file(bots_root(home), bot_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    for schedule in payload["schedules"]:
        if schedule["id"] == schedule_id:
            schedule["state"].update(fields)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _lines(home: Path, *, bot_id: str = "analyst") -> list[dict[str, Any]]:
    """The raw run lines of one bot."""
    path = runs_file(bots_root(home), bot_id)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# -- run now --------------------------------------------------------------------------------------


def test_run_executes_a_schedule_and_records_the_run(
    pbt: Callable[..., Out], home: Path, tmp_path: Path
) -> None:
    """``run`` starts a real ``chat send --schedule`` turn, in the schedule origin."""
    _, record = _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h")

    data = ok(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))

    assert data["bot_id"] == "analyst"
    assert data["schedule_id"] == "daily"
    assert data["trigger"] == "manual"
    assert data["actor"] == "user"
    assert data["due_at"] is None
    assert data["status"] == "ok"
    assert data["reason"] is None
    assert data["late_seconds"] == 0 and data["missed_count"] == 0
    assert data["error"] is None
    assert data["run_id"] == f"daily.{data['started_at'].replace('-', '').replace(':', '')}"
    assert data["session_id"].startswith("s_")
    assert data["message_id"].startswith("m_")
    assert data["duration_ms"] >= 0

    lines = _lines(home)
    assert [line["status"] for line in lines] == ["running", "ok"]
    assert {line["run_id"] for line in lines} == {data["run_id"]}
    assert lines[-1]["session_id"] == data["session_id"]

    session = ChatStore(get_db_path(home)).get_session(data["session_id"])
    assert session is not None
    assert session.bot_id == "analyst"
    assert session.schedule_id == "daily"

    seen = json.loads(record.read_text(encoding="utf-8"))
    assert seen["prompt"] == "Write the report."
    assert seen["env"]["VT_BOT_ORIGIN"] == "schedule"
    assert seen["env"]["VT_BOT_ID"] == "analyst"
    assert seen["env"]["VT_HOME"] == str(home.resolve())


def test_run_text_form(pbt: Callable[..., Out], tmp_path: Path) -> None:
    """The text form names the run, the session and nothing else when the run is ok."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h")

    out = pbt("bots", "schedules", "run", "analyst", "daily")
    assert out.code == 0, out.stderr
    assert out.stdout.startswith("Run daily.")
    assert ": ok" in out.stdout
    assert "Session: s_" in out.stdout
    assert "Error [" not in out.stdout


def test_run_ndjson_events(pbt: Callable[..., Out], tmp_path: Path) -> None:
    """``--ndjson`` prints the started run, the finished run and the result envelope."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h")

    out = pbt("bots", "schedules", "run", "analyst", "daily", "--ndjson")
    assert out.code == 0, out.stderr
    events = out.lines()
    assert events[0] == {"event": "start", "command": "bots schedules run"}

    runs = [event["run"] for event in events if event["event"] == "run"]
    assert [run["status"] for run in runs] == ["running"]
    assert runs[0]["finished_at"] is None

    assert events[-1]["event"] == "result"
    assert events[-1]["ok"] is True
    assert events[-1]["schema"] == "vt.bots.schedules.run.v1"
    assert events[-1]["data"]["status"] == "ok"
    assert events[-1]["data"]["run_id"] == runs[0]["run_id"]


def test_run_exit_code_one_when_the_run_fails(pbt: Callable[..., Out], tmp_path: Path) -> None:
    """A failed run keeps ``ok: true`` in the envelope but exits 1 (section 10.10)."""
    _setup(pbt, tmp_path)
    _add(pbt, "broken", "--every", "1h", prompt="FAIL please")

    out = pbt("bots", "schedules", "run", "analyst", "broken", "--json")
    assert out.code == 1, out.stderr
    envelope = out.json()
    assert envelope["ok"] is True
    data = envelope["data"]
    assert data["status"] == "failed"
    assert data["error"]["code"] == "CONFIG_ERROR"
    assert data["session_id"].startswith("s_")

    out = pbt("bots", "schedules", "run", "analyst", "broken")
    assert out.code == 1
    assert ": failed" in out.stdout
    assert "Error [CONFIG_ERROR]" in out.stdout


def test_run_works_for_a_paused_schedule(pbt: Callable[..., Out], tmp_path: Path) -> None:
    """Run now ignores the enabled flag and the kill switch (Spec 32 section 8.5)."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h", "--paused")
    ok(pbt("bots", "schedules", "pause", "--all", "--json"))

    data = ok(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))
    assert data["status"] == "ok"


def test_run_errors_before_the_run(pbt: Callable[..., Out], home: Path, tmp_path: Path) -> None:
    """Unknown schedule, disabled bot, overlap and capacity refuse before any run line."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h")

    unknown = error(pbt("bots", "schedules", "run", "analyst", "nope", "--json"))
    assert unknown["code"] == "SCHEDULE_NOT_FOUND"
    assert unknown["message"] == "schedule 'nope' of bot 'analyst' not found"

    ok(pbt("bots", "disable", "analyst", "--json"))
    disabled = error(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))
    assert disabled["code"] == "BOT_FORBIDDEN"
    assert disabled["details"]["reason"] == "disabled"
    assert disabled["message"] == (
        "bot 'analyst' is disabled; enable it with: vth bots enable analyst"
    )
    ok(pbt("bots", "enable", "analyst", "--json"))

    root = bots_root(home)
    bot_lock = FileLock(lock_path(root, "run-analyst"))
    assert bot_lock.try_acquire()
    try:
        overlap = error(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))
    finally:
        bot_lock.release()
    assert overlap["code"] == "SCHEDULE_BUSY"
    assert overlap["details"]["reason"] == "overlap"
    assert overlap["message"] == "bot 'analyst' is already running a scheduled turn"

    slots = [FileLock(lock_path(root, f"slot-{index}")) for index in range(2)]
    assert all(lock.try_acquire() for lock in slots)
    try:
        capacity = error(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))
    finally:
        for lock in slots:
            lock.release()
    assert capacity["code"] == "SCHEDULE_BUSY"
    assert capacity["details"]["reason"] == "capacity"
    assert capacity["message"] == "2 scheduled turns are already running; try again later"

    assert _lines(home) == []


# -- the command-level re-check (Spec 32 section 5.8) ---------------------------------------------


def _organization(pbt: Callable[..., Out]) -> None:
    """Departments ``research`` (headed by ``lead``) and ``ops`` on the test home."""
    ok(pbt("departments", "create", "research", "--json"))
    ok(pbt("departments", "create", "ops", "--json"))
    ok(pbt("bots", "create", "lead", "--harness", "claude", "--json"))
    ok(pbt("bots", "move", "lead", "--department", "research", "--json"))
    ok(pbt("departments", "edit", "research", "--head", "lead", "--json"))


def test_run_rechecks_a_head_target_before_claiming(
    pbt: Callable[..., Out], home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A head whose target left its department after the guard is refused before the claim."""
    _setup(pbt, tmp_path)
    _organization(pbt)
    ok(pbt("bots", "move", "analyst", "--department", "research", "--json"))
    _add(pbt, "daily", "--every", "1h")
    ok(pbt("bots", "move", "analyst", "--department", "ops", "--json"))
    # The guard is bypassed by the in-process call; the department changed after it would have run.
    monkeypatch.setenv("VT_BOT_ID", "lead")

    refused = error(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))

    assert refused["code"] == "BOT_FORBIDDEN"
    assert refused["details"]["reason"] == "department"
    assert refused["message"] == "'bots schedules run' is not allowed for bot 'lead' (department)"
    assert not runs_file(bots_root(home), "analyst").exists()
    assert not lock_path(bots_root(home), "run-analyst").exists()
    assert not lock_path(bots_root(home), "slot-0").exists()
    assert ChatStore(get_db_path(home)).list_sessions(bot_id="analyst") == []


def test_run_by_a_worker_of_its_own_schedule(
    pbt: Callable[..., Out], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker still runs its own schedule, recorded with the bot actor."""
    _setup(pbt, tmp_path)
    ok(pbt("bots", "create", "worker", "--harness", "claude", "--json"))
    _add(pbt, "daily", "--every", "1h", bot_id="worker")
    monkeypatch.setenv("VT_BOT_ID", "worker")

    data = ok(pbt("bots", "schedules", "run", "worker", "daily", "--json"))

    assert data["status"] == "ok"
    assert data["actor"] == "bot:worker"
    assert data["session_id"].startswith("s_")


def test_run_by_a_worker_of_another_bot_is_refused(
    pbt: Callable[..., Out], home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker may not start a run of another bot's schedule."""
    _setup(pbt, tmp_path)
    ok(pbt("bots", "create", "worker", "--harness", "claude", "--json"))
    _add(pbt, "daily", "--every", "1h")
    monkeypatch.setenv("VT_BOT_ID", "worker")

    refused = error(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))

    assert refused["code"] == "BOT_FORBIDDEN"
    assert refused["details"]["reason"] == "bound"
    assert refused["message"] == "'bots schedules run' is not allowed for bot 'worker' (bound)"
    assert not runs_file(bots_root(home), "analyst").exists()
    assert not lock_path(bots_root(home), "run-analyst").exists()
    assert ChatStore(get_db_path(home)).list_sessions(bot_id="analyst") == []


def test_run_by_the_user_is_unchanged(pbt: Callable[..., Out], tmp_path: Path) -> None:
    """Without ``VT_BOT_ID`` the re-check returns and the run behaves as before."""
    _setup(pbt, tmp_path)
    _organization(pbt)
    ok(pbt("bots", "move", "analyst", "--department", "research", "--json"))
    _add(pbt, "daily", "--every", "1h")

    data = ok(pbt("bots", "schedules", "run", "analyst", "daily", "--json"))

    assert data["status"] == "ok"
    assert data["actor"] == "user"
    assert data["session_id"].startswith("s_")


def test_run_releases_bots_lock_during_the_turn(
    pbt: Callable[..., Out], home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``bots_lock`` is free while the fake harness runs the turn."""
    _, record = _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h", prompt="BLOCK report.")
    started_marker = record.with_suffix(".started")
    go = record.with_suffix(".go")
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    shared = runner.Shared(settings, None, None, extra={})
    outcome: dict[str, Any] = {}

    def command() -> None:
        outcome["envelope"] = runner.run_in_process(
            root_command(),
            ["bots", "schedules", "run", "analyst", "daily", "--json"],
            shared=shared,
        )

    thread = threading.Thread(target=command, name="vt-schedule-run")
    thread.start()
    acquired = False
    try:
        deadline = time.monotonic() + 20.0
        while not started_marker.exists() and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert started_marker.exists(), "the fake harness never started"
        try:
            with bots_lock(bots_root(home), timeout=2.0):
                acquired = True
        except BotBusy:
            acquired = False
    finally:
        go.write_text("go", encoding="utf-8")
        thread.join(timeout=30.0)

    assert not thread.is_alive()
    assert acquired, "bots_lock was held while the harness ran"
    envelope = outcome["envelope"]
    assert envelope["ok"] is True, envelope
    assert envelope["data"]["status"] == "ok"


# -- runs -----------------------------------------------------------------------------------------


def _fake_run(
    run_id: str, schedule_id: str, started_at: str, status: str, **overrides: Any
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "schema": "vt.schedules.run.v1",
        "run_id": run_id,
        "bot_id": "analyst",
        "schedule_id": schedule_id,
        "trigger": "schedule",
        "actor": "scheduler",
        "due_at": started_at,
        "started_at": started_at,
        "finished_at": started_at,
        "status": status,
        "reason": None,
        "late_seconds": 0,
        "missed_count": 0,
        "session_id": None,
        "message_id": None,
        "error": None,
        "duration_ms": 0,
    }
    record.update(overrides)
    return record


def test_runs_orders_filters_and_renders(
    pbt: Callable[..., Out], home: Path, tmp_path: Path
) -> None:
    """``runs`` is newest first and honours the schedule, status and limit filters."""
    _setup(pbt, tmp_path)
    path = runs_file(bots_root(home), "analyst")
    path.parent.mkdir(parents=True, exist_ok=True)
    records = [
        _fake_run(
            "daily.20261122T010000Z",
            "daily",
            "2026-11-22T01:00:00Z",
            "ok",
            session_id="s_1",
            duration_ms=7_000,
        ),
        _fake_run(
            "scan.20261122T020000Z",
            "scan",
            "2026-11-22T02:00:00Z",
            "failed",
            error={"code": "CONFIG_ERROR", "message": "no harness"},
        ),
        _fake_run(
            "daily.20261122T030000Z",
            "daily",
            "2026-11-22T03:00:00Z",
            "skipped",
            reason="missed",
        ),
    ]
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")

    data = ok(pbt("bots", "schedules", "runs", "analyst", "--json"))
    assert data["bot_id"] == "analyst" and data["schedule_id"] is None
    assert data["total"] == 3
    assert [item["run_id"] for item in data["items"]] == [
        "daily.20261122T030000Z",
        "scan.20261122T020000Z",
        "daily.20261122T010000Z",
    ]
    assert [item["status"] for item in data["items"]] == ["skipped", "failed", "ok"]

    filtered = ok(pbt("bots", "schedules", "runs", "analyst", "daily", "--json"))
    assert filtered["schedule_id"] == "daily"
    assert [item["run_id"] for item in filtered["items"]] == [
        "daily.20261122T030000Z",
        "daily.20261122T010000Z",
    ]
    assert filtered["total"] == 2

    limited = ok(pbt("bots", "schedules", "runs", "analyst", "--limit", "2", "--json"))
    assert [item["run_id"] for item in limited["items"]] == [
        "daily.20261122T030000Z",
        "scan.20261122T020000Z",
    ]

    failed = ok(pbt("bots", "schedules", "runs", "analyst", "--status", "failed", "--json"))
    assert [item["run_id"] for item in failed["items"]] == ["scan.20261122T020000Z"]

    text = pbt("bots", "schedules", "runs", "analyst")
    assert text.code == 0
    for header in ("Run", "Status", "Started (UTC)", "Duration", "Session", "Error"):
        assert header in text.stdout
    assert "CONFIG_ERROR: no harness" in text.stdout
    assert "2 min" not in text.stdout  # 7 s is rendered as seconds

    bad_status = error(pbt("bots", "schedules", "runs", "analyst", "--status", "nope", "--json"))
    assert bad_status["code"] == "SCHEDULE_INVALID"
    assert bad_status["details"]["reason"] == "status"
    bad_limit = error(pbt("bots", "schedules", "runs", "analyst", "--limit", "0", "--json"))
    assert bad_limit["code"] == "SCHEDULE_INVALID"
    assert bad_limit["details"]["reason"] == "limit"

    empty = ok(pbt("bots", "schedules", "runs", "scout", "--json"))
    assert empty["items"] == [] and empty["total"] == 0


# -- run-due --------------------------------------------------------------------------------------


def test_run_due_fires_one_due_schedule(
    pbt: Callable[..., Out], home: Path, tmp_path: Path
) -> None:
    """A due schedule runs at the fixed ``--now`` time and its next run moves forward."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h")
    _state(home, "daily", next_run_at=BASE)

    data = ok(pbt("bots", "schedules", "run-due", "--now", NOW, "--json"))

    assert data["status"] == "done"
    assert data["now"] == NOW
    assert data["skipped"] == []
    assert data["waiting"] == 0 and data["repaired"] == 0
    assert len(data["started"]) == 1
    run = data["started"][0]
    assert run["status"] == "ok"
    assert run["trigger"] == "schedule"
    assert run["actor"] == "scheduler"
    assert run["due_at"] == BASE
    assert run["late_seconds"] == 10
    assert run["session_id"].startswith("s_")

    payload = json.loads(schedule_file(bots_root(home), "analyst").read_text(encoding="utf-8"))
    state = payload["schedules"][0]["state"]
    assert state["next_run_at"] is not None
    assert state["next_run_at"] > NOW
    assert state["last_status"] == "ok"
    assert state["last_run_id"] == run["run_id"]

    text = pbt("bots", "schedules", "run-due", "--now", NOW)
    assert text.code == 0
    assert "Started 0 run(s), skipped 0" in text.stdout


def test_run_due_skips_a_missed_fire(pbt: Callable[..., Out], home: Path, tmp_path: Path) -> None:
    """A fire outside the grace and the catch-up window is one ``skipped`` line."""
    _setup(pbt, tmp_path)
    _add(pbt, "stale", "--every", "1h", "--misfire", "skip")
    _state(home, "stale", next_run_at="2026-11-22T01:00:00Z")

    data = ok(pbt("bots", "schedules", "run-due", "--now", NOW, "--json"))

    assert data["status"] == "done"
    assert data["started"] == []
    assert len(data["skipped"]) == 1
    skipped = data["skipped"][0]
    assert skipped["status"] == "skipped"
    assert skipped["reason"] == "missed"
    assert skipped["actor"] == "scheduler"
    assert skipped["trigger"] == "schedule"
    assert skipped["duration_ms"] == 0
    assert skipped["missed_count"] >= 0

    records = _lines(home)
    assert [record["status"] for record in records] == ["skipped"]


def test_run_due_busy_paused_and_idle(pbt: Callable[..., Out], home: Path, tmp_path: Path) -> None:
    """Busy, paused and idle homes all exit 0 with their own status and text."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "1h")

    ok(pbt("bots", "schedules", "pause", "--all", "--json"))
    paused = ok(pbt("bots", "schedules", "run-due", "--now", NOW, "--json"))
    assert paused["status"] == "paused" and paused["started"] == []
    paused_text = pbt("bots", "schedules", "run-due", "--now", NOW)
    assert paused_text.code == 0
    assert paused_text.stdout.strip() == "All schedules are paused"
    ok(pbt("bots", "schedules", "resume", "--all", "--json"))

    root = bots_root(home)
    lock = FileLock(lock_path(root, "scheduler"))
    assert lock.try_acquire()
    try:
        busy = ok(pbt("bots", "schedules", "run-due", "--now", NOW, "--json"))
        assert busy["status"] == "busy"
        assert busy["started"] == [] and busy["skipped"] == []
        busy_text = pbt("bots", "schedules", "run-due", "--now", NOW)
        assert busy_text.code == 0
        assert busy_text.stdout.strip() == "Another scheduler runs for this home"
    finally:
        lock.release()

    empty = tmp_path / "empty-home"
    empty.mkdir()
    idle = CliRunner().invoke(
        app, ["bots", "schedules", "run-due", "--now", NOW, "--home", str(empty), "--json"]
    )
    assert idle.exit_code == 0, idle.stderr
    payload = json.loads(idle.stdout)
    assert payload["data"]["status"] == "idle"


def test_run_due_refuses_a_bad_now(pbt: Callable[..., Out]) -> None:
    """``--now`` is an absolute UTC time in the shape of section 10.2."""
    for text in ("2026-11-22 16:00:00", "2026-11-22T16:00:00", "yesterday"):
        out = pbt("bots", "schedules", "run-due", "--now", text, "--json")
        error_data = error(out)
        assert error_data["code"] == "SCHEDULE_INVALID"
        assert error_data["details"]["reason"] == "time"


# -- daemon and the command registry --------------------------------------------------------------


def test_daemon_refuses_when_another_scheduler_holds_the_lock(
    pbt: Callable[..., Out], home: Path
) -> None:
    """A held scheduler lock is ``SCHEDULE_BUSY`` reason ``scheduler`` with the holder named."""
    root = bots_root(home)
    lock = FileLock(lock_path(root, "scheduler"))
    assert lock.try_acquire()
    scheduler_file(root).parent.mkdir(parents=True, exist_ok=True)
    scheduler_file(root).write_text(
        json.dumps(
            {
                "schema": "vt.scheduler.v1",
                "pid": 4242,
                "host": "serve",
                "started_at": "2026-11-22T05:00:00Z",
                "heartbeat_at": "2026-11-22T05:00:00Z",
                "version": "0.4.0",
            }
        ),
        encoding="utf-8",
    )
    try:
        out = pbt("bots", "schedules", "daemon", "--json")
    finally:
        lock.release()

    error_data = error(out)
    assert error_data["code"] == "SCHEDULE_BUSY"
    assert error_data["details"]["reason"] == "scheduler"
    assert error_data["message"] == "another scheduler runs for this home (pid 4242, serve)"


@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT"])
def test_a_signal_that_another_thread_gets_stops_the_daemon(
    pbt: Callable[..., Out], home: Path, tmp_path: Path, name: str
) -> None:
    """A finished run leaves its thread behind. Python runs the handler only when the main thread
    wakes up, and that one waits up to 30 seconds for the next tick."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "2h")
    _state(home, "daily", next_run_at=_stamp(-timedelta(seconds=1)))
    command = ["bots", "schedules", "daemon", "--json", "--home", str(home)]
    with (tmp_path / "daemon.out").open("w") as out, (tmp_path / "daemon.err").open("w") as err:
        daemon = subprocess.Popen(
            [sys.executable, "-m", "vector_trading.cli.main", *command], stdout=out, stderr=err
        )
        try:
            assert wait_until(lambda: any(line["status"] == "ok" for line in _lines(home)), 60)
            signal_another_thread(daemon.pid, getattr(signal, name))
            assert daemon.wait(5) == 0
        finally:
            if daemon.poll() is None:
                daemon.kill()
            daemon.wait(10)
    data = json.loads((tmp_path / "daemon.out").read_text())["data"]
    assert data["stopped"] is True
    assert 1 <= data["ticks"] <= 4  # the short waits do not make more ticks: one in 30 seconds
    assert not scheduler_file(bots_root(home)).exists()


def test_the_new_commands_are_classified_for_the_gateway() -> None:
    """``run`` streams and is a gateway command; ``run-due`` and ``daemon`` are not."""
    assert runner.REGISTRY["bots schedules run"].stream is True
    assert runner.REGISTRY["bots schedules run"].gateway is True
    assert runner.REGISTRY["bots schedules runs"].stream is False
    assert runner.REGISTRY["bots schedules runs"].gateway is True
    assert runner.REGISTRY["bots schedules board"].stream is False
    assert runner.REGISTRY["bots schedules board"].gateway is True
    assert runner.REGISTRY["bots schedules run-due"].gateway is False
    assert runner.REGISTRY["bots schedules daemon"].gateway is False


# -- board ----------------------------------------------------------------------------------------


def _stamp(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def _board_runs(home: Path, pbt: Callable[..., Out], tmp_path: Path) -> list[str]:
    """One bot with a schedule, and a run of it, of a deleted schedule and an old one."""
    _setup(pbt, tmp_path)
    _add(pbt, "daily", "--every", "2h", "--name", "Daily report")
    stamps = [_stamp(-timedelta(hours=1)), _stamp(-timedelta(hours=2)), _stamp(-timedelta(days=2))]
    records = [
        _fake_run("daily.20261122T010000Z", "daily", stamps[0], "ok", session_id="s_1"),
        _fake_run("gone.20261122T020000Z", "gone", stamps[1], "failed"),
        _fake_run("daily.20261120T010000Z", "daily", stamps[2], "ok"),
    ]
    path = runs_file(bots_root(home), "analyst")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return stamps


def test_board_json(pbt: Callable[..., Out], home: Path, tmp_path: Path) -> None:
    _board_runs(home, pbt, tmp_path)

    out = pbt("bots", "schedules", "board", "--json")

    data = ok(out)
    assert out.json()["schema"] == "vt.bots.schedules.board.v1"
    assert data["range"] == "24h" and data["more"] is False
    assert data["from"] < data["now"] < data["to"]
    assert [item["id"] for item in data["schedules"]] == ["daily"]
    assert [(run["schedule_id"], run["schedule_name"]) for run in data["runs"]] == [
        ("daily", "Daily report"),
        ("gone", "gone"),
    ]
    assert {run["bot_name"] for run in data["runs"]} == {"Analyst"}
    assert {item["schedule_id"] for item in data["upcoming"]} == {"daily"}

    week = ok(pbt("bots", "schedules", "board", "--range", "7d", "--status", "ok", "--json"))
    assert [run["status"] for run in week["runs"]] == ["ok", "ok"]
    assert ok(pbt("bots", "schedules", "board", "--bot", "father", "--json"))["schedules"] == []


def test_board_text(pbt: Callable[..., Out], home: Path, tmp_path: Path) -> None:
    _board_runs(home, pbt, tmp_path)

    out = pbt("bots", "schedules", "board")

    assert out.code == 0, out.stderr
    lines = out.stdout.splitlines()
    for header in ("Started (UTC)", "Bot", "Schedule", "Status", "Duration", "Session"):
        assert header in lines[0]
    assert "analyst  daily" in lines[1] and "s_1" in lines[1]
    after = lines[lines.index("Next:") + 1]
    assert re.match(r"\A\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC  analyst  daily\Z", after)


def test_board_errors(pbt: Callable[..., Out]) -> None:
    assert error(pbt("bots", "schedules", "board", "--range", "1y", "--json"))["details"] == {
        "reason": "range"
    }
    assert error(pbt("bots", "schedules", "board", "--status", "x", "--json"))["details"] == {
        "reason": "status"
    }
    assert error(pbt("bots", "schedules", "board", "--bot", "ghost", "--json"))["code"] == (
        "BOT_NOT_FOUND"
    )
