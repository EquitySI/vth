"""Unit tests for the Grok Build (grok) chat harness driver (Spec 29, Issue #39)."""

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
    DEFAULT_GROK_MODELS,
    DEFAULT_GROK_REASONING,
    GrokBuildDriver,
    GrokDriver,
    SendRequest,
)
from vector_trading.services.chat.harnesses import (
    HarnessConfig,
    get_driver,
    list_harnesses,
    load_config,
)


def _create_fake_grok(directory: Path, script_body: str | None = None) -> Path:
    """Create a mock grok executable that records argv and emits expected json protocol events."""
    directory.mkdir(parents=True, exist_ok=True)
    argv_log = directory / "argv.json"
    fake_bin = directory / ("fake_grok.bat" if sys.platform == "win32" else "fake_grok")

    if script_body is None:
        script_body = f"""#!{sys.executable}
import sys
import json
import time
from pathlib import Path

argv_log = Path(r"{argv_log}")
try:
    argv_log.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
except Exception:
    pass

argv = sys.argv[1:]

if "--version" in argv:
    print("grok 1.0.92 (b06756fd6256)")
    sys.exit(0)

if "models" in argv:
    print("You are not authenticated.")
    print("")
    print("Default model: grok-4.6")
    print("")
    print("Available models:")
    print("  * grok-4.6 (default)")
    print("  - grok-4.5")
    sys.exit(0)

if "-p" in argv:
    prompt = argv[-1] if argv else ""

    if prompt == "__HANG_PROBE__":
        time.sleep(10.0)
        sys.exit(0)

    if prompt == "__SLEEP_FOREVER__":
        while True:
            time.sleep(0.05)

    if prompt == "__EXIT_CODE_1__":
        sys.stderr.write("Fatal error: model not found\\n")
        sys.exit(1)

    if prompt == "__ERROR_EVENT__":
        print(json.dumps({{
            "type": "error",
            "message": "Not signed in. To authenticate without a browser, run: grok login",
        }}))
        sys.exit(1)

    if prompt == "__GARBAGE_LINES__":
        print("[debug] non-json log message")
        print("not json at all")
        print(json.dumps({{
            "type": "thought",
            "data": "Internal reasoning hidden from response",
        }}))
        print(json.dumps({{
            "type": "text",
            "data": "recovered text",
        }}))
        print(json.dumps({{
            "type": "end",
            "stopReason": "end_turn",
            "sessionId": "ses_garbage_123",
        }}))
        sys.exit(0)

    # Standard run response
    session_id = "ses_grok_default_001"
    if "--resume" in argv:
        idx = argv.index("--resume")
        if idx + 1 < len(argv):
            session_id = argv[idx + 1]

    print(json.dumps({{
        "type": "thought",
        "data": "Thinking about the user query...",
    }}))

    print(json.dumps({{
        "type": "text",
        "data": "Hello ",
    }}))

    print(json.dumps({{
        "type": "text",
        "data": "world!",
    }}))

    print(json.dumps({{
        "type": "usage",
        "messageId": "msg_001",
        "stopReason": "end_turn",
        "usage": {{"input_tokens": 10, "output_tokens": 5}},
    }}))

    print(json.dumps({{
        "type": "end",
        "stopReason": "end_turn",
        "sessionId": session_id,
        "requestId": "req_001",
        "total_cost_usd": 0.001,
        "usage": {{"input_tokens": 15, "output_tokens": 10, "total_tokens": 25}},
    }}))
    sys.exit(0)

sys.exit(0)
"""

    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_grok_detection_and_version(tmp_path: Path) -> None:
    """Prove grok detection and version reporting."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    assert driver.name == "grok"
    assert driver.display_name == "Grok Build"
    assert driver.binary_names == ["grok"]
    assert driver.default_model == "grok-4.6"

    # Configured path detects version
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "grok 1.0.92 (b06756fd6256)"

    # Non-existent path returns (None, None)
    bad_path, bad_ver = driver.detect(configured_path="/non/existent/path/to/grok")
    assert bad_path is None
    assert bad_ver is None

    # Alias check
    assert GrokBuildDriver is GrokDriver


def test_grok_models_list_live(tmp_path: Path) -> None:
    """Prove grok models querying parses live output and falls back correctly."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    res = driver.list_models(str(fake_bin), refresh=True, cache_dir=tmp_path / "chat")
    assert res.source == "live"
    assert res.note is None
    assert len(res.items) == 2
    assert res.items[0].id == "grok-4.6"
    assert res.items[0].is_default is True
    assert res.items[0].reasoning_levels == DEFAULT_GROK_REASONING
    assert res.items[1].id == "grok-4.5"
    assert res.items[1].is_default is False

    # Backward compatibility helper
    legacy = driver.models(str(fake_bin))
    assert len(legacy) == 2


def test_grok_models_list_fallback(tmp_path: Path) -> None:
    """Prove grok models querying falls back to static list on command failure."""
    driver = GrokDriver()

    res = driver.list_models(
        "/non/existent/grok",
        refresh=True,
        cache_dir=tmp_path / "chat",
    )
    assert res.source == "static"
    assert res.note is not None
    assert len(res.items) == len(DEFAULT_GROK_MODELS)
    assert any(m.is_default for m in res.items)


def test_grok_models_cache_hit_and_refresh(tmp_path: Path) -> None:
    """Prove model cache hit on repeat calls and refresh bypass."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()
    c_dir = tmp_path / "chat"

    # First call - live
    res1 = driver.list_models(str(fake_bin), refresh=False, cache_dir=c_dir)
    assert res1.source == "live"
    assert len(res1.items) == 2

    # Second call - cached hit
    res2 = driver.list_models(str(fake_bin), refresh=False, cache_dir=c_dir)
    assert res2.source == "live"
    assert len(res2.items) == 2

    # Refresh call
    res3 = driver.list_models(str(fake_bin), refresh=True, cache_dir=c_dir)
    assert res3.source == "live"
    assert len(res3.items) == 2


def test_grok_reasoning_levels(tmp_path: Path) -> None:
    """Prove reasoning levels query returns static canonical levels."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    res = driver.reasoning_levels(str(fake_bin))
    assert res.source == "static"
    assert res.items == DEFAULT_GROK_REASONING
    assert "none" in res.items
    assert "low" in res.items
    assert "medium" in res.items
    assert "high" in res.items
    assert "max" in res.items


def test_grok_send_exact_argv_and_streaming(tmp_path: Path) -> None:
    """Prove exact argv construction, unchanged prompt text, and delta streaming."""
    fake_bin = _create_fake_grok(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = GrokDriver()

    req = SendRequest(
        prompt="Hello agent! Tell me 1+1.",
        session_id="local_sess_1",
    )
    events = list(driver.send(str(fake_bin), req))

    # Verify argv recorded by fake CLI
    assert argv_log.exists()
    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv == [
        "-p",
        "--output-format",
        "streaming-json",
        "-m",
        "grok-4.6",
        "--",
        "Hello agent! Tell me 1+1.",
    ]

    # Verify deltas: thought should be ignored, only text emitted
    deltas = [ev["text"] for ev in events if ev.get("event") == "delta"]
    assert deltas == ["Hello ", "world!"]

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["response"] == "Hello world!"
    assert result["conversation_id"] == "ses_grok_default_001"
    assert result["status"] == "SUCCESS"
    assert result["usage"]["input_tokens"] == 15
    assert result["usage"]["output_tokens"] == 10
    assert result["usage"]["cost"] == 0.001


def test_grok_send_reasoning_flag(tmp_path: Path) -> None:
    """Prove reasoning effort flag is properly passed."""
    fake_bin = _create_fake_grok(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = GrokDriver()

    req = SendRequest(
        prompt="Solve this problem",
        session_id="local_sess_reason",
        reasoning="high",
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert "--reasoning-effort" in logged_argv
    idx = logged_argv.index("--reasoning-effort")
    assert logged_argv[idx + 1] == "high"


def test_grok_send_session_resume(tmp_path: Path) -> None:
    """Prove session ID capture and resume on subsequent messages."""
    fake_bin = _create_fake_grok(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = GrokDriver()

    req = SendRequest(
        prompt="Follow up message",
        session_id="local_sess_2",
        conversation_id="ses_custom_resumed_999",
        model="grok-4.5",
    )
    events = list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv == [
        "-p",
        "--output-format",
        "streaming-json",
        "-m",
        "grok-4.5",
        "--resume",
        "ses_custom_resumed_999",
        "--",
        "Follow up message",
    ]

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["conversation_id"] == "ses_custom_resumed_999"


def test_grok_send_prompt_with_leading_dash(tmp_path: Path) -> None:
    """Prove prompts starting with a dash are properly protected by '--'."""
    fake_bin = _create_fake_grok(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = GrokDriver()

    req = SendRequest(
        prompt="-p --flag test",
        session_id="local_sess_dash",
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv[-2:] == ["--", "\n-p --flag test"]


def test_grok_send_extra_args(tmp_path: Path) -> None:
    """Prove extra_args are passed into the CLI."""
    fake_bin = _create_fake_grok(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = GrokDriver()

    req = SendRequest(
        prompt="hello with extra",
        session_id="local_sess_extra",
        extra_args=["--always-approve", "--cwd", str(tmp_path)],
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert "--always-approve" in logged_argv
    assert "--cwd" in logged_argv
    assert logged_argv[-2:] == ["--", "hello with extra"]


def test_grok_garbage_lines_tolerance(tmp_path: Path) -> None:
    """Prove non-JSON lines mixed in stdout are ignored gracefully."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    req = SendRequest(prompt="__GARBAGE_LINES__", session_id="sess_garbage")
    events = list(driver.send(str(fake_bin), req))

    deltas = [ev["text"] for ev in events if ev.get("event") == "delta"]
    assert deltas == ["recovered text"]
    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["response"] == "recovered text"
    assert result["conversation_id"] == "ses_garbage_123"


def test_grok_error_exit_code(tmp_path: Path) -> None:
    """Prove non-zero exit code raises ConfigError with stderr details."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    req = SendRequest(prompt="__EXIT_CODE_1__", session_id="sess_err")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "exited with code 1" in str(exc_info.value)
    assert "model not found" in str(exc_info.value)


def test_grok_error_event(tmp_path: Path) -> None:
    """Prove JSON error event in stream surfaces descriptive message in ConfigError."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    req = SendRequest(prompt="__ERROR_EVENT__", session_id="sess_err_ev")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "Not signed in" in str(exc_info.value)


def test_grok_cancel_token(tmp_path: Path) -> None:
    """Prove cancellation via cancel_token cleanly terminates child process."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    class FakeCancelToken:
        def __init__(self) -> None:
            self.cancelled = False

    token = FakeCancelToken()

    def cancel_after_delay() -> None:
        time.sleep(0.1)
        token.cancelled = True

    t = threading.Thread(target=cancel_after_delay)
    t.start()

    req = SendRequest(
        prompt="__SLEEP_FOREVER__",
        session_id="sess_cancel",
        cancel_token=token,
    )
    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join(timeout=1.0)


def test_grok_cancel_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove cancellation via VT_CANCEL_FILE cleanly terminates child process."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()
    cancel_file = tmp_path / "cancel.signal"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))

    def trigger_cancel() -> None:
        time.sleep(0.1)
        cancel_file.write_text("cancel", encoding="utf-8")

    t = threading.Thread(target=trigger_cancel)
    t.start()

    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="sess_cancel_file")
    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join(timeout=1.0)


def test_grok_cancel_method(tmp_path: Path) -> None:
    """Prove cancel() method on driver terminates process."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = GrokDriver()

    def call_cancel() -> None:
        time.sleep(0.1)
        driver.cancel()

    t = threading.Thread(target=call_cancel)
    t.start()

    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="sess_cancel_meth")
    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join(timeout=1.0)


def test_grok_registered_in_known_drivers(tmp_path: Path) -> None:
    """Prove grok is registered in KNOWN_DRIVERS and appears in list_harnesses."""
    fake_bin = _create_fake_grok(tmp_path)
    driver = get_driver("grok")
    assert isinstance(driver, GrokDriver)

    config_file = tmp_path / "chat" / "harnesses.json"
    cfg = load_config(config_file)
    cfg.harnesses["grok"] = HarnessConfig(
        path=str(fake_bin),
        enabled=True,
        default_model="grok-4.6",
    )

    items = list_harnesses(cfg)
    names = {h.name: h for h in items}
    assert "grok" in names
    info = names["grok"]
    assert info.status == "ready"
    assert info.detected is True
    assert info.version == "grok 1.0.92 (b06756fd6256)"
    assert info.default_model == "grok-4.6"


@pytest.mark.network
def test_grok_real_cli_smoke() -> None:
    """Optional live test against installed grok CLI. Skipped unless explicitly enabled."""
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real grok network test.")

    driver = GrokDriver()
    binary_path, _version = driver.detect()
    if not binary_path:
        pytest.skip("grok binary not detected on this host.")

    req = SendRequest(
        prompt="Reply with the single word 'ok' and nothing else.",
        session_id="smoke_test_session",
        model="grok-4.6",
    )
    events = list(driver.send(binary_path, req))
    result = next((ev for ev in events if ev.get("event") == "result"), None)
    assert result is not None
    assert result["status"] == "SUCCESS"
    assert "ok" in result["response"].lower()
    assert result["conversation_id"] is not None
