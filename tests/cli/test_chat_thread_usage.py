"""``vth chat send`` stores the tokens of one turn, not of the conversation (Spec 29 section 6.2).

vth keeps the last total of a conversation and gives it to the plugin, which takes the difference.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness import fake_harness, leave
from tests.python.fake_harness_plugin import made_harnesses

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

START = {"type": "system", "session_id": "c-1"}
REPLY = {"type": "text", "text": "ok"}


def _done(tokens_in: int, tokens_out: int) -> dict[str, Any]:
    """The program says the tokens of the whole conversation, never those of one turn."""
    total = {"input_tokens": tokens_in, "output_tokens": tokens_out}
    return {"type": "result", "thread_usage": total}


def test_each_message_has_the_tokens_of_its_own_turn(pbt: Callable[..., Out], home: Path) -> None:
    program = fake_harness(
        home / "bin",
        [START, REPLY, _done(3570, 418)],
        [START, REPLY, _done(7166, 759)],
        [START, leave(1)],
        [START, REPLY, _done(9000, 1000)],
        [START, REPLY, _done(10, 1)],
        name="codex",
    )
    seed_harness(home, "codex", program)
    first = pbt("chat", "send", "--harness", "codex", "--new", "--json", "new", "one").json()[
        "data"
    ]
    session_id = first["session"]["id"]
    assert "thread_usage" not in str(first)
    codes = [pbt("chat", "send", session_id, "more", "--json").code for _ in range(4)]
    assert codes == [0, 1, 0, 0]

    shown = pbt("chat", "sessions", "show", session_id, "--json").json()["data"]
    assert "thread_usage" not in str(shown)
    replies = [m["usage"] for m in shown["messages"] if m["role"] == "assistant"]
    assert replies == [
        {"input_tokens": 3570, "output_tokens": 418},
        {"input_tokens": 3596, "output_tokens": 341},
        None,  # the reply that says the turn failed
        # The tokens of the failed turn fall into the next one.
        {"input_tokens": 1834, "output_tokens": 241},
        None,  # the total went down
    ]
