"""The conversation of a stopped or failed first turn is kept (Spec 29 section 6.5)."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness import fake_harness, leave, pause, started
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.conversation import Conversation
from vector_trading.services.chat.drivers import CodexDriver, OmpDriver, QwenDriver, SendRequest
from vector_trading.services.chat.drivers.base import Driver
from vector_trading.services.chat.store import ChatStore


class Token:
    """A cancel token the test sets."""

    cancelled = False


#: The first record of each CLI: the one that names the conversation.
FIRST: dict[str, tuple[type[Driver], Any]] = {
    "codex": (CodexDriver, lambda i: {"type": "thread.started", "thread_id": i}),
    "omp": (OmpDriver, lambda i: {"type": "session", "version": 3, "id": i}),
    "qwen": (QwenDriver, lambda i: {"type": "system", "subtype": "init", "session_id": i}),
}
REPLY: dict[str, list[dict[str, Any]]] = {
    "codex": [
        {"type": "item.completed", "item": {"id": "item_1", "type": "agent_message", "text": "ok"}},
        {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
    ],
    "omp": [
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "ok"}],
                "stopReason": "stop",
            },
        }
    ],
    "qwen": [{"type": "result", "is_error": False, "result": "ok"}],
}
RESUME = {"codex": "resume", "omp": "--resume", "qwen": "--resume"}
NAMES = sorted(FIRST)


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("VT_CANCEL_FILE", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)


@pytest.mark.parametrize("name", NAMES)
def test_a_driver_reports_the_conversation_before_the_turn_ends(name: str, tmp_path: Path) -> None:
    driver_class, first = FIRST[name]
    program = fake_harness(tmp_path, [first("conv-1"), pause(8)])
    token = Token()
    seen: list[str] = []

    def report(conversation_id: str) -> None:
        seen.append(conversation_id)
        token.cancelled = True

    request = SendRequest(prompt="hi", session_id="s", cancel_token=token, on_conversation=report)
    began = time.monotonic()
    with pytest.raises(CancelledError):
        list(driver_class().send(str(program), request))
    assert seen == ["conv-1"]
    assert time.monotonic() - began < 6


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("odd", [None, 7, "", "--yolo", {"id": "x"}, ["x"], "a b", "x" * 500])
def test_an_odd_conversation_id_is_not_taken(name: str, odd: Any, tmp_path: Path) -> None:
    """The id becomes a word of the next command line, so only an id is one."""
    driver_class, first = FIRST[name]
    program = fake_harness(tmp_path, [first(odd), *REPLY[name]])
    seen: list[str] = []
    request = SendRequest(prompt="hi", session_id="s", on_conversation=seen.append)
    events = list(driver_class().send(str(program), request))
    assert seen == []
    assert events[-1]["conversation_id"] is None
    assert events[-1]["response"] == "ok"


@pytest.fixture
def store(tmp_path: Path) -> ChatStore:
    return ChatStore(tmp_path / "chat.sqlite3")


def _run(store: ChatStore, session_id: str, driver: Driver, program: Path, **fields: Any) -> Any:
    """One turn as ``chat send`` runs it: the events, or the error, with the id kept."""
    session = store.get_session(session_id)
    assert session is not None
    conversation = Conversation(store, session, driver)
    request = SendRequest(
        prompt="hi", session_id=session.id, conversation_id=session.conversation_id, **fields
    )
    events: list[dict[str, Any]] = []
    try:
        events.extend(conversation.events(str(program), request))
    except Exception as exc:
        conversation.keep()
        return exc
    ended = events[-1]
    store.update_session(session.id, conversation_id=ended["conversation_id"])
    return events


@pytest.mark.parametrize("name", NAMES)
def test_the_turn_after_a_failed_first_turn_resumes_it(
    name: str, tmp_path: Path, store: ChatStore
) -> None:
    driver_class, first = FIRST[name]
    program = fake_harness(tmp_path, [first("conv-1"), leave(1)], [first("conv-1"), *REPLY[name]])
    session = store.create_session(harness=name, model="m")
    assert isinstance(_run(store, session.id, driver_class(), program), ConfigError)
    kept = store.get_session(session.id)
    assert kept is not None
    assert kept.conversation_id == "conv-1"

    events = _run(store, session.id, driver_class(), program)
    assert [e["event"] for e in events] == ["delta", "result"]
    argv = started(program)[1]["argv"]
    assert RESUME[name] in argv
    assert "conv-1" in argv


@pytest.mark.parametrize("name", NAMES)
def test_a_refused_id_of_a_cut_off_turn_starts_a_new_conversation_and_says_so(
    name: str, tmp_path: Path, store: ChatStore
) -> None:
    driver_class, first = FIRST[name]
    program = fake_harness(
        tmp_path,
        [first("conv-1"), leave(1)],
        [leave(1)],  # the CLI refuses the id: it ends before it names a conversation
        [first("conv-2"), *REPLY[name]],
        [first("conv-2"), *REPLY[name]],
    )
    session = store.create_session(harness=name, model="m")
    _run(store, session.id, driver_class(), program)
    events = _run(store, session.id, driver_class(), program)

    assert [e["event"] for e in events] == ["notice", "delta", "result"]
    assert "starts a new conversation" in events[0]["message"]
    starts = [s["argv"] for s in started(program)]
    assert "conv-1" in starts[1]
    assert "conv-1" not in starts[2]
    assert RESUME[name] not in starts[2]
    kept = store.get_session(session.id)
    assert kept is not None
    assert kept.conversation_id == "conv-2"
    # The next turn resumes the new conversation, and it is an ordinary one now.
    _run(store, session.id, driver_class(), program)
    assert "conv-2" in started(program)[3]["argv"]


def test_a_program_that_never_starts_keeps_the_id(tmp_path: Path, store: ChatStore) -> None:
    """A failure of both tries says nothing about the id, so it is still there for the next turn."""
    _, first = FIRST["omp"]
    program = fake_harness(tmp_path, [first("conv-1"), leave(1)], [leave(1)])
    session = store.create_session(harness="omp", model="m")
    for _ in range(3):
        assert isinstance(_run(store, session.id, OmpDriver(), program), ConfigError)
        kept = store.get_session(session.id)
        assert kept is not None
        assert kept.conversation_id == "conv-1"


@pytest.mark.parametrize("second", [[leave(1)], ["named", leave(1)]], ids=["silent", "named"])
def test_the_old_conversation_is_not_given_up_without_a_word(
    second: list[Any], tmp_path: Path, store: ChatStore
) -> None:
    """A second try that fails before its first event says nothing and changes nothing."""
    _, first = FIRST["omp"]
    again = [first("conv-2") if step == "named" else step for step in second]
    program = fake_harness(tmp_path, [first("conv-1"), leave(1)], [leave(1)], again)
    session = store.create_session(harness="omp", model="m")
    _run(store, session.id, OmpDriver(), program)
    cut = store.get_session(session.id)
    assert cut is not None
    conversation = Conversation(store, cut, OmpDriver())
    request = SendRequest(prompt="hi", session_id=cut.id, conversation_id=cut.conversation_id)
    events: list[dict[str, Any]] = []
    with pytest.raises(ConfigError):
        events.extend(conversation.events(str(program), request))
    conversation.keep()
    assert events == []
    assert len(started(program)) == 3
    kept = store.get_session(session.id)
    assert kept is not None
    assert kept.conversation_id == "conv-1"


def test_a_conversation_that_once_ended_well_is_never_given_up(
    tmp_path: Path, store: ChatStore
) -> None:
    _, first = FIRST["omp"]
    program = fake_harness(tmp_path, [first("conv-1"), *REPLY["omp"]], [leave(1)])
    session = store.create_session(harness="omp", model="m")
    _run(store, session.id, OmpDriver(), program)
    failed = _run(store, session.id, OmpDriver(), program)
    assert isinstance(failed, ConfigError)
    assert len(started(program)) == 2  # not tried again without the id
    kept = store.get_session(session.id)
    assert kept is not None
    assert kept.conversation_id == "conv-1"


def test_a_failure_after_the_resumed_conversation_opened_is_not_tried_again(
    tmp_path: Path, store: ChatStore
) -> None:
    _, first = FIRST["omp"]
    program = fake_harness(tmp_path, [first("conv-1"), leave(1)])
    session = store.create_session(harness="omp", model="m")
    _run(store, session.id, OmpDriver(), program)
    assert isinstance(_run(store, session.id, OmpDriver(), program), ConfigError)
    assert len(started(program)) == 2


def test_a_failure_after_an_event_is_not_a_refusal(tmp_path: Path, store: ChatStore) -> None:
    """The harness worked on the message, so sending it again could do the work twice."""
    _, first = FIRST["codex"]
    work = {"id": "item_0", "type": "command_execution", "command": "make", "status": "in_progress"}
    call = {"type": "item.started", "item": work}
    program = fake_harness(tmp_path, [first("conv-1"), leave(1)], [call, leave(1)])
    session = store.create_session(harness="codex", model="m")
    for _ in range(2):
        assert isinstance(_run(store, session.id, CodexDriver(), program), ConfigError)
    assert len(started(program)) == 2


def test_a_failed_turn_keeps_the_conversation_it_resumed(tmp_path: Path, store: ChatStore) -> None:
    _, first = FIRST["omp"]
    program = fake_harness(tmp_path, [first("conv-1"), *REPLY["omp"]], [first("conv-9"), leave(1)])
    session = store.create_session(harness="omp", model="m")
    _run(store, session.id, OmpDriver(), program)
    assert isinstance(_run(store, session.id, OmpDriver(), program), ConfigError)
    kept = store.get_session(session.id)
    assert kept is not None
    assert (kept.conversation_id, kept.conversation_cut) == ("conv-1", False)


def test_a_stop_is_not_a_refusal(tmp_path: Path, store: ChatStore) -> None:
    _, first = FIRST["omp"]
    program = fake_harness(tmp_path, [first("conv-1"), leave(1)], [pause(8)])
    session = store.create_session(harness="omp", model="m")
    _run(store, session.id, OmpDriver(), program)
    token = Token()
    timer = threading.Timer(0.4, lambda: setattr(token, "cancelled", True))
    timer.start()
    stopped = _run(store, session.id, OmpDriver(), program, cancel_token=token)
    assert isinstance(stopped, CancelledError)
    assert len(started(program)) == 2


def test_the_id_is_not_stored_when_the_session_moved_on(tmp_path: Path, store: ChatStore) -> None:
    """A harness change, another turn's id or a deleted session wins over the cut-off turn."""
    session = store.create_session(harness="omp", model="m")
    store.set_session_harness(session.id, "codex", "m", None)
    store.keep_conversation(session, "conv-omp")
    changed = store.get_session(session.id)
    assert changed is not None
    assert changed.conversation_id is None

    other = store.create_session(harness="omp", model="m")
    store.update_session(other.id, conversation_id="conv-good")
    store.keep_conversation(other, "conv-late")
    kept = store.get_session(other.id)
    assert kept is not None
    assert (kept.conversation_id, kept.conversation_cut) == ("conv-good", False)

    store.delete_session(other.id)
    store.keep_conversation(other, "conv-late")  # nothing to keep, and no error in its place
    assert store.get_session(other.id) is None


def test_the_mark_of_a_cut_off_conversation_is_private_and_ends(store: ChatStore) -> None:
    session = store.create_session(harness="omp", model="m")
    store.keep_conversation(session, "conv-1")
    cut = store.get_session(session.id)
    assert cut is not None
    assert cut.conversation_cut
    assert "conversation_cut" not in cut.to_dict()
    assert not store.update_session(session.id, conversation_id="conv-1").conversation_cut


def test_an_older_database_gets_the_new_columns(tmp_path: Path, store: ChatStore) -> None:
    session = store.create_session(harness="omp", model="m")
    with contextlib.closing(sqlite3.connect(store.db_path)) as conn, conn:
        conn.execute("ALTER TABLE sessions DROP COLUMN conversation_cut;")
    again = ChatStore(store.db_path)
    read = again.get_session(session.id)
    assert read is not None
    assert read.conversation_cut is False
