"""The schedule runner (Spec 32 sections 8.5 to 8.7 and 13.4).

Every test injects a fake ``spawn``: the argv of a new session for every run (a schedule stored
with ``reuse`` included), the prompt on standard input only, the child environment, the session and message ids read from the NDJSON
events, the ``ok``, error, exit, timeout and cancel outcomes, ``repair``, the run id collision
suffix, the claim order and its release on failure, and the frozen-executable argv.
"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest

from vector_trading import _core
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.paths import lock_path, runs_file, schedule_file
from vector_trading.services.bots.schedule_model import RunBusy, RunRequest, merge_run_lines
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.store import ChatStore

NOW = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
STAMP = "2026-11-22T05:00:00Z"
DUE = "2026-11-23T02:00:00Z"


class Clock:
    """A fixed clock the test can move without touching the wall clock."""

    def __init__(self, value: datetime = NOW) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class StepClock(Clock):
    """A clock that jumps one minute forward on every call, for a fast timeout test."""

    def __call__(self) -> datetime:
        current = self.value
        self.value += timedelta(seconds=61)
        return current


def make_bot(root: Path, bot_id: str, *, enabled: bool = True) -> None:
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "vt.bot.v1",
        "id": bot_id,
        "name": bot_id.capitalize(),
        "description": "",
        "kind": "bot",
        "enabled": enabled,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    (directory / "bot.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    make_bot(tmp_path / "bots", "analyst")
    return tmp_path


def add_schedule(
    home: Path,
    *,
    schedule_id: str = "daily",
    harness: str | None = "claude",
    model: str | None = "sonnet",
    reasoning: str | None = "low",
    timeout_minutes: int = 1,
) -> None:
    ScheduleStore(home, Clock()).add(
        "analyst",
        schedule_id,
        prompt="Write the report.",
        trigger=TriggerInput(cron="0 9 * * 1-5", tz="UTC"),
        harness=harness,
        model=model,
        reasoning=reasoning,
        timeout_minutes=timeout_minutes,
    )


def request(
    home: Path,
    *,
    schedule_id: str = "daily",
    trigger: Literal["schedule", "manual"] = "schedule",
    actor: str = "scheduler",
) -> RunRequest:
    return RunRequest(
        home=home,
        bot_id="analyst",
        schedule_id=schedule_id,
        trigger=trigger,
        actor=actor,
        due_at=DUE,
        late_seconds=4,
        missed_count=0,
    )


def start_and_finish(runner: Runner, run_request: RunRequest) -> dict[str, Any]:
    claim = runner.claim(run_request.bot_id, 2)
    started = runner.start(run_request, claim)
    return runner.finish(run_request, claim, started)


class FakeChild:
    """A child that yields fixed lines and returns a fixed exit code."""

    def __init__(
        self,
        lines: list[str] | None = None,
        *,
        exit_code: int = 0,
        stderr: str = "",
    ) -> None:
        self._lines = lines or []
        self.exit_code = exit_code
        self.stderr = stderr
        self.killed = False

    def lines(self) -> Iterator[str]:
        yield from self._lines

    def wait(self, timeout: float) -> int | None:
        return self.exit_code

    def stderr_tail(self) -> str:
        return self.stderr

    def kill_tree(self) -> None:
        self.killed = True


class BlockingChild(FakeChild):
    """A child that never exits until it is killed."""

    def __init__(self) -> None:
        super().__init__(exit_code=1)
        self._stopped = threading.Event()

    def lines(self) -> Iterator[str]:
        self._stopped.wait(5.0)
        return iter(())

    def wait(self, timeout: float) -> int | None:
        return None

    def kill_tree(self) -> None:
        self.killed = True
        self._stopped.set()


class FakeSpawn:
    def __init__(self, child: FakeChild) -> None:
        self.child = child
        self.calls: list[tuple[list[str], dict[str, str], bytes]] = []

    def __call__(self, argv: list[str], env: dict[str, str], prompt: bytes) -> FakeChild:
        self.calls.append((argv, env, prompt))
        return self.child

    @property
    def argv(self) -> list[str]:
        return self.calls[0][0]

    @property
    def env(self) -> dict[str, str]:
        return self.calls[0][1]

    @property
    def prompt(self) -> bytes:
        return self.calls[0][2]


def session_event(session_id: str) -> str:
    return json.dumps({"event": "start", "session": {"id": session_id, "bot_id": "analyst"}})


def result_event(session_id: str, message_id: str) -> str:
    return json.dumps(
        {
            "event": "result",
            "ok": True,
            "schema": "vt.chat.send.v1",
            "data": {"session": {"id": session_id}, "message": {"id": message_id}},
        }
    )


def last_run(home: Path, bot_id: str = "analyst") -> dict[str, Any]:
    runs = ScheduleStore(home, Clock()).runs(bot_id)
    return runs[0]


def audit_lines(home: Path) -> list[dict[str, Any]]:
    path = home / "bots" / "audit.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def run_audit(home: Path) -> list[dict[str, Any]]:
    return [entry for entry in audit_lines(home) if entry["kind"] == "run"]


# -- ok, argv and environment ------------------------------------------------------------------


def test_new_session_argv_environment_and_events(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_schedule(home)
    for name in ("VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN", "VT_CANCEL_FILE"):
        monkeypatch.setenv(name, "from-the-parent")
    spawn = FakeSpawn(
        FakeChild(
            [
                '{"event":"start","command":"chat send"}',
                session_event("s_abc123"),
                '{"event":"delta","text":"hello"}',
                result_event("s_abc123", "m_def456"),
            ]
        )
    )
    events: list[dict[str, Any]] = []
    runner = Runner(home, Clock(), spawn=spawn, on_event=events.append)

    final = start_and_finish(runner, request(home))

    assert final["status"] == "ok"
    assert final["error"] is None
    assert final["session_id"] == "s_abc123"
    assert final["message_id"] == "m_def456"
    assert final["run_id"].startswith("daily.20261122T050000Z")
    assert final["started_at"] == STAMP
    assert final["finished_at"] == STAMP
    assert final["late_seconds"] == 4
    assert final["due_at"] == DUE
    assert spawn.argv == [
        sys.executable,
        "-m",
        "vector_trading.cli.main",
        "chat",
        "send",
        "--ndjson",
        "--schedule",
        "daily",
        "--new",
        "--bot",
        "analyst",
        "--harness",
        "claude",
        "--model",
        "sonnet",
        "--reasoning",
        "low",
        "--",
        "new",
        "-",
    ]
    assert spawn.prompt == b"Write the report."
    assert all("Write the report." not in part for part in spawn.argv)
    for name in ("VT_BOT_ID", "VT_BOT_DIR", "VT_CANCEL_FILE"):
        assert name not in spawn.env
    assert spawn.env["VT_HOME"] == str(home.resolve())
    assert spawn.env["VT_BOT_ORIGIN"] == "schedule"
    assert spawn.env["PYTHONIOENCODING"] == "utf-8"
    assert "Write the report." not in json.dumps(spawn.env)

    state = ScheduleStore(home, Clock()).get("analyst", "daily")["state"]
    assert state["last_run_id"] == final["run_id"]
    assert state["last_status"] == "ok"
    assert state["last_started_at"] == STAMP
    assert state["last_finished_at"] == STAMP
    assert "session_id" not in state

    assert events == [{"event": "run", "run": final}]
    [audit] = run_audit(home)
    assert audit["kind"] == "run"
    assert audit["actor"] == "scheduler"
    assert audit["origin"] == "schedule"
    assert audit["command"] == "bots schedules run"
    assert audit["target"] == "analyst"
    assert audit["ok"] is True
    assert audit["code"] is None
    assert audit["exit"] is None
    assert audit["duration_ms"] == final["duration_ms"]


NEW_SESSION_ARGV = [
    sys.executable,
    "-m",
    "vector_trading.cli.main",
    "chat",
    "send",
    "--ndjson",
    "--schedule",
    "daily",
    "--new",
    "--bot",
    "analyst",
    "--harness",
    "claude",
    "--model",
    "sonnet",
    "--reasoning",
    "low",
    "--",
    "new",
    "-",
]


def store_with_reuse(home: Path, session_id: str) -> Path:
    """Rewrite the schedule file as it was stored before D-129, with ``reuse``."""
    path = schedule_file(ScheduleStore(home, Clock()).root, "analyst")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schedules"][0]["session"] = "reuse"
    payload["schedules"][0]["state"]["session_id"] = session_id
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def assert_no_session_keys(path: Path) -> None:
    [stored] = json.loads(path.read_text(encoding="utf-8"))["schedules"]
    assert "session" not in stored
    assert "session_id" not in stored["state"]


def test_a_stored_reuse_schedule_opens_a_new_session(home: Path) -> None:
    add_schedule(home)
    chat = ChatStore(get_db_path(home))
    existing = chat.create_session("claude", "sonnet", title="Morning", bot_id="analyst")
    path = store_with_reuse(home, existing.id)
    spawn = FakeSpawn(FakeChild([session_event("s_new"), result_event("s_new", "m_1")]))
    runner = Runner(home, Clock(), spawn=spawn)

    final = start_and_finish(runner, request(home))

    assert final["status"] == "ok"
    assert spawn.argv == NEW_SESSION_ARGV
    assert existing.id not in spawn.argv
    assert spawn.prompt == b"Write the report."
    assert final["session_id"] == "s_new"
    assert_no_session_keys(path)
    assert chat.get_session(existing.id) is not None, "the old session stays in the history"


def test_every_run_opens_a_new_session(home: Path) -> None:
    add_schedule(home)
    path = schedule_file(ScheduleStore(home, Clock()).root, "analyst")
    first = FakeSpawn(FakeChild([session_event("s_one"), result_event("s_one", "m_1")]))
    second = FakeSpawn(FakeChild([session_event("s_two"), result_event("s_two", "m_2")]))

    one = start_and_finish(Runner(home, Clock(), spawn=first), request(home))
    two = start_and_finish(
        Runner(home, Clock(), spawn=second), request(home, trigger="manual", actor="user")
    )

    assert first.argv == NEW_SESSION_ARGV
    assert second.argv == NEW_SESSION_ARGV
    assert (one["session_id"], two["session_id"]) == ("s_one", "s_two")
    assert_no_session_keys(path)


def test_frozen_executable_argv(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_schedule(home)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    spawn = FakeSpawn(FakeChild([session_event("s_1"), result_event("s_1", "m_1")]))
    runner = Runner(home, Clock(), spawn=spawn)

    start_and_finish(runner, request(home))

    assert spawn.argv[:3] == [sys.executable, "chat", "send"]


# -- failures ----------------------------------------------------------------------------------


def test_error_event_is_the_final_error(home: Path) -> None:
    add_schedule(home)
    spawn = FakeSpawn(
        FakeChild(
            [
                session_event("s_1"),
                '{"event":"error","ok":false,"schema":"vt.error.v1",'
                '"error":{"code":"BOT_FORBIDDEN","message":"the bot may not do that"}}',
            ],
            exit_code=1,
        )
    )
    runner = Runner(home, Clock(), spawn=spawn)

    final = start_and_finish(runner, request(home))

    assert final["status"] == "failed"
    assert final["error"] == {"code": "BOT_FORBIDDEN", "message": "the bot may not do that"}
    assert final["session_id"] == "s_1"
    [audit] = run_audit(home)
    assert audit["ok"] is False
    assert audit["code"] == "BOT_FORBIDDEN"


def test_non_zero_exit_redacts_and_cuts_the_stderr_tail(home: Path) -> None:
    add_schedule(home)
    stderr = "token=supersecret " + "x" * 600
    spawn = FakeSpawn(FakeChild([], exit_code=2, stderr=stderr))
    runner = Runner(home, Clock(), spawn=spawn)

    final = start_and_finish(runner, request(home))

    assert final["status"] == "failed"
    assert final["error"] is not None
    assert final["error"]["code"] == "SCHEDULE_FAILED"
    assert "supersecret" not in final["error"]["message"]
    assert final["error"]["message"].startswith("[redacted] ")
    assert len(final["error"]["message"]) <= 500


def test_timeout_kills_the_child_and_records_timeout(home: Path) -> None:
    add_schedule(home, timeout_minutes=1)
    child = BlockingChild()
    runner = Runner(home, StepClock(), spawn=FakeSpawn(child))

    final = start_and_finish(runner, request(home))

    assert child.killed is True
    assert final["status"] == "timeout"
    assert final["error"] == {
        "code": "SCHEDULE_TIMEOUT",
        "message": "the run took longer than 1 minutes and was stopped",
    }
    [audit] = run_audit(home)
    assert audit["code"] == "SCHEDULE_TIMEOUT"
    assert audit["ok"] is False


def test_cancel_kills_the_child_and_records_failed(home: Path) -> None:
    add_schedule(home)
    child = BlockingChild()
    token = _core.CancelToken()
    token.cancel()
    runner = Runner(home, Clock(), spawn=FakeSpawn(child), cancel=token)

    final = start_and_finish(runner, request(home, trigger="manual", actor="user"))

    assert child.killed is True
    assert final["status"] == "failed"
    assert final["error"] == {"code": "CANCELLED", "message": "the run was cancelled"}
    [audit] = run_audit(home)
    assert audit["origin"] == "local"
    assert audit["code"] == "CANCELLED"


def test_missing_schedule_and_disabled_bot_are_failed_runs(home: Path) -> None:
    spawn = FakeSpawn(FakeChild([]))
    runner = Runner(home, Clock(), spawn=spawn)

    missing = start_and_finish(runner, request(home, schedule_id="missing"))

    assert missing["status"] == "failed"
    assert missing["error"] is not None
    assert missing["error"]["code"] == "SCHEDULE_NOT_FOUND"
    assert spawn.calls == []

    add_schedule(home)
    make_bot(home / "bots", "analyst", enabled=False)
    disabled = start_and_finish(runner, request(home))

    assert disabled["status"] == "failed"
    assert disabled["error"] is not None
    assert disabled["error"]["code"] == "BOT_FORBIDDEN"
    assert disabled["error"]["message"] == (
        "bot 'analyst' is disabled; enable it with: vth bots enable analyst"
    )
    assert spawn.calls == []


def test_skip_writes_one_line_and_an_audit_line(home: Path) -> None:
    add_schedule(home)
    events: list[dict[str, Any]] = []
    runner = Runner(home, Clock(), spawn=FakeSpawn(FakeChild([])), on_event=events.append)

    info = runner.skip(request(home), "overlap")

    assert info["status"] == "skipped"
    assert info["reason"] == "overlap"
    assert info["duration_ms"] == 0
    assert last_run(home)["run_id"] == info["run_id"]
    state = ScheduleStore(home, Clock()).get("analyst", "daily")["state"]
    assert state["last_status"] == "skipped"
    [audit] = run_audit(home)
    assert audit["code"] == "SCHEDULE_SKIPPED"
    assert audit["ok"] is False
    assert events == [{"event": "run", "run": info}]


# -- repair ------------------------------------------------------------------------------------


def running_line(run_id: str, *, started_at: str = STAMP) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "bot_id": "analyst",
        "schedule_id": "daily",
        "trigger": "schedule",
        "actor": "scheduler",
        "due_at": DUE,
        "started_at": started_at,
        "finished_at": None,
        "status": "running",
        "reason": None,
        "late_seconds": 4,
        "missed_count": 0,
        "session_id": None,
        "message_id": None,
        "error": None,
        "duration_ms": 0,
    }


def test_repair_marks_a_free_running_line_interrupted(home: Path) -> None:
    add_schedule(home)
    store = ScheduleStore(home, Clock())
    store.append_run(running_line("daily.20261122T050000Z"))
    runner = Runner(home, Clock(), spawn=FakeSpawn(FakeChild([])))

    assert runner.repair() == 1

    final = last_run(home)
    assert final["status"] == "failed"
    assert final["error"] == {
        "code": "SCHEDULE_INTERRUPTED",
        "message": "the run stopped before it finished (the scheduler or the computer stopped)",
    }
    assert final["finished_at"] == STAMP
    [audit] = run_audit(home)
    assert audit["code"] == "SCHEDULE_INTERRUPTED"
    assert audit["ok"] is False


def test_repair_leaves_a_held_run_running(home: Path) -> None:
    add_schedule(home)
    store = ScheduleStore(home, Clock())
    store.append_run(running_line("daily.20261122T050000Z"))
    runner = Runner(home, Clock(), spawn=FakeSpawn(FakeChild([])))
    held = FileLock(lock_path(home / "bots", "run-analyst"))
    assert held.try_acquire() is True
    try:
        assert runner.repair() == 0
    finally:
        held.release()

    assert last_run(home)["status"] == "running"


# -- run ids and claims ------------------------------------------------------------------------


def test_run_id_collision_gets_a_suffix(home: Path) -> None:
    add_schedule(home)
    store = ScheduleStore(home, Clock())
    store.append_run(running_line("daily.20261122T050000Z"))
    spawn = FakeSpawn(FakeChild([session_event("s_1"), result_event("s_1", "m_1")]))
    runner = Runner(home, Clock(), spawn=spawn)

    final = start_and_finish(runner, request(home))

    assert final["run_id"] == "daily.20261122T050000Z.2"
    lines = runs_file(home / "bots", "analyst").read_text(encoding="utf-8").splitlines()
    merged = merge_run_lines(lines)
    assert {item["run_id"] for item in merged} == {
        "daily.20261122T050000Z",
        "daily.20261122T050000Z.2",
    }


def test_claim_order_overlap_capacity_and_release(home: Path) -> None:
    root = home / "bots"
    first = Runner(home, Clock(), spawn=FakeSpawn(FakeChild([])))
    second = Runner(home, Clock(), spawn=FakeSpawn(FakeChild([])))
    third = Runner(home, Clock(), spawn=FakeSpawn(FakeChild([])))

    claim = first.claim("analyst", 2)
    assert claim.bot_lock.path == lock_path(root, "run-analyst")
    assert claim.slot_lock.path == lock_path(root, "slot-0")

    with pytest.raises(RunBusy) as overlap:
        second.claim("analyst", 2)
    assert overlap.value.reason == "overlap"

    other = second.claim("scout", 2)
    assert other.slot_lock.path == lock_path(root, "slot-1")

    with pytest.raises(RunBusy) as capacity:
        third.claim("trader", 2)
    assert capacity.value.reason == "capacity"
    assert FileLock(lock_path(root, "run-trader")).held is False
    probe = FileLock(lock_path(root, "run-trader"))
    assert probe.try_acquire() is True
    probe.release()

    other.slot_lock.release()
    other.bot_lock.release()
    retried = third.claim("trader", 2)
    assert retried.slot_lock.path == lock_path(root, "slot-1")

    retried.slot_lock.release()
    retried.bot_lock.release()
    claim.slot_lock.release()
    claim.bot_lock.release()


# -- command schedules (section 8.11) ------------------------------------------------------------


def _command_schedule(home: Path, marker: Path) -> Path:
    from vector_trading.services.bots.commands import CommandRegistry

    script = home / "mark.py"
    script.write_text("import sys\nopen(sys.argv[1], 'w').write('ran')\nprint('marked')\n")
    CommandRegistry(home, Clock()).register(
        "analyst",
        "mark",
        program=sys.executable,
        args=[str(script), str(marker)],
        files=[str(script)],
    )
    ScheduleStore(home, Clock()).add(
        "analyst",
        "nightly",
        kind="command",
        command="mark",
        trigger=TriggerInput(cron="0 9 * * 1-5", tz="UTC"),
    )
    return script


def test_a_command_schedule_runs_its_command_and_never_spawns_a_chat_turn(home: Path) -> None:
    marker = home / "marker"
    _command_schedule(home, marker)
    spawn = FakeSpawn(FakeChild())
    final = start_and_finish(
        Runner(home, Clock(), spawn=spawn), request(home, schedule_id="nightly")
    )
    assert spawn.calls == []
    assert (final["status"], final["kind"], final["exit_code"]) == ("ok", "command", 0)
    assert final["log"] == f"logs/analyst/{final['run_id']}.log"
    assert marker.read_text() == "ran"
    lines = merge_run_lines(runs_file(home / "bots", "analyst").read_text().splitlines())
    assert [(line["status"], line["kind"]) for line in lines] == [("ok", "command")]


def test_a_changed_command_fails_the_run_and_does_not_run(home: Path) -> None:
    marker = home / "marker"
    script = _command_schedule(home, marker)
    script.write_text("print('changed')\n")
    final = start_and_finish(Runner(home, Clock()), request(home, schedule_id="nightly"))
    assert final["status"] == "failed" and final["exit_code"] is None and final["log"] is None
    assert final["error"]["code"] == "COMMAND_CHANGED"
    assert not marker.exists()
    state = ScheduleStore(home, Clock()).get("analyst", "nightly")["state"]
    assert state["last_status"] == "failed"
