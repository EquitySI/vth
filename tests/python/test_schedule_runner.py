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
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest

from vector_trading import _core
from vector_trading.services.agent_events import AgentEvents
from vector_trading.services.alert_check import scheduled_command_ended, scheduled_sign_in
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots import schedule_runner
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.paths import lock_path, runs_file, schedule_file
from vector_trading.services.bots.schedule_model import RunBusy, RunRequest, merge_run_lines
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.settings import load_settings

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


# -- a turn the bots lock kept from beginning (section 8.7, FINAL-59) ------------------------------

COMMAND = '{"event":"start","command":"chat send"}'
BUSY_MESSAGE = "another vth process is changing bots; try again"
BUSY = json.dumps({"event": "error", "error": {"code": "BOT_BUSY", "message": BUSY_MESSAGE}})


def busy(*more: str) -> FakeChild:
    """What ``vth chat send`` leaves when it could not take the bots lock."""
    return FakeChild([COMMAND, *more, BUSY], exit_code=1)


def works() -> FakeChild:
    return FakeChild([COMMAND, session_event("s_ok"), result_event("s_ok", "m_ok")])


class Children:
    """Starts the given children one after another, each after its ``before``."""

    def __init__(self, *children: FakeChild, before: Callable[[], None] = lambda: None) -> None:
        self.children, self.before = list(children), before
        self.starts: list[tuple[list[str], dict[str, str], bytes]] = []

    def __call__(self, argv: list[str], env: dict[str, str], prompt: bytes) -> FakeChild:
        self.starts.append((argv, env, prompt))
        self.before()
        return self.children[len(self.starts) - 1]


def lines_of(home: Path) -> list[tuple[str, str]]:
    lines = runs_file(home / "bots", "analyst").read_text(encoding="utf-8").splitlines()
    return [(line["run_id"], line["status"]) for line in map(json.loads, lines)]


def alerts_of(home: Path) -> list[dict[str, Any]]:
    path = load_settings({"VT_HOME": str(home)}).db_path
    items: list[dict[str, Any]] = AlertStore(path, Clock()).list()["items"]
    return items


@pytest.fixture(autouse=True)
def no_other_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VT_DB_PATH", raising=False)


@pytest.mark.parametrize("failures", [1, 2])
def test_a_turn_that_did_not_begin_is_started_again_in_the_same_run(
    home: Path, failures: int
) -> None:
    add_schedule(home)
    spawn = Children(*[busy() for _ in range(failures)], works())
    waits: list[float] = []

    def pause() -> float:
        waits.append(0.01)
        return 0.01

    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=pause), request(home))

    assert (final["status"], final["error"], final["session_id"]) == ("ok", None, "s_ok")
    assert len(spawn.starts) == failures + 1 and len(waits) == failures
    assert all(start == spawn.starts[0] for start in spawn.starts)
    assert lines_of(home) == [(final["run_id"], "running"), (final["run_id"], "ok")]
    assert len(run_audit(home)) == 1
    assert alerts_of(home) == []


def test_a_turn_that_never_starts_fails_once_and_raises_one_alert(home: Path) -> None:
    add_schedule(home)
    spawn = Children(*[busy() for _ in range(9)])

    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=lambda: 0.0), request(home))

    assert len(spawn.starts) == 3
    assert final["status"] == "failed"
    assert final["error"] == {"code": "BOT_BUSY", "message": BUSY_MESSAGE}
    assert lines_of(home) == [(final["run_id"], "running"), (final["run_id"], "failed")]
    [alert] = alerts_of(home)
    assert (alert["kind"], alert["ref"], alert["count"]) == ("run_failed", final["run_id"], 1)
    assert alert["subject"] == "analyst: a scheduled turn did not start"


class OpenChild(FakeChild):
    """It ended, but something still holds its standard output: more lines may come."""

    def lines(self) -> Iterator[str]:
        yield from self._lines
        time.sleep(1.0)


@pytest.mark.parametrize(
    "child",
    [
        busy(session_event("s_1")),
        busy('{"event":"start","command":"chat send","session":null}'),
        busy('{"event":"delta","text":"I bought"}'),
        busy('{"event":"tool","item":{}}'),
        busy('{"event":"notice","message":"m"}'),
        busy("no JSON"),
        busy("[]"),
        FakeChild([COMMAND, BUSY, BUSY], exit_code=1),
        FakeChild([COMMAND, BUSY], exit_code=0),
        OpenChild([COMMAND, BUSY], exit_code=1),
    ],
)
def test_a_child_that_may_have_begun_its_turn_is_never_followed_by_another(
    home: Path, monkeypatch: pytest.MonkeyPatch, child: FakeChild
) -> None:
    """The second child is in doubt; the first one was not, so a run does start a second one."""
    monkeypatch.setattr(schedule_runner, "_READER_GRACE_SECONDS", 0.2)
    add_schedule(home)
    spawn = Children(busy(), child, works())

    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=lambda: 0.0), request(home))

    assert len(spawn.starts) == 2
    assert (final["status"], final["error"]["code"]) == ("failed", "BOT_BUSY")
    assert alerts_of(home) == [], "it is not certain that the turn did nothing"


@pytest.mark.parametrize("schedule_id", ["daily", "weekly"])
def test_a_recorded_turn_is_never_started_again(home: Path, schedule_id: str) -> None:
    """The message is stored before the harness starts, so it is a turn though nothing was said."""
    add_schedule(home)
    chat = ChatStore(get_db_path(home))

    def session(schedule: str, *, message: bool) -> None:
        made = chat.create_session(
            "claude", "sonnet", title="T", bot_id="analyst", schedule_id=schedule
        )
        if message:
            chat.add_message(made.id, role="user", content="Write the report.")

    session("daily", message=True)  # yesterday's turn is no turn of this run

    def child() -> None:
        session("daily", message=False)
        if len(spawn.starts) == 2:
            session(schedule_id, message=True)

    spawn = Children(busy(), busy(), busy(), before=child)
    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=lambda: 0.0), request(home))

    assert len(spawn.starts) == (2 if schedule_id == "daily" else 3)
    assert final["error"]["code"] == "BOT_BUSY"


def test_chat_sessions_nobody_can_read_mean_no_further_start(home: Path) -> None:
    add_schedule(home)
    path = get_db_path(home)
    path.parent.mkdir(parents=True)

    def damaged(at: int) -> int:
        """How often the run starts its turn when the file is damaged by child ``at``."""

        def child() -> None:
            if len(spawn.starts) == at:
                path.write_bytes(b"not a database" * 100)

        spawn = Children(busy(), busy(), busy(), before=child)
        runner = Runner(home, Clock(), spawn=spawn, pause=lambda: 0.0)
        final = start_and_finish(runner, request(home))
        assert (final["status"], final["error"]["code"]) == ("failed", "BOT_BUSY")
        return len(spawn.starts)

    assert damaged(at=2) == 2
    assert damaged(at=0) == 1, "it was damaged before the run"


def stopped_in_the_wait(home: Path, stop: Callable[[Runner], None], **options: Any) -> Any:
    """The run, and its starts, when ``stop`` comes 0.2 s into a wait of 20 s."""
    spawn = Children(busy(), works())
    timers: list[threading.Timer] = []

    def pause() -> float:
        timers.append(threading.Timer(0.2, stop, [runner]))
        timers[0].start()
        return 20.0

    runner = Runner(home, Clock(), spawn=spawn, pause=pause, **options)
    begun = time.monotonic()
    final = start_and_finish(runner, request(home))
    assert time.monotonic() - begun < 10
    assert len(timers) == 1
    return final, len(spawn.starts)


def test_a_cancel_during_the_wait_ends_the_run_and_starts_nothing(home: Path) -> None:
    add_schedule(home)
    token = _core.CancelToken()
    final, starts = stopped_in_the_wait(home, lambda _: token.cancel(), cancel=token)
    assert starts == 1
    assert final["status"] == "failed"
    assert final["error"] == {"code": "CANCELLED", "message": "the run was cancelled"}
    assert alerts_of(home) == [], "the person who cancelled knows"


def test_a_shutdown_during_the_wait_ends_the_run_and_starts_nothing(home: Path) -> None:
    add_schedule(home)
    final, starts = stopped_in_the_wait(home, Runner.shutdown)
    assert starts == 1
    assert (final["status"], final["error"]["code"]) == ("failed", "BOT_BUSY")
    assert len(alerts_of(home)) == 1
    assert FileLock(lock_path(home / "bots", "run-analyst")).try_acquire(), "the claim is free"


def pause_schedule(home: Path) -> None:
    ScheduleStore(home, Clock()).pause("analyst", "daily")


def pause_all(home: Path) -> None:
    ScheduleStore(home, Clock()).set_settings(enabled=False)


def delete_schedule(home: Path) -> None:
    ScheduleStore(home, Clock()).delete("analyst", "daily")


@pytest.mark.parametrize("change", [pause_schedule, pause_all, delete_schedule])
def test_a_schedule_stopped_during_the_wait_is_not_started_again(
    home: Path, change: Callable[[Path], None]
) -> None:
    add_schedule(home)
    spawn = Children(busy(), works())

    def pause() -> float:
        change(home)
        return 0.0

    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=pause), request(home))
    assert len(spawn.starts) == 1
    assert (final["status"], final["error"]["code"]) == ("failed", "BOT_BUSY")
    assert len(alerts_of(home)) == 1


def test_run_now_of_a_paused_schedule_is_started_again_too(home: Path) -> None:
    add_schedule(home)
    pause_schedule(home)
    spawn = Children(busy(), works())
    final = start_and_finish(
        Runner(home, Clock(), spawn=spawn, pause=lambda: 0.0),
        request(home, trigger="manual", actor="user"),
    )
    assert (final["status"], len(spawn.starts)) == ("ok", 2)


def test_the_time_limit_of_the_run_covers_every_start(home: Path) -> None:
    add_schedule(home, timeout_minutes=1)
    clock = Clock()

    def later() -> None:
        clock.value += timedelta(seconds=25)

    # 25 s, 50 s and 75 s after the run began: the third child is past the one minute of the run.
    last = BlockingChild()
    spawn = Children(busy(), busy(), last, before=later)
    final = start_and_finish(Runner(home, clock, spawn=spawn, pause=lambda: 0.0), request(home))
    assert (len(spawn.starts), last.killed) == (3, True)
    assert (final["status"], final["error"]["code"]) == ("timeout", "SCHEDULE_TIMEOUT")


def test_no_wait_goes_past_the_time_limit_of_the_run(home: Path) -> None:
    add_schedule(home, timeout_minutes=1)
    spawn = Children(busy(), works())
    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=lambda: 60.0), request(home))
    assert len(spawn.starts) == 1
    assert (final["status"], final["error"]["code"]) == ("failed", "BOT_BUSY")
    assert len(alerts_of(home)) == 1


def test_the_wait_is_random_between_one_and_five_seconds(home: Path) -> None:
    waits = [Runner(home, Clock())._pause() for _ in range(200)]
    assert 1.0 <= min(waits) < 2.0 and 4.0 < max(waits) <= 5.0


def test_a_turn_that_could_not_start_for_another_reason_raises_one_alert_and_is_not_repeated(
    home: Path,
) -> None:
    add_schedule(home)
    error = {"code": "CONFIG", "message": "Harness 'claude' is not installed or detected."}
    child = FakeChild([COMMAND, json.dumps({"event": "error", "error": error})], exit_code=1)
    spawn = Children(child, works())
    final = start_and_finish(Runner(home, Clock(), spawn=spawn, pause=lambda: 0.0), request(home))
    assert (len(spawn.starts), final["error"]["code"]) == (1, "CONFIG")
    [alert] = alerts_of(home)
    assert (alert["ref"], alert["count"]) == (final["run_id"], 1)

    def refused(*_: Any) -> FakeChild:
        raise OSError("no more processes")

    again = start_and_finish(Runner(home, Clock(), spawn=refused), request(home))
    assert again["error"] == {"code": "SCHEDULE_FAILED", "message": "no more processes"}
    [alert] = alerts_of(home)
    assert (alert["ref"], alert["count"]) == (again["run_id"], 2)

    _command_schedule(home, home / "marker").write_text("print('changed')\n")
    command = start_and_finish(Runner(home, Clock()), request(home, schedule_id="nightly"))
    assert command["status"] == "failed"
    subjects = [item["subject"] for item in alerts_of(home)]
    assert subjects == [
        "analyst: a scheduled command failed",
        "analyst: a scheduled turn did not start",
    ]


# -- a command schedule and a run that was cut off tell the person (FINAL-5705) --------------------


def only(items: list[dict[str, Any]]) -> dict[str, Any]:
    assert len(items) == 1, items
    return items[0]


def order_row(home: Path, run: str, code: str | None, *, actor: str = "bot:analyst") -> None:
    """The audit row of an order that a command of ``run`` sent; ``code`` when it was refused."""
    root = home / "connectors"
    root.mkdir(exist_ok=True)
    row = {
        "at": "2026-11-22T05:00:00.000Z",
        "sent": True,
        "actor": actor,
        "schedule": "nightly",
        "run": run,
        "action": "submit",
        "account": "fake:main",
        "dry_run": False,
        "client_order_id": "c-1",
        "error": code and {"code": code, "message": "the venue said: order 991122 of 10.1.2.3"},
    }
    with (root / "fake-main.orders.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(row) + "\n")


def events_of(home: Path) -> list[dict[str, Any]]:
    path = load_settings({"VT_HOME": str(home)}).db_path
    items = AgentEvents(home, path, Clock()).list()["items"]
    return [item for item in items if item["type"] == "agent"]


def run_command(home: Path, runner: Runner, code: str | None, **row: Any) -> dict[str, Any]:
    """One run of the command schedule; the order it sent ended with ``code``."""
    ask = request(home, schedule_id="nightly")
    claim = runner.claim(ask.bot_id, 2)
    started = runner.start(ask, claim)
    order_row(home, started["run_id"], code, **row)
    return runner.finish(ask, claim, started)


def test_an_order_refused_in_a_command_schedule_is_one_alert(home: Path) -> None:
    """The command itself ends well, so only the audit knows of it."""
    _command_schedule(home, home / "marker")
    runner = Runner(home, Clock())
    assert run_command(home, runner, None)["status"] == "ok"
    assert alerts_of(home) == []
    final = run_command(home, runner, "ORDER_REJECTED")
    assert (final["status"], final["error"]) == ("ok", None)  # the run says what it did before
    alert = only(alerts_of(home))
    assert (alert["kind"], alert["severity"], alert["count"]) == ("run_failed", "warning", 1)
    assert alert["subject"] == "analyst: a scheduled order was refused"
    assert "schedule nightly" in alert["message"]
    assert (alert["ref"], alert["link"]) == (final["run_id"], "/bots/schedules")
    assert {key: alert["details"][key] for key in ("run_kind", "bot", "schedule", "code")} == {
        "run_kind": "schedule",
        "bot": "analyst",
        "schedule": "nightly",
        "code": "ORDER_REJECTED",
    }
    for word in ("991122", "10.1.2.3", "fake:main"):  # no word of the venue and no account
        assert word not in json.dumps(alert)
    # Another bot's order in a run of the same name is not this run's.
    run_command(home, runner, "ORDER_REJECTED", actor="bot:other")
    assert alerts_of(home) == [alert]
    assert run_command(home, runner, "INSUFFICIENT_FUNDS")["status"] == "ok"
    assert [item["count"] for item in alerts_of(home)] == [2]  # the next run is news


@pytest.mark.parametrize("status", ["failed", "timeout"])
def test_a_command_schedule_that_ends_in_error_is_one_alert(home: Path, status: str) -> None:
    script = _command_schedule(home, home / "marker")
    if status == "failed":
        script.write_text("print('changed')\n")
        final = start_and_finish(Runner(home, Clock()), request(home, schedule_id="nightly"))
        code = "COMMAND_CHANGED"
    else:
        code = "SCHEDULE_TIMEOUT"
        final = {
            "bot_id": "analyst",
            "schedule_id": "nightly",
            "run_id": "nightly.20261122T050000Z",
            "status": status,
            "error": {"code": code, "message": "/srv/private took 60 s"},
        }
        path = load_settings({"VT_HOME": str(home)}).db_path
        for _ in range(2):  # told once, however often the end is learned
            assert scheduled_command_ended(AlertStore(path, Clock()), home, final)
    assert final["status"] == status
    alert = only(alerts_of(home))
    assert alert["subject"] == "analyst: a scheduled command failed"
    assert (alert["count"], alert["details"]["code"]) == (1, code)
    assert f"The error is {code}. Read its run log on the PC." in alert["message"]
    assert "private" not in alert["message"]
    assert events_of(home) == []  # one row, not two


def test_a_cancelled_command_and_one_that_waits_for_a_code_raise_nothing_more(home: Path) -> None:
    store = AlertStore(load_settings({"VT_HOME": str(home)}).db_path, Clock())
    run = {
        "bot_id": "analyst",
        "schedule_id": "nightly",
        "run_id": "nightly.20261122T050000Z",
        "status": "failed",
    }
    order_row(home, "nightly.20261122T050000Z", "ORDER_REJECTED")
    cancelled = {**run, "error": {"code": "CANCELLED", "message": "x"}}
    assert scheduled_command_ended(store, home, cancelled) is False
    assert alerts_of(home) == []
    skipped = {**run, "run_id": "nightly.20261123T050000Z", "status": "skipped", "error": None}
    assert scheduled_command_ended(store, home, skipped) is False
    scheduled_sign_in(store, "dnse:main", "SANDBOX", "DNSE", "nightly.20261124T050000Z")
    waits = {
        **run,
        "run_id": "nightly.20261124T050000Z",
        "error": {"code": "SCHEDULE_FAILED", "message": "x"},
    }
    assert scheduled_command_ended(store, home, waits) is True  # it was told
    assert [item["kind"] for item in alerts_of(home)] == ["needs_sign_in"]
    another = {**waits, "run_id": "nightly.20261125T050000Z"}
    assert scheduled_command_ended(store, home, another) is True
    assert [item["kind"] for item in alerts_of(home)] == ["run_failed", "needs_sign_in"]


@pytest.mark.parametrize("kind", ["agent", "command"])
def test_a_run_cut_off_by_a_restart_is_told_once(
    home: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    schedule = "daily" if kind == "agent" else "nightly"
    if kind == "agent":
        add_schedule(home)
    else:
        _command_schedule(home, home / "marker")
    line = {**running_line(f"{schedule}.20261122T050000Z"), "schedule_id": schedule, "kind": kind}
    ScheduleStore(home, Clock()).append_run(line)
    real = ScheduleStore.append_run

    def dies(self: Any, record: Any) -> Any:
        raise KeyboardInterrupt

    # The server is stopped again between the alert and the line that ends the run ...
    monkeypatch.setattr(ScheduleStore, "append_run", dies)
    with pytest.raises(KeyboardInterrupt):
        Runner(home, Clock()).repair()
    monkeypatch.setattr(ScheduleStore, "append_run", real)
    # ... so the next start finds the run a second time, and the one after it finds none.
    assert [Runner(home, Clock()).repair() for _ in range(2)] == [1, 0]
    alert = only(alerts_of(home))
    assert alert["subject"] == "analyst: a scheduled run did not finish"
    assert (alert["kind"], alert["severity"], alert["count"]) == ("run_failed", "warning", 1)
    assert (alert["ref"], alert["details"]["code"]) == (
        f"{schedule}.20261122T050000Z",
        "SCHEDULE_INTERRUPTED",
    )
    assert events_of(home) == []


@pytest.mark.parametrize("began", [True, False])
def test_the_words_of_a_run_without_an_end_are_true_whether_it_began_or_not(
    home: Path, began: bool
) -> None:
    """vth stopped in the middle of a turn, or after its running line and before the turn began."""
    add_schedule(home)
    turns: list[str] = []

    def spawn(*_: Any) -> Any:
        turns.append("began")
        raise KeyboardInterrupt

    runner = Runner(home, Clock(), spawn=spawn)
    claim = runner.claim("analyst", 1)
    assert claim is not None
    asked = request(home)
    started = runner.start(asked, claim)
    if began:
        with pytest.raises(KeyboardInterrupt):
            runner.finish(asked, claim, started)
    else:
        claim.slot_lock.release()
        claim.bot_lock.release()
    assert turns == ["began"] * began
    assert Runner(home, Clock()).repair() == 1
    alert = only(alerts_of(home))
    assert alert["subject"] == "analyst: a scheduled run did not finish"
    assert alert["message"] == (
        "vth serve or the PC stopped before the run of bot analyst in schedule daily ended. "
        "The run was cut off, or it had not begun yet. vth does not run it again: look at what it "
        "did before you run it yourself."
    )


def test_a_run_whose_due_time_was_not_moved_on_is_no_cut_run(home: Path) -> None:
    """The process ended after the running line and before the due time was moved on. No turn began,
    and the next tick starts one for the same due time: an alert would be false (AGT-R5)."""
    add_schedule(home)
    store = ScheduleStore(home, Clock())
    due = store.get("analyst", "daily")["state"]["next_run_at"]
    assert due is not None
    store.append_run({**running_line("daily.20261122T050000Z"), "due_at": due})
    assert Runner(home, Clock()).repair() == 1
    assert alerts_of(home) == []
    # The same line once the due time was moved on, and a run that a person started.
    store.append_run({**running_line("daily.20261122T060000Z"), "due_at": DUE})
    assert store.get("analyst", "daily")["state"]["next_run_at"] != DUE
    by_hand = {**running_line("daily.20261122T070000Z"), "due_at": due, "trigger": "manual"}
    store.append_run(by_hand)
    assert Runner(home, Clock()).repair() == 2
    assert [item["count"] for item in alerts_of(home)] == [2]


def raises(call: Callable[[], Any]) -> bool:
    try:
        call()
    except OSError:
        return True
    return False


@pytest.mark.parametrize("how", ["repair", "finish"])
def test_an_alert_that_cannot_be_written_never_stops_the_runner(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, how: str
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no space for /srv/private")

    _command_schedule(home, home / "marker").write_text("print('changed')\n")
    runner = Runner(home, Clock())
    monkeypatch.setattr(Runner, "_alerts", broken)
    if how == "repair":
        line = {
            **running_line("nightly.20261122T050000Z"),
            "schedule_id": "nightly",
            "kind": "command",
        }
        ScheduleStore(home, Clock()).append_run(line)
        assert not raises(runner.repair)
        assert last_run(home)["error"]["code"] == "SCHEDULE_INTERRUPTED"
    else:
        assert not raises(lambda: start_and_finish(runner, request(home, schedule_id="nightly")))
        assert last_run(home)["error"]["code"] == "COMMAND_CHANGED"
    assert "raised no alert: OSError" in caplog.text and "private" not in caplog.text
    assert [item["kind"] for item in events_of(home)] == ["failed"]  # the event tells it then
