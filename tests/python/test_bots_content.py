"""Tests for bot content: AGENTS.md, skills, memory and files (Spec 31 section 13.1)."""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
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
    MAX_SOUL_BYTES,
    BotContent,
    read_agent_text,
    read_soul_text,
)
from vector_trading.services.bots.defaults import (
    BOT_AGENT_MD,
    CHIEF_AGENT_MD,
    CHIEF_SOUL_MD,
    DEFAULT_SOUL_MD,
)
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotConflict,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
)
from vector_trading.services.bots.frontmatter import parse
from vector_trading.services.bots.layout import TAIL_MARKER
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
    directory = root / "bots" / "analyst" / ".agents" / "skills" / name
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
    agent = tmp_path / "bots" / "analyst" / "AGENTS.md"

    shown = content.agent_show("analyst")
    assert shown["file"] == "AGENTS.md"
    assert shown["text"] == BOT_AGENT_MD.format(name="Analyst", description="Reads runs.")
    assert shown["bytes"] == len(shown["text"].encode("utf-8"))
    assert shown["sha256"] == _digest(shown["text"])
    assert shown["updated_at"]

    text = "# Analyst\n\nReads the runs.\n"
    saved = content.agent_set("analyst", text)
    assert saved == {
        "bot_id": "analyst",
        "file": "AGENTS.md",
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
    father_agent = tmp_path / "bots" / "father" / "AGENTS.md"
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
    assert (
        tmp_path / "bots" / "analyst" / ".agents" / "skills" / "weekly-report" / "SKILL.md"
    ).read_text(encoding="utf-8") == text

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

    broken = tmp_path / "bots" / "analyst" / ".agents" / "skills" / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("# no front-matter\n", encoding="utf-8")
    items = content.skills_list("analyst")["items"]
    assert [item["name"] for item in items] == ["alpha", "broken", "schedules", "weekly-report"]
    assert items[1]["valid"] is False
    assert items[1]["problem"]
    assert items[3]["valid"] is True
    with pytest.raises(BotInvalid):
        content.skills_show("analyst", "broken")

    extra = tmp_path / "bots" / "analyst" / ".agents" / "skills" / "alpha" / "notes.txt"
    extra.write_text("kept with the skill\n", encoding="utf-8")
    assert content.skills_delete("analyst", "alpha") == {
        "bot_id": "analyst",
        "name": "alpha",
        "deleted": True,
    }
    assert not (tmp_path / "bots" / "analyst" / ".agents" / "skills" / "alpha").exists()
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
            "source": "builtin",
            "path": ".vt/skills/schedules/SKILL.md",
            "overridden": None,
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
    index = tmp_path / "bots" / "analyst" / "MEMORY.md"

    appended = content.memory_append("analyst", "looked at the runs")
    assert appended == {
        "bot_id": "analyst",
        "file": "MEMORY.md",
        "line": "- 2026-11-22: looked at the runs",
        "bytes": len("# Memory\n- 2026-11-22: looked at the runs\n"),
        "sha256": _digest("# Memory\n- 2026-11-22: looked at the runs\n"),
        "updated_at": FIXED_TEXT,
    }
    assert index.read_text(encoding="utf-8") == ("# Memory\n- 2026-11-22: looked at the runs\n")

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
    assert (tmp_path / "bots" / "analyst" / "MEMORY.md").exists()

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


# ----- layout 2: AGENTS.md user part, SOUL.md, root MEMORY.md, .agents/skills -----


def _tail_file(user: str) -> str:
    return f"{user}{TAIL_MARKER}\n# Platform\ngenerated\n"


def test_agent_show_and_set_act_on_the_user_part_and_keep_the_tail(tmp_path: Path) -> None:
    content = _content(tmp_path)
    agents = tmp_path / "bots" / "analyst" / "AGENTS.md"
    agents.write_text(_tail_file("# Mine\n\nRules.\n"), encoding="utf-8")

    shown = content.agent_show("analyst")
    assert shown["file"] == "AGENTS.md"
    assert shown["text"] == "# Mine\n\nRules.\n"
    assert shown["bytes"] == len("# Mine\n\nRules.\n")
    assert shown["sha256"] == _digest("# Mine\n\nRules.\n")

    saved = content.agent_set("analyst", "# New\n", if_match=shown["sha256"])
    assert saved["file"] == "AGENTS.md"
    assert saved["sha256"] == _digest("# New\n")
    assert agents.read_text(encoding="utf-8") == _tail_file("# New\n")

    with pytest.raises(BotConflict):
        content.agent_set("analyst", "other\n", if_match=shown["sha256"])

    content.agent_reset("analyst")
    assert agents.read_text(encoding="utf-8").endswith(f"{TAIL_MARKER}\n# Platform\ngenerated\n")
    assert content.agent_show("analyst")["text"] == BOT_AGENT_MD.format(
        name="Analyst", description="Reads runs."
    )


def test_agent_set_normalises_a_missing_final_newline_before_the_marker(tmp_path: Path) -> None:
    content = _content(tmp_path)
    agents = tmp_path / "bots" / "analyst" / "AGENTS.md"
    agents.write_text(_tail_file("old\n"), encoding="utf-8")

    saved = content.agent_set("analyst", "no newline")
    assert saved["sha256"] == _digest("no newline\n")
    assert content.agent_show("analyst")["text"] == "no newline\n"


def test_agent_set_refuses_the_marker_line_and_too_long_a_user_part(tmp_path: Path) -> None:
    content = _content(tmp_path)
    for text in (
        f"a\n{TAIL_MARKER}\nb\n",
        f"{TAIL_MARKER}\n",
        f"a\r\n{TAIL_MARKER}\r\n",
        f"﻿{TAIL_MARKER}\n",
    ):
        with pytest.raises(BotInvalid) as caught:
            content.agent_set("analyst", text)
        assert caught.value.reason == "marker"
    assert TAIL_MARKER not in content.agent_show("analyst")["text"]

    inside_a_line = f"see {TAIL_MARKER} for details\n"
    assert content.agent_set("analyst", inside_a_line)["bytes"] == len(inside_a_line)

    exact = "x" * MAX_AGENT_BYTES
    assert content.agent_set("analyst", exact)["bytes"] == MAX_AGENT_BYTES
    with pytest.raises(BotInvalid) as caught:
        content.agent_set("analyst", exact + "x")
    assert caught.value.reason == "size"


@pytest.mark.parametrize(
    "text",
    ["line one\r\nline two\r\n", "﻿# Mine\n", "﻿# Mine\r\n\r\ntext\r\n"],
    ids=["crlf", "bom", "bom-and-crlf"],
)
def test_agent_set_accepts_crlf_and_a_bom(tmp_path: Path, text: str) -> None:
    content = _content(tmp_path)
    saved = content.agent_set("analyst", text)
    assert saved["bytes"] == len(text.encode("utf-8"))
    agents = tmp_path / "bots" / "analyst" / "AGENTS.md"
    assert agents.read_bytes() == text.encode("utf-8")
    assert content.agent_show("analyst")["text"] == text
    agents.write_bytes(_tail_file(text).encode("utf-8"))
    assert content.agent_show("analyst")["text"] == text


def test_agent_show_of_a_crlf_file_with_a_crlf_marker_line(tmp_path: Path) -> None:
    content = _content(tmp_path)
    agents = tmp_path / "bots" / "analyst" / "AGENTS.md"
    agents.write_bytes(f"mine\r\n{TAIL_MARKER}\r\ntail\r\n".encode())
    assert content.agent_show("analyst")["text"] == "mine\r\n"
    assert read_agent_text(tmp_path / "bots", "analyst") == "mine\r\n"


def test_agent_show_refuses_a_missing_or_linked_agents_file(tmp_path: Path) -> None:
    content = _content(tmp_path)
    agents = tmp_path / "bots" / "analyst" / "AGENTS.md"
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n", encoding="utf-8")
    agents.unlink()
    with pytest.raises(BotInvalid) as missing:
        content.agent_show("analyst")
    assert missing.value.reason == "missing"
    os.symlink(outside, agents)
    with pytest.raises(BotForbidden) as linked:
        content.agent_show("analyst")
    assert linked.value.reason == "symlink"
    with pytest.raises(BotForbidden):
        content.agent_set("analyst", "x\n")
    assert outside.read_text(encoding="utf-8") == "secret\n"


def test_soul_reads_are_capped_and_tolerate_a_missing_file(tmp_path: Path) -> None:
    _content(tmp_path)
    root = tmp_path / "bots"
    assert MAX_SOUL_BYTES == 16 * 1024
    assert read_soul_text(root, "analyst") == DEFAULT_SOUL_MD
    (root / "analyst" / "SOUL.md").write_bytes(b"x" * (MAX_SOUL_BYTES * 4))
    assert len(read_soul_text(root, "analyst")) == MAX_SOUL_BYTES + 4
    (root / "analyst" / "SOUL.md").unlink()
    assert read_soul_text(root, "analyst") == ""


def test_the_memory_index_is_at_the_bot_root_and_the_notes_stay_in_memory(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"
    content.memory_append("analyst", "root fact")
    content.memory_set("analyst", "topic.md", "note\n")
    assert (bot / "MEMORY.md").read_text(encoding="utf-8").endswith("- 2026-11-22: root fact\n")
    assert not (bot / "memory" / "MEMORY.md").exists()
    assert (bot / "memory" / "topic.md").read_text(encoding="utf-8") == "note\n"

    listed = content.memory_list("analyst")
    assert [item["file"] for item in listed["items"]] == ["MEMORY.md", "topic.md"]
    assert content.memory_show("analyst")["text"].startswith("# Memory\n")

    stray = bot / "memory" / "MEMORY.md"
    stray.write_text("old index\n", encoding="utf-8")
    assert [item["file"] for item in content.memory_list("analyst")["items"]] == [
        "MEMORY.md",
        "topic.md",
    ]


def test_memory_refuses_a_linked_notes_directory_and_a_linked_index(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.md").write_text("x\n", encoding="utf-8")
    (bot / "memory").rmdir()
    os.symlink(outside, bot / "memory")
    with pytest.raises(BotForbidden):
        content.memory_list("analyst")
    with pytest.raises(BotForbidden):
        content.memory_set("analyst", "y.md", "y\n")
    assert not (outside / "y.md").exists()

    os.unlink(bot / "memory")
    (bot / "MEMORY.md").unlink()
    os.symlink(outside / "x.md", bot / "MEMORY.md")
    with pytest.raises(BotForbidden):
        content.memory_append("analyst", "line")
    assert (outside / "x.md").read_text(encoding="utf-8") == "x\n"


def test_skills_live_in_agents_skills_and_a_link_there_is_refused(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"
    content.skills_set("analyst", "alpha", _skill_text("alpha", "First."))
    assert (bot / ".agents" / "skills" / "alpha" / "SKILL.md").is_file()
    assert not (bot / "skills").exists()
    assert [i["name"] for i in content.skills_list("analyst")["items"] if not i["builtin"]] == [
        "alpha"
    ]

    outside = tmp_path / "outside"
    (outside / "stolen").mkdir(parents=True)
    (outside / "stolen" / "SKILL.md").write_text(_skill_text("stolen"), encoding="utf-8")
    shutil.rmtree(bot / ".agents")
    os.symlink(outside, bot / ".agents")
    with pytest.raises(BotForbidden):
        content.skills_list("analyst")
    with pytest.raises(BotForbidden):
        content.skills_set("analyst", "beta", _skill_text("beta"))
    with pytest.raises(BotForbidden):
        content.skills_delete("analyst", "stolen")
    assert (outside / "stolen" / "SKILL.md").is_file()


def test_stats_and_info_count_the_new_locations(tmp_path: Path) -> None:
    content = _content(tmp_path)
    store = content._store
    bot = tmp_path / "bots" / "analyst"
    content.skills_set("analyst", "alpha", _skill_text("alpha"))
    content.memory_set("analyst", "topic.md", "note\n")
    stats = store.stats("analyst")
    assert stats["skills"] == 1
    assert stats["memory_files"] == 2
    assert stats["memory_bytes"] == len("# Memory\n") + len("note\n")
    assert store.info(store.get("analyst"))["template"] is None

    (bot / ".vt").mkdir(exist_ok=True)
    origin = bot / ".vt" / "origin.json"
    origin.write_text(
        '{"schema":"vt.bot_origin.v1","template":"quant-researcher","template_version":1}',
        encoding="utf-8",
    )
    assert store.info(store.get("analyst"))["template"] == "quant-researcher"
    for broken in ("not json", '{"schema":"other","template":"x1"}', '{"template":"Bad Id"}'):
        origin.write_text(broken, encoding="utf-8")
        assert store.info(store.get("analyst"))["template"] is None


# ----- SOUL.md and the profile (Spec 39 section 5) -----

SOUL_KEYS = {"bot", "file", "text", "bytes", "sha256", "default"}


def test_soul_show_set_reset_return_the_same_shape(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"

    shown = content.soul_show("analyst")
    assert set(shown) == SOUL_KEYS
    assert shown == {
        "bot": "analyst",
        "file": "SOUL.md",
        "text": DEFAULT_SOUL_MD,
        "bytes": len(DEFAULT_SOUL_MD.encode()),
        "sha256": _digest(DEFAULT_SOUL_MD),
        "default": True,
    }

    saved = content.soul_set("analyst", "# Soul\n\nDry and exact.\n")
    assert set(saved) == SOUL_KEYS
    assert saved["default"] is False
    assert saved["sha256"] == _digest("# Soul\n\nDry and exact.\n")
    assert (bot / "SOUL.md").read_text(encoding="utf-8") == "# Soul\n\nDry and exact.\n"
    assert content.soul_show("analyst") == saved

    reset = content.soul_reset("analyst")
    assert set(reset) == SOUL_KEYS
    assert reset["default"] is True
    assert (bot / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD


def test_the_chief_default_soul_is_its_own(tmp_path: Path) -> None:
    content = _content(tmp_path)
    assert content.soul_show("father")["default"] is True
    content.soul_set("father", DEFAULT_SOUL_MD)
    assert content.soul_show("father")["default"] is False
    assert content.soul_reset("father")["text"] == CHIEF_SOUL_MD
    content.soul_set("analyst", CHIEF_SOUL_MD)
    assert content.soul_show("analyst")["default"] is False


def test_soul_limits_16384_bytes_is_the_most(tmp_path: Path) -> None:
    content = _content(tmp_path)
    assert MAX_SOUL_BYTES == 16384

    assert content.soul_set("analyst", "x" * 16384)["bytes"] == 16384
    assert content.soul_set("analyst", "é" * 8192)["bytes"] == 16384
    for text in ("x" * 16385, "é" * 8192 + "a"):
        with pytest.raises(BotInvalid) as caught:
            content.soul_set("analyst", text)
        assert caught.value.reason == "size"
        assert caught.value.details["limit"] == "soul_bytes"
    assert content.soul_show("analyst")["bytes"] == 16384


@pytest.mark.parametrize(
    "text", ["a\x00b", "\x00", "lone \ud800 surrogate"], ids=["nul", "only-nul", "surrogate"]
)
def test_soul_refuses_nul_and_text_that_is_not_utf_8(tmp_path: Path, text: str) -> None:
    content = _content(tmp_path)
    before = (tmp_path / "bots" / "analyst" / "SOUL.md").read_bytes()
    with pytest.raises(BotInvalid) as caught:
        content.soul_set("analyst", text)
    assert caught.value.reason == "content"
    assert (tmp_path / "bots" / "analyst" / "SOUL.md").read_bytes() == before


def test_soul_accepts_crlf_a_bom_and_the_empty_text(tmp_path: Path) -> None:
    content = _content(tmp_path)
    for text in ("a\r\nb\r\n", "\ufeff# Soul\n", ""):
        saved = content.soul_set("analyst", text)
        assert saved["bytes"] == len(text.encode())
        assert (tmp_path / "bots" / "analyst" / "SOUL.md").read_bytes() == text.encode()
        assert content.soul_show("analyst")["text"] == text


def test_soul_if_match_compares_the_digest_of_the_file(tmp_path: Path) -> None:
    content = _content(tmp_path)
    digest = content.soul_show("analyst")["sha256"]

    saved = content.soul_set("analyst", "one\n", if_match=digest)
    assert saved["sha256"] == _digest("one\n")

    with pytest.raises(BotConflict) as caught:
        content.soul_set("analyst", "two\n", if_match=digest)
    assert caught.value.details["current"] == _digest("one\n")
    assert content.soul_show("analyst")["text"] == "one\n"

    # a hand edit between the read and the write is a conflict too
    (tmp_path / "bots" / "analyst" / "SOUL.md").write_text("edited\n", encoding="utf-8")
    with pytest.raises(BotConflict):
        content.soul_set("analyst", "three\n", if_match=_digest("one\n"))
    assert content.soul_set("analyst", "three\n", if_match=_digest("edited\n"))["text"] == "three\n"


def test_soul_reset_has_no_if_match_and_a_missing_file_is_the_empty_text(tmp_path: Path) -> None:
    content = _content(tmp_path)
    soul = tmp_path / "bots" / "analyst" / "SOUL.md"
    soul.unlink()

    shown = content.soul_show("analyst")
    assert (shown["text"], shown["bytes"], shown["default"]) == ("", 0, False)
    assert shown["sha256"] == _digest(b"")
    with pytest.raises(BotConflict):
        content.soul_set("analyst", "x\n", if_match=_digest("other"))
    assert content.soul_set("analyst", "x\n", if_match=shown["sha256"])["text"] == "x\n"

    soul.unlink()
    assert content.soul_reset("analyst")["default"] is True


def test_soul_refuses_a_link_a_directory_and_an_unknown_bot(tmp_path: Path) -> None:
    content = _content(tmp_path)
    soul = tmp_path / "bots" / "analyst" / "SOUL.md"
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n", encoding="utf-8")
    soul.unlink()
    os.symlink(outside, soul)
    for call in (
        lambda: content.soul_show("analyst"),
        lambda: content.soul_set("analyst", "x\n"),
        lambda: content.soul_reset("analyst"),
    ):
        with pytest.raises(BotForbidden) as caught:
            call()
        assert caught.value.reason == "symlink"
    assert outside.read_text(encoding="utf-8") == "secret\n"

    soul.unlink()
    soul.mkdir()
    with pytest.raises(BotInvalid):
        content.soul_show("analyst")
    with pytest.raises(BotInvalid):
        content.soul_set("analyst", "x\n")

    with pytest.raises(BotNotFound):
        content.soul_show("nobody")
    with pytest.raises(BotNotFound):
        content.soul_set("nobody", "x\n")


def test_soul_show_of_a_hand_edited_file_is_lenient_and_a_hard_link_is_refused(
    tmp_path: Path,
) -> None:
    content = _content(tmp_path)
    soul = tmp_path / "bots" / "analyst" / "SOUL.md"
    soul.write_bytes(b"caf\xe9\n")
    shown = content.soul_show("analyst")
    assert shown["text"] == "caf\ufffd\n"
    assert shown["bytes"] == 5
    assert shown["sha256"] == _digest(b"caf\xe9\n")
    assert content.soul_set("analyst", "ok\n", if_match=shown["sha256"])["text"] == "ok\n"

    os.link(soul, tmp_path / "other-name.md")
    with pytest.raises(BotForbidden) as caught:
        content.soul_show("analyst")
    assert caught.value.reason == "hardlink"


def test_soul_writes_are_audited_without_content(tmp_path: Path) -> None:
    content = _content(tmp_path)
    content.soul_set("analyst", "SECRET-SOUL\n")
    content.soul_reset("analyst")
    log = (tmp_path / "bots" / "audit.log").read_text(encoding="utf-8")
    assert '"command":"soul.set"' in log
    assert '"command":"soul.reset"' in log
    assert "SECRET-SOUL" not in log


def test_profile_show_has_the_three_files_the_skills_and_the_template(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"
    content.skills_set("analyst", "weekly-report", _skill_text("weekly-report", "Writes it."))
    content.memory_append("analyst", "a fact")
    (bot / "AGENTS.md").write_text(_tail_file("# Mine\n"), encoding="utf-8")

    profile = content.profile_show("analyst")

    assert list(profile) == ["bot", "template", "files", "skills"]
    assert profile["bot"] == "analyst"
    assert profile["template"] is None
    files = profile["files"]
    assert list(files) == ["AGENTS.md", "SOUL.md", "MEMORY.md"]
    for entry in files.values():
        assert set(entry) == {"text", "bytes", "sha256", "default"}
    # AGENTS.md is the user part, as `bots agent show` returns it
    agent = content.agent_show("analyst")
    assert files["AGENTS.md"] == {
        "text": "# Mine\n",
        "bytes": agent["bytes"],
        "sha256": agent["sha256"],
        "default": False,
    }
    assert files["SOUL.md"]["default"] is True
    assert files["SOUL.md"]["text"] == DEFAULT_SOUL_MD
    memory = content.memory_show("analyst")
    assert files["MEMORY.md"] == {
        "text": memory["text"],
        "bytes": memory["bytes"],
        "sha256": memory["sha256"],
        "default": False,
    }
    assert profile["skills"] == [
        {
            "name": "schedules",
            "description": profile["skills"][0]["description"],
            "source": "builtin",
            "path": ".vt/skills/schedules/SKILL.md",
        },
        {
            "name": "weekly-report",
            "description": "Writes it.",
            "source": "own",
            "path": ".agents/skills/weekly-report/SKILL.md",
        },
    ]
    assert profile["skills"][0]["description"]


def test_profile_show_marks_the_defaults_and_reads_the_template_from_origin(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"
    (bot / "AGENTS.md").write_text(
        BOT_AGENT_MD.format(name="Analyst", description="Reads runs."), encoding="utf-8"
    )
    profile = content.profile_show("analyst")
    assert profile["files"]["AGENTS.md"]["default"] is True
    assert profile["files"]["MEMORY.md"]["default"] is True
    assert profile["files"]["MEMORY.md"]["text"] == "# Memory\n"
    (bot / ".vt").mkdir(exist_ok=True)
    (bot / ".vt" / "origin.json").write_text(
        '{"schema":"vt.bot_origin.v1","template":"quant-researcher","template_version":1}',
        encoding="utf-8",
    )
    assert content.profile_show("analyst")["template"] == "quant-researcher"
    assert content.profile_show("father")["files"]["AGENTS.md"]["text"] == CHIEF_AGENT_MD


def test_profile_show_lists_the_skills_a_head_and_the_chief_have_and_own_ones_replace(
    tmp_path: Path,
) -> None:
    content = _content_org(tmp_path)
    names = [(item["name"], item["source"]) for item in content.profile_show("lead")["skills"]]
    assert names == [("manage-department", "builtin"), ("schedules", "builtin")]

    content.skills_set("lead", "schedules", _skill_text("schedules", "Mine."))
    items = {item["name"]: item for item in content.profile_show("lead")["skills"]}
    assert items["schedules"]["source"] == "own"
    assert items["schedules"]["description"] == "Mine."
    assert items["manage-department"]["source"] == "builtin"
    assert [item["name"] for item in content.profile_show("father")["skills"]] == [
        "manage-bots",
        "platform",
        "schedules",
    ]


def test_profile_show_skips_an_invalid_skill_and_tolerates_missing_files(tmp_path: Path) -> None:
    content = _content(tmp_path)
    bot = tmp_path / "bots" / "analyst"
    broken = bot / ".agents" / "skills" / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no front matter\n", encoding="utf-8")
    (bot / "SOUL.md").unlink()
    (bot / "MEMORY.md").unlink()
    (bot / "AGENTS.md").unlink()

    profile = content.profile_show("analyst")

    assert [item["name"] for item in profile["skills"]] == ["schedules"]
    for entry in profile["files"].values():
        assert (entry["text"], entry["bytes"], entry["default"]) == ("", 0, False)
        assert entry["sha256"] == _digest(b"")


def test_profile_show_refuses_a_link_and_an_unknown_bot(tmp_path: Path) -> None:
    content = _content(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n", encoding="utf-8")
    soul = tmp_path / "bots" / "analyst" / "SOUL.md"
    soul.unlink()
    os.symlink(outside, soul)
    with pytest.raises(BotForbidden):
        content.profile_show("analyst")
    with pytest.raises(BotNotFound):
        content.profile_show("nobody")
    with pytest.raises(BotInvalid):
        content.profile_show("Bad Id")
