"""Tests for the rollback from layout 2 to layout 1 and the dry run (Spec 39 section 5.4)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from tests.python.test_bots_layout import (
    SKILL,
    _audit_lines,
    _bot_json,
    _statuses,
    _tree,
    _v1_bot,
    _without_audit,
)
from vector_trading.services.bots import layout, layout_rollback
from vector_trading.services.bots.defaults import CHIEF_SOUL_MD, DEFAULT_SOUL_MD
from vector_trading.services.bots.instructions import materialize
from vector_trading.services.bots.layout import (
    LAYOUT,
    MARKER,
    TAIL_MARKER,
    migrate_home,
    read_layout,
)
from vector_trading.services.bots.layout_rollback import (
    ROLLBACK_LAYOUT,
    rollback_bot,
    rollback_home,
)

OLD_AGENT = b"# Analyst\n\nReads the runs.\n"
STEPS = ["agent", "soul", "memory", "skills", "copies"]


def _v2_home(tmp_path: Path, name: str = "bots", **agent: Any) -> Path:
    """A home that layout 1 wrote and the migration moved to layout 2."""
    root = tmp_path / name
    root.mkdir()
    _v1_bot(root, "analyst", **agent)
    migrate_home(root)
    assert read_layout(root) == LAYOUT
    return root


def _hash(root: Path) -> str:
    """One digest of every entry below ``root``: the type, the name and the bytes of each."""
    digest = hashlib.sha256()
    for rel, value in sorted(_tree(root).items()):
        digest.update(repr((rel, value)).encode())
    return digest.hexdigest()


def _bot_tree(root: Path, bot_id: str = "analyst") -> dict[str, tuple[Any, ...]]:
    return {rel: v for rel, v in _tree(root).items() if rel.split("/")[0] == bot_id}


# ----- v1 -> v2 -> v1 -----


@pytest.mark.parametrize(
    "agent",
    [
        b"# Analyst\n\nReads the runs.\n",
        b"# Analyst\r\n\r\nReads the runs.\r\n",
        b"\xef\xbb\xbf# Analyst\r\n\r\nReads the runs.\r\n",
        b"# Analyst\n\nno final line break",
        b"",
    ],
    ids=["lf", "crlf", "bom-crlf", "no-final-newline", "empty"],
)
def test_a_round_trip_restores_agent_md_byte_for_byte_when_soul_is_the_default(
    tmp_path: Path, agent: bytes
) -> None:
    root = tmp_path / "bots"
    root.mkdir()
    bot = _v1_bot(root, "analyst", agent=agent)
    before = {rel: v for rel, v in _tree(root).items() if rel != "audit.log"}

    migrate_home(root)
    assert (bot / "AGENTS.md").read_bytes() == agent
    report = rollback_home(root)

    assert report.failed == ()
    assert (report.from_layout, report.to_layout) == (LAYOUT, ROLLBACK_LAYOUT)
    assert (bot / "AGENT.md").read_bytes() == agent
    assert (root / ".layout").read_bytes() == b"1\n"
    after = _without_audit(_tree(root))
    # everything layout 1 had is back in its place, and nothing else is outside .vt
    outside = {rel: v for rel, v in after.items() if not rel.startswith("analyst/.vt")}
    outside.pop(".layout")
    assert outside == before


def test_a_round_trip_restores_the_memory_and_skill_paths(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    assert (bot / "MEMORY.md").is_file()
    assert (bot / ".agents" / "skills" / "alpha" / "SKILL.md").is_file()

    report = rollback_home(root)

    steps = {step.step: step for step in report.bots[0].steps}
    assert [step.status for step in steps.values()] == ["done", "done", "done", "done", "skipped"]
    assert (bot / "memory" / "MEMORY.md").read_bytes() == b"# Memory\n- 2026-11-01: an old fact\n"
    assert not (bot / "MEMORY.md").exists()
    for name in ("alpha", "beta"):
        text = (bot / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert text == SKILL.format(name=name)
        assert not (bot / ".agents" / "skills" / name).exists()
    assert not (bot / ".agents").exists()
    assert (bot / "memory" / "topic.md").read_text(encoding="utf-8") == "a note\n"
    assert (bot / "files" / "data.txt").read_text(encoding="utf-8") == "keep\n"


def test_the_files_of_layout_2_go_to_migrated_v2_and_nothing_is_deleted(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    generated = f"{MARKER}\n# copy\n".encode()
    (bot / "CLAUDE.md").write_bytes(generated)
    (bot / "QWEN.md").write_bytes(generated)
    agents = (bot / "AGENTS.md").read_bytes()
    soul = (bot / "SOUL.md").read_bytes()

    rollback_home(root)

    aside = bot / ".vt" / "migrated-v2"
    assert (aside / "AGENTS.md").read_bytes() == agents
    assert (aside / "SOUL.md").read_bytes() == soul
    assert (aside / "CLAUDE.md").read_bytes() == generated
    assert (aside / "QWEN.md").read_bytes() == generated
    for name in ("AGENTS.md", "SOUL.md", "CLAUDE.md", "QWEN.md"):
        assert not (bot / name).exists()
    # what the migration kept stays kept
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").read_bytes() == OLD_AGENT


def test_a_turn_between_the_migration_and_the_rollback_does_not_change_the_text(
    tmp_path: Path,
) -> None:
    """The tail that a turn writes is not part of AGENT.md; the user part is."""
    root = _v2_home(tmp_path)
    assert materialize(root, "analyst", "CLAUDE.md") is None
    bot = root / "analyst"
    assert TAIL_MARKER in (bot / "AGENTS.md").read_text(encoding="utf-8")
    assert (bot / "CLAUDE.md").read_text(encoding="utf-8").startswith(MARKER)

    report = rollback_home(root)

    assert report.failed == ()
    assert (bot / "AGENT.md").read_bytes() == OLD_AGENT
    assert (bot / ".vt" / "migrated-v2" / "CLAUDE.md").is_file()
    assert not (bot / "CLAUDE.md").exists()
    assert TAIL_MARKER in (bot / ".vt" / "migrated-v2" / "AGENTS.md").read_text(encoding="utf-8")


def test_a_copy_is_known_by_its_first_line_not_by_the_harness_that_reads_it(tmp_path: Path) -> None:
    """No plugin is installed here, so no harness says which file it reads."""
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    (bot / "DEMO.md").write_text(f"{MARKER}\n# copy\n", encoding="utf-8")
    (bot / "NOTES.md").write_text(f"# mine\n{MARKER}\n", encoding="utf-8")
    (bot / "files" / "DEMO.md").write_text(f"{MARKER}\n# copy\n", encoding="utf-8")

    report = rollback_home(root)

    assert [s.detail for s in report.bots[0].steps if s.step == "copies"] == ["moved DEMO.md"]
    assert (bot / ".vt" / "migrated-v2" / "DEMO.md").is_file()
    assert (bot / "NOTES.md").is_file() and (bot / "files" / "DEMO.md").is_file()


def test_a_hand_written_and_a_v1_copy_are_not_moved(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    (bot / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
    (bot / "QWEN.md").write_text(f"{layout.LEGACY_MARKERS[0]}\n# old\n", encoding="utf-8")

    report = rollback_home(root)

    assert _statuses(list(report.bots[0].steps))["copies"] == "skipped"
    assert (bot / "CLAUDE.md").read_text(encoding="utf-8") == "# mine\n"
    assert (bot / "QWEN.md").is_file()


def test_the_father_keeps_its_default_soul_out_of_agent_md(tmp_path: Path) -> None:
    root = tmp_path / "bots"
    root.mkdir()
    _v1_bot(root, "father", agent=b"# Chief\n")
    migrate_home(root)
    assert (root / "father" / "SOUL.md").read_text(encoding="utf-8") == CHIEF_SOUL_MD

    rollback_home(root)

    assert (root / "father" / "AGENT.md").read_bytes() == b"# Chief\n"


# ----- a soul that is not the default -----


def test_a_changed_soul_is_added_to_agent_md_under_a_soul_heading(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    (bot / "SOUL.md").write_text("# Soul\n\nDry and exact.\n", encoding="utf-8")

    report = rollback_home(root)

    expected = OLD_AGENT + b"\n## Soul\n\n# Soul\n\nDry and exact.\n"
    assert (bot / "AGENT.md").read_bytes() == expected
    assert "## Soul" in report.bots[0].steps[0].detail
    assert (
        (bot / ".vt" / "migrated-v2" / "SOUL.md")
        .read_text(encoding="utf-8")
        .endswith("Dry and exact.\n")
    )


def test_a_soul_without_a_final_newline_and_a_user_part_without_one_get_clean_breaks(
    tmp_path: Path,
) -> None:
    root = _v2_home(tmp_path, agent=b"# Analyst")
    (root / "analyst" / "SOUL.md").write_bytes(b"calm")

    rollback_home(root)

    assert (root / "analyst" / "AGENT.md").read_bytes() == b"# Analyst\n\n## Soul\n\ncalm\n"


def test_an_empty_soul_adds_nothing(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    (root / "analyst" / "SOUL.md").write_bytes(b"\n  \n")

    rollback_home(root)

    assert (root / "analyst" / "AGENT.md").read_bytes() == OLD_AGENT


def test_a_soul_that_is_not_utf_8_is_added_as_text(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    (root / "analyst" / "SOUL.md").write_bytes(b"caf\xe9 \x00 ok\n")

    rollback_home(root)

    text = (root / "analyst" / "AGENT.md").read_text(encoding="utf-8")
    assert text.endswith("## Soul\n\ncaf� � ok\n")


def test_the_chief_default_is_not_the_default_of_another_bot(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    (root / "analyst" / "SOUL.md").write_text(CHIEF_SOUL_MD, encoding="utf-8")

    rollback_home(root)

    assert (root / "analyst" / "AGENT.md").read_bytes().endswith(CHIEF_SOUL_MD.encode())


# ----- a dry run -----


def test_a_dry_run_leaves_the_tree_hash_unchanged_and_lists_what_the_run_does(
    tmp_path: Path,
) -> None:
    root = _v2_home(tmp_path)
    (root / "analyst" / "SOUL.md").write_text("# Soul\n\nDry.\n", encoding="utf-8")
    (root / "analyst" / "CLAUDE.md").write_text(f"{MARKER}\n# copy\n", encoding="utf-8")
    before = _hash(root)
    tree = _tree(root)

    planned = rollback_home(root, dry_run=True)

    assert _hash(root) == before
    assert _tree(root) == tree
    assert planned.dry_run is True
    assert (planned.from_layout, planned.to_layout) == (LAYOUT, ROLLBACK_LAYOUT)

    done = rollback_home(root)

    assert done.dry_run is False
    assert [bot.as_dict() for bot in done.bots] == [bot.as_dict() for bot in planned.bots]
    assert done.conflicts == planned.conflicts
    assert [step.status for step in planned.bots[0].steps] == [
        "done",
        "done",
        "done",
        "done",
        "done",
    ]


def test_a_dry_run_writes_no_audit_line_and_no_directory(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    lines = len(_audit_lines(root))
    shutil.rmtree(root / "analyst" / ".vt" / "migrated-v1")

    rollback_home(root, dry_run=True)

    assert len(_audit_lines(root)) == lines
    assert not (root / "analyst" / ".vt" / "migrated-v2").exists()
    assert read_layout(root) == LAYOUT


def test_a_dry_run_of_a_conflict_matches_the_run(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    (bot / "memory" / "MEMORY.md").write_text("# Memory\n- old\n", encoding="utf-8")
    (bot / "skills" / "alpha").mkdir(parents=True)
    (bot / "skills" / "alpha" / "SKILL.md").write_text("mine\n", encoding="utf-8")
    before = _hash(root)

    planned = rollback_home(root, dry_run=True)
    assert _hash(root) == before
    done = rollback_home(root)

    assert [bot.as_dict() for bot in done.bots] == [bot.as_dict() for bot in planned.bots]
    assert done.conflicts == planned.conflicts == 2


# ----- a bot that cannot be rolled back is left as it is -----


def test_over_64_kib_is_a_conflict_and_the_bot_is_left_untouched(tmp_path: Path) -> None:
    root = tmp_path / "bots"
    root.mkdir()
    _v1_bot(root, "analyst", agent=b"x" * 65536)
    _v1_bot(root, "scout")
    migrate_home(root)
    (root / "analyst" / "SOUL.md").write_text("# Soul\n\nOne more line.\n", encoding="utf-8")
    left = _bot_tree(root)

    report = rollback_home(root)

    assert _bot_tree(root) == left
    by_bot = {bot.id: bot for bot in report.bots}
    analyst = by_bot["analyst"].steps
    assert [step.step for step in analyst] == STEPS
    assert [step.status for step in analyst] == [
        "conflict",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
    ]
    assert "65536" in analyst[0].detail
    assert report.conflicts == 1
    assert report.failed == ()
    # the other bot went back, and the home is in layout 1 because a conflict is no failure
    assert (root / "scout" / "AGENT.md").is_file()
    assert read_layout(root) == ROLLBACK_LAYOUT
    assert not (root / "analyst" / "AGENT.md").exists()


def test_exactly_64_kib_is_rolled_back(tmp_path: Path) -> None:
    root = _v2_home(tmp_path, agent=b"x" * 65536)

    report = rollback_home(root)

    assert report.conflicts == 0
    assert (root / "analyst" / "AGENT.md").stat().st_size == 65536


def test_a_conflict_leaves_no_audit_line_of_a_change_but_one_of_the_conflict(
    tmp_path: Path,
) -> None:
    root = _v2_home(tmp_path, agent=b"x" * 65536)
    (root / "analyst" / "SOUL.md").write_text("# Soul\n\nMore.\n", encoding="utf-8")
    before = len(_audit_lines(root))

    rollback_home(root)

    lines = _audit_lines(root)[before:]
    assert len(lines) == 1
    assert lines[0]["command"] == "bot.rollback agent=conflict " + " ".join(
        f"{name}=skipped" for name in STEPS[1:]
    )


@pytest.mark.parametrize(
    "what", ["agents", "soul", "agent-md-differs", "vt-link", "not-utf-8", "nul"]
)
def test_whole_bot_conflicts_leave_the_bot_as_it_is(tmp_path: Path, what: str) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.md").write_bytes(b"outside\n")
    if what == "agents":
        (bot / "AGENTS.md").rename(outside / "agents-real.md")
        (bot / "AGENTS.md").symlink_to(outside / "agents-real.md")
    elif what == "soul":
        os.link(bot / "SOUL.md", outside / "soul-link.md")
    elif what == "agent-md-differs":
        (bot / "AGENT.md").write_bytes(b"something else\n")
    elif what == "vt-link":
        shutil.rmtree(bot / ".vt")
        (bot / ".vt").symlink_to(outside, target_is_directory=True)
    elif what == "not-utf-8":
        (bot / "AGENTS.md").write_bytes(b"\xff\xfe broken\n")
    else:
        (bot / "AGENTS.md").write_bytes(b"a\x00b\n")
    before = _without_audit(_tree(root))
    outside_before = _tree(outside)

    report = rollback_home(root)

    after = _without_audit(_tree(root))
    assert after.pop(".layout") == ("file", b"1\n")
    assert before.pop(".layout") == ("file", b"2\n")
    assert after == before
    assert _tree(outside) == outside_before
    steps = report.bots[0].steps
    assert steps[0].status == "conflict"
    assert [step.status for step in steps[1:]] == ["skipped"] * 4
    assert report.conflicts == 1


# ----- links and hard links in the single-file steps -----


def test_a_linked_or_hard_linked_memory_index_is_left_and_the_other_steps_go_on(
    tmp_path: Path,
) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    os.link(bot / "MEMORY.md", outside / "index-link.md")

    steps = _statuses(rollback_bot(root, "analyst"))

    assert steps == {
        "agent": "done",
        "soul": "done",
        "memory": "conflict",
        "skills": "done",
        "copies": "skipped",
    }
    assert (bot / "MEMORY.md").is_file()
    assert (outside / "index-link.md").read_bytes() == b"# Memory\n- 2026-11-01: an old fact\n"


def test_a_linked_memory_index_and_a_linked_memory_directory_are_left(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    index = (bot / "MEMORY.md").read_bytes()
    (bot / "MEMORY.md").unlink()
    (outside / "real.md").write_bytes(index)
    (bot / "MEMORY.md").symlink_to(outside / "real.md")

    assert _statuses(rollback_bot(root, "analyst"))["memory"] == "conflict"
    assert (bot / "MEMORY.md").is_symlink()

    (bot / "MEMORY.md").unlink()
    (bot / "MEMORY.md").write_bytes(index)
    shutil.rmtree(bot / "memory")
    (bot / "memory").symlink_to(outside, target_is_directory=True)

    assert _statuses(rollback_bot(root, "analyst"))["memory"] == "conflict"
    assert sorted(path.name for path in outside.iterdir()) == ["real.md"]


def test_both_indexes_keep_the_root_one_live_and_the_old_one_becomes_a_note(
    tmp_path: Path,
) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    (bot / "memory" / "MEMORY.md").write_text("# Memory\n- from v1\n", encoding="utf-8")
    (bot / "memory" / "memory-index-v2.md").write_text("taken\n", encoding="utf-8")

    steps = rollback_bot(root, "analyst")

    memory = next(step for step in steps if step.step == "memory")
    assert memory.status == "conflict"
    assert (bot / "memory" / "MEMORY.md").read_bytes() == b"# Memory\n- 2026-11-01: an old fact\n"
    assert (bot / "memory" / "memory-index-v2.md").read_text(encoding="utf-8") == "taken\n"
    assert (bot / "memory" / "memory-index-v2-2.md").read_text(encoding="utf-8") == (
        "# Memory\n- from v1\n"
    )


def test_a_skill_name_clash_and_linked_skills_are_left_in_place(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    (bot / "skills").mkdir()
    (bot / "skills" / "alpha").mkdir()
    (bot / "skills" / "alpha" / "SKILL.md").write_text("mine\n", encoding="utf-8")
    shutil.rmtree(bot / ".agents" / "skills" / "beta")
    (bot / ".agents" / "skills" / "beta").symlink_to(outside, target_is_directory=True)

    steps = rollback_bot(root, "analyst")

    skills = next(step for step in steps if step.step == "skills")
    assert skills.status == "conflict"
    assert "alpha" in skills.detail
    assert "beta (a link)" in skills.detail
    assert (bot / "skills" / "alpha" / "SKILL.md").read_text(encoding="utf-8") == "mine\n"
    assert (bot / ".agents" / "skills" / "alpha" / "SKILL.md").is_file()
    assert (bot / ".agents" / "skills" / "beta").is_symlink()
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("linked", [".agents", "skills-dir", "skills-target"])
def test_a_linked_skills_directory_leaves_the_skills_and_writes_nothing_outside(
    tmp_path: Path, linked: str
) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    if linked == ".agents":
        shutil.rmtree(bot / ".agents")
        (bot / ".agents").symlink_to(outside, target_is_directory=True)
    elif linked == "skills-dir":
        shutil.rmtree(bot / ".agents" / "skills")
        (bot / ".agents" / "skills").symlink_to(outside, target_is_directory=True)
    else:
        (bot / "skills").symlink_to(outside, target_is_directory=True)

    steps = rollback_bot(root, "analyst")

    assert _statuses(steps)["skills"] == "conflict"
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("kind", ["link", "hard"])
def test_a_linked_or_hard_linked_soul_or_copy_is_left(tmp_path: Path, kind: str) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()
    copy = f"{MARKER}\n# copy\n".encode()
    (outside / "claude.md").write_bytes(copy)
    if kind == "link":
        (bot / "CLAUDE.md").symlink_to(outside / "claude.md")
    else:
        os.link(outside / "claude.md", bot / "CLAUDE.md")

    steps = rollback_bot(root, "analyst")

    assert _statuses(steps)["copies"] == "conflict"
    assert (bot / "CLAUDE.md").exists() or (bot / "CLAUDE.md").is_symlink()
    assert (outside / "claude.md").read_bytes() == copy


def test_a_linked_bot_directory_is_not_touched(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    real = tmp_path / "real-analyst"
    (root / "analyst").rename(real)
    (root / "analyst").symlink_to(real, target_is_directory=True)
    before = _tree(real)

    report = rollback_home(root)

    assert _tree(real) == before
    assert report.bots[0].steps[0].step == "bot"
    assert report.bots[0].steps[0].status == "conflict"


# ----- idempotence and the layout file -----


def test_a_second_run_changes_nothing_and_writes_no_audit_line(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    rollback_home(root)
    after = _tree(root)

    again = rollback_home(root)

    assert _tree(root) == after
    assert (again.from_layout, again.to_layout) == (ROLLBACK_LAYOUT, ROLLBACK_LAYOUT)
    assert again.bots == ()
    assert read_layout(root) == ROLLBACK_LAYOUT


def test_the_bot_rolled_back_twice_gives_five_skipped_steps_and_no_audit_line(
    tmp_path: Path,
) -> None:
    root = _v2_home(tmp_path)
    rollback_home(root)
    lines = len(_audit_lines(root))
    after = _tree(root)

    steps = rollback_bot(root, "analyst")

    assert [step.step for step in steps] == STEPS
    assert {step.status for step in steps} == {"skipped"}
    assert _tree(root) == after
    assert len(_audit_lines(root)) == lines


@pytest.mark.parametrize("content", ["1\n", "3\n", "", "x\n"])
def test_only_a_layout_2_home_is_rolled_back(tmp_path: Path, content: str) -> None:
    root = _v2_home(tmp_path)
    (root / ".layout").write_text(content, encoding="ascii")
    before = _tree(root)

    report = rollback_home(root)

    assert report.bots == ()
    assert _tree(root) == before


def test_a_missing_home_is_an_empty_report(tmp_path: Path) -> None:
    report = rollback_home(tmp_path / "nothing")

    assert report.bots == ()
    assert not (tmp_path / "nothing").exists()


def test_the_migration_runs_again_after_a_rollback(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    bot = root / "analyst"
    (bot / "SOUL.md").write_text("# Soul\n\nDry.\n", encoding="utf-8")
    rollback_home(root)
    assert read_layout(root) == ROLLBACK_LAYOUT

    report = migrate_home(root)

    assert report.failed == ()
    assert read_layout(root) == LAYOUT
    # the soul text is in the user part now, and the platform's default soul is written again
    agents = (bot / "AGENTS.md").read_text(encoding="utf-8")
    assert agents.startswith(OLD_AGENT.decode())
    assert "## Soul\n\n# Soul\n\nDry.\n" in agents
    assert (bot / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD
    assert (bot / "memory" / "topic.md").is_file()
    assert (bot / "MEMORY.md").is_file()
    assert (bot / ".agents" / "skills" / "alpha" / "SKILL.md").is_file()
    # both generations of aside files are kept
    assert (bot / ".vt" / "migrated-v1" / "AGENT.md").is_file()
    assert (bot / ".vt" / "migrated-v1" / "AGENT-2.md").is_file()
    assert (bot / ".vt" / "migrated-v2" / "AGENTS.md").is_file()


def test_a_second_round_trip_gives_the_same_agent_md(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    rollback_home(root)
    first = (root / "analyst" / "AGENT.md").read_bytes()
    migrate_home(root)
    rollback_home(root)

    assert (root / "analyst" / "AGENT.md").read_bytes() == first == OLD_AGENT
    assert (root / "analyst" / ".vt" / "migrated-v2" / "AGENTS-2.md").is_file()


# ----- a bot that fails does not stop the others -----


def test_a_bot_that_fails_does_not_stop_the_others_and_layout_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "bots"
    root.mkdir()
    for bot_id in ("alpha", "beta", "gamma"):
        _v1_bot(root, bot_id)
    migrate_home(root)
    real = layout_rollback._ROLLBACK_STEPS["memory"]

    def failing(ctx: Any, plan: Any) -> Any:
        if ctx.bot_id == "beta":
            raise OSError("disk full")
        return real(ctx, plan)

    monkeypatch.setitem(layout_rollback._ROLLBACK_STEPS, "memory", failing)

    report = rollback_home(root)

    assert [bot_id for bot_id, _message in report.failed] == ["beta"]
    assert [bot.id for bot in report.bots] == ["alpha", "gamma"]
    assert (root / "alpha" / "AGENT.md").is_file()
    assert (root / "gamma" / "AGENT.md").is_file()
    assert read_layout(root) == LAYOUT
    assert report.to_layout == LAYOUT
    failure = [line for line in _audit_lines(root) if line["target"] == "beta"][-1]
    assert (failure["command"], failure["ok"]) == ("bot.rollback", False)

    monkeypatch.setitem(layout_rollback._ROLLBACK_STEPS, "memory", real)
    again = rollback_home(root)

    assert again.failed == ()
    assert read_layout(root) == ROLLBACK_LAYOUT
    assert (root / "beta" / "AGENT.md").is_file()
    assert (root / "beta" / "memory" / "MEMORY.md").is_file()


def test_a_dry_run_makes_no_write_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _v2_home(tmp_path)
    before = _hash(root)

    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a dry run wrote something")

    monkeypatch.setattr(os, "replace", boom)
    monkeypatch.setattr(layout, "atomic_write", boom)
    monkeypatch.setattr(layout, "make_tree", boom)

    report = rollback_home(root, dry_run=True)

    assert report.failed == ()
    assert _hash(root) == before


# ----- the audit line -----


def test_one_audit_line_per_bot_has_step_names_and_counts_and_no_content(tmp_path: Path) -> None:
    root = tmp_path / "bots"
    root.mkdir()
    _v1_bot(root, "analyst", agent=b"# SECRET-TEXT\n")
    _v1_bot(root, "scout")
    migrate_home(root)
    before = len(_audit_lines(root))

    rollback_home(root, actor="father", origin="local")

    lines = _audit_lines(root)[before:]
    assert [line["target"] for line in lines] == ["analyst", "scout"]
    assert lines[0]["command"] == (
        "bot.rollback agent=done/1 soul=done/1 memory=done/1 skills=done/2 copies=skipped"
    )
    assert all(line["actor"] == "father" and line["ok"] for line in lines)
    assert "SECRET-TEXT" not in (root / "audit.log").read_text(encoding="utf-8")


# ----- a kill at any point is repaired by the next run -----


def _reference(tmp_path: Path, with_copy: bool) -> dict[str, tuple[Any, ...]]:
    root = _v2_home(tmp_path, "reference")
    _prepare(root, with_copy)
    rollback_home(root)
    return _without_audit(_tree(root))


def _prepare(root: Path, with_copy: bool) -> None:
    (root / "analyst" / "SOUL.md").write_text("# Soul\n\nDry.\n", encoding="utf-8")
    if with_copy:
        (root / "analyst" / "CLAUDE.md").write_text(f"{MARKER}\n# copy\n", encoding="utf-8")


@pytest.mark.parametrize("point", range(1, 10))
def test_a_kill_at_any_replace_is_repaired_by_the_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: int
) -> None:
    expected = _reference(tmp_path, with_copy=True)
    root = _v2_home(tmp_path)
    _prepare(root, with_copy=True)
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
            rollback_home(root)
        except SystemExit:
            killed = True
    assert killed or count["n"] < point
    if killed:
        assert read_layout(root) == LAYOUT
        # nothing is lost: AGENTS.md or AGENT.md holds the text at every point
        bot = root / "analyst"
        assert (bot / "AGENTS.md").exists() or (bot / "AGENT.md").exists()

    report = rollback_home(root)

    assert report.failed == ()
    assert read_layout(root) == ROLLBACK_LAYOUT
    assert _without_audit(_tree(root)) == expected


def test_the_rollback_of_the_test_home_makes_eight_replaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parametrised kill points above cover every replace of this home."""
    root = _v2_home(tmp_path)
    _prepare(root, with_copy=True)
    count = {"n": 0}
    real = os.replace

    def counting(src: Any, dst: Any) -> None:
        count["n"] += 1
        real(src, dst)

    monkeypatch.setattr(os, "replace", counting)
    rollback_home(root)

    # AGENT.md (write), AGENTS.md, SOUL.md, MEMORY.md, two skills, CLAUDE.md, and .layout
    assert count["n"] == 8


@pytest.mark.skipif(os.name != "posix", reason="sends a real signal")
@pytest.mark.parametrize("point", [1, 3, 5, 7])
def test_a_process_killed_by_sigterm_mid_rollback_is_repaired(tmp_path: Path, point: int) -> None:
    expected = _reference(tmp_path, with_copy=True)
    root = _v2_home(tmp_path)
    _prepare(root, with_copy=True)
    script = textwrap.dedent(
        f"""
        import os, signal, sys
        from pathlib import Path
        from vector_trading.services.bots.layout_rollback import rollback_home
        real = os.replace
        count = [0]
        def dying(src, dst):
            count[0] += 1
            if count[0] == {point}:
                os.kill(os.getpid(), signal.SIGTERM)
                signal.pause()
            real(src, dst)
        os.replace = dying
        rollback_home(Path(sys.argv[1]))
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
    assert read_layout(root) == LAYOUT

    report = rollback_home(root)

    assert report.failed == ()
    assert read_layout(root) == ROLLBACK_LAYOUT
    assert _without_audit(_tree(root)) == expected


def test_the_rollback_runs_under_the_bots_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _v2_home(tmp_path)
    held: list[bool] = []
    original = layout_rollback._run_rollback_steps

    def checking(ctx: Any) -> Any:
        from vector_trading.services.bots import _lock

        held.append(_lock._thread_depths.depths.get(str(root.resolve()), 0) > 0)
        return original(ctx)

    monkeypatch.setattr(layout_rollback, "_run_rollback_steps", checking)

    rollback_home(root)
    rollback_home(root)
    migrate_home(root)
    rollback_bot(root, "analyst")

    assert held == [True, True]


def test_bot_json_is_not_touched_by_the_rollback(tmp_path: Path) -> None:
    root = _v2_home(tmp_path)
    expected = _bot_json("analyst")

    rollback_home(root)

    assert (root / "analyst" / "bot.json").read_bytes() == expected
