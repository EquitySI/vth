"""Tests for the built-in role skills (Spec 32 sections 6.1, 6.2 and 6.4)."""

from __future__ import annotations

import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots.authority import Role
from vector_trading.services.bots.builtin import (
    BUILTIN_NAMES,
    MANAGE_BOTS_SKILL,
    MANAGE_DEPARTMENT_SKILL,
    PLATFORM_SKILL,
    SCHEDULES_SKILL,
    BuiltinSkill,
    builtins_for,
    effective_builtins,
    effective_skills,
    sync,
)
from vector_trading.services.bots.defaults import LEGACY_FATHER_SKILLS
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.store import BotStore

FIXED = datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)

#: The names Spec 36 section 5.1 retires, as the names check spells them.
OLD_NAMES = re.compile(r"\bpbt\b|\bVectorTrading\b|Polars Trading")


class Clock:
    """An injected aware UTC clock."""

    def __call__(self) -> datetime:
        return FIXED


def _store(tmp_path: Path) -> BotStore:
    store = BotStore(tmp_path, Clock())
    store.ensure_father()
    store.create("analyst", name="Analyst")
    return store


def _skill_blocks() -> list[str]:
    spec = Path(__file__).resolve().parents[2] / "specs" / "32_BOT_ORGANIZATION_AND_SCHEDULES.md"
    text = spec.read_text(encoding="utf-8")
    section = text.split("### 6.2 Built-in texts", 1)[1]
    section = section.split("### 6.3 Rendering", 1)[0]
    return re.findall(r"```markdown\n(.*?)```", section, re.S)


def test_skill_texts_match_the_specification_byte_for_byte() -> None:
    assert _skill_blocks() == [
        PLATFORM_SKILL,
        SCHEDULES_SKILL,
        MANAGE_DEPARTMENT_SKILL,
        MANAGE_BOTS_SKILL,
    ]
    assert LEGACY_FATHER_SKILLS["platform"].replace("pbt", "vth") == PLATFORM_SKILL
    assert sorted(BUILTIN_NAMES) == [
        "manage-bots",
        "manage-department",
        "platform",
        "schedules",
    ]


def test_builtin_texts_name_only_the_new_command() -> None:
    texts = [PLATFORM_SKILL, SCHEDULES_SKILL, MANAGE_DEPARTMENT_SKILL, MANAGE_BOTS_SKILL]
    for text in texts:
        assert OLD_NAMES.search(text) is None
        assert "`vth " in text
    assert "with vth.\n" in MANAGE_BOTS_SKILL
    assert "vth refuses it with BOT_CONFIRM_REQUIRED" in SCHEDULES_SKILL


@pytest.mark.parametrize(
    ("role", "department", "name", "old"),
    [
        ("chief", None, "platform", LEGACY_FATHER_SKILLS["platform"]),
        ("head", "research", "manage-department", MANAGE_DEPARTMENT_SKILL.replace("vth", "pbt")),
        ("worker", None, "schedules", SCHEDULES_SKILL.replace("vth", "pbt")),
    ],
)
def test_sync_rewrites_an_old_builtin_text_of_an_existing_home(
    tmp_path: Path, role: Role, department: str | None, name: str, old: str
) -> None:
    store = _store(tmp_path)
    skills = builtins_for(role, "analyst", department)
    base = store.root / "analyst" / ".vt" / "skills"
    sync(store.root, "analyst", skills)
    stale = old.replace("{id}", "analyst")
    if department is not None:
        stale = stale.replace("{department}", department)
    assert OLD_NAMES.search(stale)
    (base / name / "SKILL.md").write_text(stale, encoding="utf-8")

    sync(store.root, "analyst", skills)

    for skill in skills:
        text = (base / skill.name / "SKILL.md").read_text(encoding="utf-8")
        assert text == skill.text
        assert OLD_NAMES.search(text) is None


def test_builtins_for_each_role_replaces_the_placeholders() -> None:
    chief = builtins_for("chief", "father", None)
    assert [skill.name for skill in chief] == ["manage-bots", "platform", "schedules"]
    assert chief[0].text == MANAGE_BOTS_SKILL
    assert "vth bots schedules list father" in chief[2].text
    for skill in chief:
        assert "{" not in skill.text
        assert skill.description

    head = builtins_for("head", "lead", "research")
    assert [skill.name for skill in head] == ["manage-department", "schedules"]
    assert "`research`" in head[0].text
    assert head[0].description == (
        "Manage the bots and schedules of the department research as its head."
    )
    assert "vth chat sessions list --bot <bot> --json" in head[0].text
    for skill in head:
        assert "{" not in skill.text

    worker = builtins_for("worker", "analyst", "research")
    assert [skill.name for skill in worker] == ["schedules"]
    assert "vth bots schedules list analyst" in worker[0].text
    assert "{" not in worker[0].text


def test_a_user_skill_replaces_a_builtin(tmp_path: Path) -> None:
    store = _store(tmp_path)
    skills = store.root / "analyst" / ".agents" / "skills"
    assert [
        skill.name
        for skill in effective_builtins(
            store.root, "analyst", builtins_for("chief", "analyst", None)
        )
    ] == ["manage-bots", "platform", "schedules"]

    (skills / "platform").mkdir()
    (skills / "schedules").mkdir()
    (skills / "schedules" / "SKILL.md").write_text("not a valid skill\n", encoding="utf-8")

    effective = effective_builtins(store.root, "analyst", builtins_for("chief", "analyst", None))
    assert [skill.name for skill in effective] == ["manage-bots"]


def test_sync_writes_the_role_skills_and_removes_every_other_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    directory = store.root / "analyst" / ".vt"
    base = directory / "skills"

    written = sync(store.root, "analyst", builtins_for("chief", "analyst", None))
    assert [skill.name for skill in written] == ["manage-bots", "platform", "schedules"]
    for skill in written:
        assert (base / skill.name / "SKILL.md").read_text(encoding="utf-8") == skill.text
    assert (base / "platform" / "SKILL.md").read_text(encoding="utf-8") == PLATFORM_SKILL
    if os.name == "posix":
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        assert stat.S_IMODE(base.stat().st_mode) == 0o700
        assert stat.S_IMODE((base / "platform" / "SKILL.md").stat().st_mode) == 0o600

    (base / "old").mkdir()
    (base / "old" / "SKILL.md").write_text("old\n", encoding="utf-8")
    (base / "stray.txt").write_text("stray\n", encoding="utf-8")
    (base / "platform" / "notes.txt").write_text("kept\n", encoding="utf-8")

    written = sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert [skill.name for skill in written] == ["schedules"]
    assert not (base / "manage-bots").exists()
    assert not (base / "platform").exists()
    assert not (base / "old").exists()
    assert not (base / "stray.txt").exists()
    assert (base / "schedules" / "SKILL.md").read_text(encoding="utf-8") == (
        SCHEDULES_SKILL.replace("{id}", "analyst")
    )

    calls: list[Path] = []
    monkeypatch.setattr(
        "vector_trading.services.bots.builtin.atomic_write",
        lambda path, data: calls.append(path),
    )
    sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert calls == []


def test_sync_replaces_a_non_directory_entry_of_a_builtin_name(tmp_path: Path) -> None:
    store = _store(tmp_path)
    base = store.root / "analyst" / ".vt" / "skills"
    sync(store.root, "analyst", builtins_for("worker", "analyst", None))

    directory = base / "schedules"
    for entry in directory.iterdir():
        entry.unlink()
    directory.rmdir()
    directory.write_text("junk\n", encoding="utf-8")

    sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert (base / "schedules").is_dir()
    assert (base / "schedules" / "SKILL.md").is_file()


def test_sync_refuses_a_linked_or_non_directory_vt(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bot_dir = store.root / "analyst"
    outside = tmp_path / "outside"
    outside.mkdir()

    link = bot_dir / ".vt"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(BotForbidden) as caught:
        sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert caught.value.reason == "symlink"
    assert list(outside.iterdir()) == []

    link.unlink()
    link.write_text("a file, not a directory\n", encoding="utf-8")
    with pytest.raises(BotForbidden) as caught:
        sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert caught.value.reason == "symlink"

    link.unlink()
    link.mkdir()
    skills = link / "skills"
    skills.symlink_to(outside, target_is_directory=True)
    with pytest.raises(BotForbidden) as caught:
        sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert caught.value.reason == "symlink"
    assert list(outside.iterdir()) == []


def _shared(name: str, text: str = "shared text\n") -> BuiltinSkill:
    return BuiltinSkill(name=name, description=f"Shared {name}.", text=text, source="shared")


def test_a_builtin_skill_is_a_builtin_unless_it_says_shared() -> None:
    assert {skill.source for skill in builtins_for("chief", "analyst", None)} == {"builtin"}
    assert _shared("risk-rules").source == "shared"


def test_effective_skills_resolve_own_then_shared_then_builtin(tmp_path: Path) -> None:
    store = _store(tmp_path)
    own = store.root / "analyst" / ".agents" / "skills"
    entries = [
        *builtins_for("chief", "analyst", None),
        _shared("schedules"),
        _shared("risk-rules"),
        _shared("mine"),
    ]
    (own / "mine").mkdir(parents=True)
    (own / "platform").mkdir()

    effective = effective_skills(store.root, "analyst", entries)

    assert [(skill.name, skill.source) for skill in effective] == [
        ("manage-bots", "builtin"),
        ("risk-rules", "shared"),
        ("schedules", "shared"),
    ]
    assert effective_skills(store.root, "analyst", list(reversed(entries))) == effective


def test_effective_skills_refuse_a_bad_name(tmp_path: Path) -> None:
    store = _store(tmp_path)

    with pytest.raises(ValueError, match="invalid skill name"):
        effective_skills(store.root, "analyst", [_shared("../escape")])


def test_sync_copies_shared_skills_and_removes_the_copy_a_change_hides(tmp_path: Path) -> None:
    store = _store(tmp_path)
    base = store.root / "analyst" / ".vt" / "skills"
    entries = [*builtins_for("worker", "analyst", None), _shared("risk-rules")]

    written = sync(store.root, "analyst", entries)
    assert [(skill.name, skill.source) for skill in written] == [
        ("risk-rules", "shared"),
        ("schedules", "builtin"),
    ]
    assert (base / "risk-rules" / "SKILL.md").read_text(encoding="utf-8") == "shared text\n"
    (base / "risk-rules" / "extra.txt").write_text("stray\n", encoding="utf-8")

    sync(store.root, "analyst", entries)
    assert (base / "risk-rules" / "extra.txt").exists()  # an unchanged copy is left as it is

    own = store.root / "analyst" / ".agents" / "skills" / "risk-rules"
    own.mkdir(parents=True)
    written = sync(store.root, "analyst", entries)
    assert [skill.name for skill in written] == ["schedules"]
    assert not (base / "risk-rules").exists()

    own.rmdir()
    sync(store.root, "analyst", [*builtins_for("worker", "analyst", None)])
    assert sorted(p.name for p in base.iterdir()) == ["schedules"]


def test_sync_hides_a_builtin_that_an_own_skill_replaces(tmp_path: Path) -> None:
    store = _store(tmp_path)
    base = store.root / "analyst" / ".vt" / "skills"
    sync(store.root, "analyst", builtins_for("worker", "analyst", None))
    assert (base / "schedules" / "SKILL.md").is_file()

    (store.root / "analyst" / ".agents" / "skills" / "schedules").mkdir(parents=True)

    assert sync(store.root, "analyst", builtins_for("worker", "analyst", None)) == []
    assert list(base.iterdir()) == []


def test_the_skills_explain_the_command_schedule_flow() -> None:
    """The schedules skill and the schedule-task library skill (Spec 32 sections 6.2, 10.16)."""
    assert "`vth bots commands list {id} --json`" in SCHEDULES_SKILL
    assert "`--command <command>`" in SCHEDULES_SKILL
    assert "`vth bots schedules log {id} <run_id> --json`" in SCHEDULES_SKILL
    assert "Never ask for a secret value in this chat." in SCHEDULES_SKILL
    library = (
        Path(__file__).resolve().parents[2]
        / "vector_trading/services/bots/templates/_library/skills/schedule-task/SKILL.md"
    ).read_text(encoding="utf-8")
    steps = [
        "vth bots commands list <your id> --json",
        "--dry-run --json",
        "Ask the person",
        "run the same command without `--dry-run`",
        "BOT_CONFIRM_REQUIRED",
    ]
    positions = [library.index(step) for step in steps]
    assert positions == sorted(positions)
    assert "Never ask for a key, a password or a token in the chat." in library
