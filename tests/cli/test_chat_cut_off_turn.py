"""``vth chat send`` after a first turn that was stopped or failed (Spec 29 section 6, DRV-03)."""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness import fake_harness, leave, pause, started
from tests.python.fake_harness_plugin import made_harnesses
from tests.python.test_chat_conversation import NAMES, REPLY, first

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _stop_when_started(program: Path, cancel_file: Path) -> threading.Thread:
    """Press Stop a moment after the program of the turn runs."""

    def wait() -> None:
        deadline = time.monotonic() + 20
        while not started(program) and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.4)
        cancel_file.write_text("", encoding="utf-8")

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    return thread


def _show(pbt: Callable[..., Out], session_id: str) -> dict[str, Any]:
    return pbt("chat", "sessions", "show", session_id, "--json").json()["data"]


@pytest.mark.parametrize("name", NAMES)
def test_the_message_after_a_stopped_first_turn_resumes_it(
    pbt: Callable[..., Out], home: Path, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = fake_harness(
        home / "bin", [first("conv-1"), pause(20)], [first("conv-1"), *REPLY], name=name
    )
    seed_harness(home, name, program)
    cancel_file = home / "stop"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel_file))
    stopper = _stop_when_started(program, cancel_file)
    sent = pbt("chat", "send", "--harness", name, "--new", "--ndjson", "new", "hi")
    stopper.join()
    monkeypatch.delenv("VT_CANCEL_FILE")

    assert sent.lines()[-1]["error"]["code"] == "CANCELLED"
    assert not _alive(started(program)[0]["pid"])
    session_id = next(e for e in sent.lines() if "session" in e)["session"]["id"]
    assert _show(pbt, session_id)["session"]["conversation_id"] == "conv-1"

    again = pbt("chat", "send", session_id, "more", "--json")
    assert again.code == 0, again.stdout
    argv = started(program)[1]["argv"]
    assert "--resume" in argv
    assert "conv-1" in argv
    assert again.json()["data"]["message"]["content"] == "ok"


def test_a_failed_first_turn_keeps_its_conversation_and_a_refused_one_is_said(
    pbt: Callable[..., Out], home: Path
) -> None:
    program = fake_harness(
        home / "bin",
        [first("conv-1"), leave(1)],
        [leave(1)],
        [first("conv-2"), *REPLY],
        name="omp",
    )
    seed_harness(home, "omp", program)
    failed = pbt("chat", "send", "--harness", "omp", "--new", "--ndjson", "new", "hi")
    assert failed.lines()[-1]["error"]["code"] == "CONFIG_ERROR"
    session_id = next(e for e in failed.lines() if "session" in e)["session"]["id"]
    assert _show(pbt, session_id)["session"]["conversation_id"] == "conv-1"

    sent = pbt("chat", "send", session_id, "more", "--ndjson")
    assert sent.code == 0, sent.stdout
    notices = [e["message"] for e in sent.lines() if e["event"] == "notice"]
    assert notices == [
        "oh-my-pi did not open the conversation of the stopped turn, so this message starts a new "
        "conversation: it does not see the earlier messages"
    ]
    shown = _show(pbt, session_id)
    assert shown["session"]["conversation_id"] == "conv-2"
    assert [i["text"] for i in shown["items"] if i["kind"] == "notice"] == notices
    # One question, one answer: the second try is not a second message.
    assert [m["role"] for m in shown["messages"]] == ["user", "assistant", "user", "assistant"]
