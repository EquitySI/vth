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


@pytest.fixture(autouse=True)
def _isolated_home(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep every test but the opt-in network one inside a temporary home.

    The driver reads ``~/.codex/config.toml`` and the chat model cache lives under the home, so
    without this a test would read, and write, the real account's files.
    """
    if request.node.get_closest_marker("network") is not None:
        return
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("VT_HOME", str(home / "vt"))
    monkeypatch.setattr(Path, "home", lambda: home)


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
        thread_usage={"input_tokens": 10, "output_tokens": 1, "cached_input_tokens": 5},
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
    # The CLI counts the whole thread: the turn is the difference to the total before it.
    assert res["usage"] == {"input_tokens": 15, "output_tokens": 2, "cached_input_tokens": 0}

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


# Captured from `codex exec --json` (codex-cli 0.174.0) on 2026-12-11 while the CLI's sign-in
# could not refresh its token. The thread id is replaced by a placeholder; nothing else differs.
# The stderr lines are the CLI's own log lines without the models-manager lines, which carry
# request ids.
REAL_THREAD_ID = "00000000-0000-7000-8000-000000000001"
REAL_SIGNED_OUT_MESSAGE = (
    "Your access token could not be refreshed. Please log out and sign in again."
)
REAL_SIGNED_OUT_STDOUT = [
    {"type": "thread.started", "thread_id": REAL_THREAD_ID},
    {"type": "turn.started"},
    {"type": "error", "message": REAL_SIGNED_OUT_MESSAGE},
    {"type": "turn.failed", "error": {"message": REAL_SIGNED_OUT_MESSAGE}},
]
REAL_SIGNED_OUT_STDERR = [
    "2026-12-11T05:53:06.161863Z ERROR codex_login::auth::manager: "
    "Failed to refresh token status=401 Unauthorized",
    "2026-12-11T05:53:06.162768Z ERROR codex_login::auth::manager: "
    f"Failed to refresh token: {REAL_SIGNED_OUT_MESSAGE}",
]

# Entries of `codex debug models` (codex-cli 0.174.0), cut to the keys the driver reads: the
# catalog also carries the base instructions and tool settings of every model. Two entries have
# `visibility: "hide"`: the CLI's own picker does not offer them.
REAL_MODEL_CATALOG = {
    "models": [
        {
            "slug": "gpt-6.2-sol",
            "display_name": "GPT-6.2-Sol",
            "description": "Fast, go-to model for coding and everyday work.",
            "default_reasoning_level": "low",
            "supported_reasoning_levels": [
                {"effort": "low", "description": "Fast responses with lighter reasoning"},
                {"effort": "medium", "description": "Balances speed and reasoning depth"},
                {"effort": "high", "description": "Greater reasoning depth"},
                {"effort": "xhigh", "description": "Extra high reasoning depth"},
                {"effort": "max", "description": "Maximum reasoning depth"},
                {"effort": "ultra", "description": "Ultra reasoning depth"},
            ],
            "visibility": "list",
            "priority": 1,
        },
        {
            "slug": "gpt-daybreak-blue-latest",
            "display_name": "Daybreak Blue",
            "description": "Latest frontier agentic coding model for broad defaults.",
            "default_reasoning_level": "low",
            "supported_reasoning_levels": [{"effort": "low", "description": "Fast"}],
            "visibility": "hide",
            "priority": 11,
        },
        {
            "slug": "gpt-5.5",
            "display_name": "GPT-5.5",
            "description": "Legacy coding model.",
            "default_reasoning_level": "medium",
            "supported_reasoning_levels": [
                {"effort": "low", "description": "Fast"},
                {"effort": "medium", "description": "Balanced"},
                {"effort": "high", "description": "Deep"},
                {"effort": "xhigh", "description": "Deeper"},
            ],
            "visibility": "list",
            "priority": 13,
        },
        {
            "slug": "codex-auto-review",
            "display_name": "Codex Auto Review",
            "description": "Automatic approval review model for Codex.",
            "default_reasoning_level": "medium",
            "supported_reasoning_levels": [{"effort": "low", "description": "Fast"}],
            "visibility": "hide",
            "priority": 43,
        },
    ]
}


def _replay_script(stdout: list[dict[str, object]], stderr: list[str], code: int) -> str:
    """A fake codex that prints the given events and log lines, then exits with ``code``."""
    return f"""#!{sys.executable}
import json
import sys

for event in {stdout!r}:
    print(json.dumps(event), flush=True)
for line in {stderr!r}:
    print(line, file=sys.stderr, flush=True)
sys.exit({code})
"""


@pytest.mark.parametrize("conversation_id", [None, REAL_THREAD_ID])
def test_codex_signed_out_real_events_report_the_cli_error(
    tmp_path: Path, conversation_id: str | None
) -> None:
    """The real stream of a token that cannot refresh: the error is the CLI's one sentence.

    A new turn and a resume of the thread the first one opened print the same four events, and
    the CLI exits 1 with its log lines on stderr. The turn reports the sentence of the ``error``
    event, not the log lines.
    """
    fake_bin = _create_fake_codex(
        tmp_path, _replay_script(REAL_SIGNED_OUT_STDOUT, REAL_SIGNED_OUT_STDERR, 1)
    )
    req = SendRequest(prompt="Reply with the single word pong", session_id="s_real")
    req.conversation_id = conversation_id

    with pytest.raises(ConfigError) as exc_info:
        list(CodexDriver().send(str(fake_bin), req))

    assert str(exc_info.value) == (f"Harness 'codex' exited with code 1: {REAL_SIGNED_OUT_MESSAGE}")


def test_codex_real_events_without_an_error_event_use_turn_failed(tmp_path: Path) -> None:
    """With only the real ``turn.failed`` event, its message is the error of the turn."""
    stdout = [e for e in REAL_SIGNED_OUT_STDOUT if e["type"] != "error"]
    fake_bin = _create_fake_codex(tmp_path, _replay_script(stdout, REAL_SIGNED_OUT_STDERR, 1))

    with pytest.raises(ConfigError) as exc_info:
        list(CodexDriver().send(str(fake_bin), SendRequest(prompt="x", session_id="s")))

    assert str(exc_info.value) == (f"Harness 'codex' exited with code 1: {REAL_SIGNED_OUT_MESSAGE}")


def test_codex_models_from_the_real_catalog_skip_hidden_models(tmp_path: Path) -> None:
    """`codex debug models` lists models the CLI hides; the driver offers only the listed ones."""
    script = f"""#!{sys.executable}
import json
import sys

if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.174.0")
else:
    print(json.dumps({REAL_MODEL_CATALOG!r}))
"""
    fake_bin = _create_fake_codex(tmp_path / "bin", script)
    driver = CodexDriver()

    result = driver.list_models(str(fake_bin), refresh=True, cache_dir=tmp_path / "cache")

    assert result.source == "live"
    by_id = {m.id: m for m in result.items}
    assert "gpt-daybreak-blue-latest" not in by_id
    assert "codex-auto-review" not in by_id
    assert by_id["gpt-6.2-sol"].name == "GPT-6.2-Sol"
    assert by_id["gpt-6.2-sol"].reasoning_levels == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
        "ultra",
    ]
    assert by_id["gpt-5.5"].reasoning_levels == ["low", "medium", "high", "xhigh"]
    reasoning = driver.reasoning_levels(
        str(fake_bin), model="gpt-5.5", cache_dir=tmp_path / "cache"
    )
    assert reasoning.items == ["low", "medium", "high", "xhigh"]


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
