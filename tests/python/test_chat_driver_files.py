"""Attached files reach the harness through its own flags (UX11-38).

``claude`` gets ``--add-dir`` for the folder that holds the files, so its Read tool may open
them; ``codex`` gets each picture as ``--image=<path>`` on both send forms. Every other driver
says it takes no files, and ``chat send`` refuses attachments for it. The fake harnesses below
replay recorded streams; nothing reaches a network or an account.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.chat import drivers
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.drivers.claude import ClaudeDriver
from vector_trading.services.chat.drivers.codex import CodexDriver

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")

CLAUDE_STREAM = [
    {"type": "system", "subtype": "init", "session_id": "conv-c"},
    {"type": "result", "result": "seen", "session_id": "conv-c", "is_error": False},
]
CODEX_STREAM = [
    {"type": "thread.started", "thread_id": "conv-x"},
    {
        "type": "item.completed",
        "item": {"id": "i1", "type": "agent_message", "text": "seen"},
    },
    {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
]


def _fake(directory: Path, stream: list[dict[str, object]]) -> tuple[Path, Path]:
    log = directory / "argv.jsonl"
    script = directory / "fake-harness"
    lines = "\n".join(json.dumps(frame) for frame in stream)
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"sys.stdout.write({lines!r} + '\\n')\n",
        encoding="utf-8",
    )
    script.chmod(0o700)
    return script, log


def _attached(tmp_path: Path) -> list[Path]:
    folder = tmp_path / "attached"
    folder.mkdir()
    picture = folder / "chart.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    notes = folder / "notes.txt"
    notes.write_text("n\n")
    return [notes, picture]


def _argv(log: Path) -> list[str]:
    return list(json.loads(log.read_text(encoding="utf-8").splitlines()[-1]))


def test_only_claude_and_codex_take_files() -> None:
    takers = set()
    for name in drivers.__all__:
        found = getattr(drivers, name)
        if isinstance(found, type) and issubclass(found, Driver) and found is not Driver:
            if found is drivers.PlannedDriver:
                continue
            if found().accepts_files:
                takers.add(found().name)
    assert takers == {"claude", "codex"}
    assert SendRequest(prompt="p", session_id="s").files == []


def test_claude_reads_the_files_folder(tmp_path: Path) -> None:
    files = _attached(tmp_path)
    script, log = _fake(tmp_path, CLAUDE_STREAM)
    request = SendRequest(prompt="look", session_id="s", files=files, extra_args=["--x"])
    events = list(ClaudeDriver().send(str(script), request))
    assert events[-1]["response"] == "seen"
    argv = _argv(log)
    assert argv[argv.index("--add-dir") + 1] == str(tmp_path / "attached")
    assert argv.count("--add-dir") == 1
    assert argv[argv.index("--add-dir") + 2].startswith("--")
    assert argv[-1] == "--x"


def test_claude_without_files_keeps_its_command_line(tmp_path: Path) -> None:
    script, log = _fake(tmp_path, CLAUDE_STREAM)
    list(ClaudeDriver().send(str(script), SendRequest(prompt="look", session_id="s")))
    assert "--add-dir" not in _argv(log)


@pytest.mark.parametrize("conversation", [None, "conv-x"])
def test_codex_gets_each_picture_as_an_image(tmp_path: Path, conversation: str | None) -> None:
    notes, picture = _attached(tmp_path)
    script, log = _fake(tmp_path, CODEX_STREAM)
    request = SendRequest(
        prompt="look",
        session_id="s",
        model="gpt-5",
        conversation_id=conversation,
        files=[notes, picture],
    )
    events = list(CodexDriver().send(str(script), request))
    assert events[-1]["response"] == "seen"
    argv = _argv(log)
    images = [word for word in argv if word.startswith("--image")]
    assert images == [f"--image={picture}"]
    after = argv[argv.index(images[0]) + 1]
    assert after.startswith("--")
    assert argv[-1] == "look"
    if conversation is not None:
        assert argv[:2] == ["exec", "resume"]
        assert argv[-2] == conversation


def test_codex_refuses_an_image_path_with_a_comma(tmp_path: Path) -> None:
    folder = tmp_path / "a,b"
    folder.mkdir()
    picture = folder / "chart.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    script, log = _fake(tmp_path, CODEX_STREAM)
    request = SendRequest(prompt="look", session_id="s", model="gpt-5", files=[picture])
    with pytest.raises(ConfigError):
        list(CodexDriver().send(str(script), request))
    assert not log.exists()
