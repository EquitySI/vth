"""The ``pbt departments`` commands: text, JSON, errors and help (Spec 31 sections 7.4, 7.5)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out


@pytest.fixture
def bots(home: Path) -> Path:
    """The bots root of the temporary home."""
    return home / "bots"


def make_bot(bots: Path, bot_id: str) -> None:
    """Write a bot directory with a ``bot.json``, as the store does."""
    directory = bots / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bot.json").write_text(
        json.dumps({"schema": "vt.bot.v1", "id": bot_id}), encoding="utf-8"
    )


def ok(out: Out) -> dict[str, Any]:
    """The ``data`` of a successful ``--json`` envelope."""
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    assert isinstance(envelope["data"], dict)
    return envelope["data"]


def error(out: Out) -> dict[str, Any]:
    """The ``error`` object of a failed ``--json`` envelope."""
    assert out.code == 1, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is False
    assert envelope["schema"] == "vt.error.v1"
    return envelope["error"]


# -- list -----------------------------------------------------------------------------------------


def test_departments_list_on_an_empty_home(pbt: Callable[..., Out]) -> None:
    data = ok(pbt("departments", "list", "--json"))

    assert data == {"items": [], "unassigned": []}


def test_departments_list_text_and_json(pbt: Callable[..., Out], bots: Path) -> None:
    make_bot(bots, "analyst")
    make_bot(bots, "scout")
    make_bot(bots, "helper")
    pbt("departments", "create", "research", "--json")
    pbt("departments", "create", "ops", "--json")

    data = ok(pbt("departments", "list", "--json"))
    assert [item["id"] for item in data["items"]] == ["research", "ops"]
    assert data["unassigned"] == ["analyst", "helper", "scout"]

    text = pbt("departments", "list")
    assert text.code == 0
    assert "ID" in text.stdout and "Name" in text.stdout
    assert "Head" in text.stdout and "Bots" in text.stdout
    assert "research" in text.stdout and "Research" in text.stdout


def test_departments_list_warns_about_a_missing_member(pbt: Callable[..., Out], bots: Path) -> None:
    make_bot(bots, "analyst")
    bots.mkdir(parents=True, exist_ok=True)
    (bots / "departments.json").write_text(
        json.dumps(
            {
                "schema": "vt.departments.v1",
                "departments": [
                    {
                        "id": "research",
                        "name": "Research",
                        "description": "",
                        "head": "ghost",
                        "members": ["analyst", "ghost"],
                        "created_at": "2026-11-22T05:00:00Z",
                        "updated_at": "2026-11-22T05:00:00Z",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    out = pbt("departments", "list", "--json")
    envelope = out.json()
    assert envelope["warnings"] == [
        "department 'research' named missing bot 'ghost'; it was dropped"
    ]
    assert envelope["data"]["items"][0]["members"] == ["analyst"]
    assert envelope["data"]["items"][0]["head"] is None


# -- show -----------------------------------------------------------------------------------------


def test_departments_show_text_and_json(pbt: Callable[..., Out]) -> None:
    ok(pbt("departments", "create", "research", "--json"))

    data = ok(pbt("departments", "show", "research", "--json"))
    assert data["id"] == "research"
    assert data["name"] == "Research"
    assert data["description"] == ""
    assert data["head"] is None
    assert data["members"] == []
    assert data["position"] == 0
    assert data["created_at"].endswith("Z")

    text = pbt("departments", "show", "research")
    assert text.code == 0
    assert "research" in text.stdout and "Research" in text.stdout


def test_departments_show_of_an_unknown_department(pbt: Callable[..., Out]) -> None:
    got = error(pbt("departments", "show", "nope", "--json"))

    assert got["code"] == "DEPARTMENT_NOT_FOUND"
    assert got["details"].get("reason") is None


# -- create ---------------------------------------------------------------------------------------


def test_departments_create_text_and_json(pbt: Callable[..., Out]) -> None:
    data = ok(
        pbt(
            "departments",
            "create",
            "research",
            "--name",
            "Research desk",
            "--description",
            "Ideas and backtests.",
            "--json",
        )
    )

    assert data["id"] == "research"
    assert data["name"] == "Research desk"
    assert data["description"] == "Ideas and backtests."
    assert data["members"] == [] and data["head"] is None
    assert data["position"] == 0

    text = pbt("departments", "create", "ops")
    assert text.code == 0
    assert "ops" in text.stdout


def test_departments_create_of_an_existing_id(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    got = error(pbt("departments", "create", "research", "--json"))

    assert got["code"] == "DEPARTMENT_EXISTS"


def test_departments_create_with_an_invalid_id(pbt: Callable[..., Out]) -> None:
    got = error(pbt("departments", "create", "Research", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "id"


def test_departments_create_past_fifty(pbt: Callable[..., Out]) -> None:
    for index in range(50):
        assert pbt("departments", "create", f"dept-{index:02d}", "--json").code == 0

    got = error(pbt("departments", "create", "dept-50", "--json"))

    assert got["code"] == "BOT_LIMIT"
    assert got["details"]["limit"] == "50"


# -- edit -----------------------------------------------------------------------------------------


def test_departments_edit_text_and_json(pbt: Callable[..., Out], bots: Path) -> None:
    make_bot(bots, "analyst")
    pbt("departments", "create", "research", "--json")
    bots.mkdir(parents=True, exist_ok=True)
    (bots / "departments.json").write_text(
        json.dumps(
            {
                "schema": "vt.departments.v1",
                "departments": [
                    {
                        "id": "research",
                        "name": "Research",
                        "description": "",
                        "head": None,
                        "members": ["analyst"],
                        "created_at": "2026-11-22T05:00:00Z",
                        "updated_at": "2026-11-22T05:00:00Z",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    data = ok(
        pbt(
            "departments",
            "edit",
            "research",
            "--name",
            "Research desk",
            "--description",
            "Ideas.",
            "--head",
            "analyst",
            "--json",
        )
    )
    assert data["name"] == "Research desk"
    assert data["description"] == "Ideas."
    assert data["head"] == "analyst"

    cleared = ok(pbt("departments", "edit", "research", "--clear-head", "--json"))
    assert cleared["head"] is None

    text = pbt("departments", "edit", "research", "--name", "Desk")
    assert text.code == 0
    assert "Desk" in text.stdout


def test_departments_edit_with_a_head_that_is_not_a_member(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    got = error(pbt("departments", "edit", "research", "--head", "analyst", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "head"


def test_departments_edit_with_a_head_and_a_cleared_head(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    got = error(
        pbt("departments", "edit", "research", "--head", "analyst", "--clear-head", "--json")
    )

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "options"


# -- delete ---------------------------------------------------------------------------------------


def test_departments_delete_text_and_json(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    data = ok(pbt("departments", "delete", "research", "--json"))
    assert data == {"id": "research", "deleted": True, "moved_to": None, "unassigned": []}

    text = pbt("departments", "create", "ops")
    assert text.code == 0
    deleted = pbt("departments", "delete", "ops")
    assert deleted.code == 0
    assert "Deleted department ops" in deleted.stdout


def test_departments_delete_of_an_unknown_department(pbt: Callable[..., Out]) -> None:
    got = error(pbt("departments", "delete", "nope", "--json"))

    assert got["code"] == "DEPARTMENT_NOT_FOUND"


def test_departments_delete_with_members_is_refused(pbt: Callable[..., Out], bots: Path) -> None:
    make_bot(bots, "analyst")
    pbt("departments", "create", "research", "--json")
    (bots / "departments.json").write_text(
        json.dumps(
            {
                "schema": "vt.departments.v1",
                "departments": [
                    {
                        "id": "research",
                        "name": "Research",
                        "description": "",
                        "head": None,
                        "members": ["analyst"],
                        "created_at": "2026-11-22T05:00:00Z",
                        "updated_at": "2026-11-22T05:00:00Z",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    got = error(pbt("departments", "delete", "research", "--json"))

    assert got["code"] == "DEPARTMENT_NOT_EMPTY"
    assert got["details"]["members"] == "analyst"


def test_departments_delete_with_a_move_target_and_a_force(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    got = error(pbt("departments", "delete", "research", "--move-to", "ops", "--force", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "options"


# -- the error codes of the spec ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("class_name", "code"),
    [
        ("BotNotFound", "BOT_NOT_FOUND"),
        ("BotExists", "BOT_EXISTS"),
        ("BotInvalid", "BOT_INVALID"),
        ("BotLimit", "BOT_LIMIT"),
        ("BotForbidden", "BOT_FORBIDDEN"),
        ("BotConfirmRequired", "BOT_CONFIRM_REQUIRED"),
        ("BotConflict", "BOT_CONFLICT"),
        ("BotBusy", "BOT_BUSY"),
        ("DepartmentNotFound", "DEPARTMENT_NOT_FOUND"),
        ("DepartmentExists", "DEPARTMENT_EXISTS"),
        ("DepartmentNotEmpty", "DEPARTMENT_NOT_EMPTY"),
    ],
)
def test_every_bot_error_class_has_its_code(class_name: str, code: str) -> None:
    from vector_trading.cli.runner import error_info
    from vector_trading.services.bots import errors as bot_errors

    cls = getattr(bot_errors, class_name)
    error_object, exit_code = error_info(cls("something went wrong"))

    assert error_object["code"] == code
    assert exit_code == 1


def test_the_error_text_names_the_code(pbt: Callable[..., Out]) -> None:
    out = pbt("departments", "show", "nope")

    assert out.code == 1
    assert "DEPARTMENT_NOT_FOUND" in out.stderr


# -- help -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ("departments", "list"),
        ("departments", "show"),
        ("departments", "create"),
        ("departments", "edit"),
        ("departments", "delete"),
    ],
)
def test_every_departments_command_has_working_help(
    pbt: Callable[..., Out], path: tuple[str, ...]
) -> None:
    out = pbt(*path, "--help")

    assert out.code == 0, out.stderr
    assert out.stdout.strip()


@pytest.mark.parametrize("path", [("departments",), ("bots",)])
def test_every_command_group_has_working_help(path: tuple[str, ...]) -> None:
    from typer.testing import CliRunner

    from vector_trading.cli.main import app

    result = CliRunner().invoke(app, [*path, "--help"])

    assert result.exit_code == 0, result.output
    assert result.stdout.strip()
