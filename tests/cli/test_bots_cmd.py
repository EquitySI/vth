"""The ``pbt bots`` commands: text, JSON, envelopes, errors and writes (Spec 31 sections 7.3, 7.5, 12.1)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import as_person
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.services.bots.ids import id_from_name

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

BOT_INFO_FIELDS = {
    "id",
    "name",
    "description",
    "kind",
    "enabled",
    "department",
    "is_head",
    "harness",
    "platform_access",
    "dir",
    "created_at",
    "updated_at",
    "template",
    "stats",
}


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


def envelope(out: Out) -> dict[str, Any]:
    """The whole ``--json`` envelope."""
    assert out.code == 0, out.stderr + out.stdout
    return out.json()


def make_bot(pbt: Callable[..., Out], bot_id: str, **options: str) -> dict[str, Any]:
    """Create a bot and return its BotInfo."""
    argv = ["bots", "create", bot_id]
    for key, value in options.items():
        argv.extend([f"--{key.replace('_', '-')}", value])
    return ok(pbt(*argv, "--json"))


# -- list -----------------------------------------------------------------------------------------


def test_bots_list_items_gain_the_status_fields(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst", description="Reads runs.")

    items = ok(pbt("bots", "list", "--json"))["items"]

    for item in items:
        assert BOT_INFO_FIELDS | {"avatar", "replying", "paused", "last_spoke_at"} == set(item)
        assert (item["replying"], item["paused"], item["last_spoke_at"]) == (False, False, None)
    assert items[1]["description"] == "Reads runs."
    assert "Status" in pbt("bots", "list").stdout.splitlines()[0]


def test_bots_list_on_an_empty_home_has_only_the_father(pbt: Callable[..., Out]) -> None:
    data = ok(pbt("bots", "list", "--json"))

    assert data["total"] == 1
    father = data["items"][0]
    assert father["id"] == "father"
    assert father["kind"] == "father"
    assert father["department"] is None
    assert father["is_head"] is False
    assert father["platform_access"] == "read"
    assert father["dir"] == "bots/father"
    assert father["stats"]["skills"] == 0
    assert set(father) == BOT_INFO_FIELDS | {"avatar", "replying", "paused", "last_spoke_at"}


def test_bots_list_text_has_the_columns_of_the_spec(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst", harness="claude", model="sonnet")

    out = pbt("bots", "list")

    assert out.code == 0
    for header in ("ID", "Name", "Department", "Harness", "Model", "Enabled"):
        assert header in out.stdout
    assert "father" in out.stdout and "analyst" in out.stdout
    assert "claude" in out.stdout and "sonnet" in out.stdout


def test_bots_list_orders_the_father_then_the_departments_then_the_rest(
    pbt: Callable[..., Out],
) -> None:
    pbt("departments", "create", "research", "--json")
    pbt("departments", "create", "ops", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")
    make_bot(pbt, "scout")
    pbt("bots", "move", "scout", "--department", "research", "--json")
    make_bot(pbt, "helper")

    data = ok(pbt("bots", "list", "--json"))

    assert [item["id"] for item in data["items"]] == ["father", "analyst", "scout", "helper"]
    assert data["items"][1]["department"] == "research"
    assert data["items"][3]["department"] is None


def test_bots_list_filters_by_department_and_by_unassigned(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")
    make_bot(pbt, "helper")

    members = ok(pbt("bots", "list", "--department", "research", "--json"))
    assert [item["id"] for item in members["items"]] == ["analyst"]

    rest = ok(pbt("bots", "list", "--unassigned", "--json"))
    assert [item["id"] for item in rest["items"]] == ["helper"]


def test_bots_list_refuses_two_filters_and_an_unknown_department(pbt: Callable[..., Out]) -> None:
    got = error(pbt("bots", "list", "--department", "research", "--unassigned", "--json"))
    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "options"

    got = error(pbt("bots", "list", "--department", "nope", "--json"))
    assert got["code"] == "DEPARTMENT_NOT_FOUND"


# -- show -----------------------------------------------------------------------------------------


def test_bots_show_text_and_json(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst", name="Analyst", description="Reads the runs.")

    data = ok(pbt("bots", "show", "analyst", "--json"))

    assert data["id"] == "analyst"
    assert data["name"] == "Analyst"
    assert data["description"] == "Reads the runs."
    assert data["kind"] == "bot"
    assert data["enabled"] is True
    assert data["harness"]["name"] is None
    assert data["harness"]["extra_args"] == []
    assert set(data["harness"]) == {"name", "model", "reasoning", "extra_args"}
    assert set(data["stats"]) == {
        "skills",
        "memory_files",
        "memory_bytes",
        "files",
        "files_bytes",
        "over_limit",
    }

    text = pbt("bots", "show", "analyst")
    assert text.code == 0
    assert "analyst" in text.stdout and "Analyst" in text.stdout


def test_bots_show_of_an_unknown_bot(pbt: Callable[..., Out]) -> None:
    got = error(pbt("bots", "show", "ghost", "--json"))

    assert got["code"] == "BOT_NOT_FOUND"


# -- create ---------------------------------------------------------------------------------------


def test_bots_create_text_and_json(pbt: Callable[..., Out]) -> None:
    data = ok(
        pbt(
            "bots",
            "create",
            "analyst",
            "--name",
            "Analyst",
            "--description",
            "Reads the runs.",
            "--harness",
            "claude",
            "--model",
            "sonnet",
            "--platform-access",
            "none",
            "--json",
        )
    )

    assert data["id"] == "analyst"
    assert data["name"] == "Analyst"
    assert data["harness"] == {
        "name": "claude",
        "model": "sonnet",
        "reasoning": None,
        "extra_args": [],
    }
    assert data["platform_access"] == "none"
    assert data["dir"] == "bots/analyst"

    text = pbt("bots", "create", "scout")
    assert text.code == 0
    assert "scout" in text.stdout


def test_bots_create_takes_the_name_from_the_id(pbt: Callable[..., Out]) -> None:
    data = ok(pbt("bots", "create", "risk-desk", "--json"))

    assert data["name"] == "Risk desk"


def test_bots_create_joins_a_department(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    data = ok(pbt("bots", "create", "analyst", "--department", "research", "--json"))

    assert data["department"] == "research"
    departments = ok(pbt("departments", "list", "--json"))
    assert departments["items"][0]["members"] == ["analyst"]


def test_bots_create_refuses_an_existing_id(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "create", "analyst", "--json"))

    assert got["code"] == "BOT_EXISTS"


def test_bots_create_refuses_a_bad_id_a_bad_harness_and_an_unknown_department(
    pbt: Callable[..., Out],
) -> None:
    got = error(pbt("bots", "create", "Analyst", "--json"))
    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "id"

    got = error(pbt("bots", "create", "analyst", "--harness", "nope", "--json"))
    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "harness"

    got = error(pbt("bots", "create", "analyst", "--department", "nope", "--json"))
    assert got["code"] == "DEPARTMENT_NOT_FOUND"


def test_bots_create_refuses_a_secret_in_an_extra_argument(
    pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    as_person(monkeypatch, "--arg", "api_key=abc")
    got = error(pbt("bots", "create", "analyst", "--arg", "api_key=abc", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "secret"


def test_bots_create_keeps_the_extra_arguments(
    pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    as_person(monkeypatch, "--arg=--yolo", "--arg=--sandbox")
    data = ok(pbt("bots", "create", "analyst", "--arg=--yolo", "--arg=--sandbox", "--json"))

    assert data["harness"]["extra_args"] == ["--yolo", "--sandbox"]


# -- edit -----------------------------------------------------------------------------------------


def test_bots_edit_text_and_json(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    data = ok(
        pbt(
            "bots",
            "edit",
            "analyst",
            "--name",
            "Analyst",
            "--description",
            "Reads the runs.",
            "--json",
        )
    )

    assert data["name"] == "Analyst"
    assert data["description"] == "Reads the runs."

    text = pbt("bots", "edit", "analyst", "--name", "Analyst")
    assert text.code == 0
    assert "analyst" in text.stdout


def test_bots_edit_without_an_option_is_refused(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "edit", "analyst", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "nothing"


def test_bots_edit_refuses_two_options_for_one_field(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "edit", "analyst", "--model", "sonnet", "--clear-model", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "options"


def test_bots_edit_clears_the_model_and_the_reasoning(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst", harness="claude", model="sonnet")

    data = ok(pbt("bots", "edit", "analyst", "--clear-model", "--clear-reasoning", "--json"))

    assert data["harness"]["model"] is None
    assert data["harness"]["reasoning"] is None


def test_bots_edit_of_the_father_refuses_the_access_and_the_arguments(
    pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    got = error(pbt("bots", "edit", "father", "--platform-access", "none", "--json"))
    assert got["code"] == "BOT_FORBIDDEN"
    assert got["details"]["reason"] == "father"

    as_person(monkeypatch, "--arg", "--yolo")
    got = error(pbt("bots", "edit", "father", "--arg", "--yolo", "--json"))
    assert got["code"] == "BOT_FORBIDDEN"
    assert got["details"]["reason"] == "father"


# -- enable and disable ---------------------------------------------------------------------------


def test_bots_enable_and_disable(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    disabled = ok(pbt("bots", "disable", "analyst", "--json"))
    assert disabled["enabled"] is False

    text = pbt("bots", "disable", "analyst")
    assert text.code == 0
    assert "Bot analyst is disabled" in text.stdout

    enabled = ok(pbt("bots", "enable", "analyst", "--json"))
    assert enabled["enabled"] is True

    text = pbt("bots", "enable", "analyst")
    assert text.code == 0
    assert "Bot analyst is enabled" in text.stdout


def test_bots_cannot_disable_the_father(pbt: Callable[..., Out]) -> None:
    got = error(pbt("bots", "disable", "father", "--json"))

    assert got["code"] == "BOT_FORBIDDEN"
    assert got["details"]["reason"] == "father"


# -- delete ---------------------------------------------------------------------------------------


def test_bots_delete_keeps_the_directory_in_the_trash(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    make_bot(pbt, "scout")

    data = ok(pbt("bots", "delete", "analyst", "--json"))

    assert data["id"] == "analyst"
    assert data["deleted"] is True
    assert data["purged"] is False
    assert data["trash"].startswith("bots/.trash/analyst.")

    text = pbt("bots", "delete", "scout")
    assert text.code == 0
    assert "Deleted bot scout (kept in bots/.trash/scout." in text.stdout


def test_bots_delete_with_purge_removes_the_directory(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    data = ok(pbt("bots", "delete", "analyst", "--purge", "--json"))

    assert data["purged"] is True
    assert data["trash"] is None


def test_bots_delete_takes_the_bot_out_of_its_department(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")

    ok(pbt("bots", "delete", "analyst", "--json"))

    departments = ok(pbt("departments", "list", "--json"))
    assert departments["items"][0]["members"] == []


def test_bots_cannot_delete_the_father(pbt: Callable[..., Out]) -> None:
    got = error(pbt("bots", "delete", "father", "--json"))

    assert got["code"] == "BOT_FORBIDDEN"
    assert got["details"]["reason"] == "father"


# -- move -----------------------------------------------------------------------------------------


def test_bots_move_text_and_json(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    pbt("departments", "create", "ops", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")

    data = ok(pbt("bots", "move", "analyst", "--department", "ops", "--json"))

    assert data["from"] == "research"
    assert data["to"] == "ops"
    assert data["position"] == 0
    assert data["bot"]["department"] == "ops"

    text = pbt("bots", "move", "analyst", "--department", "research")
    assert text.code == 0
    assert "Moved analyst from ops to research" in text.stdout


def test_bots_move_out_of_every_department(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")

    data = ok(pbt("bots", "move", "analyst", "--unassigned", "--json"))

    assert data["from"] == "research"
    assert data["to"] is None
    assert data["position"] is None
    assert data["bot"]["department"] is None


def test_bots_move_takes_a_position(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")
    make_bot(pbt, "scout")
    pbt("bots", "move", "analyst", "--department", "research", "--json")

    data = ok(pbt("bots", "move", "scout", "--department", "research", "--position", "0", "--json"))

    assert data["position"] == 0
    departments = ok(pbt("departments", "list", "--json"))
    assert departments["items"][0]["members"] == ["scout", "analyst"]


def test_bots_move_refuses_a_missing_option_and_an_unknown_department(
    pbt: Callable[..., Out],
) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "move", "analyst", "--json"))
    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "options"

    got = error(pbt("bots", "move", "analyst", "--department", "nope", "--json"))
    assert got["code"] == "DEPARTMENT_NOT_FOUND"


def test_bots_cannot_move_the_father(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")

    got = error(pbt("bots", "move", "father", "--department", "research", "--json"))

    assert got["code"] == "BOT_FORBIDDEN"
    assert got["details"]["reason"] == "father"
    assert got["message"] == "the chief of staff cannot be moved"


# -- agent ----------------------------------------------------------------------------------------


def test_bots_agent_show_returns_the_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    data = ok(pbt("bots", "agent", "show", "analyst", "--json"))

    assert data["bot_id"] == "analyst"
    assert data["text"].startswith("# Analyst")
    assert data["bytes"] == len(data["text"])
    assert len(data["sha256"]) == 64
    assert data["updated_at"].endswith("Z")

    text = pbt("bots", "agent", "show", "analyst")
    assert text.code == 0
    assert text.stdout.startswith("# Analyst")


def test_bots_agent_set_writes_the_standard_input(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    data = ok(pbt("bots", "agent", "set", "analyst", "-", "--json", input="# Custom\n"))

    assert data["bot_id"] == "analyst"
    assert data["bytes"] == len(b"# Custom\n")

    text = pbt("bots", "agent", "set", "analyst", "-", input="# Custom\n")
    assert text.code == 0
    assert "Saved AGENT.md of analyst (9 bytes)" in text.stdout

    shown = ok(pbt("bots", "agent", "show", "analyst", "--json"))
    assert shown["text"] == "# Custom\n"


def test_bots_agent_set_refuses_a_wrong_digest(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "agent", "set", "analyst", "-", "--if-match", "0" * 64, "--json"))

    assert got["code"] == "BOT_CONFLICT"


def test_bots_agent_set_accepts_the_current_digest(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    digest = ok(pbt("bots", "agent", "show", "analyst", "--json"))["sha256"]

    data = ok(pbt("bots", "agent", "set", "analyst", "-", "--if-match", digest, "--json"))

    assert data["sha256"] != digest


def test_bots_agent_reset_writes_the_default_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    pbt("bots", "agent", "set", "analyst", "-", input="# Custom\n")

    data = ok(pbt("bots", "agent", "reset", "analyst", "--json"))

    assert data["bytes"] > 0
    shown = ok(pbt("bots", "agent", "show", "analyst", "--json"))
    assert shown["text"].startswith("# Analyst")


# -- skills ---------------------------------------------------------------------------------------


def test_bots_skills_set_show_list_and_delete(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    skill = "---\nname: weekly\ndescription: Write the weekly report.\n---\n\n# Weekly\n"

    written = ok(pbt("bots", "skills", "set", "analyst", "weekly", "-", "--json", input=skill))
    assert written["name"] == "weekly"
    assert written["description"] == "Write the weekly report."
    assert written["created"] is True

    shown = ok(pbt("bots", "skills", "show", "analyst", "weekly", "--json"))
    assert shown["text"] == skill
    assert shown["sha256"] == written["sha256"]

    listed = ok(pbt("bots", "skills", "list", "analyst", "--json"))
    assert [item["name"] for item in listed["items"]] == ["schedules", "weekly"]
    weekly = next(item for item in listed["items"] if item["name"] == "weekly")
    assert weekly["valid"] is True
    assert weekly["problem"] is None

    text = pbt("bots", "skills", "show", "analyst", "weekly")
    assert text.code == 0
    assert text.stdout.startswith("---")

    deleted = ok(pbt("bots", "skills", "delete", "analyst", "weekly", "--json"))
    assert deleted == {"bot_id": "analyst", "name": "weekly", "deleted": True}

    daily = "---\nname: daily\ndescription: The daily report.\n---\n\n# Daily\n"
    ok(pbt("bots", "skills", "set", "analyst", "daily", "-", "--json", input=daily))
    text = pbt("bots", "skills", "delete", "analyst", "daily")
    assert text.code == 0
    assert "Deleted skill daily of analyst" in text.stdout


def test_bots_skills_set_refuses_a_broken_front_matter(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(
        pbt("bots", "skills", "set", "analyst", "weekly", "-", "--json", input="no front\n")
    )

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "frontmatter"


def test_bots_skills_list_reports_an_invalid_skill(pbt: Callable[..., Out], home: Path) -> None:
    make_bot(pbt, "analyst")
    directory = home / "bots" / "analyst" / ".agents" / "skills" / "broken"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text("no front matter\n", encoding="utf-8")

    listed = ok(pbt("bots", "skills", "list", "analyst", "--json"))

    assert listed["items"][0]["name"] == "broken"
    assert listed["items"][0]["valid"] is False
    assert listed["items"][0]["problem"]


# -- memory ---------------------------------------------------------------------------------------


def test_bots_memory_list_show_and_append(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    listed = ok(pbt("bots", "memory", "list", "analyst", "--json"))
    assert [item["file"] for item in listed["items"]] == ["MEMORY.md"]
    assert listed["limit_bytes"] == 1048576
    assert listed["over_limit"] is False

    appended = ok(pbt("bots", "memory", "append", "analyst", "read the runs", "--json"))
    assert appended["file"] == "MEMORY.md"
    assert appended["line"].endswith(": read the runs")

    text = pbt("bots", "memory", "append", "analyst", "and the weekly report")
    assert text.code == 0
    assert text.stdout.strip().endswith(": and the weekly report")

    shown = ok(pbt("bots", "memory", "show", "analyst", "--json"))
    assert shown["file"] == "MEMORY.md"
    assert "read the runs" in shown["text"]


def test_bots_memory_set_and_delete(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    written = ok(
        pbt("bots", "memory", "set", "analyst", "notes.md", "-", "--json", input="a note\n")
    )
    assert written["file"] == "notes.md"
    assert written["created"] is True

    shown = ok(pbt("bots", "memory", "show", "analyst", "notes.md", "--json"))
    assert shown["text"] == "a note\n"

    deleted = ok(pbt("bots", "memory", "delete", "analyst", "notes.md", "--json"))
    assert deleted == {"bot_id": "analyst", "file": "notes.md", "deleted": True}


def test_bots_memory_delete_refuses_the_index(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "memory", "delete", "analyst", "MEMORY.md", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "memory-index"


def test_bots_memory_append_refuses_a_second_line(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(pbt("bots", "memory", "append", "analyst", "one\ntwo", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "text"


# -- files ----------------------------------------------------------------------------------------


def test_bots_files_write_read_list_and_delete(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    written = ok(
        pbt("bots", "files", "write", "analyst", "notes.txt", "-", "--json", input="hello\n")
    )
    assert written["path"] == "notes.txt"
    assert written["bytes"] == 6
    assert written["created"] is True

    read = ok(pbt("bots", "files", "read", "analyst", "notes.txt", "--json"))
    assert read["encoding"] == "utf-8"
    assert read["content"] == "hello\n"

    text = pbt("bots", "files", "read", "analyst", "notes.txt")
    assert text.code == 0
    assert text.stdout == "hello\n"

    listed = ok(pbt("bots", "files", "list", "analyst", "--json"))
    assert [item["name"] for item in listed["items"]] == ["notes.txt"]
    assert listed["items"][0]["type"] == "file"
    assert listed["limit_bytes"] == 209715200

    deleted = ok(pbt("bots", "files", "delete", "analyst", "notes.txt", "--json"))
    assert deleted == {"bot_id": "analyst", "path": "notes.txt", "deleted": True}


def test_bots_files_write_creates_the_parents(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    ok(pbt("bots", "files", "write", "analyst", "reports/2026/notes.txt", "-", "--json", input="x"))

    listed = ok(pbt("bots", "files", "list", "analyst", "--json"))
    assert [item["name"] for item in listed["items"]] == ["reports"]
    assert listed["items"][0]["type"] == "dir"


def test_bots_files_read_refuses_a_binary_file_without_base64(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    encoded = "AAECAw=="
    ok(
        pbt(
            "bots",
            "files",
            "write",
            "analyst",
            "blob.bin",
            "-",
            "--base64",
            "--json",
            input=encoded,
        )
    )

    got = error(pbt("bots", "files", "read", "analyst", "blob.bin", "--json"))
    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "binary"

    read = ok(pbt("bots", "files", "read", "analyst", "blob.bin", "--base64", "--json"))
    assert read["encoding"] == "base64"
    assert read["content"] == encoded


def test_bots_files_delete_refuses_a_full_directory(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(pbt("bots", "files", "write", "analyst", "reports/notes.txt", "-", "--json", input="x"))

    got = error(pbt("bots", "files", "delete", "analyst", "reports", "--json"))
    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "not-empty"

    deleted = ok(pbt("bots", "files", "delete", "analyst", "reports", "--recursive", "--json"))
    assert deleted["deleted"] is True


# -- audit ----------------------------------------------------------------------------------------


def test_bots_audit_lists_the_mutations_newest_first(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")

    data = ok(pbt("bots", "audit", "--json"))

    commands = [item["command"] for item in data["items"]]
    assert "bots create" in commands
    assert "bots move" in commands
    assert data["total"] == len(data["items"])
    assert data["items"][0]["kind"] == "mutation"
    assert data["items"][0]["actor"] == "user"
    assert data["items"][0]["target"] == "analyst"


def test_bots_audit_filters_by_actor_and_target(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    by_target = ok(pbt("bots", "audit", "--target", "analyst", "--json"))
    assert by_target["items"]
    assert all(item["target"] == "analyst" for item in by_target["items"])

    by_actor = ok(pbt("bots", "audit", "--actor", "nobody", "--json"))
    assert by_actor["items"] == []


def test_bots_audit_refuses_a_limit_out_of_range(pbt: Callable[..., Out]) -> None:
    got = error(pbt("bots", "audit", "--limit", "0", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "limit"


def test_bots_audit_text_has_the_columns(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    out = pbt("bots", "audit")

    assert out.code == 0
    for header in ("Time", "Actor", "Origin", "Command", "Target", "Result"):
        assert header in out.stdout


# -- the writes stay inside the bots directory ----------------------------------------------------


def _files(root: Path) -> dict[str, tuple[int, int]]:
    """Every file below the root with its size and its modification time."""
    found: dict[str, tuple[int, int]] = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        info = path.stat()
        found[str(path)] = (info.st_size, info.st_mtime_ns)
    return found


def test_bots_writes_stay_inside(home: Path, pbt: Callable[..., Out]) -> None:
    before = _files(home)

    pbt("bots", "list", "--json")
    pbt("departments", "create", "research", "--json")
    pbt("bots", "create", "analyst", "--department", "research", "--json")
    pbt("bots", "edit", "analyst", "--name", "Analyst", "--json")
    pbt("bots", "move", "analyst", "--department", "research", "--json")
    pbt("bots", "agent", "set", "analyst", "-", "--json", input="# Custom\n")
    pbt("bots", "agent", "reset", "analyst", "--json")
    pbt("bots", "skills", "set", "analyst", "weekly", "-", "--json", input="---\nname: w\n---\n")
    pbt("bots", "skills", "delete", "analyst", "weekly", "--json")
    pbt("bots", "memory", "append", "analyst", "a note", "--json")
    pbt("bots", "memory", "set", "analyst", "notes.md", "-", "--json", input="a note\n")
    pbt("bots", "memory", "delete", "analyst", "notes.md", "--json")
    pbt("bots", "files", "write", "analyst", "notes.txt", "-", "--json", input="hello\n")
    pbt("bots", "files", "delete", "analyst", "notes.txt", "--json")
    pbt("bots", "audit", "--json")
    pbt("bots", "delete", "analyst", "--json")
    pbt("departments", "delete", "research", "--force", "--json")

    after = _files(home)
    changed = [path for path, info in after.items() if before.get(path) != info]
    assert changed, "the commands wrote nothing"
    outside = [path for path in changed if not path.startswith(str(home / "bots") + "/")]
    assert not outside, f"files written outside the bots directory: {outside}"


# -- the envelope of the father -------------------------------------------------------------------


def test_bots_list_creates_the_father_on_a_fresh_home(pbt: Callable[..., Out], home: Path) -> None:
    result = envelope(pbt("bots", "list", "--json"))

    assert result["ok"] is True
    assert result["schema"] == "vt.bots.list.v1"
    assert (home / "bots" / "father" / "AGENTS.md").is_file()
    assert (home / "bots" / "father" / "bot.json").is_file()


def test_bots_help_of_every_command(pbt: Callable[..., Out]) -> None:
    for path in (
        ["bots", "list", "--help"],
        ["bots", "show", "--help"],
        ["bots", "create", "--help"],
        ["bots", "edit", "--help"],
        ["bots", "enable", "--help"],
        ["bots", "disable", "--help"],
        ["bots", "delete", "--help"],
        ["bots", "move", "--help"],
        ["bots", "audit", "--help"],
        ["bots", "agent", "show", "--help"],
        ["bots", "agent", "set", "--help"],
        ["bots", "agent", "reset", "--help"],
        ["bots", "skills", "list", "--help"],
        ["bots", "skills", "show", "--help"],
        ["bots", "skills", "set", "--help"],
        ["bots", "skills", "delete", "--help"],
        ["bots", "memory", "list", "--help"],
        ["bots", "memory", "show", "--help"],
        ["bots", "memory", "set", "--help"],
        ["bots", "memory", "append", "--help"],
        ["bots", "memory", "delete", "--help"],
        ["bots", "files", "list", "--help"],
        ["bots", "files", "read", "--help"],
        ["bots", "files", "write", "--help"],
        ["bots", "files", "delete", "--help"],
    ):
        out = pbt(*path)
        assert out.code == 0, path
        assert out.stdout.strip(), path


def test_the_list_and_show_carry_the_avatar(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(pbt("bots", "avatar", "analyst", "--style", "4", "--json"))
    avatar = {"style": 4, "tint": None, "custom": None, "picture": None}

    assert ok(pbt("bots", "show", "analyst", "--json"))["avatar"] == avatar
    items = {item["id"]: item for item in ok(pbt("bots", "list", "--json"))["items"]}
    assert items["analyst"]["avatar"] == avatar
    assert set(items["father"]["avatar"]) == {"style", "tint", "custom", "picture"}


def test_bots_json_envelope_has_the_shape_of_the_spec(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    result = envelope(pbt("bots", "show", "analyst", "--json"))

    assert list(result) == ["ok", "schema", "data"]
    assert result["schema"] == "vt.bots.show.v1"
    assert json.dumps(result)  # the envelope is plain JSON


@pytest.mark.parametrize(
    "argv",
    [
        ["bots", "list"],
        ["bots", "show", "father"],
        ["bots", "edit", "analyst", "--name", "A"],
        ["bots", "enable", "analyst"],
        ["bots", "disable", "analyst"],
        ["bots", "delete", "analyst"],
        ["bots", "move", "analyst", "--unassigned"],
        ["bots", "agent", "show", "analyst"],
        ["bots", "skills", "list", "analyst"],
        ["bots", "memory", "list", "analyst"],
        ["bots", "memory", "show", "analyst"],
        ["bots", "files", "list", "analyst"],
        ["bots", "audit"],
    ],
)
def test_every_bots_command_answers_in_text(pbt: Callable[..., Out], argv: list[str]) -> None:
    make_bot(pbt, "analyst")
    out = pbt(*argv)

    assert out.code == 0, out.stderr + out.stdout
    assert out.stdout.strip()


# -- an id made from the name (D-130) -------------------------------------------------------------


def test_bots_create_without_an_id_makes_one_from_the_name(pbt: Callable[..., Out]) -> None:
    first = ok(pbt("bots", "create", "--name", "Đầu tư", "--json"))
    second = ok(pbt("bots", "create", "--name", "Đầu tư", "--json"))
    reserved = ok(pbt("bots", "create", "--name", "Father", "--json"))

    assert [first["id"], second["id"], reserved["id"]] == ["dau-tu", "dau-tu-2", "father-2"]
    assert first["name"] == "Đầu tư"


def test_bots_create_without_an_id_takes_the_name_of_the_template(
    pbt: Callable[..., Out],
) -> None:
    templates = ok(pbt("bots", "templates", "list", "--json"))["items"]
    template = templates[0]

    made = ok(pbt("bots", "create", "--template", template["id"], "--json"))
    named = ok(pbt("bots", "create", "--template", template["id"], "--name", "Mine", "--json"))

    assert made["id"] == id_from_name(template["name"], set())
    assert made["name"] == template["name"]
    assert named["id"] == "mine"


def test_bots_create_without_an_id_or_a_name_is_refused(pbt: Callable[..., Out]) -> None:
    got = error(pbt("bots", "create", "--json"))

    assert got["code"] == "BOT_INVALID"
    assert got["details"]["reason"] == "name"
    assert got["message"] == "give the bot a name or an id"
    assert ok(pbt("bots", "list", "--json"))["total"] == 1


def test_bots_create_without_an_id_skips_a_folder_that_is_not_a_bot(
    pbt: Callable[..., Out], home: Path
) -> None:
    ok(pbt("bots", "list", "--json"))
    (home / "bots" / "analyst").mkdir()

    made = ok(pbt("bots", "create", "--name", "Analyst", "--json"))

    assert made["id"] == "analyst-2"


def test_bots_create_without_an_id_with_a_department_and_a_bad_name(
    pbt: Callable[..., Out],
) -> None:
    ok(pbt("departments", "create", "research", "--json"))

    made = ok(pbt("bots", "create", "--name", "Scout", "--department", "research", "--json"))
    assert (made["id"], made["department"]) == ("scout", "research")
    assert error(pbt("bots", "create", "--name", " ", "--json"))["code"] == "BOT_INVALID"
    assert ok(pbt("bots", "list", "--json"))["total"] == 2
