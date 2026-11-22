"""The departments service: the org chart of bots (Spec 31 sections 2.4, 7.4 and 8)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotInvalid,
    BotLimit,
    DepartmentExists,
    DepartmentNotEmpty,
    DepartmentNotFound,
)

NOW = datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """The bots root of a temporary home."""
    return tmp_path / "bots"


@pytest.fixture
def service(root: Path) -> Departments:
    """The departments of the temporary home, with a fixed clock."""
    return Departments(root, lambda: NOW)


def make_bot(root: Path, bot_id: str) -> None:
    """Write a bot directory with a ``bot.json``, as the store does."""
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bot.json").write_text(
        json.dumps({"schema": "vt.bot.v1", "id": bot_id}), encoding="utf-8"
    )


def write_file(root: Path, departments: list[dict[str, Any]]) -> None:
    """Write a hand-made ``departments.json``."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "departments.json").write_text(
        json.dumps({"schema": "vt.departments.v1", "departments": departments}),
        encoding="utf-8",
    )


def department(id: str, members: list[str], head: str | None = None) -> dict[str, Any]:
    """One department object of a hand-made file."""
    return {
        "id": id,
        "name": id.capitalize(),
        "description": "",
        "head": head,
        "members": members,
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }


# -- creating -------------------------------------------------------------------------------------


def test_a_new_department_gets_a_default_name_and_the_clock_time(
    service: Departments, root: Path
) -> None:
    dept = service.create("research")

    assert dept.name == "Research"
    assert dept.members == [] and dept.head is None
    assert dept.created_at == "2026-11-22T05:00:00Z"
    assert dept.updated_at == "2026-11-22T05:00:00Z"
    written = json.loads((root / "departments.json").read_text(encoding="utf-8"))
    assert written["schema"] == "vt.departments.v1"
    assert written["departments"][0]["id"] == "research"


def test_an_existing_department_is_refused(service: Departments) -> None:
    service.create("research")

    with pytest.raises(DepartmentExists) as exc:
        service.create("research")
    assert exc.value.details.get("reason") is None
    assert "research" in str(exc.value)


def test_a_reserved_or_invalid_id_is_refused(service: Departments) -> None:
    with pytest.raises(BotInvalid) as exc:
        service.create("father")
    assert exc.value.reason == "reserved"

    with pytest.raises(BotInvalid) as exc:
        service.create("Research")
    assert exc.value.reason == "id"


def test_the_fifty_first_department_is_refused(service: Departments) -> None:
    for index in range(50):
        service.create(f"dept-{index:02d}")

    with pytest.raises(BotLimit) as exc:
        service.create("dept-50")
    assert exc.value.details["limit"] == "50"


def test_a_name_and_a_description_are_validated(service: Departments) -> None:
    with pytest.raises(BotInvalid) as exc:
        service.create("research", name="   ")
    assert exc.value.reason == "name"

    with pytest.raises(BotInvalid) as exc:
        service.create("research", description="x" * 501)
    assert exc.value.reason == "description"


# -- members --------------------------------------------------------------------------------------


def test_a_bot_is_in_at_most_one_department(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    service.create("research")
    service.create("ops")
    service.add_member("research", "analyst")
    service.add_member("ops", "analyst")

    assert service.department_of("analyst") == ("ops", False)
    assert service.get("research").members == []


def test_the_head_must_be_a_member(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    service.create("research")

    with pytest.raises(BotInvalid) as exc:
        service.edit("research", head="analyst")
    assert exc.value.reason == "head"


def test_a_head_and_a_cleared_head_cannot_be_combined(service: Departments) -> None:
    service.create("research")

    with pytest.raises(BotInvalid) as exc:
        service.edit("research", head="analyst", clear_head=True)
    assert exc.value.reason == "options"


def test_the_head_is_cleared_when_its_bot_leaves(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    service.create("research")
    service.add_member("research", "analyst")
    service.edit("research", head="analyst")

    service.remove_bot("analyst")

    assert service.get("research").head is None
    assert service.get("research").members == []
    assert service.department_of("analyst") == (None, False)


def test_removing_an_absent_bot_changes_nothing(service: Departments, root: Path) -> None:
    service.create("research")
    before = (root / "departments.json").read_bytes()

    service.remove_bot("nobody")

    assert (root / "departments.json").read_bytes() == before


def test_the_father_is_never_a_member(service: Departments) -> None:
    service.create("research")

    with pytest.raises(BotInvalid) as exc:
        service.add_member("research", "father")
    assert exc.value.reason == "father"
    assert str(exc.value) == "the chief of staff is never a member of a department"


def test_a_missing_department_is_refused(service: Departments) -> None:
    with pytest.raises(DepartmentNotFound):
        service.add_member("research", "analyst")
    with pytest.raises(DepartmentNotFound):
        service.get("research")


# -- deleting ------------------------------------------------------------------------------------


def test_delete_with_move_to_appends_the_members_in_order(service: Departments, root: Path) -> None:
    for bot_id in ("analyst", "scout"):
        make_bot(root, bot_id)
    service.create("research")
    service.create("ops")
    service.add_member("research", "analyst")
    service.add_member("research", "scout")

    outcome = service.delete("research", move_to="ops")

    assert outcome.moved_to == "ops"
    assert outcome.unassigned == []
    assert service.get("ops").members == ["analyst", "scout"]
    assert not service.exists("research")


def test_delete_with_force_unassigns_the_members(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    service.create("research")
    service.add_member("research", "analyst")

    outcome = service.delete("research", force=True)

    assert outcome.moved_to is None
    assert outcome.unassigned == ["analyst"]
    assert service.unassigned() == ["analyst"]


def test_delete_with_members_and_no_option_is_refused(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    service.create("research")
    service.add_member("research", "analyst")

    with pytest.raises(DepartmentNotEmpty) as exc:
        service.delete("research")
    assert exc.value.details["members"] == "analyst"
    assert service.exists("research")


def test_delete_refuses_a_move_target_and_a_force_together(service: Departments) -> None:
    service.create("research")

    with pytest.raises(BotInvalid) as exc:
        service.delete("research", move_to="ops", force=True)
    assert exc.value.reason == "options"


def test_delete_refuses_an_unknown_move_target(service: Departments) -> None:
    service.create("research")

    with pytest.raises(DepartmentNotFound):
        service.delete("research", move_to="ops")


def test_delete_refuses_itself_as_the_move_target(service: Departments) -> None:
    service.create("research")

    with pytest.raises(BotInvalid) as exc:
        service.delete("research", move_to="research")
    assert exc.value.reason == "move-to"


# -- order and moving ----------------------------------------------------------------------------


def test_the_display_order_follows_the_position_option(service: Departments) -> None:
    service.create("research")
    service.create("ops")
    service.create("risk", position=0)

    assert [dept.id for dept in service.list()] == ["risk", "research", "ops"]

    service.edit("risk", position=99)

    assert [dept.id for dept in service.list()] == ["research", "ops", "risk"]
    assert service.get("risk").position == 2


def test_a_bot_moves_into_a_department_at_a_clamped_position(
    service: Departments, root: Path
) -> None:
    for bot_id in ("analyst", "scout", "helper"):
        make_bot(root, bot_id)
    service.create("research")
    service.add_member("research", "analyst")
    service.add_member("research", "scout")

    outcome = service.move_bot("helper", "research", position=99)

    assert outcome.from_department is None
    assert outcome.to_department == "research"
    assert outcome.position == 2
    assert service.get("research").members == ["analyst", "scout", "helper"]


def test_moving_a_bot_out_of_its_department_clears_the_head(
    service: Departments, root: Path
) -> None:
    make_bot(root, "analyst")
    service.create("research")
    service.add_member("research", "analyst")
    service.edit("research", head="analyst")

    outcome = service.move_bot("analyst", None)

    assert outcome.from_department == "research"
    assert outcome.to_department is None
    assert service.get("research").head is None
    assert service.unassigned() == ["analyst"]


def test_moving_a_bot_into_a_missing_department_is_refused(
    service: Departments, root: Path
) -> None:
    make_bot(root, "analyst")
    service.create("research")
    service.add_member("research", "analyst")

    with pytest.raises(DepartmentNotFound):
        service.move_bot("analyst", "ops")

    assert service.get("research").members == ["analyst"]


# -- reading a broken or repaired file ------------------------------------------------------------


def test_a_member_whose_bot_is_gone_is_dropped_on_read(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    write_file(root, [department("research", ["analyst", "ghost"], head="ghost")])

    content = service.load()

    assert content.departments[0].members == ["analyst"]
    assert content.departments[0].head is None
    assert content.warnings == ["department 'research' named missing bot 'ghost'; it was dropped"]


def test_the_file_is_rewritten_only_by_the_next_write(service: Departments, root: Path) -> None:
    write_file(root, [department("research", ["ghost"])])
    before = (root / "departments.json").read_bytes()

    service.load()

    assert (root / "departments.json").read_bytes() == before


def test_a_duplicate_department_id_is_refused(service: Departments, root: Path) -> None:
    write_file(root, [department("research", []), department("research", [])])

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"


def test_a_bot_in_two_departments_is_refused(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    write_file(root, [department("research", ["analyst"]), department("ops", ["analyst"])])

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"


def test_a_head_that_is_not_a_member_is_refused(service: Departments, root: Path) -> None:
    make_bot(root, "analyst")
    write_file(root, [department("research", ["analyst"], head="scout")])

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"


def test_the_father_in_a_member_list_is_refused(service: Departments, root: Path) -> None:
    make_bot(root, "father")
    write_file(root, [department("research", ["father"])])

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"
    assert str(exc.value) == "the chief of staff is never a member of a department"


def test_a_file_with_another_schema_is_refused(service: Departments, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "departments.json").write_text(
        json.dumps({"schema": "vt.departments.v2", "departments": []}), encoding="utf-8"
    )

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"


def test_a_file_that_is_not_json_is_refused(service: Departments, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "departments.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"


def test_a_file_with_more_than_fifty_departments_is_refused(
    service: Departments, root: Path
) -> None:
    write_file(root, [department(f"dept-{index:02d}", []) for index in range(51)])

    with pytest.raises(BotInvalid) as exc:
        service.list()
    assert exc.value.reason == "departments"


def test_a_missing_file_means_no_departments(service: Departments) -> None:
    content = service.load()

    assert content.departments == []
    assert content.unassigned == []
    assert content.warnings == []


def test_a_missing_file_lists_every_bot_but_the_father_as_unassigned(
    service: Departments, root: Path
) -> None:
    make_bot(root, "father")
    make_bot(root, "scout")
    make_bot(root, "analyst")

    content = service.load()

    assert content.departments == []
    assert content.unassigned == ["analyst", "scout"]
    assert content.warnings == []
