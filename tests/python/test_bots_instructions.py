"""Tests for instruction rendering and materialising (Spec 31 sections 6.2 and 13.1)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots.content import (
    BotContent,
    SkillInfo,
    read_agent_text,
    read_memory_text,
    scan_skills,
)
from vector_trading.services.bots.errors import BotForbidden, BotNotFound
from vector_trading.services.bots.instructions import (
    MARKER,
    MAX_MEMORY_RENDER_BYTES,
    MAX_MEMORY_RENDER_LINES,
    MEMORY_TRUNCATED_NOTICE,
    PLATFORM_BOT,
    PLATFORM_FATHER,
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
        name="Father",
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


def _section(text: str) -> list[str]:
    return text.split("## Memory (memory/MEMORY.md)\n", 1)[1].splitlines()


def test_platform_texts_and_marker_match_the_specification() -> None:
    spec = Path(__file__).resolve().parents[2] / "specs" / "31_BOT_MODE.md"
    text = spec.read_text(encoding="utf-8")
    section = text.split("### 6.2 Instructions reach", 1)[1].split("### 6.3 The send", 1)[0]
    blocks = re.findall(r"```text\n(.*?)```", section, re.S)
    assert len(blocks) == 3
    assert blocks[0].splitlines()[0] == MARKER
    assert blocks[1] == PLATFORM_BOT
    assert blocks[2] == PLATFORM_FATHER


def test_render_golden_text_for_a_bot() -> None:
    rendered = render(
        _bot(),
        "# Analyst\n\nReads the runs.\n",
        [
            SkillInfo("weekly-report", "Write the weekly report.", True),
            SkillInfo("alpha", "The first skill.", True),
            SkillInfo("broken", "", False, "invalid SKILL.md front-matter"),
        ],
        "# Memory\n- 2026-11-22: looked at the runs\n",
        father=False,
    )
    expected = """\
<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->
# Analyst (bot `analyst`)

# Analyst

Reads the runs.

## Platform
You are the bot `analyst` of VectorTrading. This working directory is yours.
- Your data is in files/, your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/.
- Work only inside this directory.
- `pbt` runs your commands in the bot scope: only your own bot (`pbt bots ... analyst ...`) and, when allowed, read-only platform commands. Use long options with the value as the next word, and put positionals after `--`.
- Save a note with: pbt bots memory append analyst -- "<note>"

## Skills
- `alpha`: The first skill. (skills/alpha/SKILL.md)
- `weekly-report`: Write the weekly report. (skills/weekly-report/SKILL.md)

## Memory (memory/MEMORY.md)
# Memory
- 2026-11-22: looked at the runs
"""
    assert rendered == expected


def test_render_golden_text_for_the_father() -> None:
    rendered = render(
        _father(),
        "# Father\n\nManages the bots.\n",
        [],
        "# Memory\n",
        father=True,
    )
    expected = """\
<!-- vt-bot: generated from AGENT.md; edit AGENT.md, not this file -->
# Father (bot `father`)

# Father

Manages the bots.

## Platform
You are the Father of this VectorTrading workspace. This working directory is yours.
- Your notes are in memory/ (index memory/MEMORY.md), your skills are in skills/.
- `pbt` runs your commands in the Father scope: every bot and department and most platform commands. Commands that need the user's confirmation are refused with BOT_CONFIRM_REQUIRED and show the command to give the user.
- Hand a task to another bot with: pbt chat send --bot <id> --new -- new "<task>"

## Skills
No skills yet.

## Memory (memory/MEMORY.md)
# Memory
"""
    assert rendered == expected


def test_memory_is_truncated_at_two_hundred_lines() -> None:
    memory = "".join(f"line {index}\n" for index in range(MAX_MEMORY_RENDER_LINES + 1))
    rendered = render(_bot(), "# Analyst\n", [], memory, father=False)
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
    rendered = render(_bot(), "# Analyst\n", [], memory, father=False)
    lines = _section(rendered)
    kept = (MAX_MEMORY_RENDER_BYTES) // len(line)
    assert lines[:kept] == ["x" * 200] * kept
    assert lines[kept] == MEMORY_TRUNCATED_NOTICE
    assert len(lines) == kept + 1


def test_memory_at_the_limits_is_not_truncated() -> None:
    memory = "".join(f"line {index}\n" for index in range(MAX_MEMORY_RENDER_LINES))
    rendered = render(_bot(), "# Analyst\n", [], memory, father=False)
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
        father=False,
    )
    assert written == expected
    assert not (bot_dir / "AGENTS.md").exists()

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

    target.write_text(f"{MARKER}\nstale generated text\n", encoding="utf-8")
    assert materialize(store.root, "analyst", "AGENTS.md") is None
    assert target.read_text(encoding="utf-8").startswith(f"{MARKER}\n# Analyst")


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


def test_materialize_uses_the_father_platform_text(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert materialize(store.root, "father", "AGENTS.md") is None
    text = (store.root / "father" / "AGENTS.md").read_text(encoding="utf-8")
    assert "You are the Father of this VectorTrading workspace." in text
    assert "You are the bot `father`" not in text

    with pytest.raises(BotNotFound):
        materialize(store.root, "missing", "AGENTS.md")
