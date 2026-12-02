"""Tests for the profile folder of layout 2 and the migration from layout 1 (Spec 39 sections 1-4)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots import layout
from vector_trading.services.bots.content import BotContent
from vector_trading.services.bots.defaults import (
    CHIEF_AGENT_MD,
    CHIEF_SOUL_MD,
    DEFAULT_SOUL_MD,
    FATHER_AGENT_MD_V1,
    LEGACY_FATHER_SKILLS,
)
from vector_trading.services.bots.errors import BotInvalid, BotNotFound
from vector_trading.services.bots.layout import (
    LAYOUT,
    LEGACY_MARKERS,
    TAIL_MARKER,
    Step,
    migrate_bot,
    migrate_home,
    read_layout,
    split_agents,
)
from vector_trading.services.bots.model import Bot, HarnessSettings, dump_bot
from vector_trading.services.bots.paths import list_bot_ids
from vector_trading.services.bots.store import BotStore

FIXED = datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)
NOW = "2026-11-22T05:00:00Z"
SKILL = "---\nname: {name}\ndescription: Does {name}.\n---\n\n# {name}\n"
STEPS = ["agent", "soul", "memory", "skills", "copies"]


class Clock:
    """An injected aware UTC clock."""

    def __call__(self) -> datetime:
        return FIXED


def _bot_json(bot_id: str, kind: str = "bot") -> bytes:
    return dump_bot(
        Bot(
            id=bot_id,
            name=bot_id.title(),
            description="",
            kind=kind,  # type: ignore[arg-type]
            enabled=True,
            harness=HarnessSettings(),
            platform_access="read",
            created_at=NOW,
            updated_at=NOW,
        )
    )


def _v1_bot(
    root: Path,
    bot_id: str = "analyst",
    *,
    agent: bytes | None = b"# Analyst\n\nReads the runs.\n",
    memory: bytes | None = b"# Memory\n- 2026-11-01: an old fact\n",
    skills: tuple[str, ...] = ("alpha", "beta"),
) -> Path:
    """A bot directory exactly as layout 1 wrote it."""
    directory = root / bot_id
    directory.mkdir(parents=True)
    (directory / "bot.json").write_bytes(
        _bot_json(bot_id, "father" if bot_id == "father" else "bot")
    )
    if agent is not None:
        (directory / "AGENT.md").write_bytes(agent)
    (directory / "memory").mkdir()
    if memory is not None:
        (directory / "memory" / "MEMORY.md").write_bytes(memory)
    (directory / "memory" / "topic.md").write_text("a note\n", encoding="utf-8")
    (directory / "skills").mkdir()
    for name in skills:
        (directory / "skills" / name).mkdir()
        (directory / "skills" / name / "SKILL.md").write_text(
            SKILL.format(name=name), encoding="utf-8"
        )
    (directory / "files").mkdir()
    (directory / "files" / "data.txt").write_text("keep\n", encoding="utf-8")
    return directory


def _home(tmp_path: Path) -> Path:
    root = tmp_path / "bots"
    root.mkdir()
    return root


def _tree(root: Path) -> dict[str, tuple[Any, ...]]:
    """Every entry below ``root`` with its type and bytes; no link is followed."""
    found: dict[str, tuple[Any, ...]] = {}
    for current, directories, names in os.walk(root, followlinks=False):
        for name in [*directories, *names]:
            path = Path(current) / name
            rel = path.relative_to(root).as_posix()
            if name == ".lock" or ".tmp." in name:
                continue  # the lock file and the temporary file of a killed write
            if path.is_symlink():
                found[rel] = ("link", os.readlink(path))
            elif path.is_dir():
                found[rel] = ("dir",)
            else:
                found[rel] = ("file", path.read_bytes())
    return found


def _without_audit(tree: dict[str, tuple[Any, ...]]) -> dict[str, tuple[Any, ...]]:
    return {rel: value for rel, value in tree.items() if rel != "audit.log"}


def _statuses(steps: list[Step]) -> dict[str, str]:
    return {step.step: step.status for step in steps}


def _audit_lines(root: Path) -> list[dict[str, Any]]:
    path = root / "audit.log"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# ----- the plain v1 bot -----


def test_a_plain_v1_bot_moves_to_layout_2(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)

    steps = migrate_bot(root, "analyst")

    assert [step.step for step in steps] == STEPS
    assert _statuses(steps) == {
        "agent": "done",
        "soul": "done",
        "memory": "done",
        "skills": "done",
        "copies": "skipped",
    }
    assert (bot / "AGENTS.md").read_bytes() == b"# Analyst\n\nReads the runs.\n"
    assert not (bot / "AGENT.md").exists()
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").read_bytes() == (
        b"# Analyst\n\nReads the runs.\n"
    )
    assert (bot / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD
    assert (bot / "MEMORY.md").read_bytes() == b"# Memory\n- 2026-11-01: an old fact\n"
    assert not (bot / "memory" / "MEMORY.md").exists()
    assert (bot / "memory" / "topic.md").read_text(encoding="utf-8") == "a note\n"
    for name in ("alpha", "beta"):
        assert (bot / ".agents" / "skills" / name / "SKILL.md").read_text(
            encoding="utf-8"
        ) == SKILL.format(name=name)
    assert not (bot / "skills").exists()
    assert (bot / "files" / "data.txt").read_text(encoding="utf-8") == "keep\n"


def test_the_father_gets_the_chief_soul(tmp_path: Path) -> None:
    root = _home(tmp_path)
    father = _v1_bot(root, "father", agent=CHIEF_AGENT_MD.encode(), skills=())
    migrate_bot(root, "father")
    assert (father / "SOUL.md").read_text(encoding="utf-8") == CHIEF_SOUL_MD


def test_the_agent_text_is_copied_byte_for_byte_with_crlf_and_a_bom(tmp_path: Path) -> None:
    root = _home(tmp_path)
    text = "﻿# Analyst\r\n\r\nline  \r\né\t✓\r\n".encode()
    bot = _v1_bot(root, agent=text)
    migrate_bot(root, "analyst")
    assert (bot / "AGENTS.md").read_bytes() == text
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").read_bytes() == text
    user, tail = split_agents((bot / "AGENTS.md").read_bytes().decode("utf-8"))
    assert user.encode("utf-8") == text
    assert tail is None


def test_a_bot_that_is_already_in_layout_2_gives_five_skipped_steps_and_no_audit_line(
    tmp_path: Path,
) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    migrate_bot(root, "analyst")
    lines = _audit_lines(root)
    assert len(lines) == 1

    before = _tree(root)
    steps = migrate_bot(root, "analyst")
    assert [step.step for step in steps] == STEPS
    assert {step.status for step in steps} == {"skipped"}
    assert _tree(root) == before
    assert _audit_lines(root) == lines


def test_a_second_run_of_the_home_changes_nothing(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root, "father", agent=CHIEF_AGENT_MD.encode())
    _v1_bot(root, "analyst")
    _v1_bot(root, "scout", skills=())

    first = migrate_home(root)
    assert first.from_layout == 1
    assert first.to_layout == LAYOUT
    assert [bot.id for bot in first.bots] == ["father", "analyst", "scout"]
    assert read_layout(root) == LAYOUT
    assert (root / ".layout").read_bytes() == b"2\n"

    snapshot = _tree(root)
    second = migrate_home(root)
    assert second.bots == ()
    assert _tree(root) == snapshot
    forced = migrate_home(root, force=True)
    assert {step.status for bot in forced.bots for step in bot.steps} == {"skipped"}
    assert _tree(root) == snapshot


# ----- conflicts -----


def test_a_hand_written_agents_md_is_kept_as_the_user_part_and_reported(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=b"# From AGENT.md\n")
    (bot / "AGENTS.md").write_bytes(b"# Written by hand for codex\n")

    steps = migrate_bot(root, "analyst")

    agent = next(step for step in steps if step.step == "agent")
    assert agent.status == "conflict"
    assert (bot / "AGENTS.md").read_bytes() == b"# Written by hand for codex\n"
    assert not (bot / "AGENT.md").exists()
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").read_bytes() == b"# From AGENT.md\n"
    assert _statuses(steps)["soul"] == "done"


def test_an_agents_md_with_the_new_marker_next_to_an_agent_md_is_a_conflict(
    tmp_path: Path,
) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=b"# Old\n")
    kept = f"# Newer\n{TAIL_MARKER}\n# Platform\n".encode()
    (bot / "AGENTS.md").write_bytes(kept)
    steps = migrate_bot(root, "analyst")
    assert _statuses(steps)["agent"] == "conflict"
    assert (bot / "AGENTS.md").read_bytes() == kept
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").read_bytes() == b"# Old\n"


def test_a_generated_agents_md_of_layout_1_is_moved_aside(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=b"# Real text\n")
    generated = f"{LEGACY_MARKERS[0]}\n# Analyst (bot `analyst`)\n\n# Real text\n".encode()
    (bot / "AGENTS.md").write_bytes(generated)

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["agent"] == "done"
    assert (bot / "AGENTS.md").read_bytes() == b"# Real text\n"
    assert (bot / ".vt" / "migrated-v1" / "AGENTS.generated.md").read_bytes() == generated
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").read_bytes() == b"# Real text\n"


def test_a_generated_agents_md_without_an_agent_md_is_moved_aside_and_no_text_is_invented(
    tmp_path: Path,
) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=None)
    generated = f"{LEGACY_MARKERS[0]}\n# Analyst\n".encode()
    (bot / "AGENTS.md").write_bytes(generated)
    steps = migrate_bot(root, "analyst")
    assert _statuses(steps)["agent"] == "done"
    assert not (bot / "AGENTS.md").exists()
    assert (bot / ".vt" / "migrated-v1" / "AGENTS.generated.md").read_bytes() == generated


def test_no_agent_md_and_no_agents_md_is_skipped(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=None)
    steps = migrate_bot(root, "analyst")
    assert _statuses(steps)["agent"] == "skipped"
    assert not (bot / "AGENTS.md").exists()


def test_both_memory_indexes_keep_the_root_one_and_move_the_old_one_to_a_note(
    tmp_path: Path,
) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    (bot / "MEMORY.md").write_bytes(b"# Memory\n- 2026-12-01: the newer index\n")

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["memory"] == "conflict"
    assert (bot / "MEMORY.md").read_bytes() == b"# Memory\n- 2026-12-01: the newer index\n"
    assert (bot / "memory" / "memory-index-v1.md").read_bytes() == (
        b"# Memory\n- 2026-11-01: an old fact\n"
    )
    assert not (bot / "memory" / "MEMORY.md").exists()


def test_the_old_index_note_never_overwrites_an_existing_note(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    (bot / "MEMORY.md").write_bytes(b"# Memory\n")
    (bot / "memory" / "memory-index-v1.md").write_bytes(b"an earlier note\n")
    migrate_bot(root, "analyst")
    assert (bot / "memory" / "memory-index-v1.md").read_bytes() == b"an earlier note\n"
    assert (bot / "memory" / "memory-index-v1-2.md").read_bytes() == (
        b"# Memory\n- 2026-11-01: an old fact\n"
    )


def test_a_missing_index_is_created(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, memory=None)
    steps = migrate_bot(root, "analyst")
    assert _statuses(steps)["memory"] == "done"
    assert (bot / "MEMORY.md").read_text(encoding="utf-8") == "# Memory\n"


def test_a_skill_name_clash_leaves_both_in_place_and_moves_the_others(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, skills=("alpha", "beta"))
    own = bot / ".agents" / "skills" / "alpha"
    own.mkdir(parents=True)
    (own / "SKILL.md").write_text(SKILL.format(name="alpha") + "newer\n", encoding="utf-8")

    steps = migrate_bot(root, "analyst")

    skills = next(step for step in steps if step.step == "skills")
    assert skills.status == "conflict"
    assert "alpha" in skills.detail
    assert (own / "SKILL.md").read_text(encoding="utf-8").endswith("newer\n")
    assert (bot / "skills" / "alpha" / "SKILL.md").read_text(encoding="utf-8") == SKILL.format(
        name="alpha"
    )
    assert (bot / ".agents" / "skills" / "beta" / "SKILL.md").is_file()
    assert not (bot / "skills" / "beta").exists()
    # the folder stays while a skill is left in it
    assert (bot / "skills").is_dir()


def test_skills_as_a_link_is_left_in_place_and_reported(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, skills=())
    outside = tmp_path / "elsewhere"
    (outside / "stolen").mkdir(parents=True)
    (outside / "stolen" / "SKILL.md").write_text(SKILL.format(name="stolen"), encoding="utf-8")
    (bot / "skills").rmdir()
    (bot / "skills").symlink_to(outside, target_is_directory=True)

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["skills"] == "conflict"
    assert (bot / "skills").is_symlink()
    assert (outside / "stolen" / "SKILL.md").is_file()
    assert not (bot / ".agents" / "skills" / "stolen").exists()
    assert _statuses(steps)["agent"] == "done"


def test_a_skill_directory_that_is_a_link_is_left_in_place(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, skills=("beta",))
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (bot / "skills" / "linked").symlink_to(outside, target_is_directory=True)

    steps = migrate_bot(root, "analyst")

    skills = next(step for step in steps if step.step == "skills")
    assert skills.status == "conflict"
    assert "linked" in skills.detail
    assert (bot / "skills" / "linked").is_symlink()
    assert (bot / ".agents" / "skills" / "beta").is_dir()
    assert not (bot / ".agents" / "skills" / "linked").exists()


def test_a_linked_agents_directory_leaves_the_skills_and_writes_nothing_outside(
    tmp_path: Path,
) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (bot / ".agents").symlink_to(outside, target_is_directory=True)

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["skills"] == "conflict"
    assert list(outside.iterdir()) == []
    assert (bot / "skills" / "alpha" / "SKILL.md").is_file()


def test_a_linked_agent_md_is_not_read_or_copied(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=None)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET\n", encoding="utf-8")
    (bot / "AGENT.md").symlink_to(secret)

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["agent"] == "conflict"
    assert not (bot / "AGENTS.md").exists()
    assert (bot / "AGENT.md").is_symlink()
    assert secret.read_text(encoding="utf-8") == "TOP SECRET\n"
    assert "TOP SECRET" not in json.dumps(_without_audit(_tree(root)), default=str)


@pytest.mark.skipif(os.name != "posix", reason="hard links need POSIX semantics here")
def test_a_hard_linked_agent_md_is_not_read_or_copied(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root, agent=None)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET\n", encoding="utf-8")
    os.link(secret, bot / "AGENT.md")

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["agent"] == "conflict"
    assert not (bot / "AGENTS.md").exists()
    assert (bot / "AGENT.md").exists()
    assert secret.read_text(encoding="utf-8") == "TOP SECRET\n"


@pytest.mark.skipif(os.name != "posix", reason="hard links need POSIX semantics here")
def test_a_hard_linked_memory_index_is_left_in_place(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    os.link(bot / "memory" / "MEMORY.md", tmp_path / "other-name.md")
    steps = migrate_bot(root, "analyst")
    assert _statuses(steps)["memory"] == "conflict"
    assert (bot / "memory" / "MEMORY.md").is_file()
    assert not (bot / "MEMORY.md").exists()


def test_a_linked_vt_directory_keeps_agent_md_and_writes_nothing_outside(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (bot / ".vt").symlink_to(outside, target_is_directory=True)

    steps = migrate_bot(root, "analyst")

    assert _statuses(steps)["agent"] == "conflict"
    assert (bot / "AGENT.md").read_bytes() == b"# Analyst\n\nReads the runs.\n"
    assert list(outside.iterdir()) == []


def test_a_linked_soul_md_is_left_and_a_linked_bot_directory_is_not_touched(
    tmp_path: Path,
) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    outside = tmp_path / "outside.md"
    outside.write_text("x\n", encoding="utf-8")
    (bot / "SOUL.md").symlink_to(outside)
    assert _statuses(migrate_bot(root, "analyst"))["soul"] == "conflict"
    assert outside.read_text(encoding="utf-8") == "x\n"

    real = _v1_bot(tmp_path / "external", "ghost")
    (root / "ghost").symlink_to(real, target_is_directory=True)
    report = migrate_home(root)
    ghost = next(bot for bot in report.bots if bot.id == "ghost")
    assert [step.status for step in ghost.steps] == ["conflict"]
    assert (real / "AGENT.md").is_file()
    assert not (real / "SOUL.md").exists()
    assert report.failed == ()


# ----- the report, dry run and .layout -----


def test_dry_run_writes_nothing_and_plans_what_the_run_does(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root, "father", agent=CHIEF_AGENT_MD.encode())
    clash = _v1_bot(root, "analyst")
    (clash / "MEMORY.md").write_bytes(b"# Memory\n")
    (clash / "AGENTS.md").write_bytes(b"by hand\n")
    before = _tree(root)

    planned = migrate_home(root, dry_run=True)

    assert _tree(root) == before
    assert not (root / ".layout").exists()
    assert planned.dry_run is True
    assert (planned.from_layout, planned.to_layout) == (1, LAYOUT)

    done = migrate_home(root)
    assert done.dry_run is False
    assert [bot.as_dict() for bot in done.bots] == [bot.as_dict() for bot in planned.bots]
    assert planned.conflicts == done.conflicts == 2
    assert planned.as_dict() == {**done.as_dict(), "dry_run": True}
    data = done.as_dict()
    assert set(data) == {"from", "to", "dry_run", "bots", "conflicts"}
    assert data["bots"][0] == {  # type: ignore[index]
        "id": "father",
        "steps": [step.as_dict() for step in done.bots[0].steps],
    }
    assert set(done.bots[0].steps[0].as_dict()) == {"step", "status", "detail"}


def test_conflicts_are_not_failures_and_layout_is_written(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(root)
    (bot / "AGENTS.md").write_bytes(b"by hand\n")
    report = migrate_home(root)
    assert report.conflicts == 1
    assert report.failed == ()
    assert read_layout(root) == LAYOUT


def test_layout_is_not_written_while_a_bot_fails_and_the_other_bots_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _home(tmp_path)
    _v1_bot(root, "analyst")
    _v1_bot(root, "scout")
    real = layout._step_soul

    def failing(ctx: Any) -> Any:
        if ctx.bot_id == "analyst":
            raise OSError("disk full")
        return real(ctx)

    monkeypatch.setitem(layout._STEPS, "soul", failing)
    report = migrate_home(root)
    assert report.failed == (("analyst", "disk full"),)
    assert not (root / ".layout").exists()
    assert (root / "scout" / "SOUL.md").is_file()
    assert report.to_layout == 1
    failure = [line for line in _audit_lines(root) if line["ok"] is False]
    assert [line["target"] for line in failure] == ["analyst"]

    monkeypatch.setitem(layout._STEPS, "soul", real)
    report = migrate_home(root)
    assert report.failed == ()
    assert read_layout(root) == LAYOUT
    assert (root / "analyst" / "SOUL.md").is_file()
    assert (root / "analyst" / "AGENTS.md").is_file()


def test_a_newer_layout_is_left_alone(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    (root / ".layout").write_text("3\n", encoding="utf-8")
    before = _tree(root)
    report = migrate_home(root, force=True)
    assert report.bots == ()
    assert _tree(root) == before


@pytest.mark.parametrize("content", ["", "x\n", "2\n\n", "02", "1\n"])
def test_an_unreadable_or_old_layout_file_runs_the_migration(tmp_path: Path, content: str) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    (root / ".layout").write_text(content, encoding="utf-8")
    if content.strip() == "2" or content.strip() == "02":
        assert migrate_home(root).bots == ()
        return
    report = migrate_home(root)
    assert report.bots
    assert (root / ".layout").read_bytes() == b"2\n"


def test_dot_names_are_never_bot_ids(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    for name in (".shared", ".layout", ".trash"):
        (root / name).mkdir(exist_ok=True)
        (root / name / "bot.json").write_text("{}", encoding="utf-8")
    assert list_bot_ids(root) == ["analyst"]
    for name in (".shared", ".layout"):
        with pytest.raises(BotInvalid):
            migrate_bot(root, name)
    assert [bot.id for bot in migrate_home(root, dry_run=True).bots] == ["analyst"]


def test_a_layout_file_that_cannot_be_written_is_reported_not_raised(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    (root / ".layout").mkdir()
    report = migrate_home(root)
    assert [item[0] for item in report.failed] == [".layout"]
    assert (root / "analyst" / "AGENTS.md").is_file()


def test_a_missing_bot_and_a_bad_id_are_refused(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    with pytest.raises(BotNotFound):
        migrate_bot(root, "missing")
    with pytest.raises(BotInvalid):
        migrate_bot(root, "../analyst")
    with pytest.raises(BotInvalid):
        migrate_bot(root, ".shared")


def test_the_migration_runs_under_the_bots_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    events: list[str] = []

    class Recorder:
        def __enter__(self) -> None:
            events.append("enter")

        def __exit__(self, *_exc: object) -> None:
            events.append("exit")

    monkeypatch.setattr(layout, "bots_lock", lambda _root: Recorder())
    original = layout._run_steps

    def run_steps(ctx: Any) -> Any:
        events.append("steps")
        return original(ctx)

    monkeypatch.setattr(layout, "_run_steps", run_steps)
    migrate_bot(root, "analyst")
    assert events == ["enter", "steps", "exit"]


# ----- the audit line -----


def test_the_audit_line_has_step_names_and_counts_and_no_content(tmp_path: Path) -> None:
    root = _home(tmp_path)
    bot = _v1_bot(
        root,
        agent=b"password-hunter2 is in this text\n",
        memory=b"# Memory\n- 2026-11-01: api_key=sk-LEAK\n",
        skills=("secret-skill",),
    )
    (bot / "files" / "private-file.txt").write_text("x", encoding="utf-8")

    migrate_bot(root, "analyst")

    lines = _audit_lines(root)
    assert len(lines) == 1
    line = lines[0]
    assert line["kind"] == "mutation"
    assert line["target"] == "analyst"
    assert line["ok"] is True
    assert line["command"] == (
        "bot.migrate agent=done/1 soul=done/1 memory=done/1 skills=done/1 copies=skipped"
    )
    raw = (root / "audit.log").read_text(encoding="utf-8")
    for leak in ("hunter2", "sk-LEAK", "secret-skill", "private-file", "Reads the runs"):
        assert leak not in raw


def test_one_audit_line_per_bot_for_a_home(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root, "analyst")
    _v1_bot(root, "scout")
    migrate_home(root)
    assert [(line["target"], line["command"].split(" ")[0]) for line in _audit_lines(root)] == [
        ("analyst", "bot.migrate"),
        ("scout", "bot.migrate"),
    ]
    assert not (root / ".layout").is_dir()


def test_a_dry_run_writes_no_audit_line(tmp_path: Path) -> None:
    root = _home(tmp_path)
    _v1_bot(root)
    migrate_home(root, dry_run=True)
    assert _audit_lines(root) == []


# ----- a crash between steps -----


def _final_tree(tmp_path: Path, name: str) -> dict[str, tuple[Any, ...]]:
    root = tmp_path / name / "bots"
    root.mkdir(parents=True)
    _v1_bot(root, "analyst")
    migrate_home(root)
    return _without_audit(_tree(root))


def test_a_rerun_after_a_crash_between_steps_finishes_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _final_tree(tmp_path, "reference")
    root = _home(tmp_path)
    bot = _v1_bot(root)

    calls = {"count": 0}
    real = layout._step_memory

    def crash(ctx: Any) -> Any:
        calls["count"] += 1
        raise KeyboardInterrupt

    monkeypatch.setitem(layout._STEPS, "memory", crash)
    with pytest.raises(KeyboardInterrupt):
        migrate_home(root)
    assert calls["count"] == 1
    # the first two steps are done, the rest is untouched, and nothing was lost
    assert (bot / "AGENTS.md").is_file()
    assert (bot / "SOUL.md").is_file()
    assert (bot / "memory" / "MEMORY.md").is_file()
    assert (bot / "skills" / "alpha").is_dir()
    assert not (root / ".layout").exists()

    monkeypatch.setitem(layout._STEPS, "memory", real)
    report = migrate_home(root)
    assert report.failed == ()
    assert read_layout(root) == LAYOUT
    statuses = _statuses(list(report.bots[0].steps))
    assert statuses["agent"] == "skipped"
    assert statuses["memory"] == "done"
    assert statuses["skills"] == "done"
    assert _without_audit(_tree(root)) == expected


def test_a_crash_after_agents_md_is_written_but_before_agent_md_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _final_tree(tmp_path, "reference")
    root = _home(tmp_path)
    bot = _v1_bot(root)
    real = layout._Context.move_aside

    def crash(self: Any, *args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(layout._Context, "move_aside", crash)
    with pytest.raises(KeyboardInterrupt):
        migrate_bot(root, "analyst")
    assert (bot / "AGENTS.md").read_bytes() == (bot / "AGENT.md").read_bytes()

    monkeypatch.setattr(layout._Context, "move_aside", real)
    steps = migrate_bot(root, "analyst")
    assert _statuses(steps)["agent"] == "done"
    assert "already" in steps[0].detail
    assert not (bot / "AGENT.md").exists()
    migrate_home(root)
    assert _without_audit(_tree(root)) == expected


@pytest.mark.parametrize("point", range(1, 14))
def test_a_kill_at_any_replace_is_repaired_by_the_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: int
) -> None:
    expected = _final_tree(tmp_path, "reference")
    root = _home(tmp_path)
    _v1_bot(root)
    count = {"n": 0}
    real = os.replace

    def dying(src: Any, dst: Any) -> None:
        count["n"] += 1
        if count["n"] == point:
            raise SystemExit("killed")
        real(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", dying)
        killed = False
        try:
            migrate_home(root)
        except SystemExit:
            killed = True
    assert killed or count["n"] < point

    report = migrate_home(root)
    assert report.failed == ()
    assert read_layout(root) == LAYOUT
    assert _without_audit(_tree(root)) == expected


@pytest.mark.skipif(os.name != "posix", reason="sends a real signal")
@pytest.mark.parametrize("point", [1, 4, 7])
def test_a_process_killed_by_sigterm_mid_migration_is_repaired(tmp_path: Path, point: int) -> None:
    expected = _final_tree(tmp_path, "reference")
    root = _home(tmp_path)
    _v1_bot(root)
    script = textwrap.dedent(
        f"""
        import os, signal, sys
        from pathlib import Path
        from vector_trading.services.bots.layout import migrate_home
        real = os.replace
        count = [0]
        def dying(src, dst):
            count[0] += 1
            if count[0] == {point}:
                os.kill(os.getpid(), signal.SIGTERM)
                signal.pause()
            real(src, dst)
        os.replace = dying
        migrate_home(Path(sys.argv[1]))
        """
    )
    process = subprocess.run(
        [sys.executable, "-I", "-c", script, str(root)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
    )
    assert process.returncode != 0
    assert not (root / ".layout").exists()

    report = migrate_home(root)
    assert report.failed == ()
    assert read_layout(root) == LAYOUT
    assert _without_audit(_tree(root)) == expected


# ----- ensure_father runs the migration -----


def _v1_home(tmp_path: Path, **father: Any) -> BotStore:
    root = tmp_path / "bots"
    root.mkdir()
    _v1_bot(root, "father", skills=(), **father)
    _v1_bot(root, "analyst")
    return BotStore(tmp_path, Clock())


def test_ensure_father_migrates_a_v1_home_and_upgrades_the_legacy_chief_text(
    tmp_path: Path,
) -> None:
    store = _v1_home(tmp_path, agent=FATHER_AGENT_MD_V1.encode())
    father = tmp_path / "bots" / "father"
    for name, text in LEGACY_FATHER_SKILLS.items():
        (father / "skills" / name).mkdir()
        (father / "skills" / name / "SKILL.md").write_text(text, encoding="utf-8")
    (father / "skills" / "mine").mkdir()
    (father / "skills" / "mine" / "SKILL.md").write_text(SKILL.format(name="mine"), "utf-8")

    store.ensure_father()

    assert split_agents((father / "AGENTS.md").read_text(encoding="utf-8")) == (
        CHIEF_AGENT_MD,
        None,
    )
    assert not (father / "AGENT.md").exists()
    assert (father / ".vt" / "migrated-v1" / "AGENT.md").read_text(encoding="utf-8") == (
        FATHER_AGENT_MD_V1
    )
    assert (father / "SOUL.md").read_text(encoding="utf-8") == CHIEF_SOUL_MD
    # the unchanged legacy skills are gone and are not moved into .agents/skills
    assert sorted(p.name for p in (father / ".agents" / "skills").iterdir()) == ["mine"]
    assert not (father / "skills").exists()
    assert (tmp_path / "bots" / ".layout").read_bytes() == b"2\n"
    assert (tmp_path / "bots" / "analyst" / "AGENTS.md").read_bytes() == (
        b"# Analyst\n\nReads the runs.\n"
    )

    snapshot = _tree(tmp_path / "bots")
    store.ensure_father()
    assert _tree(tmp_path / "bots") == snapshot


def test_ensure_father_keeps_a_changed_chief_text(tmp_path: Path) -> None:
    store = _v1_home(tmp_path, agent=(FATHER_AGENT_MD_V1 + "\nMy own rule.\n").encode())
    store.ensure_father()
    text = (tmp_path / "bots" / "father" / "AGENTS.md").read_text(encoding="utf-8")
    assert text == FATHER_AGENT_MD_V1 + "\nMy own rule.\n"


def test_ensure_father_upgrades_the_legacy_text_below_a_tail_too(tmp_path: Path) -> None:
    store = BotStore(tmp_path, Clock())
    store.ensure_father()
    agents = tmp_path / "bots" / "father" / "AGENTS.md"
    agents.write_text(f"{FATHER_AGENT_MD_V1}{TAIL_MARKER}\n# Platform\nold tail\n", "utf-8")
    store.ensure_father()
    assert agents.read_text(encoding="utf-8") == (
        f"{CHIEF_AGENT_MD}{TAIL_MARKER}\n# Platform\nold tail\n"
    )


def test_a_fresh_home_is_created_in_layout_2(tmp_path: Path) -> None:
    store = BotStore(tmp_path, Clock())
    store.ensure_father()
    father = tmp_path / "bots" / "father"
    assert read_layout(tmp_path / "bots") == LAYOUT
    assert (father / "AGENTS.md").read_text(encoding="utf-8") == CHIEF_AGENT_MD
    assert (father / "SOUL.md").read_text(encoding="utf-8") == CHIEF_SOUL_MD
    assert (father / "MEMORY.md").read_text(encoding="utf-8") == "# Memory\n"
    assert (father / "memory").is_dir()
    assert (father / ".agents" / "skills").is_dir()
    assert not (father / "AGENT.md").exists()
    assert not (father / "skills").exists()
    assert not (father / ".vt").exists()
    assert _audit_lines(tmp_path / "bots") == []


def test_a_bot_created_by_the_store_is_in_layout_2(tmp_path: Path) -> None:
    store = BotStore(tmp_path, Clock())
    store.ensure_father()
    store.create("analyst", name="Analyst", description="Reads runs.")
    bot = tmp_path / "bots" / "analyst"
    assert sorted(p.name for p in bot.iterdir()) == [
        ".agents",
        "AGENTS.md",
        "MEMORY.md",
        "SOUL.md",
        "bot.json",
        "files",
        "memory",
    ]
    assert (bot / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD
    assert (bot / ".agents" / "skills").is_dir()
    assert [step.status for step in migrate_bot(tmp_path / "bots", "analyst")] == ["skipped"] * 5


def test_agent_show_returns_the_old_agent_md_text_after_the_migration(tmp_path: Path) -> None:
    store = _v1_home(tmp_path)
    store.ensure_father()
    shown = BotContent(store).agent_show("analyst")
    assert shown["text"] == "# Analyst\n\nReads the runs.\n"
    assert shown["file"] == "AGENTS.md"
