"""The reply, the usage and the end of a codex turn (Spec 29 section 6.2).

The records have the shape of ``codex exec --json`` (0.177.3); their texts are made up.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, leave
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import SendRequest
from vector_trading.services.chat.drivers.codex import CodexDriver
from vector_trading.services.chat.store import ChatStore

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script")

START = {"type": "thread.started", "thread_id": "c-1"}
DONE = {"type": "turn.completed"}
FAILED = {"type": "turn.failed", "error": {"message": "the model stopped"}}
COMMAND = {
    "type": "item.completed",
    "item": {
        "id": "item_1",
        "type": "command_execution",
        "command": "ls",
        "aggregated_output": "a.txt",
        "exit_code": 0,
        "status": "completed",
    },
}


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CODEX_HOME", raising=False)


def message(item: Any, text: Any) -> dict[str, Any]:
    return {"type": "item.completed", "item": {"id": item, "type": "agent_message", "text": text}}


def delta(text: str, item: str | None = None) -> dict[str, Any]:
    record = {"type": "item/agentMessage/delta", "delta": text}
    return record if item is None else {**record, "item_id": item}


def usage(tokens_in: int, tokens_out: int, **more: Any) -> dict[str, Any]:
    counts = {"input_tokens": tokens_in, "output_tokens": tokens_out, **more}
    return {"type": "turn.completed", "usage": counts}


def _send(tmp_path: Path, *steps: Any, **fields: Any) -> list[dict[str, Any]]:
    program = fake_harness(tmp_path / "bin", list(steps))
    request = SendRequest(prompt="hi", session_id="s1", **fields)
    return list(CodexDriver().send(str(program), request))


def _reply(events: list[dict[str, Any]]) -> str:
    text = "".join(e["text"] for e in events if e["event"] == "delta")
    assert events[-1]["response"] == text
    return text


@pytest.mark.parametrize(
    ("steps", "reply"),
    [
        ([message("m1", "A"), COMMAND, message("m2", "B")], "A\n\nB"),
        ([message("m1", "A"), message("m2", "A")], "A\n\nA"),
        ([message("m1", "A"), message("m2", "AB")], "A\n\nAB"),
        ([message("m1", "A"), message("m1", "A")], "A"),
        ([delta("he"), delta("llo"), message("m1", "hello")], "hello"),
        ([delta("he"), message("m1", "hello")], "hello"),
        ([delta("hello "), message("m1", "hello")], "hello "),
        ([message("m1", "A"), delta("B"), delta("C"), message("m2", "BC")], "A\n\nBC"),
        ([delta("A", "m1"), message("m1", "A"), delta("B", "m2"), message("m2", "B")], "A\n\nB"),
        ([delta("A", "m1"), message("m1", "other")], "A"),
        ([delta("A"), message("m2", "B")], "A\n\nB"),
        ([message("m1", ""), message("m2", None), message(["x"], "B")], "B"),
        ([message(None, "A"), message(None, "B")], "A\n\nB"),
    ],
    ids=[
        "message-command-message",
        "same-words-twice",
        "a-later-one-that-starts-the-same",
        "one-item-twice",
        "deltas-then-the-same",
        "deltas-then-the-rest",
        "deltas-with-a-space",
        "message-then-deltas",
        "deltas-with-ids",
        "deltas-with-id-then-another-text",
        "deltas-of-a-message-never-finished",
        "odd-texts",
        "no-ids",
    ],
)
def test_every_message_is_kept_once(steps: list[Any], reply: str, tmp_path: Path) -> None:
    assert _reply(_send(tmp_path, START, *steps, DONE)) == reply


@pytest.mark.parametrize(
    ("end", "said"),
    [
        ([FAILED], "failed: the model stopped"),
        ([{"type": "turn.failed"}], "failed: the turn failed"),
        ([{"type": "turn.failed", "error": {}}], "failed: the turn failed"),
        ([{"type": "turn.failed", "error": "no quota"}], "failed: no quota"),
        ([{"type": "error", "message": "no quota"}], "failed: no quota"),
        ([{"type": "error"}], "failed: codex gave no reason"),
        ([{"type": "error", "message": "no quota"}, leave(3)], "exited with code 3: no quota"),
    ],
)
def test_a_failed_turn_is_an_error_after_some_text_too(
    end: list[Any], said: str, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError) as caught:
        _send(tmp_path, START, message("m1", "I will look"), *end)
    assert str(caught.value) == f"Harness 'codex' {said}"


def test_an_error_the_turn_got_over_is_none(tmp_path: Path) -> None:
    events = _send(
        tmp_path, START, {"type": "error", "message": "one tool failed"}, message("m1", "ok"), DONE
    )
    assert _reply(events) == "ok"


@pytest.mark.parametrize(
    "steps",
    [
        [START],
        [START, {"type": "turn.started"}],
        [{"type": "nothing vth knows"}],
        [START, {"type": "item.completed"}],
        [START, {"type": "item.completed", "item": {"id": 1, "type": ["agent_message"]}}],
        [START, {"type": "item.completed", "item": {"id": {}, "type": "command_execution"}}],
    ],
)
def test_a_stream_that_ends_without_a_reply_is_an_error(steps: list[Any], tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="failed: codex ended without a reply"):
        _send(tmp_path, *steps)


def test_a_huge_message_is_kept_whole(tmp_path: Path) -> None:
    text = "x" * 2_000_000
    assert _reply(_send(tmp_path, START, message("m1", text), DONE)) == text


# -- usage -----------------------------------------------------------------------------------


def test_the_usage_of_a_new_thread_is_its_total(tmp_path: Path) -> None:
    result = _send(tmp_path, START, message("m", "ok"), usage(3570, 418))[-1]
    assert result["usage"] == {"input_tokens": 3570, "output_tokens": 418}
    assert result["thread_usage"] == result["usage"]


def test_the_usage_of_a_resumed_thread_is_the_difference(tmp_path: Path) -> None:
    result = _send(
        tmp_path,
        START,
        message("m", "ok"),
        usage(7166, 759, reasoning_output_tokens=7, cached_input_tokens=None),
        conversation_id="c-1",
        thread_usage={"input_tokens": 3570, "output_tokens": 418, "cached_input_tokens": 1},
    )[-1]
    assert result["usage"] == {"input_tokens": 3596, "output_tokens": 341}
    assert result["thread_usage"]["input_tokens"] == 7166


@pytest.mark.parametrize(
    ("before", "thread"),
    [
        (None, "c-1"),
        ({}, "c-1"),
        ({"input_tokens": 9000, "output_tokens": 1}, "c-1"),
        ({"input_tokens": 1, "output_tokens": 9000}, "c-1"),
        ({"input_tokens": "1", "output_tokens": True}, "c-1"),
        ({"input_tokens": 1, "output_tokens": 1}, "c-0"),
    ],
    ids=["unknown", "empty", "fewer-in", "fewer-out", "odd", "another-thread"],
)
def test_a_resumed_thread_without_a_usable_total_has_no_usage(
    before: dict[str, Any] | None, thread: str, tmp_path: Path
) -> None:
    steps = [START, message("m", "ok"), usage(7166, 759)]
    result = _send(tmp_path, *steps, conversation_id=thread, thread_usage=before)[-1]
    assert result["usage"] is None
    assert result["thread_usage"] == {"input_tokens": 7166, "output_tokens": 759}


def test_the_store_gives_the_last_total_of_the_conversation(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="codex", model="m")
    assert store.thread_usage(session.id, "c-1") is None
    for total in ({"input_tokens": 1}, {"input_tokens": 2}):
        store.add_message(session.id, "assistant", "a", thread_usage=("c-1", total))
    store.add_message(session.id, "user", "q")
    store.add_message(session.id, "assistant", "a", thread_usage=("c-1", None))
    store.add_message(session.id, "assistant", "a", thread_usage=(None, {"input_tokens": 9}))
    assert store.thread_usage(session.id, "c-1") == {"input_tokens": 2}
    assert store.thread_usage(session.id, "c-2") is None
    assert store.thread_usage(session.id, None) is None
    assert store.thread_usage("another", "c-1") is None
    store.add_message(session.id, "assistant", "a", thread_usage=("c-2", {"input_tokens": 5}))
    assert store.thread_usage(session.id, "c-1") is None
    assert "thread_usage" not in store.get_messages(session.id)[0].to_dict()
