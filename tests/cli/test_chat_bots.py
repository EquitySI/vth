"""Tests for chatting with a bot: store migration, ``--bot``, cwd/env, instructions, privacy and origin (Spec 31 §6, §13.1)."""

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
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots.instructions import MARKER, TAIL_MARKER
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.settings import load_settings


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


def _fixed_clock() -> datetime:
    return datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)


def _make_fake_claude(directory: Path, record_file: Path) -> Path:
    """Write a fake ``claude`` executable that records argv, cwd, env, and CLAUDE.md, and echoes prompt."""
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
    idx = args.index("-p")
    if idx + 1 < len(args):
        prompt = args[idx + 1]

cwd = pathlib.Path(os.getcwd())
claude_md = cwd / "CLAUDE.md"
record = {{
    "argv": sys.argv,
    "prompt": prompt,
    "cwd": str(cwd.resolve()),
    "env": {{
        "VT_HOME": os.environ.get("VT_HOME"),
        "VT_BOT_ID": os.environ.get("VT_BOT_ID"),
        "VT_BOT_DIR": os.environ.get("VT_BOT_DIR"),
        "VT_BOT_ORIGIN": os.environ.get("VT_BOT_ORIGIN"),
    }},
    "claude_md_exists": claude_md.is_file(),
    "claude_md_text": claude_md.read_text(encoding="utf-8") if claude_md.is_file() else None,
}}
pathlib.Path({json.dumps(str(record_file))}).write_text(json.dumps(record), encoding="utf-8")

print(json.dumps({{"type": "system", "subtype": "init", "session_id": "conv-claude-1"}}), flush=True)
print(
    json.dumps(
        {{
            "type": "stream_event",
            "event": {{
                "type": "content_block_delta",
                "delta": {{"type": "text_delta", "text": prompt}},
            }},
        }}
    ),
    flush=True,
)
print(
    json.dumps(
        {{
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": prompt,
            "session_id": "conv-claude-1",
        }}
    ),
    flush=True,
)
"""
    script.write_text(code, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _setup_bot_env(
    pbt: Callable[..., Out], home: Path
) -> tuple[BotStore, Path, Callable[[], dict[str, Any]]]:
    record_file = home / "claude_record.json"
    fake_claude = _make_fake_claude(home, record_file)
    seed_harness(
        home, "claude", fake_claude, model="haiku", enabled=True, extra_args=["--harness-flag"]
    )
    bot_store = BotStore(home, _fixed_clock, departments=None)
    bot_store.ensure_father()
    bot_store.create(
        "analyst",
        name="Analyst",
        description="Reads runs.",
        harness="claude",
        model="sonnet",
        reasoning="high",
        extra_args=["--bot-flag"],
    )

    def read_record() -> dict[str, Any]:
        return dict(json.loads(record_file.read_text(encoding="utf-8")))

    return bot_store, record_file, read_record


def test_chat_sqlite_migration_adds_bot_id_column_and_index(tmp_path: Path) -> None:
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
            INSERT INTO sessions (id, harness, model, conversation_id, title, created_at, updated_at, reasoning)
            VALUES ('s_legacy000001', 'claude', 'sonnet', 'c-1', 'Legacy chat', '2026-11-22T05:00:00Z', '2026-11-22T05:00:00Z', 'low');
            """
        )

    store = ChatStore(db_path)
    with sqlite3.connect(str(db_path)) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions);").fetchall()}
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(sessions);").fetchall()}
    assert "bot_id" in cols
    assert "idx_sessions_bot" in indexes

    legacy = store.get_session("s_legacy000001")
    assert legacy is not None
    assert legacy.bot_id is None
    assert list(legacy.to_dict().keys())[-1] == "schedule_id"
    assert legacy.to_dict()["schedule_id"] is None
    assert legacy.to_dict()["bot_id"] is None

    bot_sess = store.create_session("claude", "sonnet", title="Bot chat", bot_id="analyst")
    assert bot_sess.bot_id == "analyst"
    assert list(bot_sess.to_dict().keys())[-1] == "schedule_id"
    assert bot_sess.to_dict()["bot_id"] == "analyst"

    assert [s.id for s in store.list_sessions(bot_id="analyst")] == [bot_sess.id]
    assert {s.id for s in store.list_sessions()} == {"s_legacy000001", bot_sess.id}


def test_chat_send_bot_new_and_existing_session_and_instruction_file(
    pbt: Callable[..., Out], home: Path
) -> None:
    bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    bot_dir = home / "bots" / "analyst"

    # 1. New session with --bot analyst (uses bot's harness, model, reasoning, extra_args)
    res_new = pbt("chat", "send", "--ndjson", "--new", "--bot", "analyst", "--", "new", "hello")
    assert res_new.code == 0, res_new.stderr
    events = res_new.lines()
    start_ev = next(e for e in events if e.get("event") == "start" and "session" in e)
    assert start_ev["session"]["bot_id"] == "analyst"
    assert start_ev["session"]["harness"] == "claude"
    assert start_ev["session"]["model"] == "sonnet"
    assert start_ev["session"]["reasoning"] == "high"
    session_id = start_ev["session"]["id"]

    res_ev = next(e for e in events if e.get("event") == "result")
    assert res_ev["ok"] is True
    assert res_ev["data"]["session"]["bot_id"] == "analyst"
    assert res_ev["data"]["message"]["content"] == "hello"

    rec = read_record()
    assert rec["cwd"] == str(bot_dir.resolve())
    assert rec["env"] == {
        "VT_HOME": str(home.resolve()),
        "VT_BOT_ID": "analyst",
        "VT_BOT_DIR": str(bot_dir.resolve()),
        "VT_BOT_ORIGIN": "local",
    }
    assert rec["claude_md_exists"] is True
    assert rec["claude_md_text"].startswith(MARKER + "\n# Analyst\n")
    assert f"\n{TAIL_MARKER}\n# Platform\nYou are the bot `analyst`" in rec["claude_md_text"]
    assert "\n## Soul\n" in rec["claude_md_text"]
    assert "\n## Memory\n# Memory" in rec["claude_md_text"]
    assert "--harness-flag" in rec["argv"]
    assert "--bot-flag" in rec["argv"]
    assert rec["argv"].index("--harness-flag") < rec["argv"].index("--bot-flag")

    # 2. Existing session without --bot keeps bot_id, cwd, env, and re-materializes instructions
    (bot_dir / "AGENTS.md").write_text(
        "# Analyst\n\nUpdated agent instructions.\n", encoding="utf-8"
    )
    res_cont = pbt("chat", "send", "--json", "--", session_id, "second turn")
    assert res_cont.code == 0, res_cont.stderr
    cont_data = res_cont.json()["data"]
    assert cont_data["session"]["id"] == session_id
    assert cont_data["session"]["bot_id"] == "analyst"
    assert cont_data["message"]["content"] == "second turn"

    rec2 = read_record()
    assert rec2["cwd"] == str(bot_dir.resolve())
    assert rec2["env"]["VT_BOT_ID"] == "analyst"
    assert "Updated agent instructions." in rec2["claude_md_text"]

    # 3. Hand-written CLAUDE.md without MARKER is preserved and emits notice
    hand_text = "# Custom hand-written file\nDo not overwrite.\n"
    (bot_dir / "CLAUDE.md").write_text(hand_text, encoding="utf-8")
    res_notice = pbt("chat", "send", "--ndjson", "--", session_id, "third turn")
    assert res_notice.code == 0, res_notice.stderr
    notice_events = [e for e in res_notice.lines() if e.get("event") == "notice"]
    assert len(notice_events) == 1
    assert (
        notice_events[0]["message"]
        == "CLAUDE.md in bot 'analyst' was written by hand; AGENTS.md is not used for this message"
    )
    assert (bot_dir / "CLAUDE.md").read_text(encoding="utf-8") == hand_text

    # Text mode sends the notice to stderr
    res_text_notice = pbt("chat", "send", "--", session_id, "fourth turn")
    assert res_text_notice.code == 0
    assert (
        "CLAUDE.md in bot 'analyst' was written by hand; AGENTS.md is not used for this message"
        in res_text_notice.stderr
    )

    # 4. Plain chat without --bot leaves cwd and env untouched
    res_plain = pbt("chat", "send", "--json", "--new", "--harness", "claude", "--", "new", "plain")
    assert res_plain.code == 0, res_plain.stderr
    assert res_plain.json()["data"]["session"]["bot_id"] is None
    rec_plain = read_record()
    assert rec_plain["cwd"] == str(Path.cwd().resolve())
    assert rec_plain["env"]["VT_BOT_ID"] is None
    assert rec_plain["env"]["VT_BOT_DIR"] is None
    assert rec_plain["env"]["VT_BOT_ORIGIN"] is None
    assert "--bot-flag" not in rec_plain["argv"]

    # 5. Search hits include bot_id
    search_res = pbt("chat", "search", "second turn", "--json")
    assert search_res.code == 0
    hits = search_res.json()["data"]["items"]
    assert any(h["session_id"] == session_id and h["bot_id"] == "analyst" for h in hits)
    _ = bot_store


@pytest.mark.parametrize(
    "prompt",
    [
        "hello",
        "--new",
        "- item",
        "  spaced  ",
        "first line\nsecond line",
    ],
    ids=["hello", "flag_new", "dash_item", "spaced", "newline"],
)
def test_prompt_text_stays_byte_identical_for_new_and_existing_sessions(
    pbt: Callable[..., Out], home: Path, prompt: str
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    # A prompt starting with "-" reaches the harness after one newline (#459); stored as typed.
    word = "\n" + prompt if prompt.startswith("-") else prompt

    # New session via ['chat', 'send', '--json', '--new', '--bot', 'analyst', '--', 'new', prompt]
    res_new = pbt("chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", prompt)
    assert res_new.code == 0, res_new.stderr
    data_new = res_new.json()["data"]
    sess_id = data_new["session"]["id"]

    rec_new = read_record()
    assert rec_new["prompt"] == word
    p_idx = rec_new["argv"].index("-p")
    assert rec_new["argv"][p_idx + 1] == word
    assert data_new["message"]["content"] == word  # the fake replies with the word it got

    show_new = pbt("chat", "sessions", "show", "--json", "--", sess_id).json()["data"]
    user_msgs = [m for m in show_new["messages"] if m["role"] == "user"]
    assert user_msgs[-1]["content"] == prompt

    # Existing session via ['chat', 'send', '--json', '--', sess_id, prompt]
    res_existing = pbt("chat", "send", "--json", "--", sess_id, prompt)
    assert res_existing.code == 0, res_existing.stderr
    rec_existing = read_record()
    assert rec_existing["prompt"] == word
    p_idx2 = rec_existing["argv"].index("-p")
    assert rec_existing["argv"][p_idx2 + 1] == word

    show_after = pbt("chat", "sessions", "show", "--json", "--", sess_id).json()["data"]
    user_msgs_after = [m for m in show_after["messages"] if m["role"] == "user"]
    assert len(user_msgs_after) == 2
    assert user_msgs_after[1]["content"] == prompt

    # Single-positional new session form: ['chat', 'send', '--json', '--new', '--bot', 'analyst', '--', prompt]
    res_single = pbt("chat", "send", "--json", "--new", "--bot", "analyst", "--", prompt)
    assert res_single.code == 0, res_single.stderr
    rec_single = read_record()
    assert rec_single["prompt"] == word
    p_idx3 = rec_single["argv"].index("-p")
    assert rec_single["argv"][p_idx3 + 1] == word


def test_chat_send_and_sessions_new_bot_error_rules(pbt: Callable[..., Out], home: Path) -> None:
    bot_store, _record_file, _read_record = _setup_bot_env(pbt, home)
    bot_store.create("scout", harness="claude", model="haiku")

    # 1. Unknown bot on new session -> BOT_NOT_FOUND
    r_missing = pbt("chat", "send", "--json", "--new", "--bot", "ghost", "--", "new", "hi")
    assert r_missing.code == 1
    err_missing = r_missing.json()["error"]
    assert err_missing["code"] == "BOT_NOT_FOUND"
    assert err_missing["message"] == "bot 'ghost' not found"

    # 2. Create a valid session for analyst and a plain session
    r_analyst = pbt("chat", "sessions", "new", "--bot", "analyst", "--json")
    assert r_analyst.code == 0
    s_analyst = r_analyst.json()["data"]["id"]
    assert r_analyst.json()["data"]["bot_id"] == "analyst"
    assert r_analyst.json()["data"]["harness"] == "claude"
    assert r_analyst.json()["data"]["model"] == "sonnet"
    assert r_analyst.json()["data"]["reasoning"] == "high"

    r_plain = pbt("chat", "sessions", "new", "--harness", "claude", "--json")
    assert r_plain.code == 0
    s_plain = r_plain.json()["data"]["id"]
    assert r_plain.json()["data"]["bot_id"] is None

    # Overriding --harness to another harness does not reuse the bot's model or reasoning
    r_override = pbt("chat", "sessions", "new", "--bot", "analyst", "--harness", "agy", "--json")
    assert r_override.code == 0
    override_data = r_override.json()["data"]
    assert override_data["bot_id"] == "analyst"
    assert override_data["harness"] == "agy"
    assert override_data["model"] != "sonnet"
    assert override_data["reasoning"] is None

    # 3. Wrong --bot on existing bot session -> BOT_FORBIDDEN (reason: session)
    r_wrong = pbt("chat", "send", "--json", "--bot", "scout", "--", s_analyst, "hi")
    assert r_wrong.code == 1
    err_wrong = r_wrong.json()["error"]
    assert err_wrong["code"] == "BOT_FORBIDDEN"
    assert err_wrong["details"]["reason"] == "session"
    assert err_wrong["message"] == f"session '{s_analyst}' belongs to bot 'analyst'"

    # 4. --bot on existing plain session -> BOT_FORBIDDEN (reason: session, belongs to no bot)
    r_plain_bot = pbt("chat", "send", "--json", "--bot", "analyst", "--", s_plain, "hi")
    assert r_plain_bot.code == 1
    err_plain_bot = r_plain_bot.json()["error"]
    assert err_plain_bot["code"] == "BOT_FORBIDDEN"
    assert err_plain_bot["details"]["reason"] == "session"
    assert err_plain_bot["message"] == f"session '{s_plain}' belongs to no bot"

    # 5. Disabled bot on new session, sessions new, and existing session -> BOT_FORBIDDEN (disabled)
    bot_store.set_enabled("analyst", False)
    expected_disabled_msg = "bot 'analyst' is disabled; enable it with: vth bots enable analyst"

    for argv in (
        ("chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", "hi"),
        ("chat", "sessions", "new", "--json", "--bot", "analyst"),
        ("chat", "send", "--json", "--", s_analyst, "hi"),
    ):
        r_dis = pbt(*argv)
        assert r_dis.code == 1
        err_dis = r_dis.json()["error"]
        assert err_dis["code"] == "BOT_FORBIDDEN"
        assert err_dis["details"]["reason"] == "disabled"
        assert err_dis["message"] == expected_disabled_msg

    # 6. Deleted bot on existing session -> BOT_NOT_FOUND ("the bot 'X' of session 's' was deleted")
    bot_store.set_enabled("analyst", True)
    bot_store.delete("analyst")
    r_del = pbt("chat", "send", "--json", "--", s_analyst, "hi")
    assert r_del.code == 1
    err_del = r_del.json()["error"]
    assert err_del["code"] == "BOT_NOT_FOUND"
    assert err_del["message"] == f"the bot 'analyst' of session '{s_analyst}' was deleted"


def test_chat_sessions_list_filter_and_show_privacy(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bot_store, _record_file, _read_record = _setup_bot_env(pbt, home)
    bot_store.create("scout", harness="claude", model="haiku")

    s_father = pbt("chat", "sessions", "new", "--bot", "father", "--json").json()["data"]["id"]
    s_analyst = pbt("chat", "sessions", "new", "--bot", "analyst", "--json").json()["data"]["id"]
    s_scout = pbt("chat", "sessions", "new", "--bot", "scout", "--json").json()["data"]["id"]
    s_plain = pbt("chat", "sessions", "new", "--harness", "claude", "--json").json()["data"]["id"]

    # 1. chat sessions list --bot filters by bot_id
    list_analyst = pbt("chat", "sessions", "list", "--bot", "analyst", "--json").json()["data"][
        "items"
    ]
    assert [s["id"] for s in list_analyst] == [s_analyst]
    assert list_analyst[0]["bot_id"] == "analyst"

    list_scout = pbt("chat", "sessions", "list", "--bot", "scout", "--json").json()["data"]["items"]
    assert [s["id"] for s in list_scout] == [s_scout]

    list_all = pbt("chat", "sessions", "list", "--json").json()["data"]["items"]
    assert {s["id"] for s in list_all} == {s_father, s_analyst, s_scout, s_plain}

    # 2. Session privacy when VT_BOT_ID is set to a non-Father bot (Spec 31 §6.5)
    monkeypatch.setenv("VT_BOT_ID", "analyst")

    own_res = pbt("chat", "sessions", "show", s_analyst, "--json")
    assert own_res.code == 0
    assert own_res.json()["data"]["session"]["id"] == s_analyst

    for other_id in (s_scout, s_father, s_plain):
        other_res = pbt("chat", "sessions", "show", other_id, "--json")
        assert other_res.code == 1
        err = other_res.json()["error"]
        assert err["code"] == "BOT_FORBIDDEN"
        assert err["details"]["reason"] == "session"
        assert err["message"] == f"session '{other_id}' belongs to another bot"

    # 3. Father may read any session
    monkeypatch.setenv("VT_BOT_ID", "father")
    for any_id in (s_analyst, s_scout, s_father, s_plain):
        father_res = pbt("chat", "sessions", "show", any_id, "--json")
        assert father_res.code == 0


def test_remote_origin_reaches_vt_bot_origin_via_gateway(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    s_analyst = pbt("chat", "sessions", "new", "--bot", "analyst", "--json").json()["data"]["id"]

    settings = load_settings({"VT_HOME": str(home)}).ensure()

    # 1. Local gateway (remote=None) sets VT_BOT_ORIGIN="local"
    local_app = create_app(settings)
    with TestClient(local_app) as local_client:
        r_local = local_client.post(
            "/api/v1/cli",
            json={"argv": ["chat", "send", "--", s_analyst, "from local gateway"]},
        )
        assert r_local.status_code == 200
        assert r_local.json()["ok"] is True
        assert read_record()["env"]["VT_BOT_ORIGIN"] == "local"

    # 2. Remote gateway (remote=RemoteConfig(...)) sets VT_BOT_ORIGIN="remote"
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    remote_app = create_app(settings, remote=cfg)
    with TestClient(remote_app) as remote_client:
        state: RemoteState = remote_app.state.remote
        pcode = state.store.create_code(ttl_seconds=300)
        pair_resp = remote_client.post(
            "/api/v1/remote/pair",
            json={"code": pcode.code, "device_name": "Phone", "platform": "ios"},
        )
        assert pair_resp.status_code == 200
        token = pair_resp.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        r_remote = remote_client.post(
            "/api/v1/cli",
            headers=headers,
            json={"argv": ["chat", "send", "--", s_analyst, "from phone"]},
        )
        assert r_remote.status_code == 200
        body = r_remote.json()
        assert body["ok"] is True
        assert body["data"]["session"]["bot_id"] == "analyst"
        assert body["data"]["message"]["content"] == "from phone"

        rec = read_record()
        assert rec["env"]["VT_BOT_ID"] == "analyst"
        assert rec["env"]["VT_BOT_ORIGIN"] == "remote"

        r_stream = remote_client.post(
            "/api/v1/cli/stream",
            headers=headers,
            json={"argv": ["chat", "send", "--ndjson", "--", s_analyst, "stream from phone"]},
        )
        assert r_stream.status_code == 200
        lines = [json.loads(line) for line in r_stream.text.splitlines() if line.strip()]
        start_sess = next(e for e in lines if e.get("event") == "start" and "session" in e)
        assert start_sess["session"]["bot_id"] == "analyst"
        assert read_record()["env"]["VT_BOT_ORIGIN"] == "remote"
