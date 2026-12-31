"""The schedule store (Spec 32 sections 7, 8.6, 10.3 and 13.3).

Add, edit, pause, resume and delete with a fixed clock; the closed schema and version refusals;
the per-bot and total limits; prompt rules and the secret refusal; ``--prompt-file`` confinement;
status precedence; list order and filters; settings defaults and changes; audit lines; and the
run history with merge-by-last-line and trimming.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots import schedule_store
from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotForbidden,
    BotNotFound,
    DepartmentNotFound,
    ScheduleExists,
    ScheduleInvalid,
    ScheduleLimit,
    ScheduleNotFound,
)
from vector_trading.services.bots.paths import runs_file, schedule_file, settings_file
from vector_trading.services.bots.schedule_model import (
    RUN_FIELDS,
    SCHEDULE_FIELDS,
    STATE_FIELDS,
    merge_run_lines,
    read_prompt_file,
    redact,
)
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.triggers import TriggerInput

NOW = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
MONDAY = "2026-11-23T02:00:00Z"
HANOI = "Asia/Ho_Chi_Minh"


class Clock:
    """A clock the test can move without touching the wall clock."""

    def __init__(self, value: datetime = NOW) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: float) -> None:
        self.value = self.value + timedelta(**kwargs)


def make_bot(root: Path, bot_id: str, *, enabled: bool = True) -> None:
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    father = bot_id == "father"
    payload = {
        "schema": "vt.bot.v1",
        "id": bot_id,
        "name": "Father" if father else bot_id.capitalize(),
        "description": "",
        "kind": "father" if father else "bot",
        "enabled": enabled,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }
    (directory / "bot.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    root = tmp_path / "bots"
    for bot_id in ("analyst", "scout"):
        make_bot(root, bot_id)
    return tmp_path


def cron() -> TriggerInput:
    return TriggerInput(cron="0 9 * * 1-5", tz=HANOI)


def new_store(home: Path, clock: Clock | None = None, **kwargs: Any) -> ScheduleStore:
    return ScheduleStore(home, clock or Clock(), **kwargs)


def add(
    store: ScheduleStore, bot_id: str = "analyst", schedule_id: str = "daily", **kwargs: Any
) -> dict[str, Any]:
    options: dict[str, Any] = {"prompt": "Write the report.", "trigger": cron()}
    options.update(kwargs)
    return store.add(bot_id, schedule_id, **options)


def _seeded(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ScheduleStore, Path, dict[str, Any]]:
    store = new_store(home)
    add(store)
    path = schedule_file(store.root, "analyst")
    return store, path, json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


# -- add ---------------------------------------------------------------------------------------


def test_add_writes_the_closed_schedule_and_an_audit_line(home: Path) -> None:
    store = new_store(home)
    detail = add(store, prompt="  Write yesterday's report.  ")
    assert detail["saved"] is True
    assert detail["bot_id"] == "analyst"
    assert detail["id"] == "daily"
    assert detail["name"] == "Daily"
    assert detail["prompt"] == "Write yesterday's report."
    assert detail["trigger"] == {"kind": "cron", "cron": "0 9 * * 1-5", "timezone": HANOI}
    assert detail["trigger_text"] == "Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)"
    assert detail["enabled"] is True
    assert detail["status"] == "active"
    assert detail["fires_per_day"] == 1
    assert detail["next_run_at"] == MONDAY
    assert detail["next_runs"][0] == MONDAY
    assert len(detail["next_runs"]) == 5
    assert detail["last_run"] is None
    assert detail["recent_runs"] == []
    assert "session" not in detail
    assert "session_id" not in detail
    assert detail["created_at"] == "2026-11-22T05:00:00Z"
    assert detail["updated_at"] == "2026-11-22T05:00:00Z"
    assert detail["created_by"] == "user"
    path = schedule_file(store.root, "analyst")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema"] == "vt.schedules.v2"
    assert payload["bot_id"] == "analyst"
    schedule = payload["schedules"][0]
    assert list(schedule) == [k for k in SCHEDULE_FIELDS if k != "on"]  # absent: main
    assert list(schedule["state"]) == list(STATE_FIELDS)
    assert path.read_text(encoding="utf-8").startswith('{\n  "schema"')
    entries = store.audit.read()
    assert entries[0]["kind"] == "mutation"
    assert entries[0]["actor"] == "user"
    assert entries[0]["origin"] == "local"
    assert entries[0]["command"] == "bots schedules add"
    assert entries[0]["target"] == "analyst"
    assert entries[0]["ok"] is True


def test_add_paused_has_no_next_run(home: Path) -> None:
    store = new_store(home)
    detail = add(store, paused=True)
    assert detail["enabled"] is False
    assert detail["status"] == "paused"
    assert detail["next_run_at"] is None
    assert detail["next_runs"][0] == MONDAY


def test_add_dry_run_writes_nothing(home: Path) -> None:
    store = new_store(home)
    detail = add(store, dry_run=True)
    assert detail["saved"] is False
    assert detail["next_run_at"] == MONDAY
    assert not schedule_file(store.root, "analyst").exists()
    assert store.audit.read() == []


def test_add_duplicate_is_refused(home: Path) -> None:
    store = new_store(home)
    add(store)
    with pytest.raises(ScheduleExists) as caught:
        add(store)
    assert "already exists" in str(caught.value)


def test_add_per_bot_limit(home: Path) -> None:
    store = new_store(home)
    for index in range(20):
        add(store, schedule_id=f"job-{index:02d}")
    with pytest.raises(ScheduleLimit) as caught:
        add(store, schedule_id="job-20")
    assert caught.value.details["limit"] == "per-bot"


def test_add_total_limit(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vector_trading.services.bots.schedule_store.MAX_SCHEDULES_TOTAL", 2)
    store = new_store(home)
    add(store, schedule_id="one")
    add(store, schedule_id="two")
    with pytest.raises(ScheduleLimit) as caught:
        add(store, bot_id="scout", schedule_id="three")
    assert caught.value.details["limit"] == "total"


# -- closed schema -----------------------------------------------------------------------------


def test_schema_version_is_refused(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["schema"] = "vt.schedules.v3"
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "version"


def test_unknown_top_level_key_is_refused(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["extra"] = 1
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"
    assert caught.value.details["field"] == "extra"


def test_unknown_schedule_key_is_refused(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["schedules"][0]["extra"] = 1
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"
    assert caught.value.details["field"] == "extra"


def _as_stored_before_d129(
    path: Path, payload: dict[str, Any], *, session: Any, session_id: Any
) -> None:
    """Rewrite the seeded file with ``session`` and ``state.session_id`` in their old places."""
    schedule = payload["schedules"][0]
    old: dict[str, Any] = {}
    for key, value in schedule.items():
        old[key] = value
        if key == "enabled":
            old["session"] = session
    state: dict[str, Any] = {}
    for key, value in old["state"].items():
        state[key] = value
        if key == "done":
            state["session_id"] = session_id
    old["state"] = state
    payload["schedules"][0] = old
    _write(path, payload)


@pytest.mark.parametrize(
    ("session", "session_id"),
    [("new", None), ("reuse", "s_8f2a1c3d"), ("reuse", None), ("gone", 7)],
)
def test_session_keys_of_an_old_file_are_dropped_on_read_and_write(
    home: Path, monkeypatch: pytest.MonkeyPatch, session: Any, session_id: Any
) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    _as_stored_before_d129(path, payload, session=session, session_id=session_id)
    before = path.read_bytes()

    schedule = store.get("analyst", "daily")
    assert "session" not in schedule
    assert "session_id" not in schedule["state"]
    detail = store.detail("analyst", "daily")
    assert "session" not in detail and "session_id" not in detail
    assert path.read_bytes() == before, "reading must not rewrite the file"

    store.pause("analyst", "daily")

    written = json.loads(path.read_text(encoding="utf-8"))["schedules"][0]
    assert list(written) == [k for k in SCHEDULE_FIELDS if k != "on"]  # absent: main
    assert list(written["state"]) == list(STATE_FIELDS)
    assert "session" not in written
    assert "session_id" not in written["state"]


def test_the_schema_has_no_session_fields() -> None:
    assert "session" not in SCHEDULE_FIELDS
    assert "session_id" not in STATE_FIELDS
    assert "session_id" in RUN_FIELDS


def test_file_bot_id_must_match_the_name(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["bot_id"] = "scout"
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


def test_duplicate_ids_in_a_file_are_refused(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["schedules"].append(json.loads(json.dumps(payload["schedules"][0])))
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


def test_more_than_twenty_schedules_are_refused(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["schedules"] = [json.loads(json.dumps(payload["schedules"][0])) for _ in range(21)]
    for index, schedule in enumerate(payload["schedules"]):
        schedule["id"] = f"job-{index:02d}"
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


def test_oversized_file_is_refused(home: Path) -> None:
    store = new_store(home)
    path = schedule_file(store.root, "analyst")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * (1024 * 1024 + 1))
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


def test_invalid_json_is_refused(home: Path) -> None:
    store = new_store(home)
    path = schedule_file(store.root, "analyst")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


def test_bad_state_and_harness_in_a_file_are_refused(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["schedules"][0]["state"]["last_status"] = "weird"
    _write(path, payload)
    with pytest.raises(ScheduleInvalid):
        store.get("analyst", "daily")
    payload["schedules"][0]["state"]["last_status"] = None
    payload["schedules"][0]["harness"] = "no pe"
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


def test_secret_prompt_in_a_file_is_a_file_error(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, path, payload = _seeded(home, monkeypatch)
    payload["schedules"][0]["prompt"] = "token = abc123"
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "daily")
    assert caught.value.reason == "file"


# -- prompt rules ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("prompt", "reason"),
    [
        ("", "prompt"),
        ("   ", "prompt"),
        ("a" * 8001, "prompt"),
        ("a\x00b", "prompt"),
        ("api_key = abc", "secret"),
        ("password=hunter2", "secret"),
        ("sk-abcdef", "secret"),
        ("xoxb-token", "secret"),
        ("ghp_secret", "secret"),
        ("AKIA12345", "secret"),
    ],
)
def test_prompt_rules(home: Path, prompt: str, reason: str) -> None:
    store = new_store(home)
    with pytest.raises(ScheduleInvalid) as caught:
        store.add("analyst", "daily", prompt=prompt, trigger=cron())
    assert caught.value.reason == reason
    assert not schedule_file(store.root, "analyst").exists()


def test_prompt_file_is_read_and_validated(home: Path) -> None:
    root = home / "bots"
    files = root / "analyst" / "files" / "prompts"
    files.mkdir(parents=True)
    (files / "report.md").write_text("Write the report.\n", encoding="utf-8")
    assert read_prompt_file(root, "analyst", "prompts/report.md") == "Write the report.\n"


def test_prompt_file_confinement(home: Path) -> None:
    root = home / "bots"
    with pytest.raises(BotForbidden):
        read_prompt_file(root, "analyst", "../secret.md")
    outside = home / "outside.md"
    outside.write_text("secret", encoding="utf-8")
    link = root / "analyst" / "files" / "link.md"
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(outside, link)
    with pytest.raises(BotForbidden) as caught:
        read_prompt_file(root, "analyst", "link.md")
    assert caught.value.reason == "symlink"


def test_prompt_file_size_encoding_and_missing(home: Path) -> None:
    root = home / "bots"
    directory = root / "analyst" / "files"
    directory.mkdir(parents=True)
    (directory / "big.md").write_bytes(b"a" * (64 * 1024 + 1))
    with pytest.raises(ScheduleInvalid) as caught:
        read_prompt_file(root, "analyst", "big.md")
    assert caught.value.reason == "prompt"
    (directory / "bad.md").write_bytes(b"\xff\xfe")
    with pytest.raises(ScheduleInvalid) as caught:
        read_prompt_file(root, "analyst", "bad.md")
    assert caught.value.reason == "prompt"
    with pytest.raises(ScheduleInvalid) as caught:
        read_prompt_file(root, "analyst", "missing.md")
    assert caught.value.reason == "prompt"


# -- edit --------------------------------------------------------------------------------------


def test_edit_changes_fields_and_keeps_the_last_run(home: Path) -> None:
    store = new_store(home)
    add(store, name="Daily", harness="claude", model="sonnet", reasoning="high")
    store.set_state(
        "analyst",
        "daily",
        last_run_id="daily.20261122T050001Z",
        last_status="ok",
        last_started_at="2026-11-22T05:00:01Z",
        last_finished_at="2026-11-22T05:02:01Z",
    )
    detail = store.edit("analyst", "daily", name="Morning", prompt="New prompt.")
    assert detail["saved"] is True
    assert detail["name"] == "Morning"
    assert detail["prompt"] == "New prompt."
    assert "session" not in detail
    assert "session_id" not in detail
    assert detail["last_run"]["run_id"] == "daily.20261122T050001Z"
    assert detail["harness"] == "claude"
    entries = store.audit.read()
    assert entries[0]["command"] == "bots schedules edit"
    assert entries[0]["target"] == "analyst"


def test_edit_trigger_recomputes_next_run_and_resets_done(home: Path) -> None:
    clock = Clock()
    store = new_store(home, clock)
    add(store, trigger=TriggerInput(at="2026-12-01 09:00", tz=HANOI))
    store.set_state("analyst", "daily", done=True, next_run_at=None)
    detail = store.edit("analyst", "daily", trigger=TriggerInput(every="2h"))
    assert detail["trigger"] == {
        "kind": "interval",
        "minutes": 120,
        "anchor": "2026-11-22T05:00:00Z",
    }
    assert detail["next_run_at"] == "2026-11-22T07:00:00Z"
    assert store.get("analyst", "daily")["state"]["done"] is False


def test_edit_clears_harness_model_and_reasoning(home: Path) -> None:
    store = new_store(home)
    add(store, harness="claude", model="sonnet", reasoning="high")
    detail = store.edit(
        "analyst", "daily", clear_harness=True, clear_model=True, clear_reasoning=True
    )
    assert detail["harness"] is None
    assert detail["model"] is None
    assert detail["reasoning"] is None
    assert "session_id" not in detail


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({}, "nothing"),
        ({"harness": "claude", "clear_harness": True}, "options"),
        ({"model": "sonnet", "clear_model": True}, "options"),
        ({"reasoning": "high", "clear_reasoning": True}, "options"),
    ],
)
def test_edit_refusals(home: Path, options: dict[str, Any], reason: str) -> None:
    store = new_store(home)
    add(store)
    with pytest.raises(ScheduleInvalid) as caught:
        store.edit("analyst", "daily", **options)
    assert caught.value.reason == reason


def test_edit_dry_run_writes_nothing(home: Path) -> None:
    store = new_store(home)
    add(store)
    before = store.audit.read()
    detail = store.edit("analyst", "daily", name="Dry", dry_run=True)
    assert detail["saved"] is False
    assert detail["name"] == "Dry"
    assert store.get("analyst", "daily")["name"] == "Daily"
    assert store.audit.read() == before


def test_edit_trigger_on_a_paused_schedule_keeps_next_run_null(home: Path) -> None:
    store = new_store(home)
    add(store, paused=True)
    detail = store.edit("analyst", "daily", trigger=TriggerInput(every="1h"))
    assert detail["enabled"] is False
    assert detail["next_run_at"] is None


# -- pause and resume --------------------------------------------------------------------------


def test_pause_and_resume_are_idempotent(home: Path) -> None:
    store = new_store(home)
    add(store)
    paused = store.pause("analyst", "daily")
    assert paused["enabled"] is False
    assert paused["status"] == "paused"
    assert paused["next_run_at"] is None
    assert store.audit.read()[0]["command"] == "bots schedules pause"
    count = len(store.audit.read())
    store.pause("analyst", "daily")
    assert len(store.audit.read()) == count
    resumed = store.resume("analyst", "daily")
    assert resumed["enabled"] is True
    assert resumed["status"] == "active"
    assert resumed["next_run_at"] == MONDAY
    assert store.audit.read()[0]["command"] == "bots schedules resume"
    count = len(store.audit.read())
    store.resume("analyst", "daily")
    assert len(store.audit.read()) == count


def test_resume_an_interval_gets_a_new_anchor(home: Path) -> None:
    clock = Clock()
    store = new_store(home, clock)
    add(store, trigger=TriggerInput(every="30m"))
    assert store.get("analyst", "daily")["state"]["next_run_at"] == "2026-11-22T05:30:00Z"
    store.pause("analyst", "daily")
    clock.advance(minutes=70)
    detail = store.resume("analyst", "daily")
    assert detail["trigger"]["anchor"] == "2026-11-22T06:10:00Z"
    assert detail["next_run_at"] == "2026-11-22T06:40:00Z"


def test_resume_a_past_once_is_refused(home: Path) -> None:
    clock = Clock()
    store = new_store(home, clock)
    add(store, trigger=TriggerInput(at="2026-12-01 09:00", tz=HANOI))
    store.pause("analyst", "daily")
    clock.value = datetime(2026, 12, 2, tzinfo=UTC)
    with pytest.raises(ScheduleInvalid) as caught:
        store.resume("analyst", "daily")
    assert caught.value.reason == "past"
    assert 'vth bots schedules edit analyst daily --at "2026-12-01 09:00"' in str(caught.value)


def test_resume_a_done_once_is_refused(home: Path) -> None:
    store = new_store(home)
    add(store, trigger=TriggerInput(at="2026-12-01 09:00", tz=HANOI))
    store.set_state("analyst", "daily", done=True, next_run_at=None)
    assert store.detail("analyst", "daily")["next_runs"] == []
    store.pause("analyst", "daily")
    with pytest.raises(ScheduleInvalid) as caught:
        store.resume("analyst", "daily")
    assert caught.value.reason == "done"


def test_files_and_directories_have_private_modes(home: Path) -> None:
    store = new_store(home)
    add(store)
    if os.name != "posix":
        return
    assert (store.root / ".schedules").stat().st_mode & 0o777 == 0o700
    assert schedule_file(store.root, "analyst").stat().st_mode & 0o777 == 0o600
    store.set_settings(max_concurrent_runs=3)
    assert settings_file(store.root).stat().st_mode & 0o777 == 0o600


# -- delete and reads --------------------------------------------------------------------------


def test_delete_keeps_run_lines_and_audits(home: Path) -> None:
    store = new_store(home)
    add(store)
    store.append_run(
        {
            "run_id": "daily.20261122T050001Z",
            "bot_id": "analyst",
            "schedule_id": "daily",
            "trigger": "manual",
            "actor": "user",
            "due_at": None,
            "started_at": "2026-11-22T05:00:01Z",
            "finished_at": "2026-11-22T05:01:01Z",
            "status": "ok",
            "reason": None,
            "late_seconds": 0,
            "missed_count": 0,
            "session_id": "s_1",
            "message_id": "m_1",
            "error": None,
            "duration_ms": 60_000,
        }
    )
    assert store.delete("analyst", "daily") == {
        "bot_id": "analyst",
        "id": "daily",
        "deleted": True,
    }
    assert store.list(bot_id="analyst") == []
    with pytest.raises(ScheduleNotFound):
        store.get("analyst", "daily")
    assert runs_file(store.root, "analyst").read_text(encoding="utf-8").count("\n") == 1
    assert store.audit.read()[0]["command"] == "bots schedules delete"


def test_get_and_detail_errors(home: Path) -> None:
    store = new_store(home)
    with pytest.raises(ScheduleNotFound) as caught:
        store.get("analyst", "daily")
    assert str(caught.value) == "schedule 'daily' of bot 'analyst' not found"
    with pytest.raises(BotNotFound):
        store.get("ghost", "daily")
    with pytest.raises(ScheduleInvalid) as caught:
        store.get("analyst", "Bad_Id")
    assert caught.value.reason == "id"
    add(store)
    detail = store.detail("analyst", "daily")
    assert len(detail["next_runs"]) == 5
    assert detail["next_runs"][0] == MONDAY


# -- status and listing ------------------------------------------------------------------------


def test_status_precedence(home: Path) -> None:
    clock = Clock()
    root = home / "bots"
    make_bot(root, "ops", enabled=False)
    store = ScheduleStore(home, clock)
    disabled = add(store, bot_id="ops", schedule_id="disabled-job")
    assert disabled["status"] == "bot-disabled"
    paused = add(store, bot_id="ops", schedule_id="paused-job", paused=True)
    assert paused["status"] == "paused"
    add(store, bot_id="ops", schedule_id="done-job")
    store.set_state("ops", "done-job", done=True, next_run_at=None)
    store.pause("ops", "done-job")
    assert store.get("ops", "done-job")["state"]["done"] is True
    assert store.detail("ops", "done-job")["status"] == "done"
    store.set_settings(enabled=False)
    active = add(store, bot_id="analyst", schedule_id="sleeping-job")
    assert active["status"] == "scheduler-paused"
    store.set_settings(enabled=True)
    awake = add(store, bot_id="analyst", schedule_id="awake-job")
    assert awake["status"] == "active"
    assert [item["id"] for item in store.list(status="done")] == ["done-job"]
    assert {item["id"] for item in store.list(status="paused")} == {"paused-job"}
    assert {item["id"] for item in store.list(status="bot-disabled")} == {"disabled-job"}


def test_list_order_and_filters(home: Path) -> None:
    root = home / "bots"
    for bot_id in ("father", "lead", "scout", "opshead", "runner", "loner"):
        make_bot(root, bot_id)
    clock = Clock()
    departments = Departments(root, clock)
    departments.create("research", name="Research")
    departments.add_member("research", "lead")
    departments.add_member("research", "scout")
    departments.edit("research", head="lead")
    departments.create("ops", name="Ops")
    departments.add_member("ops", "opshead")
    departments.add_member("ops", "runner")
    departments.edit("ops", head="opshead")
    store = ScheduleStore(home, clock, departments=departments)
    for bot_id in ("father", "lead", "scout", "runner", "loner"):
        add(store, bot_id=bot_id, schedule_id=f"{bot_id}-job")
    add(store, bot_id="scout", schedule_id="alpha")
    items = store.list()
    assert [item["bot_id"] for item in items] == [
        "father",
        "lead",
        "scout",
        "scout",
        "runner",
        "loner",
    ]
    assert [item["id"] for item in store.list(bot_id="scout")] == ["alpha", "scout-job"]
    assert [item["bot_id"] for item in store.list(department="research")] == [
        "lead",
        "scout",
        "scout",
    ]
    store.pause("scout", "alpha")
    assert [item["id"] for item in store.list(status="paused")] == ["alpha"]
    with pytest.raises(ScheduleInvalid) as caught:
        store.list(bot_id="scout", department="research")
    assert caught.value.reason == "options"
    with pytest.raises(DepartmentNotFound):
        store.list(department="ghost")
    with pytest.raises(ScheduleInvalid) as caught:
        store.list(status="weird")
    assert caught.value.reason == "status"
    with pytest.raises(BotNotFound):
        store.list(bot_id="ghost")


def test_schedules_of_a_removed_bot_are_ignored(home: Path) -> None:
    store = new_store(home)
    add(store, bot_id="scout", schedule_id="gone-job")
    import shutil

    shutil.rmtree(store.root / "scout")
    assert store.list() == []


# -- settings ----------------------------------------------------------------------------------


def test_settings_defaults(home: Path) -> None:
    store = new_store(home)
    assert store.settings() == {
        "schema": "vt.schedules.settings.v1",
        "enabled": True,
        "max_concurrent_runs": 2,
        "default_timezone": "UTC",
        "updated_at": None,
    }
    assert store.audit.read() == []


def test_settings_changes_and_audit(home: Path) -> None:
    store = new_store(home)
    changed = store.set_settings(max_concurrent_runs=3, default_timezone=HANOI)
    assert changed["max_concurrent_runs"] == 3
    assert changed["default_timezone"] == HANOI
    assert changed["updated_at"] == "2026-11-22T05:00:00Z"
    assert store.settings() == changed
    entries = store.audit.read()
    assert entries[0]["command"] == "bots schedules config"
    assert entries[0]["target"] is None
    count = len(entries)
    store.set_settings()
    assert len(store.audit.read()) == count
    store.set_settings(enabled=False, command="bots schedules pause --all")
    assert store.audit.read()[0]["command"] == "bots schedules pause --all"


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"max_concurrent_runs": 5}, "limit"),
        ({"max_concurrent_runs": 0}, "limit"),
        ({"max_concurrent_runs": True}, "limit"),
        ({"default_timezone": "Mars/Base"}, "timezone"),
        ({"enabled": "yes"}, "options"),
    ],
)
def test_settings_refusals(home: Path, options: dict[str, Any], reason: str) -> None:
    store = new_store(home)
    with pytest.raises(ScheduleInvalid) as caught:
        store.set_settings(**options)
    assert caught.value.reason == reason
    assert store.settings()["updated_at"] is None


def test_settings_file_refusals(home: Path) -> None:
    store = new_store(home)
    path = settings_file(store.root)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, {"schema": "vt.schedules.settings.v2"})
    with pytest.raises(ScheduleInvalid) as caught:
        store.settings()
    assert caught.value.reason == "version"
    _write(path, {"schema": "vt.schedules.settings.v1", "extra": 1})
    with pytest.raises(ScheduleInvalid) as caught:
        store.settings()
    assert caught.value.reason == "file"


# -- run records -------------------------------------------------------------------------------


def _run(run_id: str, **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "run_id": run_id,
        "bot_id": "analyst",
        "schedule_id": "daily",
        "trigger": "schedule",
        "actor": "scheduler",
        "due_at": "2026-11-22T05:00:00Z",
        "started_at": "2026-11-22T05:00:01Z",
        "finished_at": "2026-11-22T05:02:01Z",
        "status": "ok",
        "reason": None,
        "late_seconds": 1,
        "missed_count": 0,
        "session_id": "s_1",
        "message_id": "m_1",
        "error": None,
        "duration_ms": 120_000,
    }
    record.update(overrides)
    return record


def test_append_run_keeps_the_last_line_per_run_id(home: Path) -> None:
    store = new_store(home)
    run_id = "daily.20261122T050001Z"
    store.append_run(
        _run(
            run_id,
            finished_at=None,
            status="running",
            duration_ms=0,
            message_id=None,
        )
    )
    assert store.runs("analyst")[0]["status"] == "running"
    store.append_run(_run(run_id))
    items = store.runs("analyst")
    assert len(items) == 1
    assert items[0]["status"] == "ok"
    assert items[0]["finished_at"] == "2026-11-22T05:02:01Z"
    assert list(items[0]) == list(RUN_FIELDS)
    assert "schema" not in items[0]
    assert (
        runs_file(store.root, "analyst")
        .read_text(encoding="utf-8")
        .startswith('{"schema":"vt.schedules.run.v2","run_id"')
    )


def test_runs_order_filters_and_limit(home: Path) -> None:
    store = new_store(home)
    store.append_run(_run("daily.20261122T050001Z"))
    store.append_run(
        _run(
            "daily.20261122T060001Z",
            started_at="2026-11-22T06:00:01Z",
            finished_at=None,
            status="running",
            duration_ms=0,
        )
    )
    store.append_run(
        _run(
            "daily.20261121T050001Z",
            schedule_id="other",
            status="failed",
            error={"code": "X", "message": "boom"},
            started_at="2026-11-21T05:00:01Z",
        )
    )
    items = store.runs("analyst")
    assert [item["run_id"] for item in items] == [
        "daily.20261122T060001Z",
        "daily.20261122T050001Z",
        "daily.20261121T050001Z",
    ]
    assert [item["run_id"] for item in store.runs("analyst", "daily")] == [
        "daily.20261122T060001Z",
        "daily.20261122T050001Z",
    ]
    assert [item["run_id"] for item in store.runs("analyst", status="running")] == [
        "daily.20261122T060001Z"
    ]
    assert len(store.runs("analyst", limit=2)) == 2
    with pytest.raises(ScheduleInvalid) as caught:
        store.runs("analyst", limit=0)
    assert caught.value.reason == "limit"
    with pytest.raises(ScheduleInvalid) as caught:
        store.runs("analyst", status="weird")
    assert caught.value.reason == "status"


def test_run_errors_are_redacted_and_cut(home: Path) -> None:
    store = new_store(home)
    message = "token = abc123 and sk-xyz and ghp_secret"
    store.append_run(
        _run("daily.20261122T050001Z", status="failed", error={"code": "X", "message": message})
    )
    stored = store.runs("analyst")[0]["error"]["message"]
    assert stored == "[redacted] and [redacted] and [redacted]"
    long = "a" * 600
    store.append_run(
        _run("daily.20261122T050002Z", status="failed", error={"code": "X", "message": long})
    )
    assert len(store.runs("analyst")[0]["error"]["message"]) == 500


def test_run_record_refusals(home: Path) -> None:
    store = new_store(home)
    with pytest.raises(ScheduleInvalid):
        store.append_run(_run("daily.20261122T050001Z", extra=1))
    with pytest.raises(ScheduleInvalid):
        store.append_run(_run("bad run id"))
    with pytest.raises(ScheduleInvalid):
        store.append_run(_run("daily.20261122T050001Z", status="weird"))
    assert not runs_file(store.root, "analyst").exists()


def test_runs_trim_to_the_newest_500_run_ids(home: Path) -> None:
    store = new_store(home)
    path = runs_file(store.root, "analyst")
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for index in range(500):
        run_id = f"old-{index:03d}"
        for _ in range(2):
            lines.append(json.dumps({"run_id": run_id, "status": "ok"}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1000
    store.append_run(_run("daily.20261122T050001Z"))
    kept = path.read_text(encoding="utf-8").splitlines()
    assert len(kept) == 999
    first = json.loads(kept[0])
    assert first["run_id"] == "old-001"
    assert json.loads(kept[-1])["run_id"] == "daily.20261122T050001Z"


def test_new_run_id_collision_suffixes(home: Path) -> None:
    store = new_store(home)
    first = store.new_run_id("analyst", "daily", "2026-11-22T05:00:01Z")
    assert first == "daily.20261122T050001Z"
    store.append_run(_run(first))
    assert store.new_run_id("analyst", "daily", "2026-11-22T05:00:01Z") == first + ".2"
    store.append_run(_run(first + ".2"))
    assert store.new_run_id("analyst", "daily", "2026-11-22T05:00:01Z") == first + ".3"
    with pytest.raises(ScheduleInvalid) as caught:
        store.new_run_id("analyst", "daily", "tomorrow")
    assert caught.value.reason == "time"


# -- state and helpers -------------------------------------------------------------------------


def test_set_state_updates_and_reports_missing(home: Path) -> None:
    store = new_store(home)
    add(store)
    updated = store.set_state(
        "analyst",
        "daily",
        next_run_at=MONDAY,
        done=True,
        last_run_id="daily.20261122T050001Z",
        last_status="ok",
        last_started_at="2026-11-22T05:00:01Z",
        last_finished_at="2026-11-22T05:02:01Z",
    )
    assert updated is not None
    state = store.get("analyst", "daily")["state"]
    assert state["done"] is True
    assert "session_id" not in state
    with pytest.raises(ScheduleInvalid) as caught:
        store.set_state("analyst", "daily", session_id="s_1")
    assert caught.value.reason == "file"
    detail = store.detail("analyst", "daily")
    assert detail["last_run"] == {
        "run_id": "daily.20261122T050001Z",
        "status": "ok",
        "started_at": "2026-11-22T05:00:01Z",
        "finished_at": "2026-11-22T05:02:01Z",
    }
    assert store.set_state("analyst", "ghost", done=True) is None
    with pytest.raises(ScheduleInvalid) as caught:
        store.set_state("analyst", "daily", extra=True)
    assert caught.value.reason == "file"
    with pytest.raises(ScheduleInvalid):
        store.set_state("analyst", "daily", last_status="weird")


def test_merge_run_lines_keeps_the_last_line() -> None:
    lines = [
        json.dumps({"run_id": "a", "status": "running"}),
        json.dumps({"run_id": "a", "status": "ok"}),
        json.dumps({"run_id": "b", "status": "skipped"}),
    ]
    merged = merge_run_lines(lines)
    assert [item["run_id"] for item in merged] == ["a", "b"]
    assert merged[0]["status"] == "ok"


def test_redact() -> None:
    assert redact("api_key=abc") == "[redacted]"
    assert redact("secret: x") == "[redacted]"
    assert redact("ghp_abcdef rest") == "[redacted] rest"
    assert redact("nothing") == "nothing"
    assert len(redact("a" * 600)) == 500


def test_writes_use_the_bots_lock(home: Path) -> None:
    store = new_store(home)
    with bots_lock(store.root):
        add(store)
    assert schedule_file(store.root, "analyst").is_file()


# -- the repeat trigger, recent runs, made ids and the board (D-129, D-130) --------------------

REPEAT = {
    "kind": "repeat",
    "repeat": "weekly",
    "time": "09:00",
    "days": [1, 3],
    "month_day": None,
    "timezone": HANOI,
}


def weekly() -> TriggerInput:
    return TriggerInput(repeat="weekly", time="09:00", days="wed,mon", tz=HANOI)


def test_a_repeat_schedule_is_stored_and_read_back(home: Path) -> None:
    store = new_store(home)
    detail = add(store, trigger=weekly())
    assert detail["trigger"] == REPEAT
    assert list(detail["trigger"]) == list(REPEAT)
    assert detail["trigger_text"] == f"Every Monday and Wednesday at 09:00 ({HANOI})"
    assert detail["fires_per_day"] == 1
    assert detail["next_run_at"] == MONDAY
    stored = json.loads(schedule_file(store.root, "analyst").read_text(encoding="utf-8"))
    assert stored["schedules"][0]["trigger"] == REPEAT
    assert store.detail("analyst", "daily")["trigger"] == REPEAT


@pytest.mark.parametrize(
    "change",
    [
        {"repeat": "hourly"},
        {"time": "9:00"},
        {"time": "24:00"},
        {"time": 900},
        {"days": [3, 1]},
        {"days": [1, 1]},
        {"days": [7]},
        {"days": [True, 3]},
        {"days": []},
        {"month_day": 1},
        {"timezone": "Mars/Base"},
        {"timezone": ""},
        {"extra": 1},
    ],
)
def test_a_stored_repeat_that_breaks_a_rule_is_refused(home: Path, change: dict[str, Any]) -> None:
    store = new_store(home)
    add(store, trigger=weekly())
    path = schedule_file(store.root, "analyst")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schedules"][0]["trigger"].update(change)
    _write(path, payload)
    with pytest.raises(ScheduleInvalid) as caught:
        store.list()
    assert caught.value.reason == "file"


def _stamp_run(minute: int, schedule_id: str = "daily", **overrides: Any) -> dict[str, Any]:
    stamp = f"2026-11-22T05:{minute:02d}:00Z"
    compact = stamp.replace("-", "").replace(":", "")
    return _run(
        f"{schedule_id}.{compact}",
        schedule_id=schedule_id,
        started_at=stamp,
        finished_at=stamp,
        **overrides,
    )


def test_recent_runs_are_the_newest_eight_oldest_first_with_skips(home: Path) -> None:
    store = new_store(home)
    add(store)
    add(store, schedule_id="other")
    for minute in range(1, 11):
        store.append_run(_stamp_run(minute))
    store.append_run(_stamp_run(11, status="skipped", reason="missed", session_id=None))
    store.append_run(_stamp_run(12, schedule_id="other", status="failed"))
    recent = store.detail("analyst", "daily")["recent_runs"]
    assert [run["started_at"][14:16] for run in recent] == [
        f"{minute:02d}" for minute in range(4, 12)
    ]
    assert recent[-1] == {
        "run_id": "daily.20261122T051100Z",
        "status": "skipped",
        "started_at": "2026-11-22T05:11:00Z",
        "finished_at": "2026-11-22T05:11:00Z",
    }
    listed = {item["id"]: item["recent_runs"] for item in store.list()}
    assert listed["daily"] == recent
    assert [run["status"] for run in listed["other"]] == ["failed"]
    # Every command that answers with a schedule carries them.
    assert store.pause("analyst", "daily")["recent_runs"] == recent
    assert store.resume("analyst", "daily")["recent_runs"] == recent
    assert store.edit("analyst", "daily", name="New")["recent_runs"] == recent


def test_add_without_an_id_makes_one_from_the_name(home: Path) -> None:
    store = new_store(home)
    first = store.add("analyst", None, name="Báo cáo sáng", prompt="Write.", trigger=cron())
    second = store.add("analyst", None, name="Báo cáo sáng", prompt="Write.", trigger=cron())
    elsewhere = store.add("scout", None, name="Báo cáo sáng", prompt="Write.", trigger=cron())
    assert [first["id"], second["id"], elsewhere["id"]] == [
        "bao-cao-sang",
        "bao-cao-sang-2",
        "bao-cao-sang",
    ]
    assert first["name"] == "Báo cáo sáng"
    dry = store.add(
        "analyst", None, name="Báo cáo sáng", prompt="Write.", trigger=cron(), dry_run=True
    )
    assert dry["id"] == "bao-cao-sang-3"
    assert dry["saved"] is False
    assert len(store.list(bot_id="analyst")) == 2


def test_add_without_an_id_needs_a_name(home: Path) -> None:
    store = new_store(home)
    with pytest.raises(ScheduleInvalid) as caught:
        store.add("analyst", None, prompt="Write.", trigger=cron())
    assert caught.value.reason == "name"
    assert store.list() == []


def _board_home(home: Path) -> tuple[ScheduleStore, Clock]:
    clock = Clock(datetime(2026, 11, 22, 5, 0, tzinfo=UTC))
    store = ScheduleStore(home, clock)
    add(store, trigger=TriggerInput(every="2h"), name="Daily report")
    add(store, schedule_id="paused", trigger=TriggerInput(every="1h"), paused=True)
    add(store, bot_id="scout", schedule_id="scan", trigger=TriggerInput(every="3h"))
    return store, clock


def test_board_window_schedules_runs_and_upcoming(home: Path) -> None:
    store, clock = _board_home(home)
    store.append_run(_stamp_run(1))
    store.append_run(_stamp_run(2, schedule_id="gone", status="failed"))
    old = _run("daily.20261121T045959Z", started_at="2026-11-21T04:59:59Z")
    edge = _run("daily.20261121T050500Z", started_at="2026-11-21T05:05:00Z")
    store.append_run(old)
    store.append_run(edge)
    clock.advance(minutes=5, microseconds=250)

    board = store.board()

    assert list(board) == ["range", "from", "to", "now", "schedules", "runs", "upcoming", "more"]
    assert board["range"] == "24h"
    assert board["now"] == "2026-11-22T05:05:00Z"
    assert board["from"] == "2026-11-21T05:05:00Z"
    assert board["to"] == "2026-11-22T11:05:00Z"
    assert board["more"] is False
    assert [(item["bot_id"], item["id"], item["status"]) for item in board["schedules"]] == [
        ("analyst", "daily", "active"),
        ("analyst", "paused", "paused"),
        ("scout", "scan", "active"),
    ]
    assert board["schedules"][0] == {
        "bot_id": "analyst",
        "bot_name": "Analyst",
        "id": "daily",
        "name": "Daily report",
        "status": "active",
        "trigger_text": "Every 2 hours",
        "next_run_at": "2026-11-22T07:00:00Z",
    }
    runs = board["runs"]
    assert [run["run_id"] for run in runs] == [
        "gone.20261122T050200Z",
        "daily.20261122T050100Z",
        "daily.20261121T050500Z",
    ]
    assert list(runs[0]) == [*RUN_FIELDS, "bot_name", "schedule_name"]
    assert [(run["bot_name"], run["schedule_name"]) for run in runs] == [
        ("Analyst", "gone"),
        ("Analyst", "Daily report"),
        ("Analyst", "Daily report"),
    ]
    assert board["upcoming"] == [
        {"bot_id": "analyst", "schedule_id": "daily", "due_at": "2026-11-22T07:00:00Z"},
        {"bot_id": "scout", "schedule_id": "scan", "due_at": "2026-11-22T08:00:00Z"},
        {"bot_id": "analyst", "schedule_id": "daily", "due_at": "2026-11-22T09:00:00Z"},
        {"bot_id": "analyst", "schedule_id": "daily", "due_at": "2026-11-22T11:00:00Z"},
        {"bot_id": "scout", "schedule_id": "scan", "due_at": "2026-11-22T11:00:00Z"},
    ]


def test_board_filters(home: Path) -> None:
    store, _clock = _board_home(home)
    store.append_run(_stamp_run(0))
    store.append_run(_stamp_run(0, schedule_id="paused", status="failed"))
    one = store.board(bot_id="scout")
    assert [item["id"] for item in one["schedules"]] == ["scan"]
    assert one["runs"] == []
    assert {item["bot_id"] for item in one["upcoming"]} == {"scout"}
    failed = store.board(status="failed")
    assert [run["schedule_id"] for run in failed["runs"]] == ["paused"]
    assert len(failed["schedules"]) == 3
    week = store.board(range_name="7d")
    assert week["from"] == "2026-11-15T05:00:00Z"
    assert week["to"] == "2026-11-23T23:00:00Z"
    for options, reason in (({"range_name": "1d"}, "range"), ({"status": "weird"}, "status")):
        with pytest.raises(ScheduleInvalid) as caught:
            store.board(**options)  # type: ignore[arg-type]
        assert caught.value.reason == reason
    with pytest.raises(BotNotFound):
        store.board(bot_id="ghost")


def test_board_caps_runs_and_upcoming(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = new_store(home)
    add(store, trigger=TriggerInput(every="5m"))
    for minute in range(1, 6):
        store.append_run(_stamp_run(minute))
    monkeypatch.setattr(schedule_store, "MAX_BOARD_RUNS", 3)
    later = ScheduleStore(home, Clock(NOW + timedelta(hours=1))).board(range_name="7d")
    assert [run["started_at"][14:16] for run in later["runs"]] == ["05", "04", "03"]
    assert later["more"] is True
    assert len(later["upcoming"]) == 100


def test_board_of_an_empty_home_creates_nothing(tmp_path: Path) -> None:
    board = new_store(tmp_path).board()
    assert (board["schedules"], board["runs"], board["upcoming"]) == ([], [], [])
    assert list(tmp_path.iterdir()) == []


# -- command schedules (section 7.2, kind command) -----------------------------------------------


def _register(home: Path, name: str = "login") -> None:
    import sys

    from vector_trading.services.bots.commands import CommandRegistry

    CommandRegistry(home, Clock()).register("analyst", name, program=sys.executable)


def test_a_command_schedule_is_stored_with_its_kind_and_command(home: Path) -> None:
    _register(home)
    store = new_store(home)
    detail = store.add("analyst", "daily-login", kind="command", command="login", trigger=cron())
    assert (detail["kind"], detail["command"], detail["prompt"]) == ("command", "login", None)
    assert detail["harness"] is None and detail["next_run_at"] == MONDAY
    stored = json.loads(schedule_file(store.root, "analyst").read_text(encoding="utf-8"))
    assert stored["schema"] == "vt.schedules.v2"
    assert stored["schedules"][0]["kind"] == "command"
    assert stored["schedules"][0]["command"] == "login"
    listed = store.list(bot_id="analyst")
    assert listed[0]["kind"] == "command" and listed[0]["status"] == "active"
    agent = add(store)
    assert "kind" not in agent and "command" not in agent


def test_command_schedule_refusals(home: Path) -> None:
    from vector_trading.services.bots.errors import CommandNotFound

    store = new_store(home)
    with pytest.raises(CommandNotFound):
        store.add("analyst", "early", kind="command", command="login", trigger=cron())
    _register(home)
    refusals: list[tuple[dict[str, Any], str]] = [
        ({"kind": "command", "command": "login", "prompt": "Do it."}, "kind"),
        ({"kind": "command", "command": "login", "harness": "claude"}, "kind"),
        ({"kind": "command"}, "command"),
        ({"kind": "agent", "command": "login", "prompt": "Do it."}, "kind"),
        ({"kind": "agent"}, "prompt"),
        ({"kind": "shell", "prompt": "Do it."}, "kind"),
    ]
    for options, reason in refusals:
        with pytest.raises(ScheduleInvalid) as caught:
            store.add("analyst", "bad", trigger=cron(), **options)
        assert caught.value.reason == reason, options
    assert not schedule_file(store.root, "analyst").exists()


def test_edit_of_a_command_schedule(home: Path) -> None:
    from vector_trading.services.bots.errors import CommandNotFound

    _register(home)
    _register(home, "refresh")
    store = new_store(home)
    store.add("analyst", "daily-login", kind="command", command="login", trigger=cron())
    add(store)
    assert store.edit("analyst", "daily-login", command="refresh")["command"] == "refresh"
    with pytest.raises(CommandNotFound):
        store.edit("analyst", "daily-login", command="ghost")
    for options in ({"prompt": "Do it."}, {"model": "sonnet"}):
        with pytest.raises(ScheduleInvalid) as caught:
            store.edit("analyst", "daily-login", **options)
        assert caught.value.reason == "kind"
    with pytest.raises(ScheduleInvalid) as caught:
        store.edit("analyst", "daily", command="login")
    assert caught.value.reason == "kind"
    renamed = store.edit("analyst", "daily-login", name="Log in", clear_model=True)
    assert renamed["name"] == "Log in" and renamed["kind"] == "command"
