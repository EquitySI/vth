"""Bot templates and ``BotStore.create(template=...)`` (Spec 39 section 6)."""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots import store as store_module
from vector_trading.services.bots.defaults import DEFAULT_SOUL_MD, MEMORY_INDEX
from vector_trading.services.bots.errors import BotInvalid, BotNotFound
from vector_trading.services.bots.layout import MAX_AGENT_BYTES, TAIL_MARKER
from vector_trading.services.bots.store import BotStore, read_origin
from vector_trading.services.bots.template_store import list_templates, load_template

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = REPO / "vector_trading" / "services" / "bots" / "templates"
FIXED = datetime(2026, 12, 2, 5, 0, 0, tzinfo=UTC)

#: The templates whose skills sit in their own folder.
OWN_SKILLS = {
    "quant-researcher": ["alpha-ideas", "explain-run"],
    "backtester": ["run-backtest", "walk-forward"],
    "risk-officer": ["risk-review"],
    "paper-trader": ["paper-status"],
    "data-steward": ["dataset-check", "download-data"],
}
#: The roles of the design (UX11-13): their skills come from the skill library.
ROLE_SKILLS = {
    "cio": ["read-alerts", "schedule-task", "explain-run", "query-data"],
    "portfolio-manager": ["rank-alphas", "explain-run", "query-data", "visualize"],
    "research-analyst": ["query-data", "rank-alphas", "visualize"],
    "data-engineer": ["get-data", "query-data", "read-alerts", "schedule-task"],
    "risk-manager": ["query-data", "explain-run", "read-alerts", "visualize"],
    "operations": ["read-alerts", "schedule-task"],
    "performance-analyst": ["explain-run", "visualize", "query-data", "rank-alphas"],
    "execution-trader": [],
    "compliance": [],
}
SKILLS = {**OWN_SKILLS, **ROLE_SKILLS}
LIBRARY = TEMPLATES / "_library" / "skills"
LIBRARY_SKILLS = {"explain-run", "get-data", "query-data", "rank-alphas", "read-alerts",
                  "schedule-task", "visualize"}  # fmt: skip
MANIFEST_KEYS = {
    "schema", "id", "version", "name", "description", "platform_access", "skills", "role",
    "department", "harness", "model", "head", "reach", "avatar", "available", "reason",
}  # fmt: skip


def _clock() -> datetime:
    return FIXED


@pytest.fixture
def store(tmp_path: Path) -> BotStore:
    home = tmp_path / "home"
    home.mkdir()
    return BotStore(home, _clock)


@pytest.fixture
def copy_root(tmp_path: Path) -> Path:
    """A copy of the shipped templates that a test may break."""
    target = tmp_path / "templates"
    shutil.copytree(TEMPLATES, target)
    return target


def _manifest(path: Path) -> dict[str, Any]:
    loaded = json.loads((path / "template.json").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _globs() -> list[re.Pattern[str]]:
    """The maturin ``include`` globs of the templates, as regular expressions."""
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = []
    for glob in data["tool"]["maturin"]["include"]:
        if "services/bots/templates/" in glob:
            patterns.append(
                re.compile("".join("[^/]*" if c == "*" else re.escape(c) for c in glob))
            )
    return patterns


# ----- the shipped templates -----


def test_the_fourteen_templates_ship_and_load_in_id_order() -> None:
    loaded = list_templates()

    assert [t.id for t in loaded] == sorted(SKILLS)
    for template in loaded:
        assert template.skill_names == SKILLS[template.id]
        assert template.version == 1
        assert template.platform_access == "read"


@pytest.mark.parametrize("tid", sorted(SKILLS))
def test_a_template_folder_holds_exactly_the_files_of_the_format(tid: str) -> None:
    folder = TEMPLATES / tid
    manifest = _manifest(folder)

    assert set(manifest) == MANIFEST_KEYS
    assert manifest["schema"] == "vt.bot_template.v1"
    assert manifest["id"] == tid
    assert manifest["skills"] == SKILLS[tid]
    found = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    expected = {"template.json", "AGENTS.md", "SOUL.md"}
    expected |= {f"skills/{name}/SKILL.md" for name in OWN_SKILLS.get(tid, [])}
    assert found == expected


@pytest.mark.parametrize("tid", sorted(SKILLS))
def test_the_texts_are_within_limits_and_the_skills_have_front_matter(tid: str) -> None:
    template = load_template(tid)

    assert 0 < len(template.agents_md.encode()) <= 64 * 1024
    assert 0 < len(template.soul_md.encode()) <= 16 * 1024
    assert TAIL_MARKER not in template.agents_md
    assert 1 <= len(template.description) <= 300
    for name, text in template.skills:
        assert len(text.encode()) <= 64 * 1024
        head = text.split("---\n")[1]
        assert f"name: {name}\n" in head
        description = re.search(r"^description: (.+)$", head, re.MULTILINE)
        assert description is not None
        assert 1 <= len(description.group(1)) <= 300


def test_every_template_file_matches_a_maturin_include_glob() -> None:
    globs = _globs()
    assert len(globs) == 3

    files = [p for p in TEMPLATES.rglob("*") if p.is_file()]
    own = sum(len(names) for names in OWN_SKILLS.values())
    assert len(files) == len(SKILLS) * 3 + own + len(LIBRARY_SKILLS)
    assert {p.name for p in LIBRARY.iterdir()} == LIBRARY_SKILLS
    for path in files:
        relative = (
            "vector_trading/services/bots/templates/" + path.relative_to(TEMPLATES).as_posix()
        )
        assert any(g.fullmatch(relative) for g in globs), relative


def test_the_texts_name_no_other_tool_and_ask_for_no_secret_or_order() -> None:
    for template in list_templates():
        for text in (template.agents_md, template.soul_md, *(t for _, t in template.skills)):
            assert "pbt" not in text.split()
            assert "http://" not in text
            assert "https://" not in text


_GUARD = re.compile(r"\b(never|do not|not run|propose|person|forbid)", re.IGNORECASE)
_FORBIDDEN = re.compile(r"vth (paper (start|stop)|live)\b")


def _blocks(text: str) -> list[str]:
    """The paragraphs and list items of a text, each on one line."""
    blocks: list[list[str]] = [[]]
    for line in text.splitlines():
        if not line.strip():
            blocks.append([])
        elif re.match(r"\s*(-|\d+\.) ", line) and not line.startswith("  "):
            blocks.append([line.strip()])
        else:
            blocks[-1].append(line.strip())
    return [" ".join(b) for b in blocks if b]


@pytest.mark.parametrize("tid", sorted(SKILLS))
def test_no_template_runs_paper_start_paper_stop_or_live(tid: str) -> None:
    template = load_template(tid)
    texts = [template.agents_md, template.soul_md, *(t for _, t in template.skills)]

    for text in texts:
        for block in _blocks(text):
            if _FORBIDDEN.search(block):
                # a mention is only a ban or a command written for the person to run
                assert _GUARD.search(block), block


def test_the_paper_trader_reads_paper_status_and_bans_the_other_commands() -> None:
    template = load_template("paper-trader")

    assert "vth paper status" in template.agents_md
    ban = next(b for b in _blocks(template.agents_md) if "Never run" in b)
    for command in ("vth paper start", "vth paper stop", "vth live"):
        assert command in ban
    skill = dict(template.skills)["paper-status"]
    assert "Do not run it" in skill
    assert not any(
        re.match(r"\s*(\$ )?vth (paper (start|stop)|live)", line)
        for line in (template.agents_md + skill).splitlines()
    )


# ----- the format check -----


def _break(root: Path, tid: str = "backtester") -> Path:
    return root / tid


def _write_manifest(folder: Path, **changes: Any) -> None:
    manifest = _manifest(folder) | changes
    (folder / "template.json").write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": 1},
        {"schema": "vt.bot_template.v2"},
        {"id": "other"},
        {"version": 0},
        {"version": True},
        {"version": "1"},
        {"name": ""},
        {"description": 5},
        {"platform_access": "write"},
        {"skills": []},
        {"skills": "run-backtest"},
        {"skills": ["run-backtest", "run-backtest"]},
        {"skills": ["run-backtest", "../walk-forward"]},
        {"skills": ["run-backtest", "Walk-Forward"]},
        {"skills": ["run-backtest"]},
        {"skills": ["run-backtest", "walk-forward", "missing-skill"]},
        {"role": ""},
        {"role": "two\nlines"},
        {"department": "Bad Dept"},
        {"harness": "nope"},
        {"harness": None},
        {"model": ""},
        {"head": "yes"},
        {"reach": ["data", "data"]},
        {"reach": ["orders"]},
        {"avatar": {"style": 8, "tint": 0}},
        {"avatar": {"style": 1}},
        {"avatar": {"style": 1, "tint": 6}},
        {"available": "yes"},
        {"reason": "An available role gives no reason."},
        {"available": False, "reason": None},
    ],
    ids=lambda c: next(iter(c)) + "=" + str(next(iter(c.values()))),
)
def test_a_manifest_that_breaks_the_closed_format_is_refused(
    copy_root: Path, changes: dict[str, Any]
) -> None:
    _write_manifest(_break(copy_root), **changes)

    with pytest.raises(BotInvalid) as exc:
        load_template("backtester", copy_root)
    assert exc.value.reason == "template"


def test_a_manifest_with_a_missing_key_or_that_is_not_an_object_is_refused(copy_root: Path) -> None:
    folder = _break(copy_root)
    manifest = _manifest(folder)
    del manifest["version"]
    (folder / "template.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BotInvalid):
        load_template("backtester", copy_root)

    for text in ("[]", "not json", ""):
        (folder / "template.json").write_text(text, encoding="utf-8")
        with pytest.raises(BotInvalid):
            load_template("backtester", copy_root)


def test_a_file_the_format_does_not_name_is_refused(copy_root: Path) -> None:
    folder = _break(copy_root)
    (folder / "notes.md").write_text("x", encoding="utf-8")
    with pytest.raises(BotInvalid, match="unexpected files"):
        load_template("backtester", copy_root)
    (folder / "notes.md").unlink()

    (folder / "skills" / "run-backtest" / "extra.md").write_text("x", encoding="utf-8")
    with pytest.raises(BotInvalid, match=r"exactly SKILL\.md"):
        load_template("backtester", copy_root)
    (folder / "skills" / "run-backtest" / "extra.md").unlink()

    (folder / "skills" / "unlisted").mkdir()
    with pytest.raises(BotInvalid, match="does not match the manifest"):
        load_template("backtester", copy_root)


def test_a_missing_file_is_refused(copy_root: Path) -> None:
    folder = _break(copy_root)
    (folder / "SOUL.md").unlink()

    with pytest.raises(BotInvalid, match="missing"):
        load_template("backtester", copy_root)


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("AGENTS.md", "a" * (MAX_AGENT_BYTES + 1)),
        ("AGENTS.md", f"user\n{TAIL_MARKER}\ntail\n"),
        ("AGENTS.md", "nul\x00byte"),
        ("SOUL.md", "s" * (16 * 1024 + 1)),
        ("MEMORY.md", "m" * (64 * 1024 + 1)),
    ],
    ids=["agents-size", "agents-marker", "agents-nul", "soul-size", "memory-size"],
)
def test_a_text_over_its_limit_or_with_a_marker_is_refused(
    copy_root: Path, name: str, text: str
) -> None:
    (_break(copy_root) / name).write_text(text, encoding="utf-8")

    with pytest.raises(BotInvalid):
        load_template("backtester", copy_root)


def test_a_text_that_is_not_utf8_is_refused(copy_root: Path) -> None:
    (_break(copy_root) / "SOUL.md").write_bytes(b"\xff\xfe")

    with pytest.raises(BotInvalid, match="UTF-8"):
        load_template("backtester", copy_root)


@pytest.mark.parametrize(
    "text",
    [
        "no front matter\n",
        "---\nname: other\ndescription: x\n---\n",
        "---\nname: run-backtest\n---\n",
        "---\nname: run-backtest\ndescription:\n---\n",
        "---\nname: run-backtest\ndescription: " + "d" * 301 + "\n---\n",
        "---\nname: run-backtest\ndescription: ok\n",
    ],
    ids=["none", "name", "no-description", "empty", "long", "unclosed"],
)
def test_a_skill_with_bad_front_matter_is_refused(copy_root: Path, text: str) -> None:
    (_break(copy_root) / "skills" / "run-backtest" / "SKILL.md").write_text(text, encoding="utf-8")

    with pytest.raises(BotInvalid, match=r"skills/run-backtest/SKILL\.md"):
        load_template("backtester", copy_root)


def test_an_optional_memory_file_is_read_when_present(copy_root: Path) -> None:
    assert load_template("backtester", copy_root).memory_md is None
    assert load_template("backtester", copy_root).detail()["memory_md"] == MEMORY_INDEX

    (_break(copy_root) / "MEMORY.md").write_text("# Memory\n- 2026-12-02: one\n", encoding="utf-8")

    assert load_template("backtester", copy_root).memory_md == "# Memory\n- 2026-12-02: one\n"


@pytest.mark.parametrize(
    "tid", ["../backtester", "backtester/..", "a/b", "..", ".", "", "Back", "x"]
)
def test_an_id_that_is_not_a_bot_id_never_names_a_path(tid: str) -> None:
    with pytest.raises(BotInvalid):
        load_template(tid)


@pytest.mark.parametrize("tid", ["father", "chief"])
def test_a_reserved_id_is_bot_invalid(tid: str) -> None:
    with pytest.raises(BotInvalid):
        load_template(tid)


def test_a_well_formed_unknown_id_is_bot_not_found() -> None:
    with pytest.raises(BotNotFound) as exc:
        load_template("no-such-template")
    assert exc.value.details["template"] == "no-such-template"


def test_a_broken_template_stops_the_listing_of_the_folder(copy_root: Path) -> None:
    (_break(copy_root) / "SOUL.md").unlink()

    with pytest.raises(BotInvalid):
        list_templates(copy_root)


# ----- create -----


def _tree(directory: Path) -> dict[str, bytes]:
    return {
        p.relative_to(directory).as_posix(): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


@pytest.mark.parametrize("tid", sorted(SKILLS))
def test_create_writes_the_exact_bytes_of_the_template(store: BotStore, tid: str) -> None:
    template = load_template(tid)

    info = store.create("tpl", template=template)

    files = _tree(store.root / "tpl")
    assert files["AGENTS.md"] == (TEMPLATES / tid / "AGENTS.md").read_bytes()
    assert files["SOUL.md"] == (TEMPLATES / tid / "SOUL.md").read_bytes()
    assert files["MEMORY.md"] == MEMORY_INDEX.encode()
    for name in SKILLS[tid]:
        own = TEMPLATES / tid / "skills" / name / "SKILL.md"
        expected = (own if own.exists() else LIBRARY / name / "SKILL.md").read_bytes()
        assert files[f".agents/skills/{name}/SKILL.md"] == expected
    assert json.loads(files[".vt/origin.json"]) == {
        "schema": "vt.bot_origin.v1",
        "template": tid,
        "template_version": 1,
    }
    assert set(files) == {
        "bot.json",
        "AGENTS.md",
        "SOUL.md",
        "MEMORY.md",
        ".vt/origin.json",
        *(f".agents/skills/{name}/SKILL.md" for name in SKILLS[tid]),
    }
    assert info["template"] == tid
    assert info["stats"]["skills"] == len(SKILLS[tid])
    assert read_origin(store.root / "tpl") == tid


def test_the_defaults_come_from_the_manifest_and_an_option_wins(store: BotStore) -> None:
    template = load_template("risk-officer")

    plain = store.create("risk-a", template=template)
    named = store.create(
        "risk-b",
        name="My desk",
        description="Mine.",
        platform_access="none",
        template=template,
    )

    assert (plain["name"], plain["description"]) == (template.name, template.description)
    assert plain["platform_access"] == "read"
    assert (named["name"], named["description"], named["platform_access"]) == (
        "My desk",
        "Mine.",
        "none",
    )


def test_a_bot_without_a_template_is_unchanged(store: BotStore) -> None:
    info = store.create("plain-bot")

    assert info["template"] is None
    assert info["platform_access"] == "read"
    assert (store.root / "plain-bot" / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD
    assert not (store.root / "plain-bot" / ".vt").exists()


def test_bot_json_stays_closed_when_a_template_is_used(store: BotStore) -> None:
    store.create("tpl", template=load_template("backtester"))
    plain = store.create("plain-bot")

    keys = set(json.loads((store.root / "tpl" / "bot.json").read_text(encoding="utf-8")))
    assert keys == set(json.loads((store.root / "plain-bot" / "bot.json").read_text("utf-8")))
    assert "template" not in keys
    assert plain["id"] == "plain-bot"


def test_a_failure_in_the_middle_of_the_copy_leaves_no_folder(
    store: BotStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = load_template("quant-researcher")
    real = store_module.atomic_write
    calls: list[str] = []

    def failing(path: Path, data: bytes) -> None:
        calls.append(path.as_posix())
        if path.name == "SKILL.md" and "explain-run" in path.as_posix():
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(store_module, "atomic_write", failing)

    with pytest.raises(OSError, match="disk full"):
        store.create("qr", template=template)

    assert any("alpha-ideas" in c for c in calls)
    assert [p.name for p in store.root.iterdir() if "qr" in p.name] == []
    assert not (store.root / "qr").exists()


def test_a_failure_at_the_origin_file_leaves_no_folder(
    store: BotStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = store_module.atomic_write

    def failing(path: Path, data: bytes) -> None:
        if path.name == "origin.json":
            raise OSError("no space")
        real(path, data)

    monkeypatch.setattr(store_module, "atomic_write", failing)

    with pytest.raises(OSError, match="no space"):
        store.create("qr", template=load_template("quant-researcher"))

    assert [p.name for p in store.root.iterdir() if "qr" in p.name] == []


# ----- scopes -----


def test_the_template_commands_are_classified_in_every_scope() -> None:
    from vector_trading.cli.main import root_command
    from vector_trading.services.bots.scopes import (
        BOT_SELF,
        FATHER_ALLOWED,
        FATHER_CONFIRM,
        FATHER_DENY,
        HEAD,
        PLATFORM_READ,
        REMOTE_ALLOWED,
    )
    from vector_trading.services.remote.scopes import MOBILE, REFUSED

    root_command()
    paths = ("bots templates list", "bots templates show")

    # every bot, with or without platform access, a head and the chief read them
    assert set(paths) <= set(BOT_SELF)
    assert not set(paths) & set(PLATFORM_READ)
    assert set(paths) <= set(HEAD)
    assert set(paths) <= FATHER_ALLOWED
    assert not set(paths) & (FATHER_DENY | FATHER_CONFIRM)
    # a head creates with a template, a worker does not create at all
    assert HEAD["bots create"].rule.options["--template"] == "str"
    assert "bots create" not in BOT_SELF
    # the phone lists the templates and creates from one; an agent in its chat does neither
    assert {"bots templates list", "bots create"} <= set(MOBILE)
    assert MOBILE["bots create"].options["--template"] == "str"
    assert "bots templates show" in REFUSED
    assert not {*paths, "bots create"} & set(REMOTE_ALLOWED)


# ----- the roles of the design (UX11-13) -----


DESIGN_ROLES = {
    "cio": ("Chief Investment Officer", "investment", "claude", "Opus 5.5", True),
    "portfolio-manager": ("Portfolio Manager", "research", "claude", "Sonnet 5.5", False),
    "research-analyst": ("Research Analyst", "research", "claude", "Sonnet 5.5", False),
    "quant-researcher": ("Quant Researcher", "research", "codex", "GPT Codex", False),
    "data-engineer": ("Data Engineer", "data", "codex", "GPT Codex", False),
    "risk-manager": ("Risk Manager", "risk", "claude", "Sonnet 5.5", False),
    "operations": ("Operations", "operations", "pi", "Pi large", False),
    "performance-analyst": ("Performance Analyst", "research", "claude", "Haiku 5.5", False),
}


@pytest.mark.parametrize("tid", sorted(DESIGN_ROLES))
def test_the_eight_roles_of_the_design_can_be_hired(tid: str) -> None:
    from vector_trading.services.bots.template_store import hireable

    template = hireable(tid)
    summary = template.summary()

    assert (summary["name"], summary["department"], summary["harness"]) == DESIGN_ROLES[tid][:3]
    assert (summary["model"], summary["head"]) == DESIGN_ROLES[tid][3:]
    assert summary["available"] is True and summary["reason"] is None
    assert summary["reach"] and summary["role"]
    assert 0 <= summary["avatar"]["style"] <= 7 and 0 <= summary["avatar"]["tint"] <= 5


@pytest.mark.parametrize(
    ("tid", "reason"),
    [
        (
            "execution-trader",
            "An agent cannot place or change an order: money paths stay with you.",
        ),
        (
            "compliance",
            "The app has no audit log, no restricted lists and no limit checks to read yet.",
        ),
    ],
)
def test_the_two_roles_that_are_not_available_say_why_and_cannot_be_hired(
    tid: str, reason: str
) -> None:
    from vector_trading.services.bots.template_store import hireable

    template = load_template(tid)
    assert (template.available, template.reason, template.skill_names) == (False, reason, [])
    with pytest.raises(BotInvalid) as caught:
        hireable(tid)
    assert caught.value.reason == "unavailable"
    assert reason in str(caught.value)


def test_a_skill_missing_from_the_folder_comes_from_the_library(copy_root: Path) -> None:
    library = copy_root / "_library" / "skills" / "query-data" / "SKILL.md"
    assert load_template("research-analyst", copy_root).skills[0] == (
        "query-data",
        library.read_text(encoding="utf-8"),
    )

    own = copy_root / "research-analyst" / "skills" / "query-data"
    own.mkdir(parents=True)
    text = "---\nname: query-data\ndescription: The role's own copy.\n---\n\n# Own\n"
    (own / "SKILL.md").write_text(text, encoding="utf-8")
    assert dict(load_template("research-analyst", copy_root).skills)["query-data"] == text

    shutil.rmtree(own.parent)
    library.unlink()
    with pytest.raises(BotInvalid, match="exactly SKILL"):
        load_template("research-analyst", copy_root)


def test_the_library_is_not_a_template_and_cannot_be_loaded_as_one() -> None:
    assert "_library" not in {template.id for template in list_templates()}
    with pytest.raises(BotInvalid):
        load_template("_library")


def test_an_available_role_needs_a_skill_and_one_that_is_not_may_have_none(
    copy_root: Path,
) -> None:
    folder = copy_root / "cio"
    _write_manifest(folder, skills=[])
    with pytest.raises(BotInvalid, match="1 to"):
        load_template("cio", copy_root)
    _write_manifest(folder, available=False, reason="Not yet.")
    assert load_template("cio", copy_root).skill_names == []
