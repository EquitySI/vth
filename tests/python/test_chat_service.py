"""Unit tests for the chat service: detection, config, store, and Antigravity driver."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import sqlite3
import stat
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat import records
from vector_trading.services.chat.drivers import AntigravityDriver, SendRequest
from vector_trading.services.chat.harnesses import (
    HarnessConfig,
    get_driver,
    list_harnesses,
    load_config,
    load_turns,
    record_turn,
    save_config,
    turn_message,
    update_harness_config,
)
from vector_trading.services.chat.records import TurnWork, need_confirm, shown_work, stamp
from vector_trading.services.chat.store import ChatStore


def _create_fake_agy(directory: Path, script_body: str | None = None) -> Path:
    """Create a mock agy script for deterministic testing without external calls."""
    fake_bin = directory / ("fake_agy.bat" if sys.platform == "win32" else "fake_agy.sh")
    if script_body is None:
        if sys.platform == "win32":
            script_body = """@echo off
if "%1"=="--version" (
    echo 1.2.3
    exit /b 0
)
if "%1"=="models" (
    echo gemini-3.8-flash-high     Gemini 3.8 Flash (High)
    echo gemini-3.8-flash-low      Gemini 3.8 Flash (Low)
    exit /b 0
)
if "%1"=="-p" (
    echo {"event":"init","conversation_id":"c-123","init":{"model":"gemini-3.8-flash-low"}}
    echo {"event":"step_update","step_update":{"conversation_id":"c-123","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"hello "}}
    echo {"event":"step_update","step_update":{"conversation_id":"c-123","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"world","usage":{"total_tokens":42}}}
    echo {"event":"result","result":{"conversation_id":"c-123","status":"SUCCESS","response":"hello world","usage":{"total_tokens":42}}}
    exit /b 0
)
exit /b 0
"""
        else:
            script_body = """#!/usr/bin/env bash
if [ "$1" = "--version" ]; then
    echo "1.2.3"
    exit 0
fi
if [ "$1" = "models" ]; then
    echo "gemini-3.8-flash-high     Gemini 3.8 Flash (High)"
    echo "gemini-3.8-flash-low      Gemini 3.8 Flash (Low)"
    exit 0
fi
if [ "$1" = "-p" ]; then
    echo '{"event":"init","conversation_id":"c-123","init":{"model":"gemini-3.8-flash-low"}}'
    echo '{"event":"step_update","step_update":{"conversation_id":"c-123","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"hello "}}'
    echo '{"event":"step_update","step_update":{"conversation_id":"c-123","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"world","usage":{"total_tokens":42}}}'
    echo '{"event":"result","result":{"conversation_id":"c-123","status":"SUCCESS","response":"hello world","usage":{"total_tokens":42}}}'
    exit 0
fi
exit 0
"""
    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_config_load_save_atomic_and_validation(tmp_path: Path) -> None:
    config_file = tmp_path / "chat" / "harnesses.json"

    # Default empty
    cfg = load_config(config_file)
    assert cfg.harnesses == {}

    # Save
    cfg.harnesses["agy"] = HarnessConfig(
        path="/custom/path/agy",
        enabled=True,
        default_model="gemini-3.8-flash-high",
        extra_args=["--arg1", "--arg2"],
    )
    save_config(config_file, cfg)
    assert config_file.exists()

    # Reload
    loaded = load_config(config_file)
    assert "agy" in loaded.harnesses
    h = loaded.harnesses["agy"]
    assert h.path == "/custom/path/agy"
    assert h.enabled is True
    assert h.default_model == "gemini-3.8-flash-high"
    assert h.extra_args == ["--arg1", "--arg2"]

    # Invalid JSON raises ConfigError
    config_file.write_text("not valid json", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid harness configuration"):
        load_config(config_file)


def test_harness_detection_and_listing(tmp_path: Path) -> None:
    fake_bin = _create_fake_agy(tmp_path)
    config_file = tmp_path / "harnesses.json"

    driver = get_driver("agy")
    assert isinstance(driver, AntigravityDriver)

    # Configured path wins over auto-detect
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "1.2.3"

    # Non-existent path returns (None, None)
    path_bad, ver_bad = driver.detect(configured_path="/non/existent/bin/agy")
    assert path_bad is None
    assert ver_bad is None

    # Update harness config
    info = update_harness_config(
        config_file,
        "agy",
        path=str(fake_bin),
        model="gemini-3.8-flash-low",
        enabled=True,
        extra_args=["--custom-flag"],
    )
    assert info.name == "agy"
    assert info.detected is True
    assert info.status == "ready"
    assert info.extra_args == ["--custom-flag"]

    # List harnesses
    cfg = load_config(config_file)
    harnesses = list_harnesses(cfg)
    names = {h.name: h for h in harnesses}
    assert "agy" in names
    assert names["agy"].status == "ready"
    assert "claude" in names
    assert names["claude"].status in ("ready", "not_detected")


def test_agy_driver_models(tmp_path: Path) -> None:
    fake_bin = _create_fake_agy(tmp_path)
    driver = AntigravityDriver()
    models = driver.models(str(fake_bin))
    assert len(models) == 2
    assert models[0].id == "gemini-3.8-flash-high"
    assert models[1].id == "gemini-3.8-flash-low"
    # The fake lists no model vth knows: the default is the first one the CLI lists.
    assert [m.id for m in models if m.is_default] == ["gemini-3.8-flash-high"]


def test_agy_driver_send_streaming(tmp_path: Path) -> None:
    fake_bin = _create_fake_agy(tmp_path)
    driver = AntigravityDriver()
    req = SendRequest(prompt="hello", session_id="s_test", model="gemini-3.8-flash-low")

    events = list(driver.send(str(fake_bin), req))
    assert len(events) >= 3

    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 2
    assert deltas[0]["text"] == "hello "
    assert deltas[1]["text"] == "world"

    result_events = [e for e in events if e.get("event") == "result"]
    assert len(result_events) == 1
    res = result_events[0]
    assert res["conversation_id"] == "c-123"
    assert res["response"] == "hello world"
    assert res["usage"] == {"total_tokens": 42}


def test_agy_driver_cancellation(tmp_path: Path) -> None:
    if sys.platform == "win32":
        sleep_script = """@echo off
if "%1"=="--version" (
    echo 1.0.0
    exit /b 0
)
:loop
ping 127.0.0.1 -n 2 >nul
goto loop
"""
    else:
        sleep_script = """#!/usr/bin/env bash
if [ "$1" = "--version" ]; then
    echo "1.0.0"
    exit 0
fi
while true; do
    sleep 0.1
done
"""
    fake_bin = _create_fake_agy(tmp_path, sleep_script)
    driver = AntigravityDriver()

    class FakeCancelToken:
        def __init__(self) -> None:
            self.cancelled = False

    token = FakeCancelToken()
    req = SendRequest(prompt="test", session_id="s_test", cancel_token=token)

    import threading
    import time

    def cancel_later() -> None:
        time.sleep(0.15)
        token.cancelled = True
        driver.cancel()

    t = threading.Thread(target=cancel_later)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_chat_store_sessions_and_messages(tmp_path: Path) -> None:
    db_file = tmp_path / "chat" / "chat.sqlite3"
    store = ChatStore(db_file)

    # Create session
    sess = store.create_session("agy", "gemini-3.8-flash-low", title="Alpha research")
    assert sess.id.startswith("s_")
    assert sess.harness == "agy"
    assert sess.model == "gemini-3.8-flash-low"
    assert sess.title == "Alpha research"
    assert sess.message_count == 0

    # Add messages
    m1 = store.add_message(sess.id, "user", "What is momentum?")
    assert m1.id.startswith("m_")
    assert m1.role == "user"
    assert m1.content == "What is momentum?"

    m2 = store.add_message(
        sess.id,
        "assistant",
        "Momentum is the rate of price change.",
        usage={"input_tokens": 10, "output_tokens": 8},
    )
    assert m2.role == "assistant"
    assert m2.usage == {"input_tokens": 10, "output_tokens": 8}

    # Verify session message count updated
    updated_sess = store.get_session(sess.id)
    assert updated_sess is not None
    assert updated_sess.message_count == 2

    # Get messages
    msgs = store.get_messages(sess.id)
    assert len(msgs) == 2
    assert msgs[0].content == "What is momentum?"
    assert msgs[1].content == "Momentum is the rate of price change."

    # Rename session
    renamed = store.rename_session(sess.id, "Momentum strategy")
    assert renamed.title == "Momentum strategy"

    # Search
    hits = store.search("momentum")
    assert len(hits) >= 1
    found_contents = [h["content"] for h in hits]
    assert any("Momentum is the rate" in c for c in found_contents)

    # Delete session
    assert store.delete_session(sess.id) is True
    assert store.get_session(sess.id) is None
    assert store.get_messages(sess.id) == []


@pytest.mark.network
def test_real_agy_live() -> None:
    """Optional live test against installed agy CLI. Skipped unless explicitly enabled."""
    if not os.environ.get("VT_TEST_NETWORK"):
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real agy network test.")

    driver = AntigravityDriver()
    path, _ver = driver.detect()
    if not path:
        pytest.skip("agy binary not detected on this host.")

    req = SendRequest(prompt="ok", session_id="s_live", model="gemini-3.8-flash-low")
    events = list(driver.send(path, req))
    assert any(e.get("event") == "result" for e in events)


# -- harness sign-in fields: login hints and the last turn (Spec 29 section 4.1) ---------------


def _status_file(home: Path) -> Path:
    return home / "chat" / "harness_status.json"


def test_login_hints_are_fixed_and_rows_keep_their_shape() -> None:
    rows = {h.name: h.to_dict() for h in list_harnesses(load_config(Path("/nonexistent/x.json")))}

    assert rows["codex"]["login_hint"] == "codex login"
    assert rows["grok"]["login_hint"] == "grok login --device-code"
    assert rows["devin"]["login_hint"] == "devin auth login"
    for name in ("agy", "claude", "omp", "opencode", "pi", "qwen"):
        assert rows[name]["login_hint"] is None
    for row in rows.values():
        assert row["last_turn"] is None
        assert list(row)[-2:] == ["login_hint", "last_turn"]


def test_turn_status_file_round_trip(tmp_path: Path) -> None:
    assert load_turns(tmp_path) == {}

    assert record_turn(
        tmp_path, "claude", False, "CONFIG_ERROR", "Harness 'claude' exited with code 1"
    )
    assert record_turn(tmp_path, "agy", True, None, None)

    turns = load_turns(tmp_path)
    assert turns["claude"]["ok"] is False
    assert turns["claude"]["code"] == "CONFIG_ERROR"
    assert turns["claude"]["message"] == "Harness 'claude' exited with code 1"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", turns["claude"]["at"])
    assert turns["agy"] == {"ok": True, "at": turns["agy"]["at"], "code": None, "message": None}
    assert json.loads(_status_file(tmp_path).read_text(encoding="utf-8")) == turns
    assert [p.name for p in (tmp_path / "chat").iterdir()] == ["harness_status.json"]

    rows = {h.name: h.to_dict() for h in list_harnesses(load_config(tmp_path / "x.json"), turns)}
    assert rows["claude"]["last_turn"] == turns["claude"]
    assert rows["codex"]["last_turn"] is None


def test_a_message_over_200_characters_or_not_written_by_vth_is_not_stored(
    tmp_path: Path,
) -> None:
    record_turn(tmp_path, "claude", False, "CONFIG_ERROR", "x" * 300)
    record_turn(tmp_path, "agy", False, "CONFIG_ERROR", "Harness 'agy' exited with code 1: hi")

    turns = load_turns(tmp_path)
    assert turns["claude"]["message"] is None
    assert turns["claude"]["code"] == "CONFIG_ERROR"
    assert turns["agy"]["message"] is None


@pytest.mark.parametrize(
    ("harness", "text", "expected"),
    [
        (
            "claude",
            "Harness 'claude' exited with code 1: PROMPT-SECRET",
            "Harness 'claude' exited with code 1",
        ),
        ("claude", "Harness 'claude' exited with code -9", "Harness 'claude' exited with code -9"),
        (
            "codex",
            "Harness 'codex' timed out after 600.0s",
            "Harness 'codex' timed out after 600.0s",
        ),
        ("codex", "Harness 'codex' failed: MODEL-OUTPUT", "Harness 'codex' failed"),
        ("omp", "Harness 'omp' error: MODEL-OUTPUT", "Harness 'omp' error"),
        (
            "claude",
            "Failed to start harness '/bin/fake': [Errno 2] sk-TOKEN",
            "Failed to start harness 'claude'",
        ),
        ("devin", "Devin CLI exited with code 3: sk-TOKEN", "Devin CLI exited with code 3"),
        (
            "devin",
            "Devin is not logged in. Run 'devin auth login' to authenticate.",
            "Devin is not logged in. Run 'devin auth login' to authenticate.",
        ),
        (
            "devin",
            "Harness 'devin' exited with code 4: PROMPT-SECRET",
            "Harness 'devin' exited with code 4",
        ),
        ("devin", "Harness 'claude' exited with code 1: PROMPT-SECRET", None),
        ("devin", "Harness 'devin' exited with code 12345678: PROMPT-SECRET", None),
        ("devin", "Harness 'devin' exited with code 1PROMPT", None),
        ("devin", "Harness 'devin' exited with code \u0661\u0662", None),
        ("claude", "Harness 'claude' failed\nPROMPT", None),
        ("devin", "Devin is not logged in. Run 'devin auth login' to authenticate. PROMPT", None),
        ("claude", "Devin CLI exited with code 3", None),
        ("claude", "Failed to start harness '/other/path': boom", None),
        ("claude", " Harness 'claude' exited with code 1", None),
        ("claude", "model said: MODEL-OUTPUT", None),
        ("claude", "", None),
    ],
)
def test_turn_message_is_rebuilt_from_vth_sentences(
    harness: str, text: str, expected: str | None
) -> None:
    assert turn_message(harness, text, "/bin/fake") == expected


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b"\xff\xfe\x00bad utf-8",
        b"[]",
        b'{"claude": []}',
        b'{"claude": {"ok": "yes", "at": "2026-11-30T00:00:00Z", "code": null, "message": null}}',
        b'{"claude": {"ok": true, "at": "yesterday", "code": null, "message": null}}',
        b'{"claude": {"ok": true, "at": "2026-11-30T00:00:00Z", "code": 7, "message": null}}',
        b'{"no such": {"ok": true, "at": "2026-11-30T00:00:00Z", "code": null, "message": null}}',
        b'{"claude": {"ok": true, "at": "2026-11-30T00:00:00Z", "message": null}}',
        b" " * (2 * 1024 * 1024),
        b"[" * 200_000,
        b'{"claude": {"ok": true, "at": "\xd9\xa2026-11-30T00:00:00Z", "code": null, "message": null}}',
    ],
)
def test_a_bad_status_file_reads_as_empty_and_is_rewritten(tmp_path: Path, content: bytes) -> None:
    _status_file(tmp_path).parent.mkdir(parents=True)
    _status_file(tmp_path).write_bytes(content)

    assert load_turns(tmp_path) == {}
    rows = [
        h.to_dict() for h in list_harnesses(load_config(tmp_path / "x.json"), load_turns(tmp_path))
    ]
    assert all(row["last_turn"] is None for row in rows)

    assert record_turn(tmp_path, "claude", True, None, None)
    assert set(json.loads(_status_file(tmp_path).read_text(encoding="utf-8"))) == {"claude"}


def test_a_turn_of_a_harness_that_is_not_here_is_skipped_and_kept(tmp_path: Path) -> None:
    """Its plugin is not installed: the other turns are still true, and its own is not thrown away
    (Spec 29 section 10)."""
    turn = {"ok": True, "at": "2026-11-30T00:00:00Z", "code": None, "message": None}
    _status_file(tmp_path).parent.mkdir(parents=True)
    _status_file(tmp_path).write_text(json.dumps({"nosuch": turn, "codex": turn}), encoding="utf-8")

    assert set(load_turns(tmp_path)) == {"codex"}
    assert record_turn(tmp_path, "claude", True, None, None)
    assert set(load_turns(tmp_path)) == {"codex", "claude"}
    stored = json.loads(_status_file(tmp_path).read_text(encoding="utf-8"))
    assert set(stored) == {"nosuch", "codex", "claude"}
    assert stored["nosuch"] == turn


def test_a_hand_edited_message_reads_as_null(tmp_path: Path) -> None:
    _status_file(tmp_path).parent.mkdir(parents=True)
    entry = {"ok": False, "at": "2026-11-30T00:00:00Z", "code": "CONFIG_ERROR"}
    _status_file(tmp_path).write_text(
        json.dumps(
            {
                "claude": {
                    **entry,
                    "message": "Harness 'claude' exited with code 1: PROMPT-SECRET",
                },
                "codex": {**entry, "message": "Harness 'codex' exited with code 2"},
                "devin": {**entry, "message": "Harness 'claude' exited with code 2"},
            }
        ),
        encoding="utf-8",
    )

    turns = load_turns(tmp_path)

    assert turns["claude"] == {**entry, "message": None}
    assert turns["codex"] == {**entry, "message": "Harness 'codex' exited with code 2"}
    assert turns["devin"] == {**entry, "message": None}


def test_an_unwritable_status_file_never_raises(tmp_path: Path) -> None:
    (tmp_path / "chat").write_text("a file where the folder should be", encoding="utf-8")

    assert record_turn(tmp_path, "claude", True, None, None) is False
    assert load_turns(tmp_path) == {}


def test_turns_recorded_at_the_same_time_in_one_process_are_all_kept(tmp_path: Path) -> None:
    names = ["agy", "claude", "codex", "devin", "grok", "omp", "opencode", "pi", "qwen"]
    threads = [
        threading.Thread(target=record_turn, args=(tmp_path, name, True, None, None))
        for name in names
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(load_turns(tmp_path)) == names


# -- what a chat is doing: the field `work` (Spec 29 section 5.4) ---------------------------------

WORK_AT = datetime(2026, 12, 26, 5, 0, 0, tzinfo=UTC)


def _work_store(tmp_path: Path) -> tuple[ChatStore, str]:
    store = ChatStore(tmp_path / "chat" / "chat.sqlite3")
    return store, store.create_session("claude", "haiku", title="Private title", bot_id="scout").id


def _work_of(store: ChatStore, session_id: str) -> dict[str, Any] | None:
    session = store.get_session(session_id)
    assert session is not None
    work: dict[str, Any] | None = session.to_dict()["work"]
    return work


def _raw_work(**fields: Any) -> str:
    """A stored work of a turn that started at ``WORK_AT`` in process 4242."""
    at = stamp(WORK_AT)
    stored = {"state": "working", "activity": "command", "since": at, "beat": at, "pid": 4242}
    return json.dumps({**stored, "turn": "m_1", "needs": None, **fields})


def test_an_old_database_gets_the_work_column_and_its_chats_have_no_work(tmp_path: Path) -> None:
    db_path = tmp_path / "chat.sqlite3"
    with contextlib.closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, harness TEXT NOT NULL, "
            "model TEXT NOT NULL, conversation_id TEXT, title TEXT NOT NULL, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
        )
        conn.execute("INSERT INTO sessions VALUES ('s_old','agy','m',NULL,'Old','2026','2026');")

    listed = ChatStore(db_path).list_sessions()

    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions);")}
    assert "work_json" in columns
    assert [(s.id, s.to_dict()["work"]) for s in listed] == [("s_old", None)]


def test_an_old_database_gets_the_columns_of_a_question_and_its_messages_have_none(
    tmp_path: Path,
) -> None:
    store, sid = _work_store(tmp_path)
    store.add_message(sid, "user", "before")
    with contextlib.closing(sqlite3.connect(store.db_path)) as conn, conn:
        conn.execute("ALTER TABLE messages DROP COLUMN files_json;")
        conn.execute("ALTER TABLE messages DROP COLUMN by_agent;")

    again = ChatStore(store.db_path)
    again.add_message(sid, "user", "after", files=[], by_agent=True)

    with contextlib.closing(sqlite3.connect(store.db_path)) as conn:
        rows = conn.execute("SELECT content, files_json, by_agent FROM messages ORDER BY rowid;")
        assert rows.fetchall() == [("before", None, None), ("after", "[]", 1)]


def test_a_turn_is_working_then_done_and_updated_at_stays(tmp_path: Path) -> None:
    store, sid = _work_store(tmp_path)
    before = store.get_session(sid)
    assert before is not None

    with TurnWork(functools.partial(store.change_work, sid), "m_1", clock=lambda: WORK_AT) as turn:
        assert _work_of(store, sid) == {
            "state": "working",
            "activity": "thinking",
            "since": "2026-12-26T05:00:00Z",
            "needs": None,
        }
        turn.saw({"event": "tool", "key": "1", "name": "Bash", "input": "cat /home/u/secret"})
        turn.step()
        running = _work_of(store, sid)
        assert running is not None
        assert running["activity"] == "command"

    assert _work_of(store, sid) == {
        "state": "done",
        "activity": None,
        "since": "2026-12-26T05:00:00Z",
        "needs": None,
    }
    after = store.get_session(sid)
    assert after is not None
    assert after.updated_at == before.updated_at


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (ConfigError("no"), "failed"),
        (RuntimeError("no"), "failed"),
        (CancelledError("stop"), "done"),
        (BrokenPipeError(), "done"),
    ],
)
def test_how_a_turn_ended_is_its_state(tmp_path: Path, error: Exception, state: str) -> None:
    store, sid = _work_store(tmp_path)

    with (
        pytest.raises(type(error)),
        TurnWork(functools.partial(store.change_work, sid), "m_1"),
    ):
        raise error

    work = _work_of(store, sid)
    assert work is not None
    assert (work["state"], work["activity"]) == (state, None)


@pytest.mark.parametrize(
    ("age", "alive", "state"),
    [(29, False, "working"), (31, True, "working"), (31, False, "failed")],
)
def test_a_turn_whose_process_is_gone_reads_as_failed(age: int, alive: bool, state: str) -> None:
    now = WORK_AT + timedelta(seconds=age)

    work = shown_work(_raw_work(), now, alive=lambda pid: alive and pid == 4242)

    assert work is not None
    assert work["state"] == state
    assert work["activity"] == ("command" if state == "working" else None)
    assert work["since"] == "2026-12-26T05:00:00Z"


def test_a_running_turn_writes_its_heartbeat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, sid = _work_store(tmp_path)
    monkeypatch.setattr(records, "STEP_SECONDS", 60.0)
    moments = iter([WORK_AT, WORK_AT + timedelta(seconds=10), WORK_AT + timedelta(seconds=11)])

    def beat() -> str:
        with contextlib.closing(sqlite3.connect(store.db_path)) as conn:
            raw = conn.execute("SELECT work_json FROM sessions WHERE id = ?;", (sid,)).fetchone()
        return str(json.loads(raw[0])["beat"])

    with TurnWork(
        functools.partial(store.change_work, sid), "m_1", clock=lambda: next(moments)
    ) as turn:
        turn.step()  # nothing changed and no heartbeat is due
        assert beat() == "2026-12-26T05:00:00Z"
        monkeypatch.setattr(records, "HEARTBEAT_SECONDS", 0.0)
        turn.step()
        assert beat() == "2026-12-26T05:00:10Z"


def test_the_later_of_two_turns_in_one_chat_is_shown(tmp_path: Path) -> None:
    store, sid = _work_store(tmp_path)
    write = functools.partial(store.change_work, sid)

    with TurnWork(write, "m_2"):
        with TurnWork(write, "m_1"):
            pass
        ended = _work_of(store, sid)
    with TurnWork(write, "m_3"):
        first = TurnWork(write, "m_4")
        first.saw({"event": "delta", "text": "x"})
        first.step()
        running = _work_of(store, sid)

    assert ended is not None
    assert ended["state"] == "done"
    assert running is not None
    assert (running["state"], running["activity"]) == ("working", "thinking")


def test_a_need_makes_a_finished_chat_wait_until_the_person_writes(tmp_path: Path) -> None:
    store, sid = _work_store(tmp_path)
    write = functools.partial(store.change_work, sid)
    need = {"kind": "confirm", "command": "paper start", "at": "2026-12-26T05:00:00Z"}

    with TurnWork(write, "m_1"):
        store.change_work(sid, need_confirm("paper start", WORK_AT), bot_id="scout")
        during = _work_of(store, sid)
    ended = _work_of(store, sid)
    with TurnWork(write, "m_2", keep_needs=True):  # an agent wrote to the chat
        pass
    by_agent = _work_of(store, sid)
    with TurnWork(write, "m_3"):  # the person wrote
        cleared = _work_of(store, sid)

    assert during is not None and ended is not None
    assert by_agent is not None and cleared is not None
    assert (during["state"], during["needs"]) == ("working", need)
    assert (ended["state"], ended["needs"]) == ("waiting", need)
    assert (by_agent["state"], by_agent["needs"]) == ("waiting", need)
    assert (cleared["state"], cleared["needs"]) == ("working", None)


def test_a_need_is_kept_only_on_a_chat_of_the_same_agent(tmp_path: Path) -> None:
    store, sid = _work_store(tmp_path)
    with TurnWork(functools.partial(store.change_work, sid), "m_1"):
        pass

    store.change_work(sid, need_confirm("paper start", WORK_AT), bot_id="other")

    work = _work_of(store, sid)
    assert work is not None
    assert work["needs"] is None


def test_a_file_that_cannot_be_written_never_fails_the_turn() -> None:
    def busy(change: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    with TurnWork(busy, "m_1") as turn:
        turn.saw({"event": "delta", "text": "x"})
        turn.step()


@pytest.mark.parametrize("error", [sqlite3.OperationalError("locked"), OSError("full")])
def test_a_turn_writes_its_rows_while_it_runs_and_a_failed_write_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    store, sid = _work_store(tmp_path)
    monkeypatch.setattr(records, "STEP_SECONDS", 0.01)
    called = threading.Event()

    def rows() -> None:
        called.set()
        raise error

    with TurnWork(functools.partial(store.change_work, sid), "m_1", rows=rows) as turn:
        assert called.wait(10)  # by the turn's own thread, with no new activity
        turn.saw({"event": "delta", "text": "x"})
        turn.step()
        running = _work_of(store, sid)

    assert running is not None
    assert (running["state"], running["activity"]) == ("working", "writing")
    ended = _work_of(store, sid)
    assert ended is not None
    assert ended["state"] == "done"
