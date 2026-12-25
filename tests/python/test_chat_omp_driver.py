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


@pytest.fixture(autouse=True)
def _isolated_home(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep every test but the opt-in network one inside a temporary home.

    The chat model cache lives under the home, so without this a test would read, and write,
    the real account's files.
    """
    if request.node.get_closest_marker("network") is not None:
        return
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("VT_HOME", str(home / "vt"))
    monkeypatch.setattr(Path, "home", lambda: home)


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
    assert res["usage"] == {
        "input_tokens": 15,
        "output_tokens": 8,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "total_tokens": 23,
        "total_cost_usd": 0.0,
    }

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


def test_omp_registry_and_listing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove omp is registered in KNOWN_DRIVERS and appears in list_harnesses."""
    # list_harnesses detects every harness; an empty PATH keeps it from running a real CLI.
    empty_path = tmp_path / "empty_path"
    empty_path.mkdir()
    monkeypatch.setenv("PATH", str(empty_path))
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


# Captured from `omp -p --mode json` (omp 19.4.9) on 2026-12-11 against a provider whose
# monthly allowance was used up. Removed: the session id (a placeholder), the working folder, the
# workspace id in the console link of the error text, and the credential id of the assistant
# message. Everything else is as printed. The CLI exited 1 and printed nothing on stderr.
REAL_SESSION_ID = "00000000-0000-7000-8000-000000000002"
REAL_PROMPT = "Reply with the single word pong"
REAL_USAGE_LIMIT = (
    "429 OpenCode Go usage limit reached (monthly, resets in 11d 1h). To keep going now, an "
    "owner or admin can turn on Use balance at https://opencode.ai/console/wrk_REDACTED/go (it "
    "switches back to your Go allowance when the limit resets). (type=GoUsageLimitError) "
    "retry-after-ms=955020000"
)
REAL_USER_MESSAGE = {
    "role": "user",
    "content": [{"type": "text", "text": REAL_PROMPT}],
    "attribution": "user",
    "timestamp": 1796968418468,
}
REAL_ERROR_MESSAGE = {
    "role": "assistant",
    "content": [],
    "api": "openai-completions",
    "provider": "opencode-go",
    "model": "deepseek-v4.1-flash",
    "usage": {
        "input": 0,
        "output": 0,
        "cacheRead": 0,
        "cacheWrite": 0,
        "totalTokens": 0,
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0},
    },
    "stopReason": "error",
    "timestamp": 1796968418817,
    "errorStatus": 429,
    "errorId": 659456,
    "errorMessage": REAL_USAGE_LIMIT,
    "duration": 399.09480799999983,
}
REAL_USAGE_LIMIT_EVENTS = [
    {
        "type": "session",
        "version": 3,
        "id": REAL_SESSION_ID,
        "timestamp": "2026-12-11T05:53:36.315Z",
        "cwd": "/work/omp-cwd",
    },
    {"type": "agent_start"},
    {"type": "advisor_cost_changed"},
    {"type": "turn_start"},
    {"type": "message_start", "message": REAL_USER_MESSAGE},
    {"type": "message_end", "message": REAL_USER_MESSAGE},
    {"type": "message_start", "message": REAL_ERROR_MESSAGE},
    {"type": "message_end", "message": REAL_ERROR_MESSAGE},
    {"type": "turn_end", "message": REAL_ERROR_MESSAGE},
    {
        "type": "auto_retry_end",
        "success": False,
        "attempt": 1,
        "finalError": (
            "Retry requires 955023859ms wait, exceeds retry.maxDelayMs (300000ms). "
            f"Original error: {REAL_USAGE_LIMIT}"
        ),
    },
    {
        "type": "agent_end",
        "messages": [REAL_USER_MESSAGE, REAL_ERROR_MESSAGE],
        "isTerminal": True,
        "yielded": False,
    },
]

# Entries of `omp models --json` (omp 19.4.9), cut to three of the 34 the machine listed.
REAL_MODEL_LIST = {
    "models": [
        {
            "provider": "opencode-go",
            "kind": "chat",
            "id": "beam-contributor",
            "selector": "opencode-go/beam-contributor",
            "name": "Beam Contributor",
            "contextWindow": 1048576,
            "maxTokens": 131072,
            "reasoning": True,
            "thinking": ["minimal", "low", "medium", "high", "xhigh"],
            "input": ["text"],
            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            "pricingStatus": "unknown",
            "compat": None,
        },
        {
            "provider": "opencode-go",
            "kind": "chat",
            "id": "deepseek-v4.1-flash",
            "selector": "opencode-go/deepseek-v4.1-flash",
            "name": "DeepSeek V4.1 Flash",
            "contextWindow": 1048576,
            "maxTokens": 131072,
            "reasoning": True,
            "thinking": ["low", "high", "max"],
            "input": ["text"],
            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            "pricingStatus": "unknown",
            "compat": None,
        },
    ]
}


def _replay_omp(
    directory: Path, events: list[dict[str, object]], code: int, stderr: str = ""
) -> Path:
    """A fake omp that prints the given events, then ``stderr``, and exits with ``code``."""
    script = f"""#!{sys.executable}
import json
import sys

for event in {events!r}:
    print(json.dumps(event), flush=True)
sys.stderr.write({stderr!r})
sys.exit({code})
"""
    return _create_fake_omp(directory, script)


def test_omp_real_usage_limit_exit_reports_the_error_message(tmp_path: Path) -> None:
    """The CLI exits 1 with nothing on stderr; the error text is in the events."""
    fake_bin = _replay_omp(tmp_path, REAL_USAGE_LIMIT_EVENTS, 1)
    req = SendRequest(
        prompt=REAL_PROMPT, session_id="s_real", model="opencode-go/deepseek-v4.1-flash"
    )

    with pytest.raises(ConfigError) as exc_info:
        list(OmpDriver().send(str(fake_bin), req))

    assert str(exc_info.value) == f"Harness 'omp' exited with code 1: {REAL_USAGE_LIMIT}"


def test_omp_real_user_message_is_not_the_reply(tmp_path: Path) -> None:
    """The user's own ``message_end`` carries the prompt as text; it never becomes the reply.

    The events are the real ones; the exit code is 0 here (the real CLI exited 1) so that the
    turn reaches the mapping of the events instead of the exit-code error.
    """
    fake_bin = _replay_omp(tmp_path, REAL_USAGE_LIMIT_EVENTS, 0)
    req = SendRequest(prompt=REAL_PROMPT, session_id="s_real")

    with pytest.raises(ConfigError, match="usage limit reached"):
        list(OmpDriver().send(str(fake_bin), req))


def test_omp_models_from_the_real_list(tmp_path: Path) -> None:
    """`omp models --json` names each model by its `selector`, which `--model` takes."""
    script = f"""#!{sys.executable}
import json
import sys

if "--version" in sys.argv:
    print("omp/19.4.9")
else:
    print(json.dumps({REAL_MODEL_LIST!r}))
"""
    fake_bin = _create_fake_omp(tmp_path / "bin", script)

    result = OmpDriver().list_models(str(fake_bin), refresh=True, cache_dir=tmp_path / "cache")

    assert result.source == "live"
    assert [m.id for m in result.items] == [
        "opencode-go/beam-contributor",
        "opencode-go/deepseek-v4.1-flash",
    ]
    assert result.items[1].name == "DeepSeek V4.1 Flash"


def test_omp_models_without_api_keys_fall_back_to_static(tmp_path: Path) -> None:
    """With no provider configured the real CLI prints ``{"models":[]}`` and exits 0."""
    script = f"""#!{sys.executable}
import sys

if "--version" in sys.argv:
    print("omp/19.4.9")
else:
    print('{{"models":[]}}')
"""
    fake_bin = _create_fake_omp(tmp_path / "bin", script)

    result = OmpDriver().list_models(str(fake_bin), refresh=True, cache_dir=tmp_path / "cache")

    assert result.source == "static"
    assert result.note == "omp models returned no models (no API keys configured)"
    assert [m.id for m in result.items] == [m.id for m in DEFAULT_OMP_MODELS]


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
