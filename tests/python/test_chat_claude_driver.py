"""Unit tests for the Claude Code (claude) chat harness driver."""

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
from vector_trading.services.chat.drivers.base import SendRequest
from vector_trading.services.chat.drivers.claude import ClaudeDriver


def _make_fake_claude(directory: Path, record_file: Path | None = None) -> Path:
    """Create a mock claude executable script for testing."""
    fake_bin = directory / ("fake_claude.py")
    record_path_str = str(record_file.resolve()) if record_file else ""

    script_content = f"""#!{sys.executable}
import sys
import json
import os
import time

record_path = "{record_path_str}"
if record_path:
    # Record argv to a json file
    record_file = open(record_path, "a", encoding="utf-8")
    record_file.write(json.dumps(sys.argv[1:]) + "\\n")
    record_file.close()

args = sys.argv[1:]

if "--version" in args:
    sys.stdout.write("2.1.330 (Claude Code)\\n")
    sys.exit(0)

# Check prompt for error triggers
prompt = ""
if "-p" in args:
    p_idx = args.index("-p")
    if p_idx + 1 < len(args):
        prompt = args[p_idx + 1]

if prompt == "__HANG_PROBE__":
    time.sleep(10.0)
    sys.exit(0)

if prompt == "__SLEEP_FOREVER__":
    while True:
        time.sleep(0.05)

if prompt == "__EXIT_CODE_1__":
    sys.stderr.write("Fatal error: unrecognized argument\\n")
    sys.exit(1)

if prompt == "__API_ERROR_RESULT__":
    # Real claude output pattern on error
    sys.stdout.write(json.dumps({{
        "type": "result",
        "subtype": "error",
        "is_error": True,
        "result": "Rate limit exceeded. Please wait 60s.",
        "session_id": "err-session-001",
    }}) + "\\n")
    sys.exit(1)

if prompt == "__GARBAGE_LINES__":
    sys.stdout.write("[claude-code:info] Some non-json debug log\\n")
    sys.stdout.write("Not valid JSON at all!\\n")
    sys.stdout.write(json.dumps({{"type": "system", "subtype": "init", "session_id": "sess-garbage-001"}}) + "\\n")
    sys.stdout.write(json.dumps({{
        "type": "stream_event",
        "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "recovered"}}}}
    }}) + "\\n")
    sys.stdout.write(json.dumps({{
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "recovered",
        "session_id": "sess-garbage-001"
    }}) + "\\n")
    sys.exit(0)

if prompt == "__ASSISTANT_FALLBACK__":
    sys.stdout.write(json.dumps({{"type": "system", "subtype": "init", "session_id": "sess-fallback-001"}}) + "\\n")
    sys.stdout.write(json.dumps({{
        "type": "assistant",
        "message": {{"content": [{{"type": "text", "text": "complete assistant message"}}]}}
    }}) + "\\n")
    sys.stdout.write(json.dumps({{
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "complete assistant message",
        "session_id": "sess-fallback-001"
    }}) + "\\n")
    sys.exit(0)

# Default streaming success
resume_id = None
if "--resume" in args:
    r_idx = args.index("--resume")
    if r_idx + 1 < len(args):
        resume_id = args[r_idx + 1]

session_id = resume_id or "sess-claude-test-001"

sys.stdout.write(json.dumps({{"type": "system", "subtype": "init", "session_id": session_id}}) + "\\n")
sys.stdout.flush()

sys.stdout.write(json.dumps({{
    "type": "stream_event",
    "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "chunk 1 "}}}}
}}) + "\\n")
sys.stdout.flush()

sys.stdout.write(json.dumps({{
    "type": "stream_event",
    "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "chunk 2"}}}}
}}) + "\\n")
sys.stdout.flush()

sys.stdout.write(json.dumps({{
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "chunk 1 chunk 2",
    "session_id": session_id,
    "total_cost_usd": 0.0012,
    "usage": {{"input_tokens": 10, "output_tokens": 6}}
}}) + "\\n")
sys.stdout.flush()
sys.exit(0)
"""
    fake_bin.write_text(script_content, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC | stat.S_IXUSR | stat.S_IXGRP)
    return fake_bin


def test_claude_driver_detection_and_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    # 1. Configured path overrides auto-detection
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "2.1.330 (Claude Code)"

    # 2. Configured non-existent path
    path_missing, ver_missing = driver.detect(configured_path=str(tmp_path / "nonexistent"))
    assert path_missing is None
    assert ver_missing is None

    # 3. Candidate path resolution via PATH
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")
    # Rename fake_bin to claude
    claude_symlink = tmp_path / "claude"
    claude_symlink.symlink_to(fake_bin)
    auto_path, auto_ver = driver.detect()
    assert auto_path is not None
    assert auto_ver == "2.1.330 (Claude Code)"


def test_claude_driver_probe_version_timeout(tmp_path: Path) -> None:
    # A script that hangs on --version
    hang_bin = tmp_path / "hang_claude.py"
    hang_content = f"""#!{sys.executable}
import time, sys
time.sleep(10.0)
sys.exit(0)
"""
    hang_bin.write_text(hang_content, encoding="utf-8")
    hang_bin.chmod(hang_bin.stat().st_mode | stat.S_IEXEC)

    driver = ClaudeDriver()
    # probe_version timeout is 2.0s, should return None and not hang indefinitely
    t0 = time.time()
    ver = driver._probe_version(str(hang_bin))
    elapsed = time.time() - t0
    assert ver is None
    assert elapsed < 3.5


def test_claude_driver_models() -> None:
    driver = ClaudeDriver()
    models = driver.models("/any/path")

    # Only the four families, smartest first.
    assert [m.id for m in models] == ["fable", "opus", "sonnet", "haiku"]

    # Default is haiku
    haiku_m = next(m for m in models if m.id == "haiku")
    assert haiku_m.is_default is True

    # Switching default_model reflects in models()
    driver.default_model = "sonnet"
    models_updated = driver.models("/any/path")
    sonnet_m = next(m for m in models_updated if m.id == "sonnet")
    assert sonnet_m.is_default is True
    haiku_m2 = next(m for m in models_updated if m.id == "haiku")
    assert haiku_m2.is_default is False


def test_claude_driver_send_argv_and_streaming(tmp_path: Path) -> None:
    record_file = tmp_path / "argv.jsonl"
    fake_bin = _make_fake_claude(tmp_path, record_file=record_file)
    driver = ClaudeDriver()

    req = SendRequest(
        prompt="User prompt with symbols: !@#$%^&*() and --flags",
        session_id="s_test",
        model="sonnet",
        extra_args=["--allowed-tools", "Bash"],
    )

    events = list(driver.send(str(fake_bin), req))

    # Verify deltas streamed
    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 2
    assert deltas[0]["text"] == "chunk 1 "
    assert deltas[1]["text"] == "chunk 2"

    # Verify result event
    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    res = results[0]
    assert res["conversation_id"] == "sess-claude-test-001"
    assert res["response"] == "chunk 1 chunk 2"
    assert res["status"] == "SUCCESS"
    assert res["usage"]["input_tokens"] == 10
    assert res["usage"]["total_cost_usd"] == 0.0012

    # Verify exact recorded argv
    assert record_file.exists()
    lines = record_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    recorded_argv = json.loads(lines[0])

    # Text must be passed unchanged
    assert recorded_argv[0] == "-p"
    assert recorded_argv[1] == "User prompt with symbols: !@#$%^&*() and --flags"
    assert "--model" in recorded_argv
    model_idx = recorded_argv.index("--model")
    assert recorded_argv[model_idx + 1] == "sonnet"
    assert "--verbose" in recorded_argv
    assert "--output-format" in recorded_argv
    assert recorded_argv[recorded_argv.index("--output-format") + 1] == "stream-json"
    assert "--include-partial-messages" in recorded_argv
    assert "--allowed-tools" in recorded_argv
    assert recorded_argv[recorded_argv.index("--allowed-tools") + 1] == "Bash"


def test_claude_driver_session_resume(tmp_path: Path) -> None:
    record_file = tmp_path / "argv_resume.jsonl"
    fake_bin = _make_fake_claude(tmp_path, record_file=record_file)
    driver = ClaudeDriver()

    # Turn 1: No previous conversation_id
    req1 = SendRequest(prompt="First message", session_id="s_turn1")
    events1 = list(driver.send(str(fake_bin), req1))
    res1 = next(e for e in events1 if e.get("event") == "result")
    captured_conv_id = res1["conversation_id"]
    assert captured_conv_id == "sess-claude-test-001"

    # Turn 2: Resume with captured conversation_id
    req2 = SendRequest(
        prompt="Second message",
        session_id="s_turn1",
        conversation_id=captured_conv_id,
    )
    events2 = list(driver.send(str(fake_bin), req2))
    res2 = next(e for e in events2 if e.get("event") == "result")
    assert res2["conversation_id"] == "sess-claude-test-001"

    # Verify recorded argv for turn 1 and turn 2
    lines = record_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    argv1 = json.loads(lines[0])
    argv2 = json.loads(lines[1])

    assert "--resume" not in argv1
    assert "--resume" in argv2
    assert argv2[argv2.index("--resume") + 1] == "sess-claude-test-001"


def test_claude_driver_fallback_assistant_event(tmp_path: Path) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    req = SendRequest(prompt="__ASSISTANT_FALLBACK__", session_id="s_fallback")
    events = list(driver.send(str(fake_bin), req))

    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 1
    assert deltas[0]["text"] == "complete assistant message"

    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    assert results[0]["response"] == "complete assistant message"


def test_claude_driver_garbage_and_invalid_json(tmp_path: Path) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    req = SendRequest(prompt="__GARBAGE_LINES__", session_id="s_garbage")
    events = list(driver.send(str(fake_bin), req))

    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 1
    assert deltas[0]["text"] == "recovered"


def test_claude_driver_error_exit_code(tmp_path: Path) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    req = SendRequest(prompt="__EXIT_CODE_1__", session_id="s_err")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    err_text = str(exc_info.value)
    assert "exited with code 1" in err_text
    assert "Fatal error: unrecognized argument" in err_text


def test_claude_driver_error_result_event(tmp_path: Path) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    req = SendRequest(prompt="__API_ERROR_RESULT__", session_id="s_err_api")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    err_text = str(exc_info.value)
    assert "Rate limit exceeded" in err_text


def test_claude_driver_cancellation_via_driver_cancel(tmp_path: Path) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="s_sleep")

    def cancel_later() -> None:
        time.sleep(0.1)
        driver.cancel()

    t = threading.Thread(target=cancel_later, daemon=True)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_claude_driver_cancellation_via_token(tmp_path: Path) -> None:
    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()

    class FakeCancelToken:
        def __init__(self) -> None:
            self.cancelled = False

    token = FakeCancelToken()
    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="s_sleep", cancel_token=token)

    def cancel_later() -> None:
        time.sleep(0.1)
        token.cancelled = True

    t = threading.Thread(target=cancel_later, daemon=True)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_claude_driver_cancellation_via_cancel_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancel_file = tmp_path / "cancel.trigger"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))

    fake_bin = _make_fake_claude(tmp_path)
    driver = ClaudeDriver()
    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="s_sleep")

    def trigger_file() -> None:
        time.sleep(0.1)
        cancel_file.write_text("cancel", encoding="utf-8")

    t = threading.Thread(target=trigger_file, daemon=True)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


@pytest.mark.network
def test_claude_driver_real_network() -> None:
    """Real network smoke test calling installed claude with cheapest model haiku."""
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real claude network test.")

    driver = ClaudeDriver()
    path, ver = driver.detect()
    assert path is not None, "Real claude CLI must be installed"
    assert ver is not None

    req = SendRequest(
        prompt="respond with the word pong",
        session_id="s_real_smoke",
        model="haiku",
    )
    events = list(driver.send(path, req))
    assert any(e.get("event") == "delta" for e in events)

    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    res = results[0]
    assert res["status"] == "SUCCESS"
    assert res["conversation_id"] is not None
    assert "pong" in res["response"].lower()


def test_claude_reasoning_follows_the_model_family() -> None:
    driver = ClaudeDriver()
    full = ["low", "medium", "high", "xhigh", "max"]
    for model in ("fable", "opus", "sonnet", "haiku", "claude-sonnet-5-5", None):
        result = driver.reasoning_levels("/any/path", model)
        assert result.source == "static"
        assert result.items == full
    # A custom id of no known family still gets the default list.
    assert driver.reasoning_levels("/any/path", "my-custom-model").items == full
    # Every listed model carries the levels of its family.
    assert all(m.reasoning_levels == full for m in driver.models("/any/path"))
