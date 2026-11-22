"""Role resolution, the target re-check, schedule ids and schedule errors (Spec 32 sections 5, 10.14)."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli import runner
from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.authority import (
    Relation,
    RoleInfo,
    actor_name,
    authorized,
    origin_of,
    require_target,
    role_of,
)
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotBusy,
    BotError,
    BotForbidden,
    BotInvalid,
    ScheduleBusy,
    ScheduleExists,
    ScheduleInvalid,
    ScheduleLimit,
    ScheduleNotFound,
)
from vector_trading.services.bots.ids import (
    RESERVED_NEW,
    check_bot_id,
    check_department_id,
    check_schedule_id,
)
from vector_trading.services.bots.paths import bots_root, list_bot_ids

SCHEMA = "vt.departments.v1"


def _clock() -> datetime:
    return datetime(2026, 11, 22, 5, 0, tzinfo=UTC)


def _make_bot(root: Path, bot_id: str) -> None:
    bdir = root / bot_id
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "bot.json").write_text('{"schema": "vt.bot.v1"}\n', encoding="utf-8")


def _department(dept_id: str, members: list[str], head: str | None = None) -> dict[str, Any]:
    return {
        "id": dept_id,
        "name": dept_id.capitalize(),
        "description": "",
        "head": head,
        "members": members,
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }


def _write_departments(root: Path, departments: list[dict[str, Any]]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "departments.json").write_text(
        json.dumps({"schema": SCHEMA, "departments": departments}), encoding="utf-8"
    )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A bots root with two departments, their heads and an unassigned bot."""
    root = bots_root(tmp_path)
    for bot_id in ("father", "lead", "scout", "quant", "opshead", "runner", "loner"):
        _make_bot(root, bot_id)
    _write_departments(
        root,
        [
            _department("research", ["lead", "scout", "quant"], head="lead"),
            _department("ops", ["opshead", "runner"], head="opshead"),
        ],
    )
    return root


# -- role_of ---------------------------------------------------------------------------------------


def test_role_of_the_chief_reads_no_departments_file(root: Path) -> None:
    (root / "departments.json").write_text("{", encoding="utf-8")
    assert role_of(root, "father") == RoleInfo("chief", "father", None, ())


def test_role_of_a_head_keeps_the_member_order(root: Path) -> None:
    assert role_of(root, "lead") == RoleInfo("head", "lead", "research", ("lead", "scout", "quant"))


def test_role_of_assigned_and_unassigned_workers(root: Path) -> None:
    assert role_of(root, "scout") == RoleInfo("worker", "scout", "research", ())
    assert role_of(root, "loner") == RoleInfo("worker", "loner", None, ())


@pytest.mark.parametrize(
    "broken",
    [
        "{",
        "[]",
        '{"schema": "vt.departments.v2", "departments": []}',
        '{"schema": "vt.departments.v1", "departments": {}}',
        '{"schema": "vt.departments.v1", "departments": [{"id": "research"}]}',
    ],
)
def test_a_broken_departments_file_demotes_heads_to_workers(root: Path, broken: str) -> None:
    (root / "departments.json").write_text(broken, encoding="utf-8")
    assert role_of(root, "lead") == RoleInfo("worker", "lead", None, ())
    assert role_of(root, "opshead") == RoleInfo("worker", "opshead", None, ())


def test_role_of_rereads_the_file_after_a_demotion(root: Path) -> None:
    assert role_of(root, "lead").role == "head"

    Departments(root, _clock).edit("research", clear_head=True)

    assert role_of(root, "lead") == RoleInfo("worker", "lead", "research", ())


# -- actor_name and origin_of ----------------------------------------------------------------------


def test_actor_name_from_the_environment() -> None:
    assert actor_name({}) == "user"
    assert actor_name({"VT_BOT_ID": ""}) == "user"
    assert actor_name({"VT_BOT_ID": "father"}) == "father"
    assert actor_name({"VT_BOT_ID": "scout"}) == "bot:scout"


def test_origin_of_from_the_environment() -> None:
    assert origin_of({}) == "local"
    for origin in ("local", "remote", "schedule"):
        assert origin_of({"VT_BOT_ORIGIN": origin}) == origin
    assert origin_of({"VT_BOT_ORIGIN": "server"}) == "local"
    assert origin_of({"VT_BOT_ORIGIN": ""}) == "local"


# -- require_target --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bot_id", "relation", "target", "reason"),
    [
        (None, "member", "scout", None),
        (None, "department", "ops", None),
        ("father", "department", "ops", None),
        ("father", "member", "runner", None),
        ("scout", "self", "scout", None),
        ("scout", "self", "quant", "bound"),
        ("scout", "self-or-member", "scout", None),
        ("scout", "self-or-member", "quant", "bound"),
        ("scout", "member", "scout", "self"),
        ("scout", "member", "quant", "bound"),
        ("scout", "department", "research", "bound"),
        ("loner", "self", "loner", None),
        ("loner", "member", "lead", "bound"),
        ("lead", "self", "lead", None),
        ("lead", "self", "scout", "department"),
        ("lead", "self-or-member", "lead", None),
        ("lead", "self-or-member", "quant", None),
        ("lead", "self-or-member", "runner", "department"),
        ("lead", "member", "scout", None),
        ("lead", "member", "quant", None),
        ("lead", "member", "lead", "self"),
        ("lead", "member", "runner", "department"),
        ("lead", "department", "research", None),
        ("lead", "department", "ops", "department"),
        ("opshead", "member", "scout", "department"),
    ],
)
def test_require_target_accepts_only_the_table_of_5_1(
    root: Path,
    bot_id: str | None,
    relation: Relation,
    target: str,
    reason: str | None,
) -> None:
    environ = {} if bot_id is None else {"VT_BOT_ID": bot_id}

    if reason is None:
        require_target(root, environ, "bots edit", target, relation)
        return

    with pytest.raises(BotForbidden) as exc:
        require_target(root, environ, "bots edit", target, relation)
    error = exc.value
    assert error.code == "BOT_FORBIDDEN"
    assert error.reason == reason
    assert str(error) == f"'bots edit' is not allowed for bot '{bot_id}' ({reason})"
    assert error.details == {"command": "bots edit", "reason": reason, "bot": bot_id}


def test_an_empty_bot_id_acts_as_the_user(root: Path) -> None:
    require_target(root, {"VT_BOT_ID": ""}, "bots delete", "runner", "member")


def test_require_target_rereads_a_demotion(root: Path) -> None:
    environ = {"VT_BOT_ID": "lead"}
    require_target(root, environ, "bots edit", "scout", "member")

    Departments(root, _clock).edit("research", clear_head=True)

    with pytest.raises(BotForbidden) as exc:
        require_target(root, environ, "bots edit", "scout", "member")
    assert exc.value.reason == "bound"


# -- authorized ------------------------------------------------------------------------------------


def test_authorized_holds_the_lock_for_the_body(tmp_path: Path) -> None:
    home = tmp_path
    root = bots_root(home)
    outcomes: list[BaseException] = []

    def contender() -> None:
        try:
            with bots_lock(root, timeout=0.1):
                outcomes.append(AssertionError("the lock was not held by authorized"))
        except BaseException as exc:  # reported by the assert below
            outcomes.append(exc)

    with authorized(home, "bots edit", "scout", "member"):
        thread = threading.Thread(target=contender)
        thread.start()
        thread.join(timeout=2.0)
        assert not thread.is_alive()

    assert len(outcomes) == 1
    assert isinstance(outcomes[0], BotBusy)


def test_authorized_refuses_inside_the_lock_and_releases_it(root: Path) -> None:
    with (
        pytest.raises(BotForbidden) as exc,
        authorized(root.parent, "bots edit", "runner", "member", {"VT_BOT_ID": "lead"}),
    ):
        raise AssertionError("the body must not run for a refused target")

    assert exc.value.reason == "department"
    with bots_lock(root, timeout=0.5):
        pass


def test_authorized_allows_a_head_to_reach_a_member(root: Path) -> None:
    with authorized(
        root.parent, "bots skills set", "scout", "self-or-member", {"VT_BOT_ID": "lead"}
    ):
        pass


def test_authorized_uses_the_given_environment_not_the_process_environment(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_BOT_ID", "loner")

    with authorized(root.parent, "bots edit", "scout", "member", {"VT_BOT_ID": "lead"}):
        pass


# -- reserved ids and schedule ids -----------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(RESERVED_NEW))
def test_reserved_new_ids_are_refused_only_when_creating(name: str) -> None:
    for check in (check_bot_id, check_department_id):
        with pytest.raises(BotInvalid) as exc:
            check(name, creating=True)
        assert exc.value.code == "BOT_INVALID"
        assert exc.value.reason == "reserved"
        assert check(name, creating=False) == name


def test_existing_bots_and_departments_with_reserved_new_ids_still_load(root: Path) -> None:
    for bot_id in ("chief", "head", "schedules", "scheduler"):
        _make_bot(root, bot_id)

    assert list_bot_ids(root) == [
        "father",
        "chief",
        "head",
        "lead",
        "loner",
        "opshead",
        "quant",
        "runner",
        "scheduler",
        "schedules",
        "scout",
    ]
    _write_departments(
        root,
        [
            _department("scheduler", ["scheduler"], head="scheduler"),
            _department("research", ["lead", "scout", "quant"], head="lead"),
        ],
    )
    departments = Departments(root, _clock).load().departments
    assert [dept.id for dept in departments] == ["scheduler", "research"]
    assert check_department_id("scheduler", creating=False) == "scheduler"


@pytest.mark.parametrize("value", ["ab", "a1", "morning-report", "a" * 32, "father", "scheduler"])
def test_schedule_ids_follow_the_id_rule_without_a_reserved_list(value: str) -> None:
    assert check_schedule_id(value) == value


@pytest.mark.parametrize(
    "value",
    ["", "a", "A", "1a", "a-", "a--b", "a_b", "a b", " a", "ab ", "ạ", "a" * 33, "ab\n"],
)
def test_invalid_schedule_ids(value: str) -> None:
    with pytest.raises(ScheduleInvalid) as exc:
        check_schedule_id(value)
    assert exc.value.code == "SCHEDULE_INVALID"
    assert exc.value.reason == "id"


# -- schedule errors -------------------------------------------------------------------------------

SCHEDULE_ERRORS = [
    (ScheduleNotFound, "SCHEDULE_NOT_FOUND"),
    (ScheduleExists, "SCHEDULE_EXISTS"),
    (ScheduleInvalid, "SCHEDULE_INVALID"),
    (ScheduleLimit, "SCHEDULE_LIMIT"),
    (ScheduleBusy, "SCHEDULE_BUSY"),
]


@pytest.mark.parametrize(("cls", "code"), SCHEDULE_ERRORS)
def test_schedule_error_classes_have_their_codes(cls: type[BotError], code: str) -> None:
    assert issubclass(cls, BotError)
    assert runner.ERROR_CODES[cls.__name__] == (code, 1)


def test_schedule_error_messages_and_details() -> None:
    not_found = ScheduleNotFound("morning-report", "analyst")
    assert str(not_found) == "schedule 'morning-report' of bot 'analyst' not found"
    assert not_found.code == "SCHEDULE_NOT_FOUND"

    exists = ScheduleExists("morning-report", "analyst")
    assert str(exists) == "schedule 'morning-report' of bot 'analyst' already exists"
    assert exists.code == "SCHEDULE_EXISTS"

    invalid = ScheduleInvalid("bad trigger", reason="trigger")
    assert invalid.details == {"reason": "trigger"}

    limit = ScheduleLimit("too many schedules", limit="per-bot")
    assert limit.details["limit"] == "per-bot"

    busy = ScheduleBusy("bot 'analyst' is already running a scheduled turn", reason="overlap")
    assert busy.details["reason"] == "overlap"

    for err in (not_found, exists, invalid, limit, busy):
        error, exit_code = runner.error_info(err)
        assert (error["code"], exit_code) == (err.code, 1)
