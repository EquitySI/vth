"""Attached files reach a harness that takes them, and no other (UX11-38).

A harness declares that it takes files; ``chat send`` refuses attachments for every other one. The
plugin gets the paths and puts them into its own words: its own tests hold which.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.python.fake_harness_plugin import NAMES, made_harnesses
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.harness_contract import Failure
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harnesses import get_driver

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

__all__ = ["made_harnesses"]

STREAM = [{"type": "result", "result": "seen", "session_id": "conv-c"}]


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


def test_only_a_harness_that_declares_it_takes_files() -> None:
    takers = {name for name in NAMES if get_driver(name).accepts_files}
    assert takers == {"claude", "codex"}
    assert Driver.accepts_files is False
    assert SendRequest(prompt="p", session_id="s").files == []


def test_a_harness_reads_the_files_folder(tmp_path: Path) -> None:
    files = _attached(tmp_path)
    script, log = _fake(tmp_path, STREAM)
    request = SendRequest(prompt="look", session_id="s", files=files, extra_args=["--x"])
    events = list(get_driver("claude").send(str(script), request))
    assert events[-1]["response"] == "seen"
    argv = _argv(log)
    assert argv[argv.index("--add-dir") + 1] == str(tmp_path / "attached")
    assert argv.count("--add-dir") == 1
    assert argv[-1] == "--x"


def test_a_turn_without_files_keeps_its_command_line(tmp_path: Path) -> None:
    script, log = _fake(tmp_path, STREAM)
    list(get_driver("claude").send(str(script), SendRequest(prompt="look", session_id="s")))
    assert "--add-dir" not in _argv(log)


def test_a_harness_that_takes_no_files_never_hears_of_them(tmp_path: Path) -> None:
    script, log = _fake(tmp_path, STREAM)
    request = SendRequest(prompt="look", session_id="s", files=_attached(tmp_path))
    list(get_driver("pi").send(str(script), request))
    assert _argv(log) == ["-p", "look"]


def test_a_plugin_that_refuses_a_file_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, log = _fake(tmp_path, STREAM)
    driver = get_driver("codex")
    assert isinstance(driver, PluginDriver)
    refused = Failure("said", "a picture path with a comma is not taken")
    monkeypatch.setattr(type(driver.harness), "start", lambda _self, _turn: refused)
    request = SendRequest(prompt="look", session_id="s", files=_attached(tmp_path))
    with pytest.raises(ConfigError, match="a comma is not taken"):
        list(driver.send(str(script), request))
    assert not log.exists()
