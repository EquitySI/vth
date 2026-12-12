"""Unit tests for the chat service: detection, config, store, and Antigravity driver."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import threading
from pathlib import Path

import pytest

from vector_trading.errors import CancelledError, ConfigError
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
        b'{"nosuch": {"ok": true, "at": "2026-11-30T00:00:00Z", "code": null, "message": null}}',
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
