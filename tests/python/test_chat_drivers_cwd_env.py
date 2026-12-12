"""Every chat driver runs its harness in the requested directory with extra environment.

A bot turn sets ``SendRequest.cwd`` to the bot directory and ``SendRequest.env`` to the ``VT_BOT_*``
variables; a plain turn leaves both unset and the child inherits the parent's directory and
environment as before. Each driver also names the instruction file its harness reads.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.chat.drivers.agy import AntigravityDriver
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.drivers.claude import ClaudeDriver
from vector_trading.services.chat.drivers.codex import CodexDriver
from vector_trading.services.chat.drivers.devin import DevinDriver
from vector_trading.services.chat.drivers.grok import GrokDriver
from vector_trading.services.chat.drivers.omp import OmpDriver
from vector_trading.services.chat.drivers.opencode import OpencodeDriver
from vector_trading.services.chat.drivers.pi import PiDriver
from vector_trading.services.chat.drivers.qwen import QwenDriver

DRIVERS: list[type[Driver]] = [
    AntigravityDriver,
    ClaudeDriver,
    CodexDriver,
    DevinDriver,
    GrokDriver,
    OmpDriver,
    OpencodeDriver,
    PiDriver,
    QwenDriver,
]

DRIVER_IDS = [driver_class.__name__ for driver_class in DRIVERS]

# One successful reply in each harness's own protocol, so the fake CLI looks like the real one.
PROTOCOL_EVENTS: dict[str, list[str]] = {
    "agy": [
        json.dumps(
            {
                "event": "result",
                "result": {
                    "conversation_id": "conv-agy",
                    "response": "ok",
                    "status": "SUCCESS",
                },
            }
        )
    ],
    "claude": [
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": "ok",
                "session_id": "sess-claude",
            }
        )
    ],
    "codex": [
        json.dumps(
            {
                "type": "result",
                "result": {
                    "conversation_id": "conv-codex",
                    "response": "ok",
                    "status": "SUCCESS",
                },
            }
        )
    ],
    "devin": [json.dumps({"session_id": "sess-devin", "text": "ok"})],
    "grok": [
        json.dumps({"type": "text", "sessionId": "sess-grok", "data": "ok"}),
        json.dumps({"type": "end", "sessionId": "sess-grok"}),
    ],
    "omp": [
        json.dumps(
            {
                "type": "result",
                "result": {
                    "conversation_id": "conv-omp",
                    "response": "ok",
                    "status": "SUCCESS",
                },
            }
        )
    ],
    "opencode": [
        json.dumps(
            {
                "type": "text",
                "sessionID": "sess-opencode",
                "part": {"id": "part-1", "text": "ok"},
            }
        )
    ],
    "pi": [
        json.dumps({"type": "session", "version": 3, "id": "sess-pi", "cwd": "/work"}),
        json.dumps(
            {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "ok"}],
                    "stopReason": "stop",
                },
            }
        ),
    ],
    "qwen": [
        json.dumps(
            {
                "type": "result",
                "session_id": "sess-qwen",
                "is_error": False,
                "result": "ok",
            }
        )
    ],
}

INSTRUCTION_FILES: dict[str, str] = {
    "agy": "AGENTS.md",
    "claude": "CLAUDE.md",
    "codex": "AGENTS.md",
    "devin": "AGENTS.md",
    "grok": "AGENTS.md",
    "omp": "AGENTS.md",
    "opencode": "AGENTS.md",
    "pi": "AGENTS.md",
    "qwen": "QWEN.md",
}


def _make_fake_cli(directory: Path, harness: str, record_file: Path) -> str:
    """Write an executable Python script that records its start and prints a reply."""
    script = directory / f"fake-{harness}"
    lines = [
        f"#!{sys.executable}",
        "import json",
        "import os",
        "import sys",
        "",
        f"with open({json.dumps(str(record_file))}, 'w', encoding='utf-8') as handle:",
        "    json.dump(",
        "        {",
        '            "cwd": os.getcwd(),',
        '            "bot_id": os.environ.get("VT_BOT_ID"),',
        '            "inherited": os.environ.get("VT_DRIVER_TEST_INHERITED"),',
        '            "argv": sys.argv,',
        "        },",
        "        handle,",
        "    )",
        "",
    ]
    lines.extend(
        f"sys.stdout.write({json.dumps(event + chr(10))})" for event in PROTOCOL_EVENTS[harness]
    )
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _send(
    driver_class: type[Driver], binary_path: str, record_file: Path, request: SendRequest
) -> dict[str, Any]:
    events = list(driver_class().send(binary_path, request))
    assert events[-1]["event"] == "result", events
    return json.loads(record_file.read_text(encoding="utf-8"))


@pytest.mark.parametrize("driver_class", DRIVERS, ids=DRIVER_IDS)
def test_cwd_and_env_reach_the_harness(
    driver_class: type[Driver], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = driver_class().name
    workdir = tmp_path / "bot"
    workdir.mkdir()
    record_file = tmp_path / f"{harness}-record.json"
    binary_path = _make_fake_cli(tmp_path, harness, record_file)
    monkeypatch.setenv("VT_DRIVER_TEST_INHERITED", "kept")

    record = _send(
        driver_class,
        binary_path,
        record_file,
        SendRequest(
            prompt="hi",
            session_id="s_1",
            cwd=workdir,
            env={"VT_BOT_ID": "analyst"},
        ),
    )

    assert record["cwd"] == str(workdir.resolve())
    assert record["bot_id"] == "analyst"
    assert record["inherited"] == "kept", "the request environment must extend, not replace, ours"
    assert "hi" in record["argv"]


@pytest.mark.parametrize("driver_class", DRIVERS, ids=DRIVER_IDS)
def test_without_cwd_and_env_the_old_behaviour_holds(
    driver_class: type[Driver], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = driver_class().name
    record_file = tmp_path / f"{harness}-record.json"
    binary_path = _make_fake_cli(tmp_path, harness, record_file)
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.delenv("VT_DRIVER_TEST_INHERITED", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))

    request = SendRequest(prompt="hi", session_id="s_1")
    assert request.cwd is None
    assert request.env is None

    record = _send(driver_class, binary_path, record_file, request)

    if harness == "devin":
        neutral = home / ".local" / "share" / "devin"
        assert record["cwd"] == str(neutral.resolve())
    else:
        assert record["cwd"] == str(Path.cwd().resolve())
    assert record["bot_id"] is None
    assert record["inherited"] is None
    assert "hi" in record["argv"]


def test_base_driver_default_instruction_file() -> None:
    assert Driver.instruction_file == "AGENTS.md"


@pytest.mark.parametrize("driver_class", DRIVERS, ids=DRIVER_IDS)
def test_instruction_file_per_driver(driver_class: type[Driver]) -> None:
    harness = driver_class().name
    expected = INSTRUCTION_FILES[harness]
    assert driver_class.instruction_file == expected
    assert driver_class().instruction_file == expected
