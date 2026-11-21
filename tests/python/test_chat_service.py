"""Unit tests for the chat service: detection, config, store, and Antigravity driver."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers import AntigravityDriver, SendRequest
from vector_trading.services.chat.harnesses import (
    HarnessConfig,
    get_driver,
    list_harnesses,
    load_config,
    save_config,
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
    assert models[1].is_default is True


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
