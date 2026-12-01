"""Unit tests for the Devin / Windsurf (devin) chat harness driver (Spec 29, Issue #37)."""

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
    DEFAULT_DEVIN_MODELS,
    DEFAULT_DEVIN_REASONING,
    DevinDriver,
    SendRequest,
)
from vector_trading.services.chat.harnesses import (
    HarnessConfig,
    get_driver,
    list_harnesses,
    load_config,
)
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    make_cache_key,
    save_cached,
)


def _create_fake_devin(directory: Path, script_body: str | None = None) -> Path:
    """Create a mock devin executable that records argv and cwd, emitting protocol events."""
    directory.mkdir(parents=True, exist_ok=True)
    argv_log = directory / "argv.json"
    cwd_log = directory / "cwd.txt"
    fake_bin = directory / ("fake_devin.bat" if sys.platform == "win32" else "fake_devin")

    if script_body is None:
        script_body = f"""#!{sys.executable}
import sys
import os
import json
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

argv_log = Path(r"{argv_log}")
cwd_log = Path(r"{cwd_log}")
try:
    argv_log.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
    cwd_log.write_text(os.getcwd(), encoding="utf-8")
except Exception:
    pass

argv = sys.argv[1:]

if "--version" in argv:
    print("devin 3000.14.30821 (a09cd7f323ee)", flush=True)
    sys.exit(0)

if "models" in argv and "list" in argv:
    if "--timeout" in argv:
        time.sleep(15.0)
        sys.exit(0)
    if "--fail" in argv:
        sys.stderr.write("Error: Not logged in. Run `devin auth login` to authenticate.\\n")
        sys.stderr.flush()
        sys.exit(1)
    if "--format" in argv and "json" in argv:
        print(json.dumps([
            {{"model_uid": "claude-sonnet-4", "label": "Claude Sonnet 4", "description": "Fast and smart"}},
            {{"model_uid": "claude-opus-4.6", "label": "Claude Opus 4.6", "description": "Deep reasoning"}},
            {{"model_uid": "codex", "label": "Codex", "description": "Code specialist"}}
        ]), flush=True)
        sys.exit(0)
    # text format
    print("Available models:", flush=True)
    print("  claude-sonnet-4", flush=True)
    print("  claude-opus-4.6", flush=True)
    sys.exit(0)

if "-p" in argv or "--print" in argv:
    prompt = argv[-1] if argv else ""

    if prompt == "__HANG_PROBE__":
        time.sleep(10.0)
        sys.exit(0)

    if prompt == "__SLEEP_FOREVER__":
        while True:
            time.sleep(0.05)

    if prompt == "__EXIT_CODE_1__":
        sys.stderr.write("Fatal error: model not found\\n")
        sys.stderr.flush()
        sys.exit(1)

    if prompt == "__NOT_LOGGED_IN__":
        print("How would you like to log in?", flush=True)
        print(" ❭ 1 Log in with browser", flush=True)
        while True:
            time.sleep(0.05)

    if prompt == "__ERROR_EVENT__":
        print(json.dumps({{
            "type": "error",
            "session_id": "ses_err_devin_123",
            "error": {{"message": "Model quota exceeded"}},
        }}), flush=True)
        sys.exit(1)

    if prompt == "__PLAIN_TEXT__":
        print("Session ID: devin_session_plain_456", flush=True)
        print("Hello from plain text output!", flush=True)
        sys.exit(0)

    # Standard print response with streaming JSON
    session_id = "ses_devin_default_001"
    if "-r" in argv:
        idx = argv.index("-r")
        if idx + 1 < len(argv):
            session_id = argv[idx + 1]

    print(json.dumps({{
        "type": "init",
        "session_id": session_id,
    }}), flush=True)

    print(json.dumps({{
        "type": "delta",
        "session_id": session_id,
        "delta": "Hello ",
    }}), flush=True)

    print(json.dumps({{
        "type": "delta",
        "session_id": session_id,
        "delta": "from Devin!",
    }}), flush=True)

    print(json.dumps({{
        "type": "result",
        "session_id": session_id,
        "usage": {{"input_tokens": 15, "output_tokens": 7, "total_tokens": 22}},
    }}), flush=True)
    sys.exit(0)

sys.exit(0)
"""

    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_devin_detection_and_version(tmp_path: Path) -> None:
    """Prove devin detection and version reporting."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    assert driver.name == "devin"
    assert driver.display_name == "Devin"
    assert driver.binary_names == ["devin"]
    assert driver.default_model == "claude-sonnet-4"

    # Configured path detects version
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "devin 3000.14.30821 (a09cd7f323ee)"

    # Non-existent path returns (None, None)
    bad_path, bad_ver = driver.detect(configured_path="/non/existent/path/to/devin")
    assert bad_path is None
    assert bad_ver is None


def test_devin_models_list_live(tmp_path: Path) -> None:
    """Prove devin models querying and parsing."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    res = driver.list_models(str(fake_bin), refresh=True, cache_dir=tmp_path)
    assert res.source == "live"
    models = res.items
    assert len(models) == 3
    assert models[0].id == "claude-sonnet-4"
    assert models[0].name == "Claude Sonnet 4"
    assert models[0].is_default is True
    assert models[1].id == "claude-opus-4.6"
    assert models[1].is_default is False


def test_devin_models_fallback_on_error(tmp_path: Path) -> None:
    """Prove fallback to static models when devin models list fails."""
    _create_fake_devin(tmp_path)
    driver = DevinDriver()

    # Pass non-existent path or trigger failure
    res = driver.list_models("/non/existent/devin", refresh=True, cache_dir=tmp_path)
    assert res.source == "static"
    assert len(res.items) == len(DEFAULT_DEVIN_MODELS)
    assert any(m.is_default for m in res.items)
    assert res.note is not None


def test_devin_models_stale_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove stale cache return when live query fails."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()
    c_path = get_model_cache_path(tmp_path)
    ver_str = "devin 3000.14.30821 (a09cd7f323ee)"
    cache_key = make_cache_key("devin", str(fake_bin), ver_str, kind="models")
    monkeypatch.setattr(driver, "_probe_version", lambda _b: ver_str)

    save_cached(
        c_path,
        cache_key,
        [{"id": "cached-model", "name": "Cached Model", "is_default": True}],
        source="live",
    )

    # Corrupt fake_bin so execution fails
    fake_bin.unlink()
    res = driver.list_models(str(fake_bin), refresh=True, cache_dir=tmp_path)
    assert res.source == "live"
    assert len(res.items) == 1
    assert res.items[0].id == "cached-model"
    assert res.note is not None
    assert "cached, refresh failed" in res.note


def test_devin_reasoning_levels(tmp_path: Path) -> None:
    """Prove Devin returns empty list for reasoning levels (no CLI effort knob)."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    res = driver.reasoning_levels(str(fake_bin))
    assert res.source == "static"
    assert res.items == []
    assert DEFAULT_DEVIN_REASONING == []


def test_devin_send_exact_argv_and_streaming(tmp_path: Path) -> None:
    """Prove exact argv construction, unchanged prompt text, and delta streaming."""
    fake_bin = _create_fake_devin(tmp_path)
    argv_log = tmp_path / "argv.json"
    cwd_log = tmp_path / "cwd.txt"
    driver = DevinDriver()

    req = SendRequest(
        prompt="Explain trading slippage in 1 sentence.",
        session_id="local_sess_1",
    )
    events = list(driver.send(str(fake_bin), req))

    # Verify argv recorded by fake CLI
    assert argv_log.exists()
    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv == [
        "-p",
        "--respect-workspace-trust",
        "false",
        "--model",
        "claude-sonnet-4",
        "--",
        "Explain trading slippage in 1 sentence.",
    ]

    # Verify neutral cwd used (not the repo folder)
    assert cwd_log.exists()
    logged_cwd = cwd_log.read_text(encoding="utf-8")
    assert logged_cwd != str(Path.cwd())

    # Verify deltas and final result event
    deltas = [ev["text"] for ev in events if ev.get("event") == "delta"]
    assert deltas == ["Hello ", "from Devin!"]

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["response"] == "Hello from Devin!"
    assert result["conversation_id"] == "ses_devin_default_001"
    assert result["status"] == "SUCCESS"
    assert result["usage"]["input_tokens"] == 15
    assert result["usage"]["output_tokens"] == 7


def test_devin_send_session_resume(tmp_path: Path) -> None:
    """Prove session ID capture and resume via -r flag on subsequent turns."""
    fake_bin = _create_fake_devin(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = DevinDriver()

    req = SendRequest(
        prompt="Follow up question",
        session_id="local_sess_2",
        conversation_id="ses_custom_resumed_999",
        model="claude-opus-4.6",
    )
    events = list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv == [
        "-p",
        "--respect-workspace-trust",
        "false",
        "--model",
        "claude-opus-4.6",
        "-r",
        "ses_custom_resumed_999",
        "--",
        "Follow up question",
    ]

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["conversation_id"] == "ses_custom_resumed_999"


def test_devin_send_prompt_with_leading_dash(tmp_path: Path) -> None:
    """Prove prompts starting with a dash are safely protected by '--'."""
    fake_bin = _create_fake_devin(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = DevinDriver()

    req = SendRequest(
        prompt="-p --flag test",
        session_id="local_sess_dash",
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv[-2:] == ["--", "\n-p --flag test"]


def test_devin_send_extra_args(tmp_path: Path) -> None:
    """Prove extra_args are passed into the CLI before '--'."""
    fake_bin = _create_fake_devin(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = DevinDriver()

    req = SendRequest(
        prompt="hello with extra",
        session_id="local_sess_extra",
        extra_args=["--permission-mode", "auto"],
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert "--permission-mode" in logged_argv
    assert "auto" in logged_argv
    assert logged_argv[-2:] == ["--", "hello with extra"]


def test_devin_send_plain_text_stream(tmp_path: Path) -> None:
    """Prove non-JSON plain text streaming and Session ID header extraction."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    req = SendRequest(prompt="__PLAIN_TEXT__", session_id="sess_plain")
    events = list(driver.send(str(fake_bin), req))

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["conversation_id"] == "devin_session_plain_456"
    assert "Hello from plain text output!" in result["response"]


def test_devin_error_exit_code(tmp_path: Path) -> None:
    """Prove non-zero exit code raises ConfigError with stderr details."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    req = SendRequest(prompt="__EXIT_CODE_1__", session_id="sess_err")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "exited with code 1" in str(exc_info.value)
    assert "model not found" in str(exc_info.value)


def test_devin_error_not_logged_in(tmp_path: Path) -> None:
    """Prove auth prompt triggers clear signed-out ConfigError."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    req = SendRequest(prompt="__NOT_LOGGED_IN__", session_id="sess_auth")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "not logged in" in str(exc_info.value).lower()
    assert "devin auth login" in str(exc_info.value).lower()


def test_devin_error_event(tmp_path: Path) -> None:
    """Prove JSON error event in stream surfaces descriptive message in ConfigError."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    req = SendRequest(prompt="__ERROR_EVENT__", session_id="sess_err_ev")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "Model quota exceeded" in str(exc_info.value)


def test_devin_cancel_token(tmp_path: Path) -> None:
    """Prove cancellation via cancel_token cleanly terminates child process."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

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


def test_devin_cancel_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove cancellation via VT_CANCEL_FILE cleanly terminates child process."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()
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


def test_devin_cancel_method(tmp_path: Path) -> None:
    """Prove cancel() method on driver terminates process."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = DevinDriver()

    def call_cancel() -> None:
        time.sleep(0.1)
        driver.cancel()

    t = threading.Thread(target=call_cancel)
    t.start()

    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="sess_cancel_meth")
    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join(timeout=1.0)


def test_devin_registered_in_known_drivers(tmp_path: Path) -> None:
    """Prove devin is registered in KNOWN_DRIVERS and appears in list_harnesses."""
    fake_bin = _create_fake_devin(tmp_path)
    driver = get_driver("devin")
    assert isinstance(driver, DevinDriver)

    config_file = tmp_path / "chat" / "harnesses.json"
    cfg = load_config(config_file)
    cfg.harnesses["devin"] = HarnessConfig(
        path=str(fake_bin),
        enabled=True,
        default_model="claude-sonnet-4",
    )

    items = list_harnesses(cfg)
    names = {h.name: h for h in items}
    assert "devin" in names
    info = names["devin"]
    assert info.status == "ready"
    assert info.detected is True
    assert info.version == "devin 3000.14.30821 (a09cd7f323ee)"
    assert info.default_model == "claude-sonnet-4"


@pytest.mark.network
def test_devin_real_cli_smoke() -> None:
    """Optional live test against installed devin CLI. Skipped unless VT_TEST_NETWORK=1."""
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real devin network test.")

    driver = DevinDriver()
    binary_path, _version = driver.detect()
    if not binary_path:
        pytest.skip("devin binary not detected on this host.")

    req = SendRequest(
        prompt="Reply with the single word 'ok' and nothing else.",
        session_id="smoke_test_session",
        model="claude-sonnet-4",
    )
    try:
        events = list(driver.send(binary_path, req))
    except ConfigError as exc:
        if "not logged in" in str(exc).lower():
            pytest.skip(f"devin CLI is installed but not authenticated: {exc}")
        raise

    result = next((ev for ev in events if ev.get("event") == "result"), None)
    assert result is not None
    assert result["status"] == "SUCCESS"
    assert "ok" in result["response"].lower()
    assert result["conversation_id"] is not None
