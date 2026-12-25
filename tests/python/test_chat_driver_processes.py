"""What a chat turn leaves behind: no process after a stop, and no crash after an unreadable line.

Spec 29 section 2.3 (stop) and section 2 (the stream of a harness).
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, pause, started
from tests.python.test_chat_conversation import FIRST, NAMES, REPLY
from vector_trading.errors import CancelledError
from vector_trading.services.chat.drivers.base import (
    SendRequest,
    terminate_process_tree,
)
from vector_trading.services.chat.harnesses import get_driver

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")

#: One record of text before the turn ends.
_TEXT: dict[str, dict[str, Any]] = {
    "codex": {"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": "a"}},
    "omp": {
        "type": "message_update",
        "assistantMessageEvent": {"type": "text_delta", "delta": "a"},
    },
    "qwen": {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "a"},
        },
    },
}

#: A child that keeps the output open and does not end on the first signal.
_STUBBORN = (
    "import signal,sys,time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "open(sys.argv[1], 'w').write('ready')\n"
    "time.sleep(20)\n"
)


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("VT_CANCEL_FILE", raising=False)


def _first(name: str) -> dict[str, Any]:
    return dict(FIRST[name][1]("c-1"))


def _runs(pid: int) -> bool:
    """True for a process that runs; one that ended and only waits to be read does not."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    with contextlib.suppress(OSError):
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    return True


def _ended(pid: int, within: float = 5.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if not _runs(pid):
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("leader_waits", [True, False])
def test_a_child_that_ignores_the_first_signal_is_ended_too(
    leader_waits: bool, tmp_path: Path
) -> None:
    ready = tmp_path / "ready"
    child = tmp_path / "child"
    parent = (
        "import subprocess,sys,time\n"
        "c = subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]])\n"
        "open(sys.argv[3], 'w').write(str(c.pid))\n" + ("time.sleep(20)\n" if leader_waits else "")
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", parent, _STUBBORN, str(ready), str(child)],
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        if not leader_waits:
            os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
        terminate_process_tree(proc)
        assert _ended(int(child.read_text()))
        assert proc.wait(timeout=5) is not None
    finally:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)


def test_a_program_whose_exit_was_read_gets_no_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = subprocess.Popen([sys.executable, "-c", ""], start_new_session=True)
    proc.wait()
    sent: list[Any] = []
    monkeypatch.setattr(os, "killpg", lambda *args: sent.append(args))
    terminate_process_tree(proc)
    assert sent == []


@pytest.mark.parametrize("name", NAMES)
def test_a_stopped_turn_leaves_no_process(name: str, tmp_path: Path) -> None:
    program = fake_harness(tmp_path / "bin", [_first(name), pause(20)])
    driver = get_driver(name)
    threading.Timer(0.8, driver.cancel).start()
    with pytest.raises(CancelledError):
        list(driver.send(str(program), SendRequest(prompt="hi", session_id="s1")))
    assert _ended(started(program)[0]["pid"])


@pytest.mark.parametrize("name", NAMES)
def test_a_turn_nobody_reads_to_its_end_leaves_no_process(name: str, tmp_path: Path) -> None:
    program = fake_harness(tmp_path / "bin", [_first(name), _TEXT[name], pause(20)])
    events: Any = get_driver(name).send(str(program), SendRequest(prompt="hi", session_id="s1"))
    next(events)
    events.close()
    assert _ended(started(program)[0]["pid"])


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    "line",
    [
        b"\xff\xfe\x00broken\n",
        b'{"type":\n',
        b"[" * 200_000 + b"\n",
        b'{"type":' + b"9" * 5000 + b"}\n",
        b"[1, 2]\n",
        b'{"type":["x"]}\n',
        b'{"type":"' + b"x" * 3_000_000 + b'"}\n',
        b"{}\n",
    ],
    ids=["bytes", "cut", "deep", "number", "list", "odd-type", "huge", "empty"],
)
def test_an_unreadable_line_does_not_end_the_turn(name: str, line: bytes, tmp_path: Path) -> None:
    program = fake_harness(tmp_path / "bin", [_first(name), line, *REPLY[name]])
    events = list(get_driver(name).send(str(program), SendRequest(prompt="hi", session_id="s1")))
    assert events[-1]["event"] == "result"
    assert events[-1]["response"]


def test_a_record_after_a_byte_order_mark_is_read() -> None:
    from vector_trading.services.chat.drivers.base import read_record

    assert read_record("\ufeff" + json.dumps({"type": "a"}) + "\r\n") == {"type": "a"}
