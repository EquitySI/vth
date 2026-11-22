"""Tests for the bot store, the Father, defaults and the audit log (Spec 31 section 13.1)."""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots.audit import BotAudit, format_audit_timestamp
from vector_trading.services.bots.defaults import (
    BOT_AGENT_MD,
    DEFAULT_DESCRIPTION,
    FATHER_AGENT_MD,
    FATHER_SKILLS,
    MEMORY_INDEX,
)
from vector_trading.services.bots.errors import (
    BotExists,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
)
from vector_trading.services.bots.model import (
    MAX_EXTRA_ARGS,
    SCHEMA,
    Bot,
    HarnessSettings,
    load_bot,
)
from vector_trading.services.bots.store import BotStore

FIXED = datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)
AUDIT_FIELDS = [
    "ts",
    "kind",
    "actor",
    "origin",
    "command",
    "target",
    "ok",
    "code",
    "exit",
    "duration_ms",
]
BOT_JSON_FIELDS = [
    "schema",
    "id",
    "name",
    "description",
    "kind",
    "enabled",
    "harness",
    "platform_access",
    "created_at",
    "updated_at",
]


class Clock:
    """An injected aware UTC clock that a test can move."""

    def __init__(self, moment: datetime = FIXED) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


class FakeDepartments:
    """A tiny DepartmentsPort that records the calls made by the store."""

    def __init__(self, members: dict[str, list[str]] | None = None) -> None:
        self.members = members if members is not None else {"research": []}
        self.heads: dict[str, str] = {}
        self.removed: list[str] = []

    def exists(self, department_id: str) -> bool:
        return department_id in self.members

    def department_of(self, bot_id: str) -> tuple[str | None, bool]:
        if bot_id == "father":
            return "research", True
        for department_id, members in self.members.items():
            if bot_id in members:
                return department_id, self.heads.get(department_id) == bot_id
        return None, False

    def add_member(self, department_id: str, bot_id: str) -> None:
        self.members[department_id].append(bot_id)

    def remove_bot(self, bot_id: str) -> None:
        self.removed.append(bot_id)
        for department_id, members in self.members.items():
            if bot_id in members:
                members.remove(bot_id)
            if self.heads.get(department_id) == bot_id:
                self.heads[department_id] = ""


def _store(
    tmp_path: Path,
    clock: Clock | None = None,
    departments: FakeDepartments | None = None,
    actor: str = "user",
    origin: str = "local",
) -> BotStore:
    return BotStore(
        tmp_path,
        clock or Clock(),
        departments,
        actor,
        origin,
    )


def _father(tmp_path: Path) -> Path:
    return tmp_path / "bots" / "father"


def _bot(tmp_path: Path, bot_id: str = "analyst") -> Path:
    return tmp_path / "bots" / bot_id


def _spec_section_three_blocks() -> list[str]:
    spec = Path(__file__).resolve().parents[2] / "specs" / "31_BOT_MODE.md"
    text = spec.read_text(encoding="utf-8")
    section = text.split("## 3. The Father and default content", 1)[1]
    section = section.split("## 4. Isolation model", 1)[0]
    return re.findall(r"```markdown\n(.*?)```", section, re.S)


def _read_json(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _write_json(path: Path, data: dict[str, object]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _locate(payload: dict[str, object], key: str) -> dict[str, object]:
    value = payload[key]
    assert isinstance(value, dict)
    return value


def test_defaults_match_the_specification_byte_for_byte() -> None:
    blocks = _spec_section_three_blocks()
    assert blocks == [
        FATHER_AGENT_MD,
        FATHER_SKILLS["manage-bots"],
        FATHER_SKILLS["platform"],
        BOT_AGENT_MD,
    ]
    assert MEMORY_INDEX == "# Memory\n"
    assert set(FATHER_SKILLS) == {"manage-bots", "platform"}
    assert "{name}" in BOT_AGENT_MD
    assert "{description}" in BOT_AGENT_MD
    assert DEFAULT_DESCRIPTION == (
        "Describe what this bot does, who it works for and how it should answer."
    )


def test_ensure_father_creates_the_exact_default_files(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    father = _father(tmp_path)

    assert (father / "AGENT.md").read_text(encoding="utf-8") == FATHER_AGENT_MD
    for skill_name, skill_text in FATHER_SKILLS.items():
        skill_file = father / "skills" / skill_name / "SKILL.md"
        assert skill_file.read_text(encoding="utf-8") == skill_text
    assert (father / "memory" / "MEMORY.md").read_text(encoding="utf-8") == MEMORY_INDEX
    assert (father / "files").is_dir()
    assert (father / "skills").is_dir()

    payload = _read_json(father / "bot.json")
    assert list(payload) == BOT_JSON_FIELDS
    assert payload["schema"] == SCHEMA
    assert payload["id"] == "father"
    assert payload["name"] == "Father"
    assert payload["description"] == ("Manages every bot and department and can run the platform.")
    assert payload["kind"] == "father"
    assert payload["enabled"] is True
    assert payload["harness"] == {
        "name": None,
        "model": None,
        "reasoning": None,
        "extra_args": [],
    }
    assert payload["platform_access"] == "read"
    assert payload["created_at"] == payload["updated_at"] == "2026-11-22T05:00:00Z"

    if os.name == "posix":
        assert stat.S_IMODE(father.stat().st_mode) == 0o700
        assert stat.S_IMODE((father / "AGENT.md").stat().st_mode) == 0o600
        assert stat.S_IMODE((father / "bot.json").stat().st_mode) == 0o600

    info = store.info(store.get("father"))
    assert info == {
        "id": "father",
        "name": "Father",
        "description": "Manages every bot and department and can run the platform.",
        "kind": "father",
        "enabled": True,
        "department": None,
        "is_head": False,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "dir": "bots/father",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
        "stats": {
            "skills": 2,
            "memory_files": 1,
            "memory_bytes": 9,
            "files": 0,
            "files_bytes": 0,
            "over_limit": False,
        },
    }


def test_ensure_father_never_overwrites_existing_files(tmp_path: Path) -> None:
    clock = Clock()
    store = _store(tmp_path, clock)
    store.ensure_father()
    father = _father(tmp_path)
    (father / "AGENT.md").write_text("my instructions\n", encoding="utf-8")
    skill = father / "skills" / "platform" / "SKILL.md"
    skill.write_text("my platform skill\n", encoding="utf-8")
    clock.moment = FIXED.replace(minute=10)
    store.edit("father", description="My father")
    store.ensure_father()

    assert (father / "AGENT.md").read_text(encoding="utf-8") == "my instructions\n"
    assert skill.read_text(encoding="utf-8") == "my platform skill\n"
    assert store.get("father").description == "My father"
    assert store.get("father").updated_at == "2026-11-22T05:10:00Z"


def test_ensure_father_does_not_rewrite_a_broken_bot_json(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    broken = _father(tmp_path) / "bot.json"
    broken.write_text("{not json", encoding="utf-8")

    with pytest.raises(BotInvalid):
        store.ensure_father()
    assert broken.read_text(encoding="utf-8") == "{not json"


def test_ensure_father_is_silent_in_the_audit_log(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    assert not (tmp_path / "bots" / "audit.log").exists()


def test_create_writes_bot_json_agent_memory_and_stats(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    info = store.create(
        "analyst",
        name=" Analyst ",
        description="Reads the runs and writes weekly notes.",
        harness="claude",
        model="sonnet",
        reasoning="high",
        extra_args=["--max-turns", "2"],
    )
    directory = _bot(tmp_path)
    assert info["id"] == "analyst"
    assert info["name"] == "Analyst"
    assert info["kind"] == "bot"
    assert info["enabled"] is True
    assert info["department"] is None and info["is_head"] is False
    assert info["harness"] == {
        "name": "claude",
        "model": "sonnet",
        "reasoning": "high",
        "extra_args": ["--max-turns", "2"],
    }
    assert info["dir"] == "bots/analyst"
    assert info["created_at"] == info["updated_at"] == "2026-11-22T05:00:00Z"
    assert info["stats"] == {
        "skills": 0,
        "memory_files": 1,
        "memory_bytes": 9,
        "files": 0,
        "files_bytes": 0,
        "over_limit": False,
    }

    payload = _read_json(directory / "bot.json")
    assert list(payload) == BOT_JSON_FIELDS
    assert payload["name"] == "Analyst"
    assert payload["harness"] == {
        "name": "claude",
        "model": "sonnet",
        "reasoning": "high",
        "extra_args": ["--max-turns", "2"],
    }
    agent = (directory / "AGENT.md").read_text(encoding="utf-8")
    assert agent == BOT_AGENT_MD.format(
        name="Analyst", description="Reads the runs and writes weekly notes."
    )
    assert (directory / "memory" / "MEMORY.md").read_text(encoding="utf-8") == MEMORY_INDEX
    assert (directory / "skills").is_dir()
    assert (directory / "files").is_dir()
    assert load_bot(directory).name == "Analyst"


def test_create_uses_the_default_name_and_description_placeholder(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    info = store.create("risk-desk")
    assert info["name"] == "Risk desk"
    assert info["description"] == ""
    agent = (_bot(tmp_path, "risk-desk") / "AGENT.md").read_text(encoding="utf-8")
    assert agent == BOT_AGENT_MD.format(name="Risk desk", description=DEFAULT_DESCRIPTION)
    assert DEFAULT_DESCRIPTION == (
        "Describe what this bot does, who it works for and how it should answer."
    )


def test_create_refuses_invalid_reserved_and_existing_ids(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    with pytest.raises(BotInvalid):
        store.create("Analyst")
    with pytest.raises(BotInvalid) as reserved:
        store.create("system")
    assert reserved.value.reason == "reserved"
    store.create("analyst")
    with pytest.raises(BotExists):
        store.create("analyst")


def test_create_refuses_more_than_one_hundred_bots_besides_father(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    bots = tmp_path / "bots"
    for index in range(100):
        other = bots / f"bot-{index:03d}"
        other.mkdir()
        (other / "bot.json").write_text("{}\n", encoding="utf-8")
    with pytest.raises(BotLimit):
        store.create("one-more")


def test_create_refuses_an_unknown_harness(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    with pytest.raises(BotInvalid) as error:
        store.create("analyst", harness="not-a-driver")
    assert error.value.reason == "harness"


@pytest.mark.parametrize(
    "argument",
    [
        "API_KEY=abc",
        "api-key = x",
        "secret=1",
        "password=1",
        "passwd=1",
        "token=1",
        "sk-live",
        "xoxb-1",
        "xoxp-1",
        "ghp_1",
        "github_pat_1",
        "AKIA1234",
    ],
)
def test_create_refuses_secret_extra_arguments(tmp_path: Path, argument: str) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    with pytest.raises(BotInvalid) as error:
        store.create("analyst", extra_args=[argument])
    assert error.value.reason == "secret"
    assert str(error.value) == (
        "extra arguments must not carry secrets; configure keys in the harness's own settings"
    )
    assert not _bot(tmp_path).exists()


def test_create_refuses_benign_looking_secret_words_and_too_many_args(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    info = store.create("analyst", extra_args=["--tokenizer=fast"])
    assert info["harness"]["extra_args"] == ["--tokenizer=fast"]
    with pytest.raises(BotInvalid) as error:
        store.create("other", extra_args=["--x"] * (MAX_EXTRA_ARGS + 1))
    assert error.value.reason == "field"
    assert error.value.details["field"] == "extra_args"


def test_create_uses_the_departments_port(tmp_path: Path) -> None:
    fake = FakeDepartments()
    store = _store(tmp_path, departments=fake)
    store.ensure_father()

    with pytest.raises(BotInvalid) as unavailable:
        _store(tmp_path).create("solo", department="research")
    assert unavailable.value.reason == "departments"

    info = store.create("analyst", department="research")
    assert fake.members["research"] == ["analyst"]
    assert info["department"] == "research"
    assert info["is_head"] is False

    fake.heads["research"] = "analyst"
    assert store.info(store.get("analyst"))["is_head"] is True
    assert store.info(store.get("father"))["department"] is None
    assert store.info(store.get("father"))["is_head"] is False


def test_get_reports_a_missing_or_invalid_bot(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    with pytest.raises(BotNotFound):
        store.get("analyst")
    with pytest.raises(BotInvalid):
        store.get("Analyst")
    store.create("analyst")
    payload = _read_json(_bot(tmp_path) / "bot.json")
    payload["schema"] = "vt.bot.v2"
    _write_json(_bot(tmp_path) / "bot.json", payload)
    with pytest.raises(BotInvalid) as error:
        store.get("analyst")
    assert error.value.reason == "version"
    assert str(error.value) == (
        "bot 'analyst' was written by a newer VectorTrading (schema vt.bot.v2)"
    )


def test_bot_json_is_a_closed_schema_and_checks_its_id_and_father_rules(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("analyst")
    model_file = _bot(tmp_path) / "bot.json"

    payload = _read_json(model_file)
    payload["environment"] = {"KEY": "value"}
    _write_json(model_file, payload)
    with pytest.raises(BotInvalid) as unknown:
        store.get("analyst")
    assert unknown.value.reason == "field"
    assert unknown.value.details["field"] == "environment"

    payload = _read_json(model_file)
    payload.pop("environment")
    payload["id"] = "someone-else"
    _write_json(model_file, payload)
    with pytest.raises(BotInvalid) as mismatch:
        store.get("analyst")
    assert mismatch.value.reason == "id"

    payload = _read_json(model_file)
    payload["id"] = "analyst"
    _write_json(model_file, payload)
    father_payload = _read_json(_father(tmp_path) / "bot.json")
    father_payload["enabled"] = False
    _write_json(_father(tmp_path) / "bot.json", father_payload)
    with pytest.raises(BotInvalid) as disabled_father:
        store.get("father")
    assert disabled_father.value.reason == "field"
    assert disabled_father.value.details["field"] == "enabled"


def test_load_bot_reads_the_harness_settings(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("analyst", harness="qwen", model="qwen3", reasoning="low")
    bot = load_bot(_bot(tmp_path))
    assert bot == Bot(
        id="analyst",
        name="Analyst",
        description="",
        kind="bot",
        enabled=True,
        harness=HarnessSettings(name="qwen", model="qwen3", reasoning="low", extra_args=[]),
        platform_access="read",
        created_at="2026-11-22T05:00:00Z",
        updated_at="2026-11-22T05:00:00Z",
    )


def test_edit_changes_fields_and_clears_on_harness_change(tmp_path: Path) -> None:
    clock = Clock()
    store = _store(tmp_path, clock)
    store.ensure_father()
    store.create("analyst", harness="claude", model="sonnet", reasoning="high")
    clock.moment = FIXED.replace(minute=10)

    info = store.edit("analyst", harness="claude")
    assert info["harness"] == {
        "name": "claude",
        "model": "sonnet",
        "reasoning": "high",
        "extra_args": [],
    }

    info = store.edit("analyst", harness="codex")
    assert info["harness"] == {
        "name": "codex",
        "model": None,
        "reasoning": None,
        "extra_args": [],
    }
    assert info["created_at"] == "2026-11-22T05:00:00Z"
    assert info["updated_at"] == "2026-11-22T05:10:00Z"

    info = store.edit(
        "analyst",
        name="Numbers",
        description="Keeps the numbers.",
        model="o3",
        reasoning="medium",
        platform_access="none",
        extra_args=["--sandbox"],
    )
    assert info["name"] == "Numbers"
    assert info["description"] == "Keeps the numbers."
    assert info["platform_access"] == "none"
    assert info["harness"] == {
        "name": "codex",
        "model": "o3",
        "reasoning": "medium",
        "extra_args": ["--sandbox"],
    }


def test_edit_clear_options_and_nothing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("analyst", harness="claude", model="sonnet", reasoning="high")
    with pytest.raises(BotInvalid) as nothing:
        store.edit("analyst")
    assert nothing.value.reason == "nothing"

    info = store.edit("analyst", clear_model=True)
    assert info["harness"]["model"] is None
    info = store.edit("analyst", clear_reasoning=True)
    assert info["harness"]["reasoning"] is None
    info = store.edit("analyst", extra_args=["--x"])
    assert info["harness"]["extra_args"] == ["--x"]
    info = store.edit("analyst", clear_args=True)
    assert info["harness"]["extra_args"] == []

    with pytest.raises(BotInvalid) as options:
        store.edit("analyst", model="x", clear_model=True)
    assert options.value.reason == "options"


def test_edit_protects_the_father(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    for changes in (
        {"platform_access": "none"},
        {"extra_args": ["--x"]},
        {"clear_args": True},
    ):
        with pytest.raises(BotForbidden) as error:
            store.edit("father", **changes)
        assert error.value.reason == "father"
    info = store.edit("father", name="Dad", description="Still the Father.")
    assert info["name"] == "Dad"
    assert info["platform_access"] == "read"
    assert info["harness"]["extra_args"] == []


def test_enable_disable_and_father_protection(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("analyst")
    assert store.set_enabled("analyst", False)["enabled"] is False
    assert store.get("analyst").enabled is False
    assert store.set_enabled("analyst", True)["enabled"] is True

    with pytest.raises(BotForbidden) as disabled:
        store.set_enabled("father", False)
    assert disabled.value.reason == "father"
    assert str(disabled.value) == "the Father cannot be disabled"
    with pytest.raises(BotForbidden) as enabled:
        store.set_enabled("father", True)
    assert enabled.value.reason == "father"


def test_delete_moves_to_trash_with_the_clock_and_purges(tmp_path: Path) -> None:
    fake = FakeDepartments()
    store = _store(tmp_path, departments=fake)
    store.ensure_father()
    store.create("analyst", department="research")

    result = store.delete("analyst")
    assert result == {
        "id": "analyst",
        "deleted": True,
        "purged": False,
        "trash": "bots/.trash/analyst.20261122T050000Z",
    }
    assert fake.removed == ["analyst"]
    assert fake.members["research"] == []
    assert not _bot(tmp_path).exists()
    trashed = tmp_path / "bots" / ".trash" / "analyst.20261122T050000Z"
    assert (trashed / "bot.json").is_file()
    with pytest.raises(BotNotFound):
        store.get("analyst")

    store.create("analyst")
    result = store.delete("analyst", purge=True)
    assert result == {"id": "analyst", "deleted": True, "purged": True, "trash": None}
    assert not _bot(tmp_path).exists()


def test_delete_protects_the_father(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    with pytest.raises(BotForbidden) as error:
        store.delete("father")
    assert error.value.reason == "father"
    assert str(error.value) == "the Father cannot be deleted"
    assert _father(tmp_path).is_dir()


def test_stats_counts_skills_memory_and_files_and_reports_over_limit(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("analyst")
    directory = _bot(tmp_path)
    (directory / "skills" / "weekly").mkdir()
    (directory / "skills" / "weekly" / "SKILL.md").write_text("skill\n", encoding="utf-8")
    (directory / "skills" / "empty").mkdir()
    (directory / "memory" / "note.md").write_text("abc", encoding="utf-8")
    (directory / "memory" / "ignore.txt").write_text("x", encoding="utf-8")
    files = directory / "files"
    (files / "nested").mkdir()
    (files / "nested" / "x.txt").write_text("hello", encoding="utf-8")
    (files / "y.txt").write_text("12345", encoding="utf-8")

    assert store.stats("analyst") == {
        "skills": 1,
        "memory_files": 2,
        "memory_bytes": 12,
        "files": 2,
        "files_bytes": 10,
        "over_limit": False,
    }

    (directory / "memory" / "big.md").write_bytes(b"a" * (64 * 1024 + 1))
    stats = store.stats("analyst")
    assert stats["over_limit"] is True
    assert stats["memory_files"] == 3


def test_list_returns_father_first_then_sorted_ids(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("zeta")
    store.create("analyst")
    assert [item["id"] for item in store.list()] == ["father", "analyst", "zeta"]


def test_each_mutation_writes_one_audit_line_without_bot_text(tmp_path: Path) -> None:
    store = _store(tmp_path, actor="father", origin="remote")
    store.ensure_father()
    store.create(
        "analyst",
        name="Secret Name Zeta",
        description="Secret Description Zeta",
    )
    agent_before = (_bot(tmp_path) / "AGENT.md").read_text(encoding="utf-8")
    assert "Secret Name Zeta" in agent_before
    store.edit("analyst", description="Changed Secret Description")
    store.set_enabled("analyst", False)
    store.set_enabled("analyst", True)
    store.delete("analyst")

    log = (tmp_path / "bots" / "audit.log").read_text(encoding="utf-8")
    assert "Secret Name Zeta" not in log
    assert "Secret Description" not in log
    lines = [json.loads(line) for line in log.splitlines()]
    assert [line["command"] for line in lines] == [
        "bots create",
        "bots edit",
        "bots disable",
        "bots enable",
        "bots delete",
    ]
    for line in lines:
        assert list(line) == AUDIT_FIELDS
        assert line["kind"] == "mutation"
        assert line["actor"] == "father"
        assert line["origin"] == "remote"
        assert line["target"] == "analyst"
        assert line["ok"] is True
        assert line["code"] is None
        assert line["exit"] is None
        assert line["duration_ms"] == 0
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", line["ts"])
        assert len(json.dumps(line)) < 4096


def test_audit_write_never_stores_extra_text(tmp_path: Path) -> None:
    audit = BotAudit(tmp_path / "bots", Clock())
    audit.write(
        kind="command",
        command="bots show",
        target="analyst",
        ok=True,
        description="a secret description",
        content="file bytes",
        argv=["--flag", "a secret argument"],
        env={"API_KEY": "a secret value"},
    )
    text = (tmp_path / "bots" / "audit.log").read_text(encoding="utf-8")
    assert "secret" not in text
    entry = json.loads(text)
    assert list(entry) == AUDIT_FIELDS
    assert entry["command"] == "bots show"
    assert entry["target"] == "analyst"


def test_audit_read_is_newest_first_and_filters(tmp_path: Path) -> None:
    clock = Clock()
    audit = BotAudit(tmp_path / "bots", clock)
    audit.write(kind="mutation", actor="user", command="bots create", target="analyst")
    clock.moment = FIXED.replace(second=1)
    audit.write(
        kind="command",
        actor="bot:analyst",
        command="runs list",
        target=None,
        ok=False,
        code="BOT_FORBIDDEN",
        exit=1,
        duration_ms=7,
    )
    clock.moment = FIXED.replace(second=2)
    audit.write(
        kind="refused",
        actor="bot:analyst",
        command="bots delete",
        target="father",
        ok=False,
        code="BOT_FORBIDDEN",
    )

    items = audit.read(limit=10)
    assert [item["kind"] for item in items] == ["refused", "command", "mutation"]
    assert audit.read(limit=10, actor="bot:analyst") == items[:2]
    assert audit.read(limit=10, target="father") == items[:1]
    assert audit.read(limit=1) == items[:1]
    assert audit.read(limit=0) == []


def test_audit_rotates_at_five_mebibytes(tmp_path: Path) -> None:
    root = tmp_path / "bots"
    root.mkdir()
    filler = b'{"kind":"mutation"}\n' * 300_000
    (root / "audit.log").write_bytes(filler)
    audit = BotAudit(root, Clock())
    audit.write(kind="command", command="runs list", target=None)

    rotated = root / "audit.log.1"
    assert rotated.is_file()
    assert rotated.stat().st_size == len(filler)
    assert audit.read(limit=1)[0]["command"] == "runs list"
    if os.name == "posix":
        assert stat.S_IMODE((root / "audit.log").stat().st_mode) == 0o600


def test_audit_timestamp_has_milliseconds() -> None:
    moment = datetime(2026, 11, 22, 4, 35, 12, 345_678, tzinfo=UTC)
    assert format_audit_timestamp(moment) == "2026-11-22T04:35:12.345Z"
