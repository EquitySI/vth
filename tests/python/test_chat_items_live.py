"""The rows of a turn that runs: stored while it runs, and read back by another window."""

from __future__ import annotations

import contextlib
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.chat import ChatStore
from vector_trading.services.chat.items import Transcript, session_items
from vector_trading.services.chat.records import stamp


def _clock() -> datetime:
    return datetime(2026, 12, 19, 8, 30, tzinfo=UTC)


def _running_question(tmp_path: Path, **work: Any) -> tuple[Path, str, str]:
    """A stored question whose turn left a call running, and what the chat's work says."""
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="claude", model="haiku", title="t")
    asked = store.add_message(session.id, role="user", content="one")
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "tool", "key": "d", "name": "Read", "state": "done"})
    transcript.add({"event": "tool", "key": "t", "name": "Bash", "input": "ls"})
    transcript.save(store.db_path, asked.id)
    beat = stamp(_clock())
    stored = {
        "state": "working",
        "beat": beat,
        "pid": 2**30,
        "turn": asked.id,
        "since": beat,
        **work,
    }
    store.change_work(session.id, lambda _work: stored)
    return store.db_path, session.id, asked.id


@pytest.mark.parametrize(
    ("work", "age", "state"),
    [
        ({}, 1, "running"),
        ({}, 31, "failed"),  # killed: no heartbeat and no process
        ({"state": "done"}, 1, "failed"),
        ({"state": "failed"}, 1, "failed"),
        ({"turn": "m_later"}, 1, "failed"),
    ],
)
def test_a_running_call_of_a_turn_that_no_longer_runs_is_given_as_failed(
    tmp_path: Path, work: dict[str, Any], age: int, state: str
) -> None:
    db_path, session, asked = _running_question(tmp_path, **work)

    found = session_items(db_path, session, _clock() + timedelta(seconds=age))

    assert [(i["message_id"], i["state"]) for i in found] == [(asked, "done"), (asked, state)]


def test_rows_are_stored_again_only_after_a_change(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="claude", model="haiku", title="t")
    asked = store.add_message(session.id, role="user", content="one")
    transcript = Transcript(home=None, clock=_clock)

    def stored() -> list[str]:
        """The ids of the stored rows, which are then taken away: a new write puts them back."""
        found = [item["id"] for item in session_items(store.db_path, session.id)]
        with contextlib.closing(sqlite3.connect(store.db_path)) as conn, conn:
            conn.execute("UPDATE messages SET items_json = NULL;")
        return found

    transcript.save_changed(store.db_path, asked.id)
    assert stored() == []
    transcript.add({"event": "tool", "key": "t", "name": "Bash"})
    transcript.save_changed(store.db_path, asked.id)
    assert stored() == ["1"]
    transcript.save_changed(store.db_path, asked.id)
    assert stored() == []
    transcript.add({"event": "tool", "key": "t", "state": "done"})
    transcript.save_changed(store.db_path, asked.id)
    assert stored() == ["1"]


def test_a_write_of_the_rows_that_fails_is_done_again(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat.sqlite3")
    session = store.create_session(harness="claude", model="haiku", title="t")
    asked = store.add_message(session.id, role="user", content="one")
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "reasoning", "text": "r"})

    with pytest.raises(sqlite3.Error):
        transcript.save_changed(tmp_path / "missing" / "chat.sqlite3", asked.id)
    transcript.save_changed(store.db_path, asked.id)

    assert [item["text"] for item in session_items(store.db_path, session.id)] == ["r"]
