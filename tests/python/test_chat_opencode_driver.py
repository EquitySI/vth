"""Unit tests for the OpenCode (opencode) chat harness driver (Spec 29, CHAT-10)."""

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
    DEFAULT_OPENCODE_MODELS,
    OpenCodeDriver,
    OpencodeDriver,
    SendRequest,
)
from vector_trading.services.chat.drivers.opencode import FALLBACK_OPENCODE_MODEL
from vector_trading.services.chat.harnesses import (
    HarnessConfig,
    get_driver,
    list_harnesses,
    load_config,
)


def _create_fake_opencode(directory: Path, script_body: str | None = None) -> Path:
    """Create a mock opencode executable that records argv and emits expected json protocol events."""
    directory.mkdir(parents=True, exist_ok=True)
    argv_log = directory / "argv.json"
    fake_bin = directory / ("fake_opencode.bat" if sys.platform == "win32" else "fake_opencode")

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
    print("opencode v2.1.2")
    sys.exit(0)

if "models" in argv:
    print("opencode/beam-free")
    print("opencode/deepseek-v4.1-flash-free")
    print("google/antigravity-gemini-3.8-flash-low")
    sys.exit(0)

if "run" in argv:
    # Check for test triggers in prompt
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
            "timestamp": 123456789,
            "sessionID": "ses_err_123",
            "error": {{"type": "provider.no-route", "message": "Model unavailable: bad-model"}},
        }}))
        sys.exit(1)

    if prompt == "__GARBAGE_LINES__":
        print("[debug] non-json log message")
        print("not json at all")
        print(json.dumps({{
            "type": "step_start",
            "timestamp": 123456780,
            "sessionID": "ses_garbage_123",
            "part": {{"id": "prt_001", "type": "step-start"}},
        }}))
        print(json.dumps({{
            "type": "text",
            "timestamp": 123456781,
            "sessionID": "ses_garbage_123",
            "part": {{"id": "prt_002", "type": "text", "text": "recovered text"}},
        }}))
        sys.exit(0)

    # Standard run response
    session_id = "ses_opencode_default_001"
    if "--session" in argv:
        idx = argv.index("--session")
        if idx + 1 < len(argv):
            session_id = argv[idx + 1]

    print(json.dumps({{
        "type": "step_start",
        "timestamp": 123456789,
        "sessionID": session_id,
        "part": {{"id": "prt_step_1", "type": "step-start"}},
    }}))

    print(json.dumps({{
        "type": "text",
        "timestamp": 123456790,
        "sessionID": session_id,
        "part": {{"id": "prt_txt_1", "type": "text", "text": "Hello "}},
    }}))

    print(json.dumps({{
        "type": "text",
        "timestamp": 123456791,
        "sessionID": session_id,
        "part": {{"id": "prt_txt_2", "type": "text", "text": "world!"}},
    }}))

    print(json.dumps({{
        "type": "step_finish",
        "timestamp": 123456792,
        "sessionID": session_id,
        "part": {{
            "id": "prt_fin_1",
            "type": "step-finish",
            "cost": 0.0005,
            "tokens": {{"input": 12, "output": 8, "reasoning": 4, "cache": {{"read": 100, "write": 0}}}},
        }},
    }}))
    sys.exit(0)

sys.exit(0)
"""

    fake_bin.write_text(script_body, encoding="utf-8")
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)
    return fake_bin


def test_opencode_detection_and_version(tmp_path: Path) -> None:
    """Prove opencode detection and version reporting."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

    assert driver.name == "opencode"
    assert driver.display_name == "opencode"
    assert driver.binary_names == ["opencode"]
    assert driver.default_model == FALLBACK_OPENCODE_MODEL

    # Configured path detects version
    path, ver = driver.detect(configured_path=str(fake_bin))
    assert path == str(fake_bin.resolve())
    assert ver == "opencode v2.1.2"

    # Non-existent path returns (None, None)
    bad_path, bad_ver = driver.detect(configured_path="/non/existent/path/to/opencode")
    assert bad_path is None
    assert bad_ver is None

    # Alias check
    assert OpenCodeDriver is OpencodeDriver


def test_opencode_models_list(tmp_path: Path) -> None:
    """Prove opencode models querying and fallback to defaults."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

    models = driver.models(str(fake_bin))
    assert len(models) == 3
    assert models[0].id == "opencode/beam-free"
    assert models[0].name == "opencode/beam-free"
    assert models[0].is_default is True
    assert models[1].id == "opencode/deepseek-v4.1-flash-free"
    assert models[1].is_default is False

    # Fallback to defaults when binary fails
    bad_models = driver.models("/non/existent/opencode")
    assert len(bad_models) == len(DEFAULT_OPENCODE_MODELS)
    assert any(m.is_default for m in bad_models)


def test_opencode_send_exact_argv_and_streaming(tmp_path: Path) -> None:
    """Prove exact argv construction, unchanged prompt text, and delta streaming."""
    fake_bin = _create_fake_opencode(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = OpencodeDriver()

    req = SendRequest(
        prompt="Hello agent! Tell me 1+1.",
        session_id="local_sess_1",
    )
    events = list(driver.send(str(fake_bin), req))

    # Verify argv recorded by fake CLI
    assert argv_log.exists()
    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv == [
        "run",
        "--format",
        "json",
        "--model",
        "opencode/beam-free",
        "--",
        "Hello agent! Tell me 1+1.",
    ]

    # Verify deltas and final result event
    deltas = [ev["text"] for ev in events if ev.get("event") == "delta"]
    assert deltas == ["Hello ", "world!"]

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["response"] == "Hello world!"
    assert result["conversation_id"] == "ses_opencode_default_001"
    assert result["status"] == "SUCCESS"
    assert result["usage"]["input_tokens"] == 12
    assert result["usage"]["output_tokens"] == 8
    assert result["usage"]["cost"] == 0.0005


def test_opencode_send_session_resume(tmp_path: Path) -> None:
    """Prove session ID capture and resume on subsequent messages."""
    fake_bin = _create_fake_opencode(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = OpencodeDriver()

    req = SendRequest(
        prompt="Follow up message",
        session_id="local_sess_2",
        conversation_id="ses_custom_resumed_999",
        model="opencode/deepseek-v4.1-flash-free",
    )
    events = list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv == [
        "run",
        "--format",
        "json",
        "--model",
        "opencode/deepseek-v4.1-flash-free",
        "--session",
        "ses_custom_resumed_999",
        "--",
        "Follow up message",
    ]

    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["conversation_id"] == "ses_custom_resumed_999"


def test_opencode_send_prompt_with_leading_dash(tmp_path: Path) -> None:
    """Prove prompts starting with a dash are properly protected by '--'."""
    fake_bin = _create_fake_opencode(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = OpencodeDriver()

    req = SendRequest(
        prompt="-p --flag test",
        session_id="local_sess_dash",
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged_argv[-2:] == ["--", "-p --flag test"]


def test_opencode_send_extra_args(tmp_path: Path) -> None:
    """Prove extra_args are passed into the CLI."""
    fake_bin = _create_fake_opencode(tmp_path)
    argv_log = tmp_path / "argv.json"
    driver = OpencodeDriver()

    req = SendRequest(
        prompt="hello with extra",
        session_id="local_sess_extra",
        extra_args=["--standalone", "--title", "my title"],
    )
    list(driver.send(str(fake_bin), req))

    logged_argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert "--standalone" in logged_argv
    assert "--title" in logged_argv
    assert logged_argv[-2:] == ["--", "hello with extra"]


def test_opencode_garbage_lines_tolerance(tmp_path: Path) -> None:
    """Prove non-JSON lines mixed in stdout are ignored gracefully."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

    req = SendRequest(prompt="__GARBAGE_LINES__", session_id="sess_garbage")
    events = list(driver.send(str(fake_bin), req))

    deltas = [ev["text"] for ev in events if ev.get("event") == "delta"]
    assert deltas == ["recovered text"]
    result = next(ev for ev in events if ev.get("event") == "result")
    assert result["response"] == "recovered text"
    assert result["conversation_id"] == "ses_garbage_123"


def test_opencode_error_exit_code(tmp_path: Path) -> None:
    """Prove non-zero exit code raises ConfigError with stderr details."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

    req = SendRequest(prompt="__EXIT_CODE_1__", session_id="sess_err")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "exited with code 1" in str(exc_info.value)
    assert "model not found" in str(exc_info.value)


def test_opencode_error_event(tmp_path: Path) -> None:
    """Prove JSON error event in stream surfaces descriptive message in ConfigError."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

    req = SendRequest(prompt="__ERROR_EVENT__", session_id="sess_err_ev")
    with pytest.raises(ConfigError) as exc_info:
        list(driver.send(str(fake_bin), req))

    assert "Model unavailable: bad-model" in str(exc_info.value)


def test_opencode_cancel_token(tmp_path: Path) -> None:
    """Prove cancellation via cancel_token cleanly terminates child process."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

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


def test_opencode_cancel_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove cancellation via VT_CANCEL_FILE cleanly terminates child process."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()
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


def test_opencode_cancel_method(tmp_path: Path) -> None:
    """Prove cancel() method on driver terminates process."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = OpencodeDriver()

    def call_cancel() -> None:
        time.sleep(0.1)
        driver.cancel()

    t = threading.Thread(target=call_cancel)
    t.start()

    req = SendRequest(prompt="__SLEEP_FOREVER__", session_id="sess_cancel_meth")
    with pytest.raises(CancelledError):
        list(driver.send(str(fake_bin), req))
    t.join(timeout=1.0)


def test_opencode_registered_in_known_drivers(tmp_path: Path) -> None:
    """Prove opencode is registered in KNOWN_DRIVERS and appears in list_harnesses."""
    fake_bin = _create_fake_opencode(tmp_path)
    driver = get_driver("opencode")
    assert isinstance(driver, OpencodeDriver)

    config_file = tmp_path / "chat" / "harnesses.json"
    cfg = load_config(config_file)
    cfg.harnesses["opencode"] = HarnessConfig(
        path=str(fake_bin),
        enabled=True,
        default_model="opencode/beam-free",
    )

    items = list_harnesses(cfg)
    names = {h.name: h for h in items}
    assert "opencode" in names
    info = names["opencode"]
    assert info.status == "ready"
    assert info.detected is True
    assert info.version == "opencode v2.1.2"
    assert info.default_model == "opencode/beam-free"


@pytest.mark.network
def test_opencode_real_cli_smoke() -> None:
    """Optional live test against installed opencode CLI. Skipped unless explicitly enabled."""
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("Set VT_TEST_NETWORK=1 to run the real opencode network test.")

    driver = OpencodeDriver()
    binary_path, _version = driver.detect()
    if not binary_path:
        pytest.skip("opencode binary not detected on this host.")

    req = SendRequest(
        prompt="Reply with the single word 'ok' and nothing else.",
        session_id="smoke_test_session",
        model="opencode/beam-free",
    )
    events = list(driver.send(binary_path, req))
    result = next((ev for ev in events if ev.get("event") == "result"), None)
    assert result is not None
    assert result["status"] == "SUCCESS"
    assert "ok" in result["response"].lower()
    assert result["conversation_id"] is not None


def _fake_opencode_listing(directory: Path, listed: list[str]) -> tuple[Path, Path]:
    """A fake ``opencode`` that lists ``listed`` and fails a run on any other model."""
    log = directory / "calls.jsonl"
    script = directory / "fake_opencode_listing"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"LISTED = {listed!r}\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "argv = sys.argv[1:]\n"
        "if argv[:1] == ['--version']:\n"
        "    print('opencode v2.4.6')\n"
        "elif argv[:1] == ['models']:\n"
        "    print('\\n'.join(LISTED))\n"
        "elif argv[:1] == ['run']:\n"
        "    model = argv[argv.index('--model') + 1].split('#')[0] if '--model' in argv else None\n"
        "    if model not in LISTED:\n"
        "        sys.stderr.write(f'Model not found: {model}\\n')\n"
        "        sys.exit(1)\n"
        "    print(json.dumps({'type': 'text', 'sessionID': 's1',\n"
        "                      'part': {'type': 'text', 'text': 'OK opencode'}}))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def _run_models(log: Path) -> list[str]:
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return [c[c.index("--model") + 1] for c in calls if c[:1] == ["run"] and "--model" in c]


@pytest.mark.skipif(sys.platform == "win32", reason="the fake opencode is a script")
def test_a_chat_with_no_model_runs_on_a_model_the_cli_lists(tmp_path: Path) -> None:
    """The constant is no longer listed: the first model of the free provider is the default."""
    binary, log = _fake_opencode_listing(tmp_path, ["opencode-go/kimi-k3", "opencode/iceman-free"])
    request = SendRequest(prompt="Reply with exactly: OK opencode", session_id="s_1")

    events = list(OpencodeDriver().send(str(binary), request))

    assert events[-1]["event"] == "result"
    assert events[-1]["model"] == "opencode/iceman-free"
    assert _run_models(log) == ["opencode/iceman-free"]


@pytest.mark.skipif(sys.platform == "win32", reason="the fake opencode is a script")
def test_a_saved_model_the_cli_no_longer_lists_falls_back_and_says_so(tmp_path: Path) -> None:
    binary, log = _fake_opencode_listing(tmp_path, [FALLBACK_OPENCODE_MODEL])
    request = SendRequest(prompt="hi", session_id="s_1", model="opencode/beam-free")

    events = list(OpencodeDriver().send(str(binary), request))

    notices = [e["message"] for e in events if e["event"] == "notice"]
    assert len(notices) == 1
    assert "opencode/beam-free" in notices[0]
    assert FALLBACK_OPENCODE_MODEL in notices[0]
    assert _run_models(log) == [FALLBACK_OPENCODE_MODEL]


@pytest.mark.skipif(sys.platform == "win32", reason="the fake opencode is a script")
def test_a_reasoning_variant_of_a_listed_model_is_kept(tmp_path: Path) -> None:
    binary, log = _fake_opencode_listing(tmp_path, [FALLBACK_OPENCODE_MODEL])
    request = SendRequest(
        prompt="hi", session_id="s_1", model=FALLBACK_OPENCODE_MODEL, reasoning="high"
    )

    events = list(OpencodeDriver().send(str(binary), request))

    assert not [e for e in events if e["event"] == "notice"]
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert f"{FALLBACK_OPENCODE_MODEL}#high" in [
        c[c.index("--model") + 1] for c in calls if "run" in c
    ]
