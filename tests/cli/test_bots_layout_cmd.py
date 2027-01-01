"""A home of layout 1 is migrated by the first bots command and by a chat turn (Spec 39 section 3)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_chat_bots import _make_fake_claude
from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.services.bots.defaults import (
    CHIEF_AGENT_MD,
    DEFAULT_SOUL_MD,
    FATHER_AGENT_MD_V1,
)
from vector_trading.services.bots.instructions import LEGACY_MARKERS, MARKER, TAIL_MARKER
from vector_trading.services.bots.model import Bot, HarnessSettings, dump_bot

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

OLD_AGENT = "# Analyst\n\nYou read the runs and say what changed.\n"
OLD_INDEX = "# Memory\n- 2026-11-01: sharpe above 1 is good enough here\n"
SKILL = "---\nname: {name}\ndescription: Does {name}.\n---\n\n# {name}\n"


@pytest.fixture
def pbt(home: Path) -> Callable[..., Out]:
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        argv = list(args)
        if "--" in argv:
            idx = argv.index("--")
            argv = [*argv[:idx], "--home", str(home), *argv[idx:]]
        else:
            argv = [*argv, "--home", str(home)]
        result = runner.invoke(app, argv, input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


def _bot_json(bot_id: str, kind: str, harness: HarnessSettings) -> bytes:
    now = datetime(2026, 11, 1, 9, 0, 0, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return dump_bot(
        Bot(
            id=bot_id,
            name="Chief of staff" if kind == "father" else bot_id.title(),
            description="Reads runs." if kind == "bot" else "",
            kind=kind,  # type: ignore[arg-type]
            enabled=True,
            harness=harness,
            platform_access="read",
            created_at=now,
            updated_at=now,
        )
    )


def _write_v1_home(root: Path) -> None:
    """Write ``<root>/bots`` the way layout 1 did: AGENT.md, skills/, memory/MEMORY.md."""
    bots = root / "bots"
    father = bots / "father"
    analyst = bots / "analyst"
    for directory, text in ((father, FATHER_AGENT_MD_V1), (analyst, OLD_AGENT)):
        (directory / "memory").mkdir(parents=True)
        (directory / "skills").mkdir()
        (directory / "files").mkdir()
        (directory / "AGENT.md").write_text(text, encoding="utf-8")
        (directory / "memory" / "MEMORY.md").write_text(OLD_INDEX, encoding="utf-8")
    (father / "bot.json").write_bytes(_bot_json("father", "father", HarnessSettings()))
    (analyst / "bot.json").write_bytes(
        _bot_json("analyst", "bot", HarnessSettings(name="claude", model="sonnet"))
    )
    for name in ("weekly-report", "alpha"):
        (analyst / "skills" / name).mkdir()
        (analyst / "skills" / name / "SKILL.md").write_text(
            SKILL.format(name=name), encoding="utf-8"
        )
    (analyst / "memory" / "topic.md").write_text("a note\n", encoding="utf-8")
    (analyst / "files" / "data.txt").write_text("keep\n", encoding="utf-8")
    (analyst / "CLAUDE.md").write_text(f"{LEGACY_MARKERS[0]}\n# old generated\n", encoding="utf-8")


@pytest.fixture
def v1_home(home: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The test home with a copy of a layout 1 home in it."""
    source = tmp_path_factory.mktemp("v1-source")
    _write_v1_home(source)
    shutil.copytree(source / "bots", home / "bots")
    return home


def _audit(home: Path) -> list[dict[str, str]]:
    path = home / "bots" / "audit.log"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_bots_list_migrates_a_v1_home(pbt: Callable[..., Out], v1_home: Path) -> None:
    bots = v1_home / "bots"
    assert not (bots / ".layout").exists()

    out = pbt("bots", "list", "--json")
    assert out.code == 0, out.stderr
    items = {item["id"]: item for item in out.json()["data"]["items"]}
    assert list(items) == ["father", "analyst"]
    assert items["analyst"]["stats"]["skills"] == 2
    assert items["analyst"]["stats"]["memory_files"] == 2
    assert items["analyst"]["template"] is None

    assert (bots / ".layout").read_bytes() == b"2\n"
    analyst = bots / "analyst"
    assert (analyst / "AGENTS.md").read_text(encoding="utf-8") == OLD_AGENT
    assert (analyst / "SOUL.md").read_text(encoding="utf-8") == DEFAULT_SOUL_MD
    assert (analyst / "MEMORY.md").read_text(encoding="utf-8") == OLD_INDEX
    assert not (analyst / "memory" / "MEMORY.md").exists()
    assert (analyst / "memory" / "topic.md").read_text(encoding="utf-8") == "a note\n"
    assert (analyst / ".agents" / "skills" / "alpha" / "SKILL.md").is_file()
    assert (analyst / ".agents" / "skills" / "weekly-report" / "SKILL.md").is_file()
    assert not (analyst / "skills").exists()
    assert not (analyst / "AGENT.md").exists()
    assert (analyst / ".vt" / "migrated-v1" / "AGENT.md").read_text(encoding="utf-8") == OLD_AGENT
    assert (analyst / "files" / "data.txt").read_text(encoding="utf-8") == "keep\n"
    # the legacy-marker CLAUDE.md waits for the next turn
    assert (analyst / "CLAUDE.md").read_text(encoding="utf-8").startswith(LEGACY_MARKERS[0])

    # the chief's unchanged legacy text is upgraded in the same command
    father = bots / "father"
    assert (father / "AGENTS.md").read_text(encoding="utf-8") == CHIEF_AGENT_MD

    lines = [line for line in _audit(v1_home) if line["command"].startswith("bot.migrate")]
    assert sorted(line["target"] for line in lines) == ["analyst", "father"]
    assert all(line["actor"] == "user" and line["ok"] for line in lines)

    again = pbt("bots", "list", "--json")
    assert again.code == 0
    assert [line for line in _audit(v1_home) if line["command"].startswith("bot.migrate")] == lines


def test_bots_agent_show_returns_the_old_agent_md_text(
    pbt: Callable[..., Out], v1_home: Path
) -> None:
    out = pbt("bots", "agent", "show", "analyst", "--json")
    assert out.code == 0, out.stderr
    data = out.json()["data"]
    assert data["text"] == OLD_AGENT
    assert data["file"] == "AGENTS.md"
    assert data["bytes"] == len(OLD_AGENT.encode())

    father = pbt("bots", "agent", "show", "father", "--json")
    assert father.json()["data"]["text"] == CHIEF_AGENT_MD


def test_the_bots_commands_read_the_migrated_files(pbt: Callable[..., Out], v1_home: Path) -> None:
    skills = pbt("bots", "skills", "list", "analyst", "--json")
    assert skills.code == 0, skills.stderr
    names = [i["name"] for i in skills.json()["data"]["items"] if not i["builtin"]]
    assert names == ["alpha", "weekly-report"]

    memory = pbt("bots", "memory", "list", "analyst", "--json")
    assert [item["file"] for item in memory.json()["data"]["items"]] == ["MEMORY.md", "topic.md"]
    shown = pbt("bots", "memory", "show", "analyst", "--json")
    assert shown.json()["data"]["file"] == "MEMORY.md"
    assert shown.json()["data"]["text"] == OLD_INDEX

    appended = pbt("bots", "memory", "append", "analyst", "--json", "--", "a new fact")
    assert appended.code == 0, appended.stderr
    assert (
        (v1_home / "bots" / "analyst" / "MEMORY.md")
        .read_text(encoding="utf-8")
        .endswith("a new fact\n")
    )


def test_bots_agent_set_keeps_the_generated_tail(pbt: Callable[..., Out], v1_home: Path) -> None:
    agents = v1_home / "bots" / "analyst" / "AGENTS.md"
    assert pbt("bots", "agent", "show", "analyst").code == 0
    agents.write_text(f"{OLD_AGENT}{TAIL_MARKER}\n# Platform\nstale\n", encoding="utf-8")

    out = pbt("bots", "agent", "set", "analyst", "-", "--json", input="# New text\n")
    assert out.code == 0, out.stderr
    assert out.json()["data"]["file"] == "AGENTS.md"
    assert agents.read_text(encoding="utf-8") == f"# New text\n{TAIL_MARKER}\n# Platform\nstale\n"

    bad = pbt("bots", "agent", "set", "analyst", "-", "--json", input=f"x\n{TAIL_MARKER}\n")
    assert bad.code != 0
    assert bad.json()["error"]["code"] == "BOT_INVALID"
    assert agents.read_text(encoding="utf-8").startswith("# New text\n")


def test_chat_send_to_a_v1_bot_writes_the_copy_with_the_user_text_the_soul_and_the_index(
    pbt: Callable[..., Out], v1_home: Path
) -> None:
    record_file = v1_home / "claude_record.json"
    fake = _make_fake_claude(v1_home, record_file)
    seed_harness(v1_home, "claude", fake, model="haiku", enabled=True, extra_args=[])
    analyst = v1_home / "bots" / "analyst"

    out = pbt("chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", "hello")
    assert out.code == 0, out.stderr
    assert out.json()["data"]["message"]["content"] == "hello"

    record = json.loads(record_file.read_text(encoding="utf-8"))
    seen = record["claude_md_text"]
    assert seen.startswith(MARKER + "\n" + OLD_AGENT + TAIL_MARKER + "\n# Platform\n")
    assert f"## Soul\n{DEFAULT_SOUL_MD.rstrip()}" in seen
    assert f"## Memory\n{OLD_INDEX.rstrip()}" in seen
    assert "- alpha: Does alpha. (.agents/skills/alpha/SKILL.md)" in seen
    assert "- weekly-report: Does weekly-report. (.agents/skills/weekly-report/SKILL.md)" in seen

    agents = (analyst / "AGENTS.md").read_text(encoding="utf-8")
    assert agents.startswith(OLD_AGENT + TAIL_MARKER + "\n")
    assert (analyst / "CLAUDE.md").read_text(encoding="utf-8") == f"{MARKER}\n{agents}"
    assert not (analyst / "AGENT.md").exists()
    assert (analyst / ".vt" / "migrated-v1" / "AGENT.md").read_text(encoding="utf-8") == OLD_AGENT
    assert (v1_home / "bots" / ".layout").read_bytes() == b"2\n"


def test_a_chat_turn_migrates_even_when_no_bots_command_ran_first(
    pbt: Callable[..., Out], v1_home: Path
) -> None:
    record_file = v1_home / "claude_record.json"
    fake = _make_fake_claude(v1_home, record_file)
    seed_harness(v1_home, "claude", fake, model="haiku", enabled=True, extra_args=[])
    # `chat send --bot` reads the bot through the store, which bootstraps the home first
    out = pbt("chat", "send", "--ndjson", "--new", "--bot", "analyst", "--", "new", "hi")
    assert out.code == 0, out.stderr
    assert (v1_home / "bots" / "analyst" / "AGENTS.md").is_file()
    assert (v1_home / "bots" / "analyst" / ".agents" / "skills" / "alpha").is_dir()


def test_a_hand_written_claude_md_keeps_the_notice_after_the_migration(
    pbt: Callable[..., Out], v1_home: Path
) -> None:
    record_file = v1_home / "claude_record.json"
    fake = _make_fake_claude(v1_home, record_file)
    seed_harness(v1_home, "claude", fake, model="haiku", enabled=True, extra_args=[])
    hand = "# Hand written for claude\r\nDo not overwrite.\r\n"
    (v1_home / "bots" / "analyst" / "CLAUDE.md").write_bytes(hand.encode())

    out = pbt("chat", "send", "--ndjson", "--new", "--bot", "analyst", "--", "new", "hi")
    assert out.code == 0, out.stderr
    notices = [e for e in out.lines() if e.get("event") == "notice"]
    assert [n["message"] for n in notices] == [
        "CLAUDE.md in bot 'analyst' was written by hand; AGENTS.md is not used for this message"
    ]
    assert (v1_home / "bots" / "analyst" / "CLAUDE.md").read_bytes() == hand.encode()
    assert (
        (v1_home / "bots" / "analyst" / "AGENTS.md")
        .read_text(encoding="utf-8")
        .startswith(OLD_AGENT + TAIL_MARKER)
    )


def test_a_v1_home_with_conflicts_still_runs_and_reports_nothing_on_stdout(
    pbt: Callable[..., Out], v1_home: Path
) -> None:
    analyst = v1_home / "bots" / "analyst"
    (analyst / "AGENTS.md").write_text("# written by hand for codex\n", encoding="utf-8")
    (analyst / "MEMORY.md").write_text("# Memory\n- 2026-12-01: newer\n", encoding="utf-8")

    out = pbt("bots", "list", "--json")
    assert out.code == 0, out.stderr
    assert out.stderr == ""
    assert out.json()["ok"] is True
    assert (analyst / "AGENTS.md").read_text(encoding="utf-8") == "# written by hand for codex\n"
    assert (analyst / "memory" / "memory-index-v1.md").read_text(encoding="utf-8") == OLD_INDEX
    assert (v1_home / "bots" / ".layout").read_bytes() == b"2\n"
    shown = pbt("bots", "agent", "show", "analyst", "--json")
    assert shown.json()["data"]["text"] == "# written by hand for codex\n"
