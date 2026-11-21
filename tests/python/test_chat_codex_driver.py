"""Unit tests for the Codex chat harness driver (Spec 29, Issue #25)."""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers import CodexDriver, SendRequest


def _create_fake_codex(directory: Path, script_body: str | None = None) -> Path:
    """Create a mock codex script for deterministic testing without external calls."""
    directory.mkdir(parents=True, exist_ok=True)
    fake_bin = directory / ("fake_codex.bat" if sys.platform == "win32" else "fake_codex.sh")
    if script_body is None:
        argv_file = (directory / "argv.json").as_posix()
        if sys.platform == "win32":
            script_body = """@echo off
if "%1"=="--version" (
    echo codex-cli 0.164.0
    exit /b 0
)
if "%1"=="exec" (
    if "%2"=="resume" (
        echo {"type":"thread.started","thread_id":"%7"}
        echo {"type":"item/agentMessage/delta","delta":"resumed "}
        echo {"type":"item/agentMessage/delta","delta":"answer"}
        echo {"type":"item.completed","item":{"id":"item-agent-2","type":"agent_message","text":"resumed answer"}}
        echo {"type":"turn.completed","usage":{"input_tokens":25,"output_tokens":3,"cached_input_tokens":5}}
        exit /b 0
    )
    echo {"type":"thread.started","thread_id":"thread-codex-abc"}
    echo {"type":"item.completed","item":{"id":"item-reasoning","type":"reasoning","text":"thinking..."}}
    echo {"type":"item/agentMessage/delta","delta":"hello "}
    echo {"type":"item/agentMessage/delta","delta":"codex"}
    echo {"type":"item.completed","item":{"id":"item-agent","type":"agent_message","text":"hello codex"}}
    echo {"type":"turn.completed","usage":{"input_tokens":15,"output_tokens":4,"cached_input_tokens":0}}
    exit /b 0
)
exit /b 0
"""
        else:
            script_body = f"""#!/usr/bin/env python3
import sys
import json

args = sys.argv[1:]
argv_log = "{argv_file}"

try:
    with open(argv_log, "a", encoding="utf-8") as f:
        f.write(json.dumps(args) + "\\n")
except Exception:
    pass

if not args:
    sys.exit(0)

if args[0] == "--version":
    print("codex-cli 0.164.0")
    sys.exit(0)

if args[0] == "exec":
    if len(args) > 1 and args[1] == "resume":
        # Find session_id and prompt
        thread_id = args[-2]
        print(json.dumps({{"type": "thread.started", "thread_id": thread_id}}))
        print(json.dumps({{"type": "item/agentMessage/delta", "delta": "resumed "}}))
        print(json.dumps({{"type": "item/agentMessage/delta", "delta": "answer"}}))
        print(json.dumps({{"type": "item.completed", "item": {{"id": "item-2", "type": "agent_message", "text": "resumed answer"}}}}))
        print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 25, "output_tokens": 3, "cached_input_tokens": 5}}}}))
        sys.exit(0)

    print(json.dumps({{"type": "thread.started", "thread_id": "thread-codex-abc"}}))
    print(json.dumps({{"type": "item.completed", "item": {{"id": "item-reasoning", "type": "reasoning", "text": "thinking..."}}}}))
    print(json.dumps({{"type": "item/agentMessage/delta", "delta": "hello "}}))
    print(json.dumps({{"type": "item/agentMessage/delta", "delta": "codex"}}))
    print(json.dumps({{"type": "item.completed", "item": {{"id": "item-agent", "type": "agent_message", "text": "hello codex"}}}}))
    print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 15, "output_tokens": 4, "cached_input_tokens": 0}}}}))
    sys.exit(0)

sys.exit(0)
"""
    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_codex_detection_and_version(tmp_path: Path) -> None:
    fake_bin = _create_fake_codex(tmp_path)
    driver = CodexDriver()

    # Configured path probe
    path, version = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert version == "codex-cli 0.164.0"

    # Nonexistent path probe
    bad_path, bad_version = driver.detect(configured_path="/path/that/does/not/exist/codex")
    assert bad_path is None
    assert bad_version is None


def test_codex_models_builtin_and_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bin = _create_fake_codex(tmp_path)
    driver = CodexDriver()

    # 1. Builtin models list
    models = driver.models(str(fake_bin))
    assert len(models) >= 5
    ids = [m.id for m in models]
    assert "gpt-6.1-sol" in ids
    assert "gpt-6-luna" in ids
    assert "gpt-5.6-sol" in ids
    default_models = [m for m in models if m.is_default]
    assert len(default_models) == 1
    assert default_models[0].id == driver.default_model

    # 2. From mock ~/.codex/models_cache.json
    mock_home = tmp_path / "mock_home"
    codex_dir = mock_home / ".codex"
    codex_dir.mkdir(parents=True)
    cache_file = codex_dir / "models_cache.json"
    cache_file.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "custom-codex-fast",
                        "display_name": "Custom Codex Fast",
                        "description": "Fast custom model",
                    },
                    {
                        "slug": "custom-codex-heavy",
                        "display_name": "Custom Codex Heavy",
                        "description": "Deep reasoning custom model",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", lambda: mock_home)

    cached_driver = CodexDriver()
    cached_models = cached_driver.models(str(fake_bin))
    cached_ids = [m.id for m in cached_models]
    assert "custom-codex-fast" in cached_ids
    assert "custom-codex-heavy" in cached_ids


def test_codex_send_exact_argv_and_delta_streaming(tmp_path: Path) -> None:
    fake_bin = _create_fake_codex(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = CodexDriver()

    prompt_text = "Analyze volatility: sigma = sqrt(Var(R)) unchanged!"
    req = SendRequest(
        prompt=prompt_text,
        session_id="s_test",
        model="gpt-6.1-sol",
        extra_args=["--some-flag", "--another-arg"],
    )

    events = list(driver.send(str(fake_bin), req))
    assert len(events) >= 3

    # Delta streaming
    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 2
    assert deltas[0]["text"] == "hello "
    assert deltas[1]["text"] == "codex"

    # Final result
    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    res = results[0]
    assert res["conversation_id"] == "thread-codex-abc"
    assert res["response"] == "hello codex"
    assert res["status"] == "SUCCESS"
    assert res["usage"] == {
        "input_tokens": 15,
        "output_tokens": 4,
        "cached_input_tokens": 0,
    }

    # Verify exact argv passed (no shell string, text unchanged)
    assert argv_log.exists()
    lines = [
        json.loads(line)
        for line in argv_log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 1
    argv = lines[0]
    expected_argv = [
        "exec",
        "--json",
        "--skip-git-repo-check",
        "-m",
        "gpt-6.1-sol",
        "--some-flag",
        "--another-arg",
        prompt_text,
    ]
    assert argv == expected_argv


def test_codex_send_resume_session(tmp_path: Path) -> None:
    fake_bin = _create_fake_codex(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = CodexDriver()

    # Second message: resume existing session
    req_resume = SendRequest(
        prompt="what was my last message?",
        session_id="s_test",
        conversation_id="thread-codex-abc",
        model="gpt-6.1-sol",
    )

    events = list(driver.send(str(fake_bin), req_resume))
    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 2
    assert deltas[0]["text"] == "resumed "
    assert deltas[1]["text"] == "answer"

    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    res = results[0]
    assert res["conversation_id"] == "thread-codex-abc"
    assert res["response"] == "resumed answer"
    assert res["usage"] == {
        "input_tokens": 25,
        "output_tokens": 3,
        "cached_input_tokens": 5,
    }

    # Verify resume argv
    assert argv_log.exists()
    lines = [
        json.loads(line)
        for line in argv_log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 1
    argv = lines[0]
    expected_resume_argv = [
        "exec",
        "resume",
        "--json",
        "--skip-git-repo-check",
        "-m",
        "gpt-6.1-sol",
        "thread-codex-abc",
        "what was my last message?",
    ]
    assert argv == expected_resume_argv


def test_codex_reasoning_and_tool_events_filtered(tmp_path: Path) -> None:
    """Ensure reasoning, command_execution and tool noise is omitted from assistant deltas."""
    script = """#!/usr/bin/env python3
import json
print(json.dumps({"type": "thread.started", "thread_id": "thread-filter-test"}))
print(json.dumps({"type": "item.started", "item": {"id": "1", "type": "reasoning"}}))
print(json.dumps({"type": "item.completed", "item": {"id": "1", "type": "reasoning", "text": "SECRET REASONING"}}))
print(json.dumps({"type": "item.started", "item": {"id": "2", "type": "command_execution", "command": "ls"}}))
print(json.dumps({"type": "item.completed", "item": {"id": "2", "type": "command_execution", "output": "file1\\n"}}))
print(json.dumps({"type": "item/agentMessage/delta", "delta": "clean "}))
print(json.dumps({"type": "item/agentMessage/delta", "delta": "output"}))
print(json.dumps({"type": "item.completed", "item": {"id": "3", "type": "agent_message", "text": "clean output"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 2}}))
"""
    fake_bin = _create_fake_codex(tmp_path, script_body=script)
    driver = CodexDriver()
    req = SendRequest(prompt="test", session_id="s1")

    events = list(driver.send(str(fake_bin), req))
    deltas = [e for e in events if e.get("event") == "delta"]
    combined = "".join(d["text"] for d in deltas)

    assert "clean output" in combined
    assert "SECRET REASONING" not in combined
    assert "command_execution" not in combined


def test_codex_error_paths(tmp_path: Path) -> None:
    driver = CodexDriver()

    # 1. Non-zero exit code with stderr tail
    err_script = """#!/usr/bin/env python3
import sys
sys.stderr.write("Failed to refresh token: Your access token could not be refreshed. Please log out and sign in again.\\n")
sys.exit(1)
"""
    err_bin = _create_fake_codex(tmp_path / "err_bin", script_body=err_script)
    req = SendRequest(prompt="test", session_id="s_err")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(err_bin), req))
    assert "exited with code 1" in str(exc_info.value)
    assert "Failed to refresh token" in str(exc_info.value)

    # 2. Corrupted / invalid JSON line ignored gracefully
    corrupt_script = """#!/usr/bin/env python3
import json
print("Reading prompt from stdin...")
print("CORRUPTED NON-JSON LINE {{{")
print(json.dumps({"type": "thread.started", "thread_id": "thread-valid"}))
print(json.dumps({"type": "item/agentMessage/delta", "delta": "recovered answer"}))
print(json.dumps({"type": "item.completed", "item": {"id": "item-1", "type": "agent_message", "text": "recovered answer"}}))
print(json.dumps({"type": "turn.completed"}))
"""
    corrupt_bin = _create_fake_codex(tmp_path / "corrupt_bin", script_body=corrupt_script)
    events = list(driver.send(str(corrupt_bin), req))
    deltas = [e for e in events if e.get("event") == "delta"]
    assert any("recovered answer" in d["text"] for d in deltas)
    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    assert results[0]["response"] == "recovered answer"

    # 3. Timeout error
    hang_script = """#!/usr/bin/env python3
import time
time.sleep(10.0)
"""
    hang_bin = _create_fake_codex(tmp_path / "hang_bin", script_body=hang_script)
    driver_with_timeout = CodexDriver(timeout=0.15)
    with pytest.raises(ConfigError) as timeout_info:
        list(driver_with_timeout.send(str(hang_bin), req))
    assert "timed out after" in str(timeout_info.value)


def test_codex_cancellation_token(tmp_path: Path) -> None:
    hang_script = """#!/usr/bin/env python3
import time
time.sleep(10.0)
"""
    hang_bin = _create_fake_codex(tmp_path, script_body=hang_script)
    driver = CodexDriver()

    class MockCancelToken:
        cancelled = False

    token = MockCancelToken()

    def do_cancel() -> None:
        time.sleep(0.1)
        token.cancelled = True

    threading.Thread(target=do_cancel, daemon=True).start()
    req = SendRequest(prompt="hang", session_id="s_cancel", cancel_token=token)

    with pytest.raises(CancelledError):
        list(driver.send(str(hang_bin), req))


def test_codex_cancellation_driver_cancel(tmp_path: Path) -> None:
    hang_script = """#!/usr/bin/env python3
import time
time.sleep(10.0)
"""
    hang_bin = _create_fake_codex(tmp_path, script_body=hang_script)
    driver = CodexDriver()

    def do_cancel() -> None:
        time.sleep(0.1)
        driver.cancel()

    threading.Thread(target=do_cancel, daemon=True).start()
    req = SendRequest(prompt="hang", session_id="s_cancel")

    with pytest.raises(CancelledError):
        list(driver.send(str(hang_bin), req))


def test_codex_cancel_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hang_script = """#!/usr/bin/env python3
import time
time.sleep(10.0)
"""
    hang_bin = _create_fake_codex(tmp_path, script_body=hang_script)
    cancel_file = tmp_path / "cancel.trigger"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))

    driver = CodexDriver()

    def create_cancel_file() -> None:
        time.sleep(0.1)
        cancel_file.write_text("cancel", encoding="utf-8")

    threading.Thread(target=create_cancel_file, daemon=True).start()
    req = SendRequest(prompt="hang", session_id="s_cancel")

    with pytest.raises(CancelledError):
        list(driver.send(str(hang_bin), req))


@pytest.mark.network
def test_codex_real_network() -> None:
    """Real network smoke test with installed codex CLI, skipped unless VT_TEST_NETWORK=1."""
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real codex network test.")

    driver = CodexDriver()
    binary_path, _ = driver.detect()
    if not binary_path:
        pytest.skip("Codex CLI not installed on this system.")

    req = SendRequest(prompt="reply with the word ok", session_id="net_test")
    events = list(driver.send(binary_path, req))
    assert any(e.get("event") == "result" for e in events)
