"""Unit tests for the oh-my-pi (omp) chat harness driver (Spec 29, CHAT-07)."""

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
    DEFAULT_OMP_MODELS,
    OhMyPiDriver,
    OmpDriver,
    SendRequest,
)
from vector_trading.services.chat.harnesses import (
    HarnessConfig,
    get_driver,
    list_harnesses,
    load_config,
)


def _create_fake_omp(directory: Path, script_body: str | None = None) -> Path:
    """Create a mock omp executable that records argv and emits expected json protocol events."""
    directory.mkdir(parents=True, exist_ok=True)
    argv_log = directory / "argv.json"
    fake_bin = directory / ("fake_omp.bat" if sys.platform == "win32" else "fake_omp")

    if script_body is None:
        script_body = f"""#!{sys.executable}
import sys
import json
from pathlib import Path

argv_log = Path(r"{argv_log}")
try:
    argv_log.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
except Exception:
    pass

argv = sys.argv[1:]

if "--version" in argv:
    print("omp/19.0.1")
    sys.exit(0)

if "models" in argv and "--json" in argv:
    out = {{
        "models": [
            {{
                "id": "gemini-2.5-flash",
                "selector": "google/gemini-2.5-flash",
                "name": "Gemini 2.5 Flash",
                "kind": "chat",
            }},
            {{
                "id": "claude-sonnet-4-6",
                "selector": "anthropic/claude-sonnet-4-6",
                "name": "Claude Sonnet 4.6",
                "kind": "chat",
            }},
        ]
    }}
    print(json.dumps(out))
    sys.exit(0)

if "-p" in argv:
    resume_id = None
    if "--resume" in argv:
        idx = argv.index("--resume")
        if idx + 1 < len(argv):
            resume_id = argv[idx + 1]

    if resume_id:
        print(json.dumps({{"type": "session", "version": 3, "id": resume_id, "timestamp": "2026-11-21T12:00:00Z"}}))
        print(json.dumps({{"type": "message_update", "assistantMessageEvent": {{"type": "text_delta", "delta": "resumed "}}}}))
        print(json.dumps({{"type": "message_update", "assistantMessageEvent": {{"type": "text_delta", "delta": "response"}}}}))
        print(json.dumps({{
            "type": "turn_end",
            "message": {{
                "role": "assistant",
                "content": [{{"type": "text", "text": "resumed response"}}],
                "usage": {{"input": 20, "output": 10, "totalTokens": 30}},
                "stopReason": "stop",
            }},
        }}))
        sys.exit(0)
    else:
        print(json.dumps({{"type": "session", "version": 3, "id": "01a1fde4-test-session-uuid", "timestamp": "2026-11-21T12:00:00Z"}}))
        print(json.dumps({{"type": "message_update", "assistantMessageEvent": {{"type": "text_delta", "delta": "hello "}}}}))
        print(json.dumps({{"type": "message_update", "assistantMessageEvent": {{"type": "text_delta", "delta": "world"}}}}))
        print(json.dumps({{
            "type": "turn_end",
            "message": {{
                "role": "assistant",
                "content": [{{"type": "text", "text": "hello world"}}],
                "usage": {{"input": 15, "output": 8, "totalTokens": 23}},
                "stopReason": "stop",
            }},
        }}))
        sys.exit(0)

sys.exit(0)
"""

    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_omp_detection_and_version(tmp_path: Path) -> None:
    """Prove omp detection and version reporting."""
    fake_bin = _create_fake_omp(tmp_path)
    driver = OmpDriver()

    assert driver.name == "omp"
    assert driver.display_name == "oh-my-pi"
    assert driver.binary_names == ["omp"]

    # Configured path detects version
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "omp/19.0.1"

    # Non-existent path returns (None, None)
    bad_path, bad_ver = driver.detect(configured_path="/non/existent/path/to/omp")
    assert bad_path is None
    assert bad_ver is None

    # Alias check
    assert OhMyPiDriver is OmpDriver


def test_omp_models_list(tmp_path: Path) -> None:
    """Prove omp models querying from JSON and fallback to defaults."""
    fake_bin = _create_fake_omp(tmp_path)
    driver = OmpDriver()

    models = driver.models(str(fake_bin))
    assert len(models) == 2
    assert models[0].id == "google/gemini-2.5-flash"
    assert models[0].name == "Gemini 2.5 Flash"
    assert models[0].is_default is False
    assert models[1].id == "anthropic/claude-sonnet-4-6"

    # Failing binary returns built-in defaults
    failing_bin = tmp_path / "failing_omp"
    failing_bin.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(1)\n", encoding="utf-8")
    failing_bin.chmod(failing_bin.stat().st_mode | stat.S_IEXEC)

    fallback_models = driver.models(str(failing_bin))
    assert len(fallback_models) == len(DEFAULT_OMP_MODELS)
    assert any(m.id == "gemini-2.5-flash" and m.is_default for m in fallback_models)


def test_omp_send_exact_argv_and_streaming(tmp_path: Path) -> None:
    """Prove argument construction preserves prompt text unchanged and streams deltas."""
    fake_bin = _create_fake_omp(tmp_path)
    driver = OmpDriver()

    complex_prompt = "Special prompt: 'single' & \"double\" $VAR \n multi-line"
    req = SendRequest(
        prompt=complex_prompt,
        session_id="s_test",
        model="google/gemini-2.5-flash",
        extra_args=["--no-tools", "--max-time=300"],
    )

    events = list(driver.send(str(fake_bin), req))

    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 2
    assert deltas[0]["text"] == "hello "
    assert deltas[1]["text"] == "world"

    results = [e for e in events if e.get("event") == "result"]
    assert len(results) == 1
    res = results[0]
    assert res["conversation_id"] == "01a1fde4-test-session-uuid"
    assert res["response"] == "hello world"
    assert res["status"] == "SUCCESS"
    assert res["usage"] == {"input": 15, "output": 8, "totalTokens": 23}

    # Verify recorded argv
    argv_log = tmp_path / "argv.json"
    assert argv_log.exists()
    recorded_argv = json.loads(argv_log.read_text(encoding="utf-8"))

    assert "-p" in recorded_argv
    assert "--mode" in recorded_argv
    mode_idx = recorded_argv.index("--mode")
    assert recorded_argv[mode_idx + 1] == "json"

    assert "--model" in recorded_argv
    model_idx = recorded_argv.index("--model")
    assert recorded_argv[model_idx + 1] == "google/gemini-2.5-flash"

    assert "--no-tools" in recorded_argv
    assert "--max-time=300" in recorded_argv

    # Prompt text passed completely unchanged as the last positional argument
    assert recorded_argv[-1] == complex_prompt


def test_omp_session_capture_and_resume(tmp_path: Path) -> None:
    """Prove capture of session ID on turn 1 and passing --resume on turn 2."""
    fake_bin = _create_fake_omp(tmp_path)
    driver = OmpDriver()

    # Turn 1: New session
    req1 = SendRequest(prompt="initial prompt", session_id="s_turn1")
    events1 = list(driver.send(str(fake_bin), req1))
    res1 = next(e for e in events1 if e.get("event") == "result")
    captured_session_id = res1["conversation_id"]
    assert captured_session_id == "01a1fde4-test-session-uuid"
    assert res1["response"] == "hello world"

    # Turn 2: Resume with captured session ID
    req2 = SendRequest(
        prompt="follow up",
        session_id="s_turn1",
        conversation_id=captured_session_id,
    )
    events2 = list(driver.send(str(fake_bin), req2))
    res2 = next(e for e in events2 if e.get("event") == "result")
    assert res2["conversation_id"] == captured_session_id
    assert res2["response"] == "resumed response"

    # Verify that --resume was recorded in turn 2
    argv_log = tmp_path / "argv.json"
    recorded_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert "--resume" in recorded_argv
    resume_idx = recorded_argv.index("--resume")
    assert recorded_argv[resume_idx + 1] == captured_session_id
    assert recorded_argv[-1] == "follow up"


def test_omp_error_paths(tmp_path: Path) -> None:
    """Prove handling of non-zero exit code, invalid JSON lines, and harness error messages."""
    driver = OmpDriver()

    # 1. Non-zero exit code raises ConfigError with stderr tail
    err_script = f"""#!{sys.executable}
import sys
sys.stderr.write("Fatal: invalid credentials or unknown flag\\n")
sys.exit(2)
"""
    fake_err_bin = _create_fake_omp(tmp_path / "err_bin", err_script)
    req = SendRequest(prompt="test", session_id="s_err")
    with pytest.raises(ConfigError, match="exited with code 2: Fatal: invalid credentials"):
        list(driver.send(str(fake_err_bin), req))

    # 2. Invalid JSON lines in stdout are ignored gracefully
    corrupt_script = f"""#!{sys.executable}
import sys
import json

print("Not a valid json line [warning]")
print(json.dumps({{"type": "session", "id": "s-corrupt-test"}}))
print("Another corrupted line {{")
print(json.dumps({{"type": "message_update", "assistantMessageEvent": {{"type": "text_delta", "delta": "valid chunk"}}}}))
print(json.dumps({{"type": "turn_end", "message": {{"role": "assistant", "stopReason": "stop"}}}}))
sys.exit(0)
"""
    fake_corrupt_bin = _create_fake_omp(tmp_path / "corrupt_bin", corrupt_script)
    events = list(driver.send(str(fake_corrupt_bin), req))
    deltas = [e for e in events if e.get("event") == "delta"]
    assert len(deltas) == 1
    assert deltas[0]["text"] == "valid chunk"
    res = next(e for e in events if e.get("event") == "result")
    assert res["response"] == "valid chunk"
    assert res["conversation_id"] == "s-corrupt-test"

    # 3. Stop reason error with error message and no text raises ConfigError
    harness_err_script = f"""#!{sys.executable}
import sys
import json

print(json.dumps({{"type": "session", "id": "s-harness-err"}}))
print(json.dumps({{
    "type": "turn_end",
    "message": {{
        "role": "assistant",
        "stopReason": "error",
        "errorMessage": "Cloud Code Assist API error (403): Subscription required",
    }},
}}))
sys.exit(0)
"""
    fake_harness_err_bin = _create_fake_omp(tmp_path / "harness_err_bin", harness_err_script)
    with pytest.raises(ConfigError, match="Subscription required"):
        list(driver.send(str(fake_harness_err_bin), req))


def test_omp_cancellation_token(tmp_path: Path) -> None:
    """Prove process tree termination when cancel_token is signalled."""
    sleep_script = f"""#!{sys.executable}
import time
import sys

# Flush to confirm start
print('{{"type": "session", "id": "s-sleep"}}', flush=True)
while True:
    time.sleep(0.05)
"""
    fake_bin = _create_fake_omp(tmp_path, sleep_script)
    driver = OmpDriver()

    class FakeCancelToken:
        def __init__(self) -> None:
            self.cancelled = False

    token = FakeCancelToken()
    req = SendRequest(prompt="sleep test", session_id="s_cancel", cancel_token=token)

    def cancel_later() -> None:
        time.sleep(0.15)
        token.cancelled = True
        driver.cancel()

    t = threading.Thread(target=cancel_later)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_omp_cancellation_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove process tree termination when VT_CANCEL_FILE appears."""
    sleep_script = f"""#!{sys.executable}
import time
import sys

print('{{"type": "session", "id": "s-sleep-file"}}', flush=True)
while True:
    time.sleep(0.05)
"""
    fake_bin = _create_fake_omp(tmp_path, sleep_script)
    driver = OmpDriver()

    cancel_file = tmp_path / "cancel.trigger"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))

    req = SendRequest(prompt="sleep test", session_id="s_cancel_file")

    def trigger_file_later() -> None:
        time.sleep(0.15)
        cancel_file.write_text("cancel", encoding="utf-8")

    t = threading.Thread(target=trigger_file_later)
    t.start()

    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join()


def test_omp_registry_and_listing(tmp_path: Path) -> None:
    """Prove omp is registered in KNOWN_DRIVERS and appears in list_harnesses."""
    fake_bin = _create_fake_omp(tmp_path)
    config_file = tmp_path / "harnesses.json"

    driver = get_driver("omp")
    assert isinstance(driver, OmpDriver)

    cfg = load_config(config_file)
    cfg.harnesses["omp"] = HarnessConfig(
        path=str(fake_bin),
        enabled=True,
        default_model="gemini-2.5-flash",
        extra_args=["--extra-flag"],
    )

    harnesses = list_harnesses(cfg)
    names = {h.name: h for h in harnesses}
    assert "omp" in names
    omp_info = names["omp"]
    assert omp_info.detected is True
    assert omp_info.status == "ready"
    assert omp_info.version == "omp/19.0.1"
    assert omp_info.default_model == "gemini-2.5-flash"
    assert omp_info.extra_args == ["--extra-flag"]


@pytest.mark.network
def test_real_omp_live() -> None:
    """Optional live test against installed omp CLI. Skipped unless explicitly enabled."""
    if not os.environ.get("VT_TEST_NETWORK"):
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real omp network test.")

    driver = OmpDriver()
    path, _ver = driver.detect()
    if not path:
        pytest.skip("omp binary not detected on this host.")

    req = SendRequest(prompt="ok", session_id="s_live_omp")
    events = list(driver.send(path, req))
    assert any(e.get("event") == "result" for e in events)
