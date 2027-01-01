"""Every harness runs in the requested directory with extra environment.

A bot turn sets ``SendRequest.cwd`` to the bot directory and ``SendRequest.env`` to the ``VT_BOT_*``
variables; a plain turn leaves both unset and the child inherits the parent's directory and
environment as before. Each harness also names the instruction file it reads.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness_plugin import NAMES, made_harnesses
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harnesses import get_driver

__all__ = ["made_harnesses"]

pytestmark = pytest.mark.usefixtures("made_harnesses")

REPLY = [{"type": "result", "result": "ok", "session_id": "c-1"}]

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
    lines.extend(f"sys.stdout.write({json.dumps(json.dumps(event) + chr(10))})" for event in REPLY)
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _send(
    harness: str, binary_path: str, record_file: Path, request: SendRequest
) -> dict[str, Any]:
    events = list(get_driver(harness).send(binary_path, request))
    assert events[-1]["event"] == "result", events
    return json.loads(record_file.read_text(encoding="utf-8"))


@pytest.mark.parametrize("harness", NAMES)
def test_cwd_and_env_reach_the_harness(
    harness: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = tmp_path / "bot"
    workdir.mkdir()
    record_file = tmp_path / f"{harness}-record.json"
    binary_path = _make_fake_cli(tmp_path, harness, record_file)
    monkeypatch.setenv("VT_DRIVER_TEST_INHERITED", "kept")

    record = _send(
        harness,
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


@pytest.mark.parametrize("harness", NAMES)
def test_without_cwd_and_env_the_old_behaviour_holds(
    harness: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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

    record = _send(harness, binary_path, record_file, request)

    assert record["cwd"] == str(Path.cwd().resolve())
    assert record["bot_id"] is None
    assert record["inherited"] is None
    assert "hi" in record["argv"]


def test_a_harness_with_a_folder_of_its_own_runs_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A declared folder below the home is made and used, but never in place of a bot's own."""
    record_file = tmp_path / "record.json"
    binary_path = _make_fake_cli(tmp_path, "devin", record_file)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    driver = get_driver("devin")
    assert isinstance(driver, PluginDriver)
    monkeypatch.setattr(type(driver.harness), "folder", ".local/share/made-up")

    plain = _send("devin", binary_path, record_file, SendRequest(prompt="hi", session_id="s_1"))
    assert plain["cwd"] == str((home / ".local/share/made-up").resolve())
    asked = SendRequest(prompt="hi", session_id="s_1", cwd=tmp_path)
    assert _send("devin", binary_path, record_file, asked)["cwd"] == str(tmp_path.resolve())


def test_base_driver_default_instruction_file() -> None:
    assert Driver.instruction_file == "AGENTS.md"


@pytest.mark.parametrize("harness", NAMES)
def test_instruction_file_per_driver(harness: str) -> None:
    assert get_driver(harness).instruction_file == INSTRUCTION_FILES[harness]
