"""Unit tests for the Qwen Code (qwen) chat harness driver (Spec 29, Issue #38)."""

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
from vector_trading.services.chat.drivers import (
    DEFAULT_QWEN_MODELS,
    QwenCodeDriver,
    QwenDriver,
    SendRequest,
)
from vector_trading.services.chat.harnesses import (
    KNOWN_DRIVERS,
    get_driver,
    list_harnesses,
)


def _make_fake_qwen(directory: Path, record_file: Path | None = None) -> Path:
    """Create a mock qwen executable script for testing."""
    fake_bin = directory / "fake_qwen.py"
    record_path_str = str(record_file.resolve()) if record_file else ""

    script_content = f"""#!{sys.executable}
import sys
import json
import os
import time

record_path = "{record_path_str}"
if record_path:
    record_file = open(record_path, "a", encoding="utf-8")
    record_file.write(json.dumps(sys.argv[1:]) + "\\n")
    record_file.close()

args = sys.argv[1:]

if "--version" in args:
    sys.stdout.write("0.28.3\\n")
    sys.exit(0)

if "models" in args:
    if "--fail" in args:
        sys.stderr.write("models query failed\\n")
        sys.exit(1)
    if "--empty" in args:
        sys.exit(0)
    if "--garbage" in args:
        sys.stdout.write("   \\n\\n")
        sys.exit(0)
    sys.stdout.write("coder-model\\nqwen3.7-max\\nqwen3.8-max\\n")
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

if prompt == "__AUTH_ERROR_RESULT__":
    sys.stdout.write(json.dumps({{
        "type": "result",
        "subtype": "error_during_execution",
        "is_error": True,
        "session_id": "err-sess-auth-001",
        "error": {{"message": "No auth type is selected. Please configure an auth type before running in non-interactive mode."}}
    }}) + "\\n")
    sys.exit(1)

if prompt == "__API_ERROR_RESULT__":
    sys.stdout.write(json.dumps({{
        "type": "result",
        "subtype": "error_during_execution",
        "is_error": True,
        "result": "Rate limit exceeded. Please wait 60s.",
        "session_id": "err-sess-api-002"
    }}) + "\\n")
    sys.exit(1)

if prompt == "__GARBAGE_LINES__":
    sys.stdout.write("[qwen-code:info] Some non-json debug log\\n")
    sys.stdout.write("Not valid JSON at all!\\n")
    sys.stdout.write(json.dumps({{
        "type": "stream_event",
        "session_id": "sess-garbage-001",
        "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "recovered text"}}}}
    }}) + "\\n")
    sys.stdout.write(json.dumps({{
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "recovered text",
        "session_id": "sess-garbage-001"
    }}) + "\\n")
    sys.exit(0)

if prompt == "__ASSISTANT_FALLBACK__":
    sys.stdout.write(json.dumps({{
        "type": "assistant",
        "session_id": "sess-fallback-001",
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

session_id = resume_id or "sess-qwen-test-001"

sys.stdout.write(json.dumps({{
    "type": "stream_event",
    "session_id": session_id,
    "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "chunk 1 "}}}}
}}) + "\\n")
sys.stdout.flush()

sys.stdout.write(json.dumps({{
    "type": "stream_event",
    "session_id": session_id,
    "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "chunk 2"}}}}
}}) + "\\n")
sys.stdout.flush()

sys.stdout.write(json.dumps({{
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "chunk 1 chunk 2",
    "session_id": session_id,
    "usage": {{"input_tokens": 15, "output_tokens": 8}}
}}) + "\\n")
sys.exit(0)
"""
    fake_bin.write_text(script_content, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC | stat.S_IXUSR | stat.S_IXGRP)
    return fake_bin


def test_qwen_driver_detection_and_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    # 1. Configured path overrides auto-detection
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "0.28.3"

    # 2. Configured non-existent path
    path_missing, ver_missing = driver.detect(configured_path=str(tmp_path / "nonexistent"))
    assert path_missing is None
    assert ver_missing is None

    # 3. Candidate path resolution via PATH
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")
    qwen_symlink = tmp_path / "qwen"
    qwen_symlink.symlink_to(fake_bin)
    auto_path, auto_ver = driver.detect()
    assert auto_path is not None
    assert auto_ver == "0.28.3"


def test_qwen_driver_probe_version_timeout(tmp_path: Path) -> None:
    hang_bin = tmp_path / "hang_qwen.py"
    hang_content = f"""#!{sys.executable}
import time, sys
time.sleep(10.0)
sys.exit(0)
"""
    hang_bin.write_text(hang_content, encoding="utf-8")
    hang_bin.chmod(hang_bin.stat().st_mode | stat.S_IEXEC)

    driver = QwenDriver()
    t0 = time.time()
    ver = driver._probe_version(str(hang_bin))
    elapsed = time.time() - t0
    assert ver is None
    assert elapsed < 3.5


def test_qwen_driver_models_static() -> None:
    driver = QwenDriver()
    models = driver.models("/any/path")
    assert [m.id for m in models] == [
        "coder-model",
        "qwen3.7-max",
        "qwen3.8-max",
        "qwen3.8-plus",
        "qwen3.5-plus",
    ]

    coder_m = next(m for m in models if m.id == "coder-model")
    assert coder_m.is_default is True

    # Switching default_model reflects in models()
    driver.default_model = "qwen3.7-max"
    models_updated = driver.models("/any/path")
    qwen37_m = next(m for m in models_updated if m.id == "qwen3.7-max")
    assert qwen37_m.is_default is True
    coder_m2 = next(m for m in models_updated if m.id == "coder-model")
    assert coder_m2.is_default is False


def test_qwen_driver_list_models_live(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()
    result = driver.list_models(str(fake_bin), refresh=True, cache_dir=tmp_path / "cache")
    assert result.source == "live"
    assert result.note is None
    assert len(result.items) == 3
    assert result.items[0].id == "coder-model"
    assert result.items[1].id == "qwen3.7-max"
    assert result.items[2].id == "qwen3.8-max"


def test_qwen_driver_list_models_fallback_on_failure(tmp_path: Path) -> None:
    fail_bin = tmp_path / "fail_qwen.py"
    fail_bin.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(1)\n", encoding="utf-8")
    fail_bin.chmod(fail_bin.stat().st_mode | stat.S_IEXEC)

    driver = QwenDriver()
    result = driver.list_models(str(fail_bin), refresh=True, cache_dir=tmp_path / "cache")
    assert result.source == "static"
    assert result.note is not None
    assert "falling back to static list" in result.note
    assert len(result.items) == len(DEFAULT_QWEN_MODELS)


def test_qwen_driver_list_models_fallback_on_empty_and_garbage(tmp_path: Path) -> None:
    empty_bin = tmp_path / "empty_qwen.py"
    empty_bin.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(0)\n", encoding="utf-8")
    empty_bin.chmod(empty_bin.stat().st_mode | stat.S_IEXEC)

    driver = QwenDriver()
    result = driver.list_models(str(empty_bin), refresh=True, cache_dir=tmp_path / "cache")
    assert result.source == "static"
    assert result.note is not None
    assert len(result.items) == len(DEFAULT_QWEN_MODELS)


def test_qwen_driver_list_models_cache_hit_and_refresh(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()
    cache_dir = tmp_path / "cache"

    # Initial live query
    res1 = driver.list_models(str(fake_bin), refresh=False, cache_dir=cache_dir)
    assert res1.source == "live"
    assert len(res1.items) == 3

    # Replace fake_bin with a script where models fails but --version still works
    failing_script = f"""#!{sys.executable}
import sys
if "--version" in sys.argv:
    sys.stdout.write("0.28.3\\n")
    sys.exit(0)
sys.exit(1)
"""
    fake_bin.write_text(failing_script, encoding="utf-8")

    # Second query without refresh -> cache hit
    res2 = driver.list_models(str(fake_bin), refresh=False, cache_dir=cache_dir)
    assert res2.source == "live"
    assert len(res2.items) == 3

    # Query with refresh -> bypasses cache, runs failing script -> falls back to static
    res3 = driver.list_models(str(fake_bin), refresh=True, cache_dir=cache_dir)
    assert res3.source == "static"
    assert len(res3.items) == len(DEFAULT_QWEN_MODELS)


def test_qwen_driver_reasoning_levels() -> None:
    driver = QwenDriver()
    res = driver.reasoning_levels("/any/qwen")
    assert res.source == "static"
    assert res.items == []
    assert res.note is not None
    assert "does not provide a reasoning/effort option" in res.note


def test_qwen_driver_send_exact_argv_and_streaming(tmp_path: Path) -> None:
    record_file = tmp_path / "argv.jsonl"
    fake_bin = _make_fake_qwen(tmp_path, record_file=record_file)
    driver = QwenDriver()

    req = SendRequest(
        prompt="User prompt with symbols: !@#$%^&*() and --flags",
        session_id="s_test",
        model="qwen3.7-max",
        extra_args=["--bare"],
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
    assert res["conversation_id"] == "sess-qwen-test-001"
    assert res["response"] == "chunk 1 chunk 2"
    assert res["status"] == "SUCCESS"
    assert res["usage"]["input_tokens"] == 15
    assert res["usage"]["output_tokens"] == 8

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
    assert recorded_argv[model_idx + 1] == "qwen3.7-max"
    assert "--output-format" in recorded_argv
    assert recorded_argv[recorded_argv.index("--output-format") + 1] == "stream-json"
    assert "--include-partial-messages" in recorded_argv
    assert "--bare" in recorded_argv


def test_qwen_driver_send_reasoning_and_resume_flags(tmp_path: Path) -> None:
    record_file = tmp_path / "argv_flags.jsonl"
    fake_bin = _make_fake_qwen(tmp_path, record_file=record_file)
    driver = QwenDriver()

    req = SendRequest(
        prompt="Test message",
        session_id="s_test",
        reasoning="high",
        conversation_id="conv-12345",
    )

    list(driver.send(str(fake_bin), req))

    lines = record_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    recorded_argv = json.loads(lines[0])

    assert "--effort" in recorded_argv
    assert recorded_argv[recorded_argv.index("--effort") + 1] == "high"
    assert "--resume" in recorded_argv
    assert recorded_argv[recorded_argv.index("--resume") + 1] == "conv-12345"


def test_qwen_driver_session_resume(tmp_path: Path) -> None:
    record_file = tmp_path / "argv_resume.jsonl"
    fake_bin = _make_fake_qwen(tmp_path, record_file=record_file)
    driver = QwenDriver()

    # Turn 1: No previous conversation_id
    req1 = SendRequest(prompt="First message", session_id="s_turn1")
    events1 = list(driver.send(str(fake_bin), req1))
    res1 = next(e for e in events1 if e.get("event") == "result")
    captured_conv_id = res1["conversation_id"]
    assert captured_conv_id == "sess-qwen-test-001"

    # Turn 2: Resume with captured conversation_id
    req2 = SendRequest(
        prompt="Second message",
        session_id="s_turn1",
        conversation_id=captured_conv_id,
    )
    events2 = list(driver.send(str(fake_bin), req2))
    res2 = next(e for e in events2 if e.get("event") == "result")
    assert res2["conversation_id"] == "sess-qwen-test-001"

    # Verify recorded argv for turn 1 and turn 2
    lines = record_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    argv1 = json.loads(lines[0])
    argv2 = json.loads(lines[1])

    assert "--resume" not in argv1
    assert "--resume" in argv2
    assert argv2[argv2.index("--resume") + 1] == "sess-qwen-test-001"


def test_qwen_driver_fallback_assistant_event(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    req = SendRequest(prompt="__ASSISTANT_FALLBACK__", session_id="s_fallback")
    events = list(driver.send(str(fake_bin), req))

    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 1
    assert deltas[0]["text"] == "complete assistant message"

    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    assert results[0]["response"] == "complete assistant message"


def test_qwen_driver_garbage_and_invalid_json(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    req = SendRequest(prompt="__GARBAGE_LINES__", session_id="s_garbage")
    events = list(driver.send(str(fake_bin), req))

    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 1
    assert deltas[0]["text"] == "recovered text"


def test_qwen_driver_error_auth_result_event(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    req = SendRequest(prompt="__AUTH_ERROR_RESULT__", session_id="s_err_auth")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    err_text = str(exc_info.value)
    assert "exited with code 1" in err_text
    assert "No auth type is selected" in err_text


def test_qwen_driver_error_api_result_event(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    req = SendRequest(prompt="__API_ERROR_RESULT__", session_id="s_err_api")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    err_text = str(exc_info.value)
    assert "Rate limit exceeded" in err_text


def test_qwen_driver_error_exit_code_stderr(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    req = SendRequest(prompt="__EXIT_CODE_1__", session_id="s_err_stderr")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    err_text = str(exc_info.value)
    assert "exited with code 1" in err_text
    assert "Fatal error: unrecognized argument" in err_text


def test_qwen_driver_cancellation_via_driver_cancel(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="s_sleep")

    def cancel_later() -> None:
        time.sleep(0.1)
        driver.cancel()

    t = threading.Thread(target=cancel_later, daemon=True)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_qwen_driver_cancellation_via_token(tmp_path: Path) -> None:
    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()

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


def test_qwen_driver_cancellation_via_cancel_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancel_file = tmp_path / "cancel.trigger"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))

    fake_bin = _make_fake_qwen(tmp_path)
    driver = QwenDriver()
    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="s_sleep")

    def trigger_file() -> None:
        time.sleep(0.1)
        cancel_file.write_text("cancel", encoding="utf-8")

    t = threading.Thread(target=trigger_file, daemon=True)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_qwen_registered_in_known_drivers(tmp_path: Path) -> None:
    assert "qwen" in KNOWN_DRIVERS
    assert isinstance(KNOWN_DRIVERS["qwen"], QwenDriver)
    assert isinstance(get_driver("qwen"), QwenDriver)
    assert QwenCodeDriver is QwenDriver

    from vector_trading.services.chat.harnesses import ChatConfig

    harness_infos = list_harnesses(ChatConfig())
    names = [h.name for h in harness_infos]
    assert "qwen" in names


@pytest.mark.network
def test_qwen_driver_real_network() -> None:
    """Network smoke test calling real qwen CLI if installed and VT_TEST_NETWORK=1."""
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real qwen network test.")

    driver = QwenDriver()
    path, ver = driver.detect()
    if not path:
        # Check clone-local install
        clone_local = Path(".tools/qwen/node_modules/.bin/qwen")
        if clone_local.exists():
            path, ver = driver.detect(configured_path=str(clone_local))
    if not path:
        pytest.skip("Real qwen CLI not found")
    assert ver is not None

    req = SendRequest(
        prompt="respond with the word pong",
        session_id="s_real_smoke",
        model="coder-model",
    )
    events = list(driver.send(path, req))
    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    assert results[0]["status"] == "SUCCESS"
