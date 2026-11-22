"""Tests for bot content: AGENT.md, skills, memory and files (Spec 31 section 13.1)."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots.builtin import builtins_for
from vector_trading.services.bots.content import (
    MAX_AGENT_BYTES,
    MAX_FILE_BYTES,
    MAX_MEMORY_APPEND_TEXT,
    MAX_MEMORY_BYTES,
    MAX_MEMORY_FILE_BYTES,
    MAX_MEMORY_FILES,
    MAX_SKILL_BYTES,
    MAX_SKILLS,
    BotContent,
)
from vector_trading.services.bots.defaults import BOT_AGENT_MD, CHIEF_AGENT_MD
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotConflict,
    BotForbidden,
    BotInvalid,
    BotLimit,
)
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.store import BotStore

FIXED = datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)
FIXED_TEXT = "2026-11-22T05:00:00Z"


class Clock:
    """An injected aware UTC clock."""

    def __init__(self, moment: datetime = FIXED) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


def _content(tmp_path: Path) -> BotContent:
    store = BotStore(tmp_path, Clock())
    store.ensure_father()
    store.create("analyst", name="Analyst", description="Reads runs.")
    return BotContent(store)


def _content_org(tmp_path: Path) -> BotContent:
    root = tmp_path / "bots"
    departments = Departments(root, Clock())
    store = BotStore(tmp_path, Clock(), departments)
    store.ensure_father()
    departments.create("research")
    store.create("lead", department="research")
    store.create("scout", department="research")
    departments.edit("research", head="lead")
    return BotContent(store)


def _digest(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def _skill_text(name: str, description: str = "Does one thing.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n"


def _write_skill(root: Path, name: str) -> None:
    directory = root / "bots" / "analyst" / "skills" / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(_skill_text(name), encoding="utf-8")


def test_frontmatter_parser_accepts_the_supported_subset() -> None:
    assert parse("---\nname: weekly-report\ndescription: Write it.\n---\nbody\n") == {
        "name": "weekly-report",
        "description": "Write it.",
    }
    assert parse('---\nname: x\nsub-key_2: "say \\"hi\\" and \\\\ bye"\n---\n') == {
        "name": "x",
        "sub-key_2": 'say "hi" and \\ bye',
    }
    assert parse("---\n\nname: x\n\ndescription: a: b\n---") == {
        "name": "x",
        "description": "a: b",
    }
    assert parse("---\nname: x\ndescription:\n---\n") == {"name": "x", "description": ""}


@pytest.mark.parametrize(
    "text",
    [
        "name: x\ndescription: y\n---\n",
        "---\nname: x\ndescription: y\n",
        "---\ntags:\n  - a\n---\n",
        "---\nName: x\n---\n",
        "---\nna me: x\n---\n",
        "---\njust text\n---\n",
    ],
)
def test_frontmatter_parser_rejects_everything_else(text: str) -> None:
    with pytest.raises(BotInvalid) as caught:
        parse(text)
    assert caught.value.reason == "frontmatter"


def test_agent_show_set_reset_and_if_match(tmp_path: Path) -> None:
    content = _content(tmp_path)
    agent = tmp_path / "bots" / "analyst" / "AGENT.md"

    shown = content.agent_show("analyst")
    assert shown["text"] == BOT_AGENT_MD.format(name="Analyst", description="Reads runs.")
    assert shown["bytes"] == len(shown["text"].encode("utf-8"))
    assert shown["sha256"] == _digest(shown["text"])
    assert shown["updated_at"]

    text = "# Analyst\n\nReads the runs.\n"
    saved = content.agent_set("analyst", text)
    assert saved == {
        "bot_id": "analyst",
        "bytes": len(text),
        "sha256": _digest(text),
        "updated_at": FIXED_TEXT,
    }
    assert agent.read_text(encoding="utf-8") == text
    if os.name == "posix":
        assert stat.S_IMODE(agent.stat().st_mode) == 0o600

    with pytest.raises(BotConflict) as caught:
        content.agent_set("analyst", "other\n", if_match="0" * 64)
    assert caught.value.details["current"] == _digest(text)

    assert content.agent_set("analyst", "next\n", if_match=_digest(text))["bytes"] == 5
    assert content.agent_show("analyst")["text"] == "next\n"

    with pytest.raises(BotInvalid) as caught:
        content.agent_set("analyst", "x" * (MAX_AGENT_BYTES + 1))
    assert caught.value.reason == "size"
    assert caught.value.details["limit"] == "agent_bytes"

    with pytest.raises(BotInvalid) as caught:
        content.agent_set("analyst", "a\x00b")
    assert caught.value.reason == "content"

    assert content.agent_reset("analyst")["sha256"] == _digest(
        BOT_AGENT_MD.format(name="Analyst", description="Reads runs.")
    )
    assert agent.read_text(encoding="utf-8") == BOT_AGENT_MD.format(
        name="Analyst", description="Reads runs."
    )

    assert content.agent_reset("father")["sha256"] == _digest(CHIEF_AGENT_MD)
    father_agent = tmp_path / "bots" / "father" / "AGENT.md"
    assert father_agent.read_text(encoding="utf-8") == CHIEF_AGENT_MD


def test_skills_set_list_show_delete_and_frontmatter_rules(tmp_path: Path) -> None:
    content = _content(tmp_path)
    text = _skill_text("weekly-report", "Write the weekly report.")

    saved = content.skills_set("analyst", "weekly-report", text)
    assert saved == {
        "bot_id": "analyst",
        "name": "weekly-report",
        "description": "Write the weekly report.",
        "bytes": len(text),
        "sha256": _digest(text),
        "updated_at": FIXED_TEXT,
        "created": True,
    }
    assert (tmp_path / "bots" / "analyst" / "skills" / "weekly-report" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == text

    shown = content.skills_show("analyst", "weekly-report")
    assert shown["text"] == text
    assert shown["description"] == "Write the weekly report."

    content.skills_set("analyst", "alpha", _skill_text("alpha", "First."))
    listed = content.skills_list("analyst")
    assert [item["name"] for item in listed["items"]] == [
        "alpha",
        "schedules",
        "weekly-report",
    ]
    assert all(item["valid"] for item in listed["items"])

    assert (
        content.skills_set("analyst", "alpha", _skill_text("alpha", "First."))["created"] is False
    )

    with pytest.raises(BotConflict) as caught:
        content.skills_set("analyst", "alpha", _skill_text("alpha"), if_match="0" * 64)
    assert caught.value.details["current"] == _digest(_skill_text("alpha", "First."))

    invalid = [
        "---\nname: other\ndescription: Fine.\n---\n",
        "---\nname: alpha\n---\n",
        "---\nname: alpha\ndescription: " + "x" * 301 + "\n---\n",
        "---\nname: alpha\ndescription:\n  - one\n---\n",
        "---\nname: alpha\ndescription: Fine.\n",
    ]
    for text in invalid:
        with pytest.raises(BotInvalid) as caught:
            content.skills_set("analyst", "alpha", text)
        assert caught.value.reason == "frontmatter"

    with pytest.raises(BotInvalid) as caught:
        content.skills_set("analyst", "Bad", _skill_text("Bad"))
    assert caught.value.reason == "name"
    with pytest.raises(BotInvalid) as caught:
        content.skills_show("analyst", "Bad")
    assert caught.value.reason == "name"
    with pytest.raises(BotInvalid) as caught:
        content.skills_show("analyst", "missing")
    assert caught.value.reason == "missing"

    broken = tmp_path / "bots" / "analyst" / "skills" / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("# no front-matter\n", encoding="utf-8")
    items = content.skills_list("analyst")["items"]
    assert [item["name"] for item in items] == ["alpha", "broken", "schedules", "weekly-report"]
    assert items[1]["valid"] is False
    assert items[1]["problem"]
    assert items[3]["valid"] is True
    with pytest.raises(BotInvalid):
        content.skills_show("analyst", "broken")

    extra = tmp_path / "bots" / "analyst" / "skills" / "alpha" / "notes.txt"
    extra.write_text("kept with the skill\n", encoding="utf-8")
    assert content.skills_delete("analyst", "alpha") == {
        "bot_id": "analyst",
        "name": "alpha",
        "deleted": True,
    }
    assert not (tmp_path / "bots" / "analyst" / "skills" / "alpha").exists()
    with pytest.raises(BotInvalid):
        content.skills_delete("analyst", "alpha")


def test_skills_list_and_show_report_the_builtins_of_the_role(tmp_path: Path) -> None:
    content = _content(tmp_path)
    builtin = builtins_for("worker", "analyst", None)[0]

    items = content.skills_list("analyst")["items"]
    assert items == [
        {
            "name": "schedules",
            "description": builtin.description,
            "bytes": len(builtin.text.encode("utf-8")),
            "sha256": _digest(builtin.text),
            "updated_at": None,
            "valid": True,
            "problem": None,
            "builtin": True,
            "replaces_builtin": False,
        }
    ]

    shown = content.skills_show("analyst", "schedules")
    assert shown == {
        "bot_id": "analyst",
        "name": "schedules",
        "description": builtin.description,
        "text": builtin.text,
        "bytes": len(builtin.text.encode("utf-8")),
        "sha256": _digest(builtin.text),
        "updated_at": None,
        "builtin": True,
    }

    org = _content_org(tmp_path / "org")
    assert [item["name"] for item in org.skills_list("lead")["items"]] == [
        "manage-department",
        "schedules",
    ]
    assert [item["name"] for item in org.skills_list("scout")["items"]] == ["schedules"]
    assert [item["name"] for item in org.skills_list("father")["items"]] == [
        "manage-bots",
        "platform",
        "schedules",
    ]
    head_skill = org.skills_show("lead", "manage-department")
    assert head_skill["description"] == (
        "Manage the bots and schedules of the department research as its head."
    )
    assert "You are the head of `research`." in head_skill["text"]


def test_a_user_skill_replaces_a_builtin_and_delete_refuses_the_builtin(
    tmp_path: Path,
) -> None:
    content = _content(tmp_path)
    text = _skill_text("schedules", "Mine.")

    content.skills_set("analyst", "schedules", text)
    items = content.skills_list("analyst")["items"]
    assert len(items) == 1
    assert items[0]["name"] == "schedules"
    assert items[0]["builtin"] is False
    assert items[0]["replaces_builtin"] == "schedules"
    shown = content.skills_show("analyst", "schedules")
    assert shown["builtin"] is False
    assert shown["text"] == text

    content.skills_delete("analyst", "schedules")
    with pytest.raises(BotInvalid) as caught:
        content.skills_delete("analyst", "schedules")
    assert caught.value.reason == "builtin"
    assert str(caught.value) == (
        "skill 'schedules' is built in; write a skill with the same name to replace it"
    )


def test_skills_limits(tmp_path: Path) -> None:
    content = _content(tmp_path)
    for index in range(MAX_SKILLS):
        _write_skill(tmp_path, f"skill-{index:02d}")
    with pytest.raises(BotLimit) as caught:
        content.skills_set("analyst", "extra", _skill_text("extra"))
    assert caught.value.details["limit"] == "skills"
    assert content.skills_set("analyst", "skill-00", _skill_text("skill-00"))["created"] is False

    with pytest.raises(BotInvalid) as caught:
        content.skills_set("analyst", "skill-00", "x" * (MAX_SKILL_BYTES + 1))
    assert caught.value.reason == "size"
    assert caught.value.details["limit"] == "skill_bytes"


def test_memory_append_show_and_list(tmp_path: Path) -> None:
    content = _content(tmp_path)
    memory = tmp_path / "bots" / "analyst" / "memory"

    appended = content.memory_append("analyst", "looked at the runs")
    assert appended == {
        "bot_id": "analyst",
        "file": "MEMORY.md",
        "line": "- 2026-11-22: looked at the runs",
        "bytes": len("# Memory\n- 2026-11-22: looked at the runs\n"),
        "sha256": _digest("# Memory\n- 2026-11-22: looked at the runs\n"),
        "updated_at": FIXED_TEXT,
    }
    assert (memory / "MEMORY.md").read_text(encoding="utf-8") == (
        "# Memory\n- 2026-11-22: looked at the runs\n"
    )

    content.memory_append("analyst", "first note", file="notes.md")
    assert (memory / "notes.md").read_text(encoding="utf-8") == "- 2026-11-22: first note\n"

    (memory / "plain.md").write_text("abc", encoding="utf-8")
    content.memory_append("analyst", "second", file="plain.md")
    assert (memory / "plain.md").read_text(encoding="utf-8") == "abc\n- 2026-11-22: second\n"

    shown = content.memory_show("analyst")
    assert shown["file"] == "MEMORY.md"
    assert shown["text"].startswith("# Memory\n")
    assert content.memory_show("analyst", "notes.md")["text"] == "- 2026-11-22: first note\n"

    listed = content.memory_list("analyst")
    assert [item["file"] for item in listed["items"]] == [
        "MEMORY.md",
        "notes.md",
        "plain.md",
    ]
    assert listed["limit_bytes"] == MAX_MEMORY_BYTES
    assert listed["total_bytes"] == sum(item["bytes"] for item in listed["items"])
    assert listed["over_limit"] is False

    for bad in ["", "two\nlines", "carriage\rreturn", "x" * (MAX_MEMORY_APPEND_TEXT + 1)]:
        with pytest.raises(BotInvalid) as caught:
            content.memory_append("analyst", bad)
        assert caught.value.reason == "text"


def test_memory_limits_and_index_protection(tmp_path: Path) -> None:
    content = _content(tmp_path)
    memory = tmp_path / "bots" / "analyst" / "memory"

    with pytest.raises(BotLimit) as caught:
        content.memory_set("analyst", "MEMORY.md", "x" * (MAX_MEMORY_FILE_BYTES + 1))
    assert caught.value.details["limit"] == "memory_file_bytes"

    for index in range(MAX_MEMORY_FILES - 1):
        (memory / f"note-{index:03d}.md").write_text("note\n", encoding="utf-8")
    with pytest.raises(BotLimit) as caught:
        content.memory_set("analyst", "one-more.md", "note\n")
    assert caught.value.details["limit"] == "memory_files"
    assert content.memory_set("analyst", "note-000.md", "changed\n")["created"] is False

    with pytest.raises(BotInvalid) as caught:
        content.memory_delete("analyst", "MEMORY.md")
    assert caught.value.reason == "memory-index"
    assert (memory / "MEMORY.md").exists()

    assert content.memory_delete("analyst", "note-000.md") == {
        "bot_id": "analyst",
        "file": "note-000.md",
        "deleted": True,
    }
    assert not (memory / "note-000.md").exists()


def test_memory_writes_are_refused_while_the_tree_is_over_limit(tmp_path: Path) -> None:
    content = _content(tmp_path)
    memory = tmp_path / "bots" / "analyst" / "memory"

    huge = memory / "huge.md"
    huge.write_bytes(b"x" * (MAX_MEMORY_FILE_BYTES + 1))
    with pytest.raises(BotLimit) as caught:
        content.memory_set("analyst", "MEMORY.md", "# Memory\n")
    assert caught.value.details["limit"] == "memory_file_bytes"
    assert content.memory_list("analyst")["over_limit"] is True
    huge.unlink()
    assert content.memory_set("analyst", "MEMORY.md", "# Memory\n")["created"] is False

    for index in range(MAX_MEMORY_FILES):
        (memory / f"note-{index:03d}.md").write_text("note\n", encoding="utf-8")
    with pytest.raises(BotLimit) as caught:
        content.memory_set("analyst", "MEMORY.md", "# Memory\n")
    assert caught.value.details["limit"] == "memory_files"
    (memory / "note-000.md").unlink()
    assert content.memory_set("analyst", "MEMORY.md", "# Memory\n")["created"] is False


def test_memory_total_limit_counts_a_hand_written_tree(tmp_path: Path) -> None:
    content = _content(tmp_path)
    memory = tmp_path / "bots" / "analyst" / "memory"
    block = "x" * MAX_MEMORY_FILE_BYTES
    for index in range(16):
        (memory / f"big-{index:02d}.md").write_text(block, encoding="utf-8")

    listed = content.memory_list("analyst")
    assert listed["over_limit"] is True
    assert listed["total_bytes"] > MAX_MEMORY_BYTES

    with pytest.raises(BotLimit) as caught:
        content.memory_set("analyst", "small.md", "x")
    assert caught.value.details["limit"] == "memory_bytes"

    for index in range(16):
        (memory / f"big-{index:02d}.md").unlink()
    assert content.memory_set("analyst", "small.md", "x")["created"] is True
    assert content.memory_list("analyst")["over_limit"] is False


def test_files_text_base64_and_if_match(tmp_path: Path) -> None:
    content = _content(tmp_path)

    saved = content.files_write("analyst", "reports/2026/a.txt", "hello\n")
    assert saved == {
        "bot_id": "analyst",
        "path": "reports/2026/a.txt",
        "bytes": 6,
        "sha256": _digest("hello\n"),
        "updated_at": FIXED_TEXT,
        "created": True,
    }
    read = content.files_read("analyst", "reports/2026/a.txt")
    assert read["encoding"] == "utf-8"
    assert read["content"] == "hello\n"
    assert read["bytes"] == 6
    if os.name == "posix":
        reports = tmp_path / "bots" / "analyst" / "files" / "reports"
        assert stat.S_IMODE(reports.stat().st_mode) == 0o700
        assert stat.S_IMODE((reports / "2026").stat().st_mode) == 0o700

    with pytest.raises(BotConflict) as caught:
        content.files_write("analyst", "reports/2026/a.txt", "new\n", if_match="0" * 64)
    assert caught.value.details["current"] == _digest("hello\n")
    with pytest.raises(BotConflict) as caught:
        content.files_write("analyst", "brand-new.txt", "x", if_match="")
    assert caught.value.details["current"] == ""
    assert (
        content.files_write("analyst", "reports/2026/a.txt", "new\n", if_match=_digest("hello\n"))[
            "created"
        ]
        is False
    )

    binary = b"\x00\xff\x01binary"
    encoded = base64.b64encode(binary).decode("ascii")
    assert content.files_write("analyst", "blob.bin", encoded, base64=True)["bytes"] == len(binary)
    with pytest.raises(BotInvalid) as caught:
        content.files_read("analyst", "blob.bin")
    assert caught.value.reason == "binary"
    assert content.files_read("analyst", "blob.bin", base64=True)["content"] == encoded
    assert content.files_read("analyst", "blob.bin", base64=True)["encoding"] == "base64"

    with pytest.raises(BotInvalid) as caught:
        content.files_write("analyst", "bad.bin", "not base64!", base64=True)
    assert caught.value.reason == "base64"

    large = "a" * (1024 * 1024 + 1)
    content.files_write("analyst", "large.txt", large)
    with pytest.raises(BotInvalid) as caught:
        content.files_read("analyst", "large.txt")
    assert caught.value.reason == "binary"
    assert content.files_read("analyst", "large.txt", base64=True)["bytes"] == len(large)

    with pytest.raises(BotInvalid) as caught:
        content.files_write("analyst", "too-big.bin", "x" * (MAX_FILE_BYTES + 1))
    assert caught.value.reason == "size"
    assert caught.value.details["limit"] == "file_bytes"

    with pytest.raises(BotForbidden) as caught:
        content.files_read("analyst", "../AGENT.md")
    assert caught.value.reason == "path"


def test_files_list_skips_hidden_and_reports_links(tmp_path: Path) -> None:
    content = _content(tmp_path)
    base = tmp_path / "bots" / "analyst" / "files"
    content.files_write("analyst", "b.txt", "bb")
    content.files_write("analyst", "dir/a.txt", "aaa")
    (base / ".hidden").write_text("secret\n", encoding="utf-8")
    (base / "other").mkdir()

    listed = content.files_list("analyst")
    assert listed["path"] == ""
    assert [item["name"] for item in listed["items"]] == ["dir", "other", "b.txt"]
    assert listed["items"][0]["type"] == "dir"
    assert listed["items"][2]["type"] == "file"
    assert listed["items"][2]["bytes"] == 2
    # The hidden file is skipped by the listing but still counts against the area total.
    assert listed["total_bytes"] == 12
    assert listed["limit_bytes"] == 200 * 1024 * 1024

    nested = content.files_list("analyst", "dir")
    assert [item["path"] for item in nested["items"]] == ["dir/a.txt"]

    if os.name != "posix":
        pytest.skip("symbolic links are POSIX only here")
    os.symlink("/etc", base / "link")
    items = {item["name"]: item for item in content.files_list("analyst")["items"]}
    assert items["link"]["type"] == "symlink"
    assert items["link"]["bytes"] is None
    with pytest.raises(BotForbidden) as caught:
        content.files_read("analyst", "link")
    assert caught.value.reason == "symlink"


def test_files_delete_recursive_and_links(tmp_path: Path) -> None:
    content = _content(tmp_path)
    base = tmp_path / "bots" / "analyst" / "files"
    content.files_write("analyst", "reports/a.txt", "a")

    with pytest.raises(BotInvalid) as caught:
        content.files_delete("analyst", "reports")
    assert caught.value.reason == "not-empty"
    assert content.files_delete("analyst", "reports", recursive=True)["deleted"] is True
    assert not (base / "reports").exists()

    (base / "empty").mkdir()
    assert content.files_delete("analyst", "empty")["deleted"] is True

    with pytest.raises(BotInvalid) as caught:
        content.files_delete("analyst", "missing.txt")
    assert caught.value.reason == "missing"

    if os.name != "posix":
        pytest.skip("symbolic links are POSIX only here")
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me\n", encoding="utf-8")
    os.symlink(outside, base / "link.txt")
    os.symlink(tmp_path, base / "link-dir")
    assert content.files_delete("analyst", "link.txt")["deleted"] is True
    assert not (base / "link.txt").exists()
    assert outside.read_text(encoding="utf-8") == "keep me\n"
    assert content.files_delete("analyst", "link-dir")["deleted"] is True
    assert tmp_path.exists()
