"""``chat send --schedule`` and the session ``schedule_id`` column (Spec 32 sections 9.1 to 9.3).

A fake ``claude`` harness records ``VT_BOT_ORIGIN``, the prompt and its argv. The tests cover a new
scheduled session, the refusal of an existing one, the generated title in the trigger's time zone,
the option refusals, the origin of a gateway call and of an inherited environment, and the migration of
an old database.
"""

from __future__ import annotations

import json
import sqlite3
import stat
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness
from vector_trading.cli import runner
from vector_trading.cli.main import app, root_command
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput, local_text
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.settings import load_settings

HANOI = "Asia/Ho_Chi_Minh"


def _stamp(moment: datetime | None = None) -> str:
    return (moment or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_fake_claude(directory: Path, record_file: Path) -> Path:
    """A ``claude`` that records argv, prompt and environment, then answers with one result."""
    script = directory / "fake_claude.py"
    code = f"""#!{sys.executable}
import json
import os
import pathlib
import sys

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake-claude)")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    index = args.index("-p")
    if index + 1 < len(args):
        prompt = args[index + 1]

record = {{
    "argv": sys.argv,
    "prompt": prompt,
    "env": {{
        "VT_BOT_ID": os.environ.get("VT_BOT_ID"),
        "VT_BOT_DIR": os.environ.get("VT_BOT_DIR"),
        "VT_BOT_ORIGIN": os.environ.get("VT_BOT_ORIGIN"),
    }},
}}
pathlib.Path({json.dumps(str(record_file))}).write_text(json.dumps(record), encoding="utf-8")

print(json.dumps({{"type": "system", "subtype": "init", "session_id": "conv-1"}}), flush=True)
print(
    json.dumps(
        {{
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": prompt,
            "session_id": "conv-1",
        }}
    ),
    flush=True,
)
"""
    script.write_text(code, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


@pytest.fixture
def pbt(home: Path) -> Callable[..., Out]:
    cli = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        argv = list(args)
        if "--" in argv:
            index = argv.index("--")
            argv = [*argv[:index], "--home", str(home), *argv[index:]]
        else:
            argv = [*argv, "--home", str(home)]
        result = cli.invoke(app, argv, input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


@pytest.fixture
def setup(home: Path) -> tuple[Path, Path]:
    """A home with the ``analyst`` bot, a fake ``claude`` and two schedules."""
    record_file = home / "claude_record.json"
    fake = _make_fake_claude(home, record_file)
    seed_harness(home, "claude", fake, model="sonnet", enabled=True)
    bot_store = BotStore(home, lambda: datetime.now(UTC), departments=None)
    bot_store.ensure_father()
    bot_store.create(
        "analyst",
        name="Analyst",
        description="Reads runs.",
        harness="claude",
        model="sonnet",
        reasoning="low",
    )
    store = ScheduleStore(home, lambda: datetime.now(UTC))
    store.add(
        "analyst",
        "daily",
        prompt="Write the report.",
        name="Morning report",
        trigger=TriggerInput(cron="0 9 * * 1-5", tz=HANOI),
        harness="claude",
        model="sonnet",
        reasoning="low",
    )
    store.add(
        "analyst",
        "other",
        prompt="Write the other report.",
        name="Other report",
        trigger=TriggerInput(every="30m"),
        harness="claude",
    )
    return record_file, home


def _record(record_file: Path) -> dict[str, Any]:
    return dict(json.loads(record_file.read_text(encoding="utf-8")))


def _start_session(events: list[dict[str, Any]]) -> dict[str, Any]:
    for event in events:
        if isinstance(event.get("session"), dict):
            return event
    raise AssertionError("the start event with a session is missing")


def _title(prefix: str) -> set[str]:
    """The two titles a run can produce when the minute changes between two readings."""
    before = local_text(_stamp(), HANOI)
    after = local_text(_stamp(), HANOI)
    return {f"{prefix} · {before}", f"{prefix} · {after}"}


def test_new_scheduled_session_title_and_schedule_id(
    setup: tuple[Path, Path], pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    record_file, _home = setup
    monkeypatch.delenv("VT_BOT_ORIGIN", raising=False)
    before = _title("Morning report")

    res = pbt(
        "chat",
        "send",
        "--ndjson",
        "--schedule",
        "daily",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Write the report.",
    )

    assert res.code == 0, res.stderr
    events = res.lines()
    start = _start_session(events)
    assert start["session"]["schedule_id"] == "daily"
    assert start["session"]["bot_id"] == "analyst"
    assert start["session"]["title"] in before | _title("Morning report")
    assert " · " in start["session"]["title"]
    result = next(event for event in events if event.get("event") == "result")
    assert result["ok"] is True
    assert result["data"]["session"]["schedule_id"] == "daily"
    assert result["data"]["session"]["title"] == start["session"]["title"]
    record = _record(record_file)
    assert record["prompt"] == "Write the report."
    assert record["env"]["VT_BOT_ID"] == "analyst"
    assert record["env"]["VT_BOT_ORIGIN"] == "local"


def test_interval_title_uses_the_default_timezone(
    setup: tuple[Path, Path], pbt: Callable[..., Out]
) -> None:
    _record_file, home = setup
    ScheduleStore(home, lambda: datetime.now(UTC)).set_settings(default_timezone=HANOI)
    before = _title("Other report")

    res = pbt(
        "chat",
        "send",
        "--ndjson",
        "--schedule",
        "other",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Write the other report.",
    )

    assert res.code == 0, res.stderr
    title = _start_session(res.lines())["session"]["title"]
    assert title in before | _title("Other report")


def test_repeat_title_uses_the_zone_of_the_trigger(
    setup: tuple[Path, Path], pbt: Callable[..., Out]
) -> None:
    _record_file, home = setup
    store = ScheduleStore(home, lambda: datetime.now(UTC))
    store.add(
        "analyst",
        "weekly",
        prompt="Write the weekly report.",
        name="Weekly report",
        trigger=TriggerInput(repeat="daily", time="09:00", tz=HANOI),
        harness="claude",
    )
    assert store.settings()["default_timezone"] == "UTC"
    before = _title("Weekly report")

    res = pbt(
        "chat",
        "send",
        "--ndjson",
        "--schedule",
        "weekly",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Write the weekly report.",
    )

    assert res.code == 0, res.stderr
    title = _start_session(res.lines())["session"]["title"]
    assert title in before | _title("Weekly report")


@pytest.mark.parametrize(
    ("schedule_id", "options"),
    [
        ("daily", []),
        ("daily", ["--bot", "analyst"]),
        ("other", []),
    ],
)
def test_an_existing_session_is_refused(
    setup: tuple[Path, Path],
    pbt: Callable[..., Out],
    home: Path,
    schedule_id: str,
    options: list[str],
) -> None:
    record_file, _home = setup
    first = pbt(
        "chat",
        "send",
        "--ndjson",
        "--schedule",
        "daily",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Write the report.",
    )
    assert first.code == 0, first.stderr
    session_id = _start_session(first.lines())["session"]["id"]
    record_file.unlink()
    chat = ChatStore(home / "chat" / "chat.sqlite3")
    before = len(chat.get_messages(session_id))

    again = pbt(
        "chat",
        "send",
        "--json",
        "--schedule",
        schedule_id,
        *options,
        "--",
        session_id,
        "-",
        input="Write the report again.",
    )

    assert again.code == 1
    error = again.json()["error"]
    assert error["code"] == "SCHEDULE_INVALID"
    assert error["details"]["reason"] == "options"
    assert error["message"] == "--schedule needs --new and --bot"
    assert len(chat.get_messages(session_id)) == before
    assert not record_file.exists(), "no harness turn may start"


def test_a_continued_scheduled_session_takes_a_plain_send(
    setup: tuple[Path, Path], pbt: Callable[..., Out]
) -> None:
    _record_file, _home = setup
    first = pbt(
        "chat",
        "send",
        "--ndjson",
        "--schedule",
        "daily",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Write the report.",
    )
    assert first.code == 0, first.stderr
    session_id = _start_session(first.lines())["session"]["id"]

    reply = pbt("chat", "send", "--json", "--", session_id, "-", input="Thank you.")

    assert reply.code == 0, reply.stderr
    session = reply.json()["data"]["session"]
    assert session["id"] == session_id
    assert session["schedule_id"] == "daily"


def test_schedule_option_refusals(
    setup: tuple[Path, Path], pbt: Callable[..., Out], home: Path
) -> None:
    _record_file, _home = setup

    no_bot = pbt(
        "chat",
        "send",
        "--json",
        "--schedule",
        "daily",
        "--new",
        "--",
        "new",
        "-",
        input="Prompt.",
    )
    assert no_bot.code == 1
    assert no_bot.json()["error"]["code"] == "SCHEDULE_INVALID"
    assert no_bot.json()["error"]["details"]["reason"] == "options"
    assert no_bot.json()["error"]["message"] == "--schedule needs --new and --bot"

    missing = pbt(
        "chat",
        "send",
        "--json",
        "--schedule",
        "missing",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Prompt.",
    )
    assert missing.code == 1
    assert missing.json()["error"]["code"] == "SCHEDULE_NOT_FOUND"

    plain = ChatStore(home / "chat" / "chat.sqlite3").create_session(
        "claude", "sonnet", title="Plain chat"
    )
    no_bot_session = pbt(
        "chat",
        "send",
        "--json",
        "--schedule",
        "daily",
        "--",
        plain.id,
        "-",
        input="Prompt.",
    )
    assert no_bot_session.code == 1
    assert no_bot_session.json()["error"]["code"] == "SCHEDULE_INVALID"
    assert no_bot_session.json()["error"]["details"]["reason"] == "options"


def test_gateway_origin_reaches_the_harness(
    setup: tuple[Path, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_file, _home = setup
    monkeypatch.setenv("VT_BOT_ORIGIN", "local")
    cfg = load_settings({"VT_HOME": str(home)}).ensure()
    shared = runner.Shared(cfg, None, None, extra={"origin": "remote"})

    envelope = runner.run_in_process(
        root_command(),
        [
            "chat",
            "send",
            "--json",
            "--schedule",
            "daily",
            "--new",
            "--bot",
            "analyst",
            "--",
            "new",
            "-",
        ],
        shared=shared,
        stdin="Write the report.",
    )

    assert envelope["ok"] is True, envelope
    assert envelope["data"]["session"]["schedule_id"] == "daily"
    assert _record(record_file)["env"]["VT_BOT_ORIGIN"] == "remote"


def test_inherited_origin_reaches_the_harness(
    setup: tuple[Path, Path], pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    record_file, _home = setup
    monkeypatch.setenv("VT_BOT_ORIGIN", "schedule")

    res = pbt(
        "chat",
        "send",
        "--json",
        "--schedule",
        "daily",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "-",
        input="Write the report.",
    )

    assert res.code == 0, res.stderr
    assert _record(record_file)["env"]["VT_BOT_ORIGIN"] == "schedule"


def test_schedule_id_column_and_migration(tmp_path: Path) -> None:
    db_path = tmp_path / "chat" / "chat.sqlite3"
    db_path.parent.mkdir(parents=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                harness TEXT NOT NULL,
                model TEXT NOT NULL,
                conversation_id TEXT,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                reasoning TEXT
            );
            """
        )
        conn.execute(
            """
            INSERT INTO sessions
                (id, harness, model, conversation_id, title, created_at, updated_at, reasoning)
            VALUES ('s_legacy000001', 'claude', 'sonnet', 'c-1', 'Legacy chat',
                    '2026-11-22T05:00:00Z', '2026-11-22T05:00:00Z', 'low');
            """
        )

    store = ChatStore(db_path)
    with sqlite3.connect(str(db_path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions);").fetchall()}
    assert "schedule_id" in columns

    legacy = store.get_session("s_legacy000001")
    assert legacy is not None
    assert legacy.schedule_id is None
    assert list(legacy.to_dict().keys())[-1] == "schedule_id"
    assert legacy.to_dict()["schedule_id"] is None

    session = store.create_session(
        "claude", "sonnet", title="Scheduled", bot_id="analyst", schedule_id="daily"
    )
    assert session.schedule_id == "daily"
    loaded = store.get_session(session.id)
    assert loaded is not None
    assert loaded.schedule_id == "daily"
    assert list(loaded.to_dict().keys())[-1] == "schedule_id"
    assert [item.schedule_id for item in store.list_sessions() if item.id == session.id] == [
        "daily"
    ]
