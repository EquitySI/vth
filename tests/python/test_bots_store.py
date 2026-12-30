"""Tests for the bot store, the Father, defaults and the audit log (Spec 31 section 13.1)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots import legacy_defaults
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.audit import BotAudit, format_audit_timestamp
from vector_trading.services.bots.defaults import (
    BOT_AGENT_MD,
    CHIEF_AGENT_MD,
    CHIEF_AGENT_MD_V2,
    CHIEF_DESCRIPTION,
    CHIEF_NAME,
    DEFAULT_DESCRIPTION,
    FATHER_AGENT_MD_V1,
    FATHER_DESCRIPTION_V1,
    FATHER_NAME_V1,
    LEGACY_FATHER_SKILLS,
    MEMORY_INDEX,
)
from vector_trading.services.bots.errors import (
    BotExists,
    BotForbidden,
    BotInvalid,
    BotLimit,
    BotNotFound,
    ScheduleBusy,
)
from vector_trading.services.bots.model import (
    MAX_EXTRA_ARGS,
    SCHEMA,
    Bot,
    HarnessSettings,
    load_bot,
)
from vector_trading.services.bots.paths import lock_path, runs_file, schedule_file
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


def _spec_section_four_two_block() -> str:
    spec = Path(__file__).resolve().parents[2] / "specs" / "32_BOT_ORGANIZATION_AND_SCHEDULES.md"
    text = spec.read_text(encoding="utf-8")
    section = text.split("### 4.2 `CHIEF_AGENT_MD`", 1)[1]
    section = section.split("### 4.3 Bootstrap", 1)[0]
    blocks = re.findall(r"```markdown\n(.*?)```", section, re.S)
    assert len(blocks) == 1
    return blocks[0]


def _spec_section_four_three_block() -> str:
    spec = Path(__file__).resolve().parents[2] / "specs" / "32_BOT_ORGANIZATION_AND_SCHEDULES.md"
    text = spec.read_text(encoding="utf-8")
    section = text.split("### 4.3 Bootstrap", 1)[1]
    section = section.split("### 4.4 Messages", 1)[0]
    blocks = re.findall(r"```markdown\n(.*?)```", section, re.S)
    assert len(blocks) == 1
    return blocks[0]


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
        FATHER_AGENT_MD_V1,
        LEGACY_FATHER_SKILLS["manage-bots"],
        LEGACY_FATHER_SKILLS["platform"],
        BOT_AGENT_MD,
    ]
    assert _spec_section_four_two_block() == CHIEF_AGENT_MD
    assert _spec_section_four_three_block() == CHIEF_AGENT_MD_V2
    assert MEMORY_INDEX == "# Memory\n"
    assert set(LEGACY_FATHER_SKILLS) == {"manage-bots", "platform"}
    assert CHIEF_NAME == "Chief of staff"
    assert CHIEF_DESCRIPTION == (
        "Manages every bot, department and schedule and can run the platform."
    )
    assert FATHER_NAME_V1 == "Father"
    assert FATHER_DESCRIPTION_V1 == ("Manages every bot and department and can run the platform.")
    assert "{name}" in BOT_AGENT_MD
    assert "{description}" in BOT_AGENT_MD
    assert DEFAULT_DESCRIPTION == (
        "Describe what this bot does, who it works for and how it should answer."
    )


def test_the_old_texts_are_re_exported_from_defaults() -> None:
    assert legacy_defaults.FATHER_AGENT_MD_V1 is FATHER_AGENT_MD_V1
    assert legacy_defaults.LEGACY_FATHER_SKILLS is LEGACY_FATHER_SKILLS
    assert legacy_defaults.CHIEF_AGENT_MD_V2 is CHIEF_AGENT_MD_V2


def test_the_new_chief_text_names_only_the_new_product_and_command() -> None:
    old_names = re.compile(r"\bpbt\b|\bVectorTrading\b|Polars Trading")
    assert old_names.search(CHIEF_AGENT_MD) is None
    assert "this Vector Trading Harness workspace" in CHIEF_AGENT_MD
    assert "`vth bots ...`" in CHIEF_AGENT_MD
    assert (
        CHIEF_AGENT_MD_V2.replace("pbt", "vth").replace(
            "this VectorTrading workspace. You manage every bot, department and\nschedule",
            "this Vector Trading Harness workspace. You manage every bot,\ndepartment and schedule",
        )
        == CHIEF_AGENT_MD
    )


def test_ensure_father_creates_the_exact_default_files(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    father = _father(tmp_path)

    assert (father / "AGENTS.md").read_text(encoding="utf-8") == CHIEF_AGENT_MD
    assert not (father / ".agents" / "skills" / "manage-bots").exists()
    assert not (father / ".agents" / "skills" / "platform").exists()
    assert (father / "MEMORY.md").read_text(encoding="utf-8") == MEMORY_INDEX
    assert (father / "files").is_dir()
    assert (father / ".agents" / "skills").is_dir()
    assert list((father / ".agents" / "skills").iterdir()) == []

    payload = _read_json(father / "bot.json")
    assert list(payload) == BOT_JSON_FIELDS
    assert payload["schema"] == SCHEMA
    assert payload["id"] == "father"
    assert payload["name"] == CHIEF_NAME
    assert payload["description"] == CHIEF_DESCRIPTION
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
        assert stat.S_IMODE((father / "AGENTS.md").stat().st_mode) == 0o600
        assert stat.S_IMODE((father / "bot.json").stat().st_mode) == 0o600

    info = store.info(store.get("father"))
    assert info == {
        "id": "father",
        "name": CHIEF_NAME,
        "description": CHIEF_DESCRIPTION,
        "kind": "father",
        "enabled": True,
        "department": None,
        "is_head": False,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "dir": "bots/father",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
        "template": None,
        "stats": {
            "skills": 0,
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
    (father / "AGENTS.md").write_text("my instructions\n", encoding="utf-8")
    skill = father / ".agents" / "skills" / "platform" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("my platform skill\n", encoding="utf-8")
    clock.moment = FIXED.replace(minute=10)
    store.edit("father", description="My father")
    store.ensure_father()

    assert (father / "AGENTS.md").read_text(encoding="utf-8") == "my instructions\n"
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


def _make_version_one_father(father: Path) -> None:
    payload = _read_json(father / "bot.json")
    payload["name"] = FATHER_NAME_V1
    payload["description"] = FATHER_DESCRIPTION_V1
    payload["harness"] = {
        "name": "claude",
        "model": "sonnet",
        "reasoning": "high",
        "extra_args": ["--x"],
    }
    payload["created_at"] = "2026-01-02T03:04:05Z"
    payload["updated_at"] = "2026-01-02T03:04:05Z"
    _write_json(father / "bot.json", payload)
    (father / "AGENTS.md").write_text(FATHER_AGENT_MD_V1, encoding="utf-8")
    for name, text in LEGACY_FATHER_SKILLS.items():
        directory = father / ".agents" / "skills" / name
        directory.mkdir()
        (directory / "SKILL.md").write_text(text, encoding="utf-8")


def test_ensure_father_upgrades_the_unchanged_version_1_texts(tmp_path: Path) -> None:
    clock = Clock()
    store = _store(tmp_path, clock)
    store.ensure_father()
    father = _father(tmp_path)
    _make_version_one_father(father)
    clock.moment = FIXED.replace(minute=10)

    store.ensure_father()

    upgraded = _read_json(father / "bot.json")
    assert upgraded["name"] == CHIEF_NAME
    assert upgraded["description"] == CHIEF_DESCRIPTION
    assert upgraded["created_at"] == "2026-01-02T03:04:05Z"
    assert upgraded["updated_at"] == "2026-11-22T05:10:00Z"
    assert upgraded["harness"] == {
        "name": "claude",
        "model": "sonnet",
        "reasoning": "high",
        "extra_args": ["--x"],
    }
    assert (father / "AGENTS.md").read_text(encoding="utf-8") == CHIEF_AGENT_MD
    assert not (father / ".agents" / "skills" / "manage-bots").exists()
    assert not (father / ".agents" / "skills" / "platform").exists()
    assert list((father / ".agents" / "skills").iterdir()) == []


def test_ensure_father_upgrades_each_step_independently(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    father = _father(tmp_path)
    payload = _read_json(father / "bot.json")
    payload["name"] = FATHER_NAME_V1
    payload["description"] = FATHER_DESCRIPTION_V1
    _write_json(father / "bot.json", payload)
    (father / "AGENTS.md").write_text("my own instructions\n", encoding="utf-8")

    store.ensure_father()

    upgraded = _read_json(father / "bot.json")
    assert upgraded["name"] == CHIEF_NAME
    assert upgraded["description"] == CHIEF_DESCRIPTION
    assert (father / "AGENTS.md").read_text(encoding="utf-8") == "my own instructions\n"


def test_ensure_father_keeps_the_changed_version_1_content(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    father = _father(tmp_path)
    payload = _read_json(father / "bot.json")
    payload["name"] = FATHER_NAME_V1
    payload["description"] = "Written by the user."
    _write_json(father / "bot.json", payload)
    (father / "AGENTS.md").write_text(FATHER_AGENT_MD_V1 + "\nextra\n", encoding="utf-8")
    edited = father / ".agents" / "skills" / "platform"
    edited.mkdir()
    (edited / "SKILL.md").write_text(
        LEGACY_FATHER_SKILLS["platform"] + "\nextra\n", encoding="utf-8"
    )
    extended = father / ".agents" / "skills" / "manage-bots"
    extended.mkdir()
    (extended / "SKILL.md").write_text(LEGACY_FATHER_SKILLS["manage-bots"], encoding="utf-8")
    (extended / "notes.txt").write_text("kept\n", encoding="utf-8")

    store.ensure_father()

    kept = _read_json(father / "bot.json")
    assert kept["name"] == FATHER_NAME_V1
    assert kept["description"] == "Written by the user."
    assert (father / "AGENTS.md").read_text(encoding="utf-8").startswith(FATHER_AGENT_MD_V1)
    assert (edited / "SKILL.md").read_text(encoding="utf-8").endswith("\nextra\n")
    assert extended.is_dir()
    assert (extended / "notes.txt").read_text(encoding="utf-8") == "kept\n"


def test_ensure_father_upgrades_the_unchanged_version_2_agent_md_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    store = _store(tmp_path, clock)
    store.ensure_father()
    father = _father(tmp_path)
    (father / "AGENTS.md").write_text(CHIEF_AGENT_MD_V2, encoding="utf-8")
    before = _read_json(father / "bot.json")
    clock.moment = FIXED.replace(minute=10)

    store.ensure_father()

    assert (father / "AGENTS.md").read_bytes() == CHIEF_AGENT_MD.encode("utf-8")
    assert _read_json(father / "bot.json") == before
    assert list((father / ".agents" / "skills").iterdir()) == []
    assert not (tmp_path / "bots" / "audit.log").exists()

    writes: list[Path] = []
    monkeypatch.setattr(
        "vector_trading.services.bots.store.atomic_write",
        lambda path, data: writes.append(path),
    )
    store.ensure_father()
    assert writes == []
    assert (father / "AGENTS.md").read_bytes() == CHIEF_AGENT_MD.encode("utf-8")


@pytest.mark.parametrize(
    "edited",
    [
        CHIEF_AGENT_MD_V2 + "\nextra\n",
        CHIEF_AGENT_MD_V2.replace("\n", "\r\n"),
        CHIEF_AGENT_MD_V2.replace("pbt", "vth"),
        "my own instructions with `pbt runs list`\n",
    ],
)
def test_ensure_father_keeps_an_edited_version_2_agent_md(tmp_path: Path, edited: str) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    father = _father(tmp_path)
    (father / "AGENTS.md").write_bytes(edited.encode("utf-8"))

    store.ensure_father()

    assert (father / "AGENTS.md").read_bytes() == edited.encode("utf-8")


def _run_cli(home: Path, *args: str) -> dict[str, object]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    env["VT_HOME"] = str(home)
    env.pop("VT_BOT_ID", None)
    env.pop("VT_BOT_ORIGIN", None)
    done = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert isinstance(payload, dict)
    return _locate(payload, "data")


def test_cli_upgrades_a_version_2_chief_and_keeps_an_edited_one(tmp_path: Path) -> None:
    upgraded = tmp_path / "upgraded"
    edited = tmp_path / "edited"
    for home in (upgraded, edited):
        _store(home).ensure_father()
    (upgraded / "bots" / "father" / "AGENTS.md").write_text(CHIEF_AGENT_MD_V2, encoding="utf-8")
    own = CHIEF_AGENT_MD_V2 + "- My own rule.\n"
    (edited / "bots" / "father" / "AGENTS.md").write_text(own, encoding="utf-8")

    assert _run_cli(upgraded, "bots", "agent", "show", "father", "--json")["text"] == (
        CHIEF_AGENT_MD
    )
    assert (upgraded / "bots" / "father" / "AGENTS.md").read_text(encoding="utf-8") == (
        CHIEF_AGENT_MD
    )
    assert _run_cli(edited, "bots", "agent", "show", "father", "--json")["text"] == own
    assert (edited / "bots" / "father" / "AGENTS.md").read_text(encoding="utf-8") == own

    platform = _run_cli(upgraded, "bots", "skills", "show", "father", "platform", "--json")
    assert platform["builtin"] is True
    assert "`vth runs list --json`" in str(platform["text"])
    assert "pbt" not in str(platform["text"])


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
    agent = (directory / "AGENTS.md").read_text(encoding="utf-8")
    assert agent == BOT_AGENT_MD.format(
        name="Analyst", description="Reads the runs and writes weekly notes."
    )
    assert (directory / "MEMORY.md").read_text(encoding="utf-8") == MEMORY_INDEX
    assert (directory / ".agents" / "skills").is_dir()
    assert (directory / "files").is_dir()
    assert load_bot(directory).name == "Analyst"


def test_create_uses_the_default_name_and_description_placeholder(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    info = store.create("risk-desk")
    assert info["name"] == "Risk desk"
    assert info["description"] == ""
    agent = (_bot(tmp_path, "risk-desk") / "AGENTS.md").read_text(encoding="utf-8")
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
    with pytest.raises(BotLimit) as error:
        store.create("one-more")
    assert str(error.value) == "at most 100 bots are allowed besides the chief of staff"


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
        "bot 'analyst' was written by a newer Vector Trading Harness (schema vt.bot.v2)"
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
    assert str(disabled_father.value) == "the chief of staff is always enabled"

    father_payload["enabled"] = True
    father_payload["platform_access"] = "none"
    _write_json(_father(tmp_path) / "bot.json", father_payload)
    with pytest.raises(BotInvalid) as access_father:
        store.get("father")
    assert access_father.value.reason == "field"
    assert access_father.value.details["field"] == "platform_access"
    assert str(access_father.value) == ("the chief of staff always has platform access 'read'")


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
        assert str(error.value) == (
            "the chief of staff cannot be given platform access or extra arguments"
        )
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
    assert str(disabled.value) == "the chief of staff cannot be disabled"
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
    assert str(error.value) == "the chief of staff cannot be deleted"
    assert _father(tmp_path).is_dir()


def _write_schedule_files(root: Path, bot_id: str) -> tuple[Path, Path, Path]:
    schedules = schedule_file(root, bot_id)
    runs = runs_file(root, bot_id)
    run_lock = lock_path(root, f"run-{bot_id}")
    for path, text in (
        (schedules, '{"schema": "vt.schedules.v1"}\n'),
        (runs, '{"kind": "run"}\n'),
        (run_lock, ""),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return schedules, runs, run_lock


def test_create_removes_leftover_schedule_files(tmp_path: Path) -> None:
    store = _store(tmp_path)
    leftover = _write_schedule_files(store.root, "analyst")
    assert all(path.exists() for path in leftover)

    store.create("analyst")

    assert not any(path.exists() for path in leftover)


def test_delete_moves_the_schedule_files_into_the_trash(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create("analyst")
    schedules, runs, run_lock = _write_schedule_files(store.root, "analyst")

    store.delete("analyst")

    trash = tmp_path / "bots" / ".trash" / "analyst.20261122T050000Z"
    assert (trash / ".vt" / "schedules.json").read_text(encoding="utf-8") == (
        '{"schema": "vt.schedules.v1"}\n'
    )
    assert (trash / ".vt" / "schedule-runs.jsonl").read_text(encoding="utf-8") == (
        '{"kind": "run"}\n'
    )
    assert not schedules.exists()
    assert not runs.exists()
    assert not run_lock.exists()


def test_purge_removes_the_schedule_files(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create("analyst")
    leftovers = _write_schedule_files(store.root, "analyst")

    store.delete("analyst", purge=True)

    assert not any(path.exists() for path in leftovers)
    assert not (tmp_path / "bots" / ".trash").exists()


def test_delete_refuses_while_the_run_lock_is_held(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create("analyst")
    lock = FileLock(lock_path(store.root, "run-analyst"))
    assert lock.try_acquire()
    try:
        with pytest.raises(ScheduleBusy) as caught:
            store.delete("analyst")
    finally:
        lock.release()

    assert caught.value.reason == "overlap"
    assert str(caught.value) == (
        "bot 'analyst' is running a scheduled turn; try again when it ends"
    )
    assert _bot(tmp_path).is_dir()


def test_stats_counts_skills_memory_and_files_and_reports_over_limit(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ensure_father()
    store.create("analyst")
    directory = _bot(tmp_path)
    (directory / ".agents" / "skills" / "weekly").mkdir()
    (directory / ".agents" / "skills" / "weekly" / "SKILL.md").write_text(
        "skill\n", encoding="utf-8"
    )
    (directory / ".agents" / "skills" / "empty").mkdir()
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
    agent_before = (_bot(tmp_path) / "AGENTS.md").read_text(encoding="utf-8")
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


def test_the_avatar_of_the_list_says_what_the_picture_is_and_never_holds_it(tmp_path: Path) -> None:
    """Spec 31 section 7.1: an agent with neither, with a mark, and with a picture."""
    from vector_trading.services.bots.avatar import default_style, set_mark, set_picture

    store = BotStore(tmp_path, lambda: datetime(2026, 12, 26, tzinfo=UTC))
    store.create("scout", name="Scout")
    plain = {"style": default_style("scout"), "tint": None, "custom": None, "picture": None}
    assert store.avatar("scout") == plain

    set_mark(store.root, "scout", style=3, tint=2)
    assert store.avatar("scout") == {"style": 3, "tint": 2, "custom": None, "picture": None}

    raw = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    set_picture(store.root, "scout", raw)
    digest = hashlib.sha256(raw).hexdigest()
    assert store.avatar("scout") == {
        "style": 3,
        "tint": 2,
        "custom": None,
        "picture": {"mime": "image/png", "bytes": len(raw), "sha256": digest},
    }
