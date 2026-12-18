"""Shared skills: ``.shared/skills``, the precedence own > shared > built-in, sync and limits (Spec 39 section 7)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots import builtin
from vector_trading.services.bots.builtin import SCHEDULES_SKILL, builtins_for, sync
from vector_trading.services.bots.content import BotContent, scan_shared_skills
from vector_trading.services.bots.errors import (
    BotConflict,
    BotForbidden,
    BotInvalid,
    BotLimit,
)
from vector_trading.services.bots.instructions import materialize
from vector_trading.services.bots.paths import confine_shared
from vector_trading.services.bots.shared import MAX_SHARED_SKILLS, SharedSkills
from vector_trading.services.bots.store import BotStore

FIXED = datetime(2026, 12, 2, 5, 0, 0, tzinfo=UTC)


def _skill(name: str, description: str = "Check the risk limits.", body: str = "# Rules\n") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}"


@pytest.fixture
def store(tmp_path: Path) -> BotStore:
    bots = BotStore(tmp_path, lambda: FIXED)
    bots.ensure_father()
    bots.create("analyst", name="Analyst")
    return bots


@pytest.fixture
def shared(store: BotStore) -> SharedSkills:
    return SharedSkills(store)


def _own(store: BotStore, name: str, text: str | None = None) -> Path:
    directory = store.root / "analyst" / ".agents" / "skills" / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(text or _skill(name, "Own copy."), encoding="utf-8")
    return directory


def _copies(store: BotStore) -> dict[str, str]:
    base = store.root / "analyst" / ".vt" / "skills"
    return {p.name: (p / "SKILL.md").read_text(encoding="utf-8") for p in sorted(base.iterdir())}


def _skills_section(store: BotStore) -> list[str]:
    text = (store.root / "analyst" / "AGENTS.md").read_text(encoding="utf-8")
    section = text.split("## Skills\n", 1)[1].split("\n\n", 1)[0]
    return section.splitlines()


# ----- the commands' service -----


def test_set_list_show_delete_round_trip(store: BotStore, shared: SharedSkills) -> None:
    text = _skill("risk-rules")

    created = shared.set("risk-rules", text)

    assert created["created"] is True
    assert created["description"] == "Check the risk limits."
    assert created["path"] == ".shared/skills/risk-rules/SKILL.md"
    assert (store.root / ".shared" / "skills" / "risk-rules" / "SKILL.md").read_text() == text
    items = shared.list()
    assert items["total"] == 1
    assert items["items"][0]["name"] == "risk-rules"
    assert items["items"][0]["source"] == "shared"
    assert items["items"][0]["valid"] is True
    shown = shared.show("risk-rules")
    assert shown["text"] == text
    assert shown["sha256"] == created["sha256"]

    assert shared.set("risk-rules", text)["created"] is False
    assert shared.delete("risk-rules") == {"name": "risk-rules", "deleted": True}
    assert shared.list() == {"items": [], "total": 0}
    with pytest.raises(BotInvalid) as missing:
        shared.show("risk-rules")
    assert missing.value.reason == "missing"
    with pytest.raises(BotInvalid):
        shared.delete("risk-rules")


def test_the_audit_log_holds_the_skill_name_and_never_the_text(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("risk-rules", _skill("risk-rules", body="# secret-marker-text\n"))
    shared.delete("risk-rules")

    log = (store.root / "audit.log").read_text(encoding="utf-8")
    entries = [json.loads(line) for line in log.splitlines()]
    mine = [e for e in entries if str(e["command"]).startswith("shared_skill.")]
    assert [(e["command"], e["target"]) for e in mine] == [
        ("shared_skill.set", "risk-rules"),
        ("shared_skill.delete", "risk-rules"),
    ]
    assert "secret-marker-text" not in log


def test_a_stale_if_match_is_a_conflict_and_a_current_one_writes(
    shared: SharedSkills,
) -> None:
    first = shared.set("risk-rules", _skill("risk-rules"))
    shared.set("risk-rules", _skill("risk-rules", body="# Second\n"), if_match=first["sha256"])

    with pytest.raises(BotConflict) as caught:
        shared.set("risk-rules", _skill("risk-rules", body="# Third\n"), if_match=first["sha256"])

    assert "# Second" in shared.show("risk-rules")["text"]
    assert caught.value.details["current"] == shared.show("risk-rules")["sha256"]


def test_if_match_on_a_missing_skill_is_a_conflict(shared: SharedSkills) -> None:
    with pytest.raises(BotConflict):
        shared.set("risk-rules", _skill("risk-rules"), if_match="0" * 64)


# ----- limits and format -----


def test_at_most_fifty_shared_skills(shared: SharedSkills) -> None:
    for number in range(MAX_SHARED_SKILLS):
        shared.set(f"skill-{number}", _skill(f"skill-{number}"))

    with pytest.raises(BotLimit) as caught:
        shared.set("one-more", _skill("one-more"))

    assert caught.value.details["limit"] == "shared_skills"
    assert shared.list()["total"] == MAX_SHARED_SKILLS
    shared.set("skill-3", _skill("skill-3", body="# Changed\n"))  # a change is not a new skill


def test_a_skill_is_at_most_64_kib(shared: SharedSkills) -> None:
    big = _skill("big", body="x" * (64 * 1024))

    with pytest.raises(BotInvalid) as caught:
        shared.set("big", big)

    assert caught.value.reason == "size"
    exact = _skill("big", body="")
    exact += "y" * (64 * 1024 - len(exact.encode()))
    assert len(exact.encode()) == 64 * 1024
    assert shared.set("big", exact)["bytes"] == 64 * 1024


@pytest.mark.parametrize(
    ("description", "ok"),
    [("", False), ("d" * 300, True), ("d" * 301, False)],
)
def test_the_description_is_1_to_300_characters(
    shared: SharedSkills, description: str, ok: bool
) -> None:
    text = f"---\nname: described\ndescription: {description}\n---\n\n# x\n"

    if ok:
        assert shared.set("described", text)["description"] == description
    else:
        with pytest.raises(BotInvalid) as caught:
            shared.set("described", text)
        assert caught.value.reason == "frontmatter"


def test_the_frontmatter_name_must_match_the_folder(shared: SharedSkills) -> None:
    with pytest.raises(BotInvalid) as caught:
        shared.set("risk-rules", _skill("other-name"))

    assert caught.value.reason == "frontmatter"
    assert shared.list()["total"] == 0
    with pytest.raises(BotInvalid):
        shared.set("risk-rules", "no front matter\n")


@pytest.mark.parametrize("name", ["Bad", "a b", "..", "a/b", "", "-x", "x" * 80])
def test_a_bad_skill_name_is_refused(shared: SharedSkills, name: str) -> None:
    with pytest.raises(BotInvalid) as caught:
        shared.set(name, _skill("x"))
    assert caught.value.reason == "name"
    with pytest.raises(BotInvalid):
        shared.show(name)
    with pytest.raises(BotInvalid):
        shared.delete(name)


# ----- links -----


def _outside(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text(_skill("risk-rules"), encoding="utf-8")
    return outside


@pytest.mark.skipif(os.name != "posix", reason="symbolic links")
def test_a_link_at_shared_or_skills_is_refused_everywhere(
    store: BotStore, shared: SharedSkills, tmp_path: Path
) -> None:
    outside = _outside(tmp_path)
    link = store.root / ".shared"
    link.symlink_to(outside, target_is_directory=True)

    for call in (
        lambda: shared.list(),
        lambda: shared.show("risk-rules"),
        lambda: shared.set("risk-rules", _skill("risk-rules")),
        lambda: shared.delete("risk-rules"),
        lambda: confine_shared(store.root, "risk-rules", for_write=True),
    ):
        with pytest.raises(BotForbidden) as caught:
            call()
        assert caught.value.reason == "symlink"
    assert sorted(p.name for p in outside.iterdir()) == ["SKILL.md"]

    link.unlink()
    (store.root / ".shared").mkdir()
    (store.root / ".shared" / "skills").symlink_to(outside, target_is_directory=True)
    with pytest.raises(BotForbidden) as caught:
        shared.set("risk-rules", _skill("risk-rules"))
    assert caught.value.reason == "symlink"


@pytest.mark.skipif(os.name != "posix", reason="symbolic links")
def test_a_link_at_a_skill_folder_or_skill_file_is_refused(
    store: BotStore, shared: SharedSkills, tmp_path: Path
) -> None:
    outside = _outside(tmp_path)
    skills = store.root / ".shared" / "skills"
    skills.mkdir(parents=True)
    (skills / "risk-rules").symlink_to(outside, target_is_directory=True)

    for call in (
        lambda: shared.show("risk-rules"),
        lambda: shared.set("risk-rules", _skill("risk-rules", body="# New\n")),
        lambda: shared.delete("risk-rules"),
    ):
        with pytest.raises(BotForbidden) as caught:
            call()
        assert caught.value.reason == "symlink"
    assert (outside / "SKILL.md").read_text(encoding="utf-8") == _skill("risk-rules")
    listed = shared.list()["items"]
    assert [(i["name"], i["valid"], i["problem"]) for i in listed] == [
        ("risk-rules", False, "symbolic link refused")
    ]

    (skills / "risk-rules").unlink()
    folder = skills / "risk-rules"
    folder.mkdir()
    (folder / "SKILL.md").symlink_to(outside / "SKILL.md")
    with pytest.raises(BotForbidden):
        shared.set("risk-rules", _skill("risk-rules", body="# New\n"))
    assert shared.list()["items"][0]["valid"] is False


@pytest.mark.skipif(os.name != "posix", reason="hard links")
def test_a_hard_linked_skill_file_is_not_read_or_copied(
    store: BotStore, shared: SharedSkills, tmp_path: Path
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    shared.set("fine-one", _skill("fine-one"))
    target = store.root / ".shared" / "skills" / "risk-rules" / "SKILL.md"
    os.link(target, tmp_path / "second-name.md")

    with pytest.raises(BotForbidden) as caught:
        shared.show("risk-rules")
    assert caught.value.reason == "hardlink"
    by_name = {i["name"]: i for i in shared.list()["items"]}
    assert by_name["risk-rules"]["valid"] is False
    assert by_name["fine-one"]["valid"] is True

    materialize(store.root, "analyst", "CLAUDE.md")
    assert sorted(_copies(store)) == ["fine-one", "schedules"]


@pytest.mark.skipif(os.name != "posix", reason="symbolic links")
def test_materialize_with_a_linked_shared_dir_copies_no_shared_skill(
    store: BotStore, shared: SharedSkills, tmp_path: Path
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    materialize(store.root, "analyst", "CLAUDE.md")
    assert "risk-rules" in _copies(store)

    real = store.root / ".shared"
    moved = tmp_path / "moved"
    real.rename(moved)
    real.symlink_to(moved, target_is_directory=True)

    notice = materialize(store.root, "analyst", "CLAUDE.md")

    assert notice is not None
    assert ".shared" in notice
    assert sorted(_copies(store)) == ["schedules"]
    assert sorted(p.name for p in (moved / "skills").iterdir()) == ["risk-rules"]


# ----- precedence and sync -----


def test_a_shared_skill_is_copied_and_listed_as_shared(
    store: BotStore, shared: SharedSkills
) -> None:
    text = _skill("risk-rules")
    shared.set("risk-rules", text)

    materialize(store.root, "analyst", "CLAUDE.md")

    assert _copies(store)["risk-rules"] == text
    assert _skills_section(store) == [
        "- risk-rules: Check the risk limits. (.vt/skills/risk-rules/SKILL.md, shared)",
        "- schedules: "
        + builtins_for("worker", "analyst", None)[0].description
        + " (.vt/skills/schedules/SKILL.md, built in)",
    ]


def test_shared_hides_a_builtin_of_the_same_name(store: BotStore, shared: SharedSkills) -> None:
    text = _skill("schedules", "Our own rules for schedules.")
    shared.set("schedules", text)

    materialize(store.root, "analyst", "CLAUDE.md")

    assert _copies(store) == {"schedules": text}
    assert _skills_section(store) == [
        "- schedules: Our own rules for schedules. (.vt/skills/schedules/SKILL.md, shared)"
    ]


def test_an_own_skill_hides_shared_and_builtin_in_render_and_sync(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    shared.set("schedules", _skill("schedules", "Shared schedules."))
    materialize(store.root, "analyst", "CLAUDE.md")
    assert sorted(_copies(store)) == ["risk-rules", "schedules"]

    _own(store, "risk-rules")
    _own(store, "schedules")
    materialize(store.root, "analyst", "CLAUDE.md")

    assert _copies(store) == {}
    assert _skills_section(store) == [
        "- risk-rules: Own copy. (.agents/skills/risk-rules/SKILL.md)",
        "- schedules: Own copy. (.agents/skills/schedules/SKILL.md)",
    ]
    assert shared.show("risk-rules")["text"] == _skill("risk-rules")  # the shared file stays


def test_deleting_the_own_skill_brings_the_shared_copy_back(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    own = _own(store, "risk-rules")
    materialize(store.root, "analyst", "CLAUDE.md")
    assert "risk-rules" not in _copies(store)

    (own / "SKILL.md").unlink()
    own.rmdir()
    materialize(store.root, "analyst", "CLAUDE.md")

    assert _copies(store)["risk-rules"] == _skill("risk-rules")
    assert any(line.endswith("shared)") for line in _skills_section(store))


def test_a_stale_copy_goes_when_the_shared_skill_is_deleted(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    materialize(store.root, "analyst", "CLAUDE.md")
    assert "risk-rules" in _copies(store)

    shared.delete("risk-rules")
    materialize(store.root, "analyst", "CLAUDE.md")

    assert sorted(_copies(store)) == ["schedules"]
    assert not any("risk-rules" in line for line in _skills_section(store))


def test_a_changed_shared_skill_is_copied_again(store: BotStore, shared: SharedSkills) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    materialize(store.root, "analyst", "CLAUDE.md")

    shared.set("risk-rules", _skill("risk-rules", "A new description.", "# v2\n"))
    materialize(store.root, "analyst", "CLAUDE.md")

    assert _copies(store)["risk-rules"].endswith("# v2\n")
    assert "- risk-rules: A new description. (" in "\n".join(_skills_section(store))


def test_an_invalid_shared_skill_is_not_copied(store: BotStore, shared: SharedSkills) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    broken = store.root / ".shared" / "skills" / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text(_skill("another"), encoding="utf-8")

    materialize(store.root, "analyst", "CLAUDE.md")

    assert sorted(_copies(store)) == ["risk-rules", "schedules"]
    by_name = {i.name: i for i in scan_shared_skills(store.root)}
    assert by_name["broken"].valid is False
    assert by_name["broken"].problem is not None


def test_sync_is_idempotent(
    store: BotStore, shared: SharedSkills, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))
    materialize(store.root, "analyst", "CLAUDE.md")
    before = {p: p.read_bytes() for p in (store.root / "analyst").rglob("*") if p.is_file()}
    writes: list[Path] = []
    real = builtin.atomic_write
    monkeypatch.setattr(builtin, "atomic_write", lambda p, d: (writes.append(p), real(p, d)))

    materialize(store.root, "analyst", "CLAUDE.md")

    assert writes == []
    after = {p: p.read_bytes() for p in (store.root / "analyst").rglob("*") if p.is_file()}
    assert after == before


def test_sync_takes_entries_of_both_sources_and_resolves_them(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("schedules", _skill("schedules", "Shared."))
    shared.set("risk-rules", _skill("risk-rules"))
    from vector_trading.services.bots.content import shared_skill_copies

    entries = [*builtins_for("chief", "analyst", None), *shared_skill_copies(store.root)]
    written = sync(store.root, "analyst", entries)

    assert [(s.name, s.source) for s in written] == [
        ("manage-bots", "builtin"),
        ("platform", "builtin"),
        ("risk-rules", "shared"),
        ("schedules", "shared"),
    ]
    assert _copies(store)["schedules"] == _skill("schedules", "Shared.")
    assert SCHEDULES_SKILL not in _copies(store).values()


def test_every_bot_gets_the_shared_skill(store: BotStore, shared: SharedSkills) -> None:
    store.create("trader", name="Trader")
    shared.set("risk-rules", _skill("risk-rules"))

    for bot_id in ("father", "analyst", "trader"):
        materialize(store.root, bot_id, "CLAUDE.md")
        copy = store.root / bot_id / ".vt" / "skills" / "risk-rules" / "SKILL.md"
        assert copy.read_text(encoding="utf-8") == _skill("risk-rules")


# ----- bots skills list / show / delete of a bot -----


def test_skills_list_reports_source_and_path_for_every_kind(
    store: BotStore, shared: SharedSkills
) -> None:
    content = BotContent(store)
    shared.set("risk-rules", _skill("risk-rules"))
    shared.set("hidden", _skill("hidden"))
    _own(store, "hidden")
    _own(store, "notes")

    items = {item["name"]: item for item in content.skills_list("analyst")["items"]}

    assert sorted(items) == ["hidden", "notes", "risk-rules", "schedules"]
    assert (items["notes"]["source"], items["notes"]["path"]) == (
        "own",
        ".agents/skills/notes/SKILL.md",
    )
    assert items["hidden"]["source"] == "own"
    assert (items["risk-rules"]["source"], items["risk-rules"]["path"]) == (
        "shared",
        ".vt/skills/risk-rules/SKILL.md",
    )
    assert items["risk-rules"]["builtin"] is False
    assert items["risk-rules"]["replaces_builtin"] is False
    assert (items["schedules"]["source"], items["schedules"]["builtin"]) == ("builtin", True)
    assert items["schedules"]["path"] == ".vt/skills/schedules/SKILL.md"
    assert items["notes"]["replaces_builtin"] is False


def test_a_shared_skill_named_like_a_builtin_replaces_it_in_the_list(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("schedules", _skill("schedules", "Shared schedules."))

    items = BotContent(store).skills_list("analyst")["items"]

    assert [(i["name"], i["source"], i["replaces_builtin"]) for i in items] == [
        ("schedules", "shared", "schedules")
    ]


def test_show_and_profile_of_a_bot_see_the_shared_skill(
    store: BotStore, shared: SharedSkills
) -> None:
    content = BotContent(store)
    shared.set("risk-rules", _skill("risk-rules"))

    shown = content.skills_show("analyst", "risk-rules")
    profile = content.profile_show("analyst")

    assert shown["builtin"] is False
    assert shown["text"] == _skill("risk-rules")
    skills = {s["name"]: s for s in profile["skills"]}
    assert skills["risk-rules"] == {
        "name": "risk-rules",
        "description": "Check the risk limits.",
        "source": "shared",
        "path": ".vt/skills/risk-rules/SKILL.md",
    }

    _own(store, "risk-rules", _skill("risk-rules", "Own copy."))
    assert content.skills_show("analyst", "risk-rules")["description"] == "Own copy."


def test_a_bot_cannot_delete_a_shared_skill_through_its_own_commands(
    store: BotStore, shared: SharedSkills
) -> None:
    shared.set("risk-rules", _skill("risk-rules"))

    with pytest.raises(BotInvalid) as caught:
        BotContent(store).skills_delete("analyst", "risk-rules")

    assert caught.value.reason == "shared"
    assert shared.list()["total"] == 1


# ----- what a higher source hides (UX-08i) -----


def test_skills_list_marks_each_skill_a_higher_source_hides(
    store: BotStore, shared: SharedSkills
) -> None:
    content = BotContent(store)
    shared.set("schedules", _skill("schedules", "Shared schedules."))
    shared.set("notes", _skill("notes"))
    _own(store, "notes")

    data = content.skills_list("analyst")

    assert [(i["name"], i["source"], i["overridden"]) for i in data["items"]] == [
        ("notes", "own", None),
        ("schedules", "shared", None),
    ]
    assert [(h["name"], h["source"], h["overridden"]) for h in data["hidden"]] == [
        ("notes", "shared", "own"),
        ("schedules", "builtin", "shared"),
    ]
    assert data["hidden"][1]["description"] != "Shared schedules."


def test_a_bot_without_shadowed_skills_hides_nothing(store: BotStore) -> None:
    data = BotContent(store).skills_list("analyst")
    assert data["hidden"] == [] and data["items"][0]["overridden"] is None


def test_deleting_a_shared_skill_waits_for_the_person() -> None:
    from vector_trading.services.bots.scopes import FATHER_ALLOWED, FATHER_CONFIRM

    assert "bots shared-skills delete" in FATHER_CONFIRM
    assert "bots shared-skills delete" not in FATHER_ALLOWED
