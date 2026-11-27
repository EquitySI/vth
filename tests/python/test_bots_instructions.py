"""Tests for instruction rendering and materialising (Spec 32 sections 6.1 to 6.3)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots.builtin import builtins_for
from vector_trading.services.bots.content import (
    BotContent,
    SkillInfo,
    read_agent_text,
    read_memory_text,
    scan_skills,
)
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotForbidden, BotNotFound
from vector_trading.services.bots.instructions import (
    MARKER,
    MAX_MEMORY_RENDER_BYTES,
    MAX_MEMORY_RENDER_LINES,
    MEMORY_TRUNCATED_NOTICE,
    PLATFORM_BOT,
    PLATFORM_CHIEF,
    PLATFORM_HEAD,
    DepartmentView,
    materialize,
    render,
)
from vector_trading.services.bots.model import Bot, HarnessSettings
from vector_trading.services.bots.store import BotStore

FIXED = datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)


class Clock:
    """An injected aware UTC clock."""

    def __call__(self) -> datetime:
        return FIXED


def _bot() -> Bot:
    return Bot(
        id="analyst",
        name="Analyst",
        description="Reads the runs.",
        kind="bot",
        enabled=True,
        harness=HarnessSettings(name="claude", model="sonnet"),
        platform_access="read",
        created_at="2026-11-22T05:00:00Z",
        updated_at="2026-11-22T05:00:00Z",
    )


def _father() -> Bot:
    return Bot(
        id="father",
        name="Chief of staff",
        description="Manages every bot.",
        kind="father",
        enabled=True,
        harness=HarnessSettings(),
        platform_access="read",
        created_at="2026-11-22T05:00:00Z",
        updated_at="2026-11-22T05:00:00Z",
    )


def _store(tmp_path: Path) -> BotStore:
    store = BotStore(tmp_path, Clock())
    store.ensure_father()
    store.create("analyst", name="Analyst", description="Reads runs.")
    return store


def _org(tmp_path: Path) -> tuple[BotStore, Departments]:
    root = tmp_path / "bots"
    departments = Departments(root, Clock())
    store = BotStore(tmp_path, Clock(), departments)
    store.ensure_father()
    departments.create("research", name="Research")
    store.create("lead", name="Lead", description="Runs research.", department="research")
    store.create("scout", name="Scout", department="research")
    departments.edit("research", head="lead")
    return store, departments


def _section(text: str) -> list[str]:
    return text.split("## Memory (memory/MEMORY.md)\n", 1)[1].splitlines()


def test_platform_texts_and_layout_match_the_specification() -> None:
    spec = Path(__file__).resolve().parents[2] / "specs" / "32_BOT_ORGANIZATION_AND_SCHEDULES.md"
    text = spec.read_text(encoding="utf-8")
    section = text.split("### 6.3 Rendering", 1)[1].split("### 6.4 `bots skills`", 1)[0]
    blocks = re.findall(r"```text\n(.*?)```", section, re.S)
    assert len(blocks) == 4
    assert blocks[0].splitlines()[0] == MARKER
    assert blocks[1] == PLATFORM_CHIEF
    assert blocks[2] == PLATFORM_HEAD
    assert blocks[3] == PLATFORM_BOT
    for platform in (PLATFORM_CHIEF, PLATFORM_HEAD, PLATFORM_BOT):
        assert re.search(r"\bpbt\b|\bVectorTrading\b", platform) is None
        assert "- `vth` runs your commands in the " in platform


def test_render_golden_text_for_a_worker() -> None:
    rendered = render(
        _bot(),
        "# Analyst\n\nReads the runs.\n",
        [
            SkillInfo("weekly-report", "Write the weekly report.", True),
            SkillInfo("alpha", "The first skill.", True),
            SkillInfo("broken", "", False, "invalid SKILL.md front-matter"),
        ],
        "# Memory\n- 2026-11-22: looked at the runs\n",
        role="worker",
        builtins=builtins_for("worker", "analyst", None),
    )
    expected = """\
<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->
# Analyst (bot `analyst`)

# Analyst

Reads the runs.

## Platform
You are the bot `analyst` of Vector Trading Harness. This working directory is yours.
- Your data is in files/, your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/ and .vt/skills/.
- Work only inside this directory.
- `vth` runs your commands in the bot scope: only your own bot (`vth bots ... analyst ...`), your own schedules and, when allowed, read-only platform commands. Use long options with the value as the next word, and put positionals after `--`.
- Before you create, change, pause, resume, delete or run one of your schedules, show the user the exact vth command and wait for the user's yes in this chat.
- In a turn started by a schedule (VT_BOT_ORIGIN is `schedule`) nobody answers: do not change schedules; say in your reply what the user should run.
- Save a note with: vth bots memory append analyst -- "<note>"

## Skills
- `alpha`: The first skill. (skills/alpha/SKILL.md)
- `schedules`: Create, change, pause, resume, delete and run schedules that start a chat turn of a bot at set times. (.vt/skills/schedules/SKILL.md, built in)
- `weekly-report`: Write the weekly report. (skills/weekly-report/SKILL.md)

## Memory (memory/MEMORY.md)
# Memory
- 2026-11-22: looked at the runs
"""
    assert rendered == expected


def test_render_golden_text_for_a_head() -> None:
    department = DepartmentView(
        id="research",
        name="Research",
        members=(("lead", "Lead", True), ("scout", "Scout", False)),
    )
    rendered = render(
        Bot(
            id="lead",
            name="Lead",
            description="Runs research.",
            kind="bot",
            enabled=True,
            harness=HarnessSettings(),
            platform_access="read",
            created_at="2026-11-22T05:00:00Z",
            updated_at="2026-11-22T05:00:00Z",
        ),
        "# Lead\n\nRuns research.\n",
        [],
        "# Memory\n",
        role="head",
        department=department,
        builtins=builtins_for("head", "lead", "research"),
    )
    expected = """\
<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->
# Lead (bot `lead`)

# Lead

Runs research.

## Platform
You are the bot `lead` of Vector Trading Harness and the head of the department `research` (Research). This working directory is yours.
- Your data is in files/, your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/ and .vt/skills/.
- `vth` runs your commands in the head scope: your own bot, the bots of the department `research` (their instructions, skills, memory, files, settings and schedules), new bots inside `research`, and, when allowed, read-only platform commands. Use long options with the value as the next word, and put positionals after `--`.
- You cannot change other departments, the chief of staff, who is head, or any bot's platform access or extra arguments. Deleting a bot needs the user: vth refuses it with BOT_CONFIRM_REQUIRED and shows the command to give the user.
- Before you create, change, move or disable a bot, or create, change, pause, resume, delete or run a schedule, show the user the exact vth command and wait for the user's yes in this chat.
- In a turn started by a schedule (VT_BOT_ORIGIN is `schedule`) nobody answers: do not change bots or schedules; say in your reply what the user should run.
- Hand a task to a bot of your department with: vth chat send --bot <id> --new -- new "<task>"
- Save a note with: vth bots memory append lead -- "<note>"

## Department `research` (Research)
- `lead`: Lead (you, head)
- `scout`: Scout (disabled)

## Skills
- `manage-department`: Manage the bots and schedules of the department research as its head. (.vt/skills/manage-department/SKILL.md, built in)
- `schedules`: Create, change, pause, resume, delete and run schedules that start a chat turn of a bot at set times. (.vt/skills/schedules/SKILL.md, built in)

## Memory (memory/MEMORY.md)
# Memory
"""
    assert rendered == expected


def test_render_golden_text_for_the_chief() -> None:
    rendered = render(
        _father(),
        "# Chief of staff\n\nManages the bots.\n",
        [],
        "# Memory\n",
        role="chief",
        builtins=builtins_for("chief", "father", None),
    )
    expected = """\
<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->
# Chief of staff (bot `father`)

# Chief of staff

Manages the bots.

## Platform
You are the chief of staff of this Vector Trading Harness workspace (bot id `father`). The user may call you the chief, the chief of staff or the Father. This working directory is yours.
- Your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/ and .vt/skills/.
- `vth` runs your commands in the chief scope: every bot, department and schedule and most platform commands. Commands that need the user's confirmation are refused with BOT_CONFIRM_REQUIRED and show the command to give the user.
- Before you create, change, move, disable or delete a bot or a department, or create, change, pause, resume, delete or run a schedule, show the user the exact vth command and wait for the user's yes in this chat.
- In a turn started by a schedule (VT_BOT_ORIGIN is `schedule`) nobody answers: do not change bots, departments or schedules; say in your reply what the user should run.
- Hand a task to another bot with: vth chat send --bot <id> --new -- new "<task>"

## Skills
- `manage-bots`: Create, change, move and delete bots, departments, heads and schedules with vth. (.vt/skills/manage-bots/SKILL.md, built in)
- `platform`: The vth commands for runs, alphas, datasets and paper trading. (.vt/skills/platform/SKILL.md, built in)
- `schedules`: Create, change, pause, resume, delete and run schedules that start a chat turn of a bot at set times. (.vt/skills/schedules/SKILL.md, built in)

## Memory (memory/MEMORY.md)
# Memory
"""
    assert rendered == expected


def test_render_uses_the_bot_text_without_a_department_for_a_head() -> None:
    rendered = render(_bot(), "# Analyst\n", [], "# Memory\n", role="head", department=None)
    assert "the head of the department" not in rendered
    assert f"## Platform\n{PLATFORM_BOT.format(id='analyst')}" in rendered
    assert "## Department" not in rendered


def test_memory_is_truncated_at_two_hundred_lines() -> None:
    memory = "".join(f"line {index}\n" for index in range(MAX_MEMORY_RENDER_LINES + 1))
    rendered = render(_bot(), "# Analyst\n", [], memory, role="worker")
    lines = _section(rendered)
    assert lines[:MAX_MEMORY_RENDER_LINES] == [
        f"line {index}" for index in range(MAX_MEMORY_RENDER_LINES)
    ]
    assert lines[MAX_MEMORY_RENDER_LINES] == MEMORY_TRUNCATED_NOTICE
    assert len(lines) == MAX_MEMORY_RENDER_LINES + 1


def test_memory_is_truncated_at_the_byte_limit_on_a_line_end() -> None:
    line = "x" * 200 + "\n"
    memory = line * 150
    assert len(memory.encode("utf-8")) > MAX_MEMORY_RENDER_BYTES
    rendered = render(_bot(), "# Analyst\n", [], memory, role="worker")
    lines = _section(rendered)
    kept = (MAX_MEMORY_RENDER_BYTES) // len(line)
    assert lines[:kept] == ["x" * 200] * kept
    assert lines[kept] == MEMORY_TRUNCATED_NOTICE
    assert len(lines) == kept + 1


def test_memory_at_the_limits_is_not_truncated() -> None:
    memory = "".join(f"line {index}\n" for index in range(MAX_MEMORY_RENDER_LINES))
    rendered = render(_bot(), "# Analyst\n", [], memory, role="worker")
    lines = _section(rendered)
    assert lines == [f"line {index}" for index in range(MAX_MEMORY_RENDER_LINES)]


def test_materialize_writes_the_instruction_file_and_skips_equal_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    content = BotContent(store)
    bot_dir = store.root / "analyst"

    assert materialize(store.root, "analyst", "CLAUDE.md") is None
    written = (bot_dir / "CLAUDE.md").read_text(encoding="utf-8")
    assert written.startswith(MARKER + "\n")
    expected = render(
        store.get("analyst"),
        read_agent_text(store.root, "analyst"),
        scan_skills(store.root, "analyst"),
        read_memory_text(store.root, "analyst"),
        role="worker",
        builtins=builtins_for("worker", "analyst", None),
    )
    assert written == expected
    assert not (bot_dir / "AGENTS.md").exists()
    builtin_file = bot_dir / ".vt" / "skills" / "schedules" / "SKILL.md"
    assert (
        builtin_file.read_text(encoding="utf-8") == builtins_for("worker", "analyst", None)[0].text
    )

    content.memory_append("analyst", "a note")
    assert materialize(store.root, "analyst", "CLAUDE.md") is None
    assert "a note" in (bot_dir / "CLAUDE.md").read_text(encoding="utf-8")

    calls: list[Path] = []
    monkeypatch.setattr(
        "vector_trading.services.bots.instructions.atomic_write",
        lambda path, data: calls.append(path),
    )
    assert materialize(store.root, "analyst", "CLAUDE.md") is None
    assert calls == []


def test_materialize_keeps_a_hand_written_file(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bot_dir = store.root / "analyst"
    target = bot_dir / "AGENTS.md"
    target.write_text("my own instructions\n", encoding="utf-8")

    notice = materialize(store.root, "analyst", "AGENTS.md")
    assert notice == (
        "AGENTS.md in bot 'analyst' was written by hand; AGENT.md is not used for this message"
    )
    assert target.read_text(encoding="utf-8") == "my own instructions\n"
    assert (bot_dir / ".vt" / "skills" / "schedules" / "SKILL.md").is_file()

    target.write_text(f"{MARKER}\nstale generated text\n", encoding="utf-8")
    assert materialize(store.root, "analyst", "AGENTS.md") is None
    assert target.read_text(encoding="utf-8").startswith(f"{MARKER}\n# Analyst")


def test_materialize_reports_a_linked_vt_and_joins_both_notices(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bot_dir = store.root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    (bot_dir / ".vt").symlink_to(outside, target_is_directory=True)

    notice = materialize(store.root, "analyst", "AGENTS.md")
    assert notice == ".vt in bot 'analyst' is a link; built-in skills are not written"
    text = (bot_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Skills\nNo skills yet." in text
    assert list(outside.iterdir()) == []

    (bot_dir / "AGENTS.md").write_text("my own instructions\n", encoding="utf-8")
    notice = materialize(store.root, "analyst", "AGENTS.md")
    assert notice == (
        "AGENTS.md in bot 'analyst' was written by hand; AGENT.md is not used for this message"
        "; .vt in bot 'analyst' is a link; built-in skills are not written"
    )
    assert (bot_dir / "AGENTS.md").read_text(encoding="utf-8") == "my own instructions\n"


def test_materialize_writes_only_the_given_file_name(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bot_dir = store.root / "analyst"
    assert materialize(store.root, "analyst", "QWEN.md") is None
    assert (bot_dir / "QWEN.md").is_file()
    assert not (bot_dir / "AGENTS.md").exists()
    assert not (bot_dir / "CLAUDE.md").exists()

    with pytest.raises(BotForbidden) as caught:
        materialize(store.root, "analyst", "../AGENT.md")
    assert caught.value.reason == "path"

    with pytest.raises(BotForbidden):
        materialize(store.root, "analyst", "sub/AGENTS.md")


def test_materialize_uses_the_chief_platform_text(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert materialize(store.root, "father", "AGENTS.md") is None
    text = (store.root / "father" / "AGENTS.md").read_text(encoding="utf-8")
    assert "You are the chief of staff of this Vector Trading Harness workspace" in text
    assert "You are the bot `father`" not in text
    assert (store.root / "father" / ".vt" / "skills" / "manage-bots" / "SKILL.md").is_file()

    with pytest.raises(BotNotFound):
        materialize(store.root, "missing", "AGENTS.md")


def test_materialize_renders_a_head_and_demotion_removes_the_department(
    tmp_path: Path,
) -> None:
    store, departments = _org(tmp_path)
    bot_dir = store.root / "lead"

    assert materialize(store.root, "lead", "AGENTS.md") is None
    text = (bot_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "the head of the department `research` (Research)" in text
    assert "## Department `research` (Research)" in text
    assert "- `lead`: Lead (you, head)" in text
    assert "- `scout`: Scout" in text
    assert (bot_dir / ".vt" / "skills" / "manage-department" / "SKILL.md").is_file()

    departments.edit("research", clear_head=True)
    assert materialize(store.root, "lead", "AGENTS.md") is None
    text = (bot_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Department" not in text
    assert "the head of the department" not in text
    assert (
        "You are the bot `lead` of Vector Trading Harness. This working directory is yours."
        in text
    )
    assert not (bot_dir / ".vt" / "skills" / "manage-department").exists()
    assert not (bot_dir / ".vt" / "skills" / "manage-bots").exists()
    assert (bot_dir / ".vt" / "skills" / "schedules" / "SKILL.md").is_file()
