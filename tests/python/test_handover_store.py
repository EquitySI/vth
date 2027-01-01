"""Hand-overs in the chat database: a database and rows from before, a running turn, and when the
chat of a hand-over is stored."""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.chat import ChatStore, get_db_path, handover
from vector_trading.services.chat.items import Transcript, session_items

NOW = datetime(2026, 12, 19, 8, 30, tzinfo=UTC)
STAMP = "2026-12-19T08:30:00Z"


def command(words: str, bot: str = "scout") -> str:
    return shlex.join(["vth", "chat", "send", "--bot", bot, "--new", "--", "new", words])


def stored_items(db: Path, message: str) -> list[dict[str, Any]]:
    with sqlite3.connect(db) as conn:
        [raw] = conn.execute("SELECT items_json FROM messages WHERE id = ?;", (message,)).fetchone()
    return list(json.loads(raw))


def _old_database(db: Path, items: list[dict[str, Any]]) -> None:
    """The chat tables as the version before this one made them, with a question of an agent."""
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as conn:
        conn.executescript(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, harness TEXT NOT NULL, model TEXT "
            "NOT NULL, conversation_id TEXT, title TEXT NOT NULL, created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, reasoning TEXT, bot_id TEXT, schedule_id TEXT, home "
            "INTEGER NOT NULL DEFAULT 0, home_until TEXT, conversation_cut INTEGER NOT NULL "
            "DEFAULT 0, work_json TEXT);"
            "CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES "
            "sessions(id) ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL, "
            "created_at TEXT NOT NULL, usage TEXT, harness TEXT, model TEXT, context_json "
            "TEXT, items_json TEXT, thread_usage TEXT, files_json TEXT, by_agent INTEGER);"
        )
        conn.execute(
            "INSERT INTO sessions VALUES "
            "('s_1','claude','m',NULL,'t',?,?,NULL,'father',NULL,0,NULL,0,NULL);",
            (STAMP, STAMP),
        )
        conn.execute(
            "INSERT INTO messages VALUES "
            "('m_1','s_1','user','ask',?,NULL,NULL,NULL,NULL,?,NULL,NULL,1);",
            (STAMP, json.dumps(items)),
        )


def _old_item(at: str, text: str, name: str = "scout", state: str = "replied") -> dict[str, Any]:
    return {"id": at, "kind": "agent", "at": STAMP, "name": name, "text": text, "state": state}


def test_an_old_database_and_its_rows_are_read_and_nothing_is_rewritten(tmp_path: Path) -> None:
    db = get_db_path(tmp_path)
    cut = command("a very long task " * 5)[:60] + "…"
    items = [
        _old_item("1", command("Check it")),
        _old_item("2", "cat x | " + command("-")),
        _old_item("3", cut, state="failed"),
        _old_item("4", "Read every file", name="general-purpose"),
        _old_item("5", "vth chat send is broken, find out why", name="general-purpose"),
        {"id": "6", "kind": "tool", "at": STAMP, "name": "Bash", "input": command("x")},
    ]
    _old_database(db, items)

    store = ChatStore(db)
    shown = session_items(db, "s_1", home=tmp_path)

    assert [item["text"] for item in shown[:5]] == [
        "Check it",
        "A message to scout",
        cut.split("'", 1)[1],  # what the row still holds of the message
        "Read every file",
        "vth chat send is broken, find out why",
    ]
    assert [item["session_id"] for item in shown[:5]] == [None] * 5
    assert "session_id" not in shown[5]  # a tool call keeps its command
    assert shown[5]["input"] == command("x")
    assert stored_items(db, "m_1") == items, "nothing stored is rewritten"
    assert handover.senders(store.db_path, "s_1") == {"m_1": {"bot_id": None, "session_id": None}}


def _chat_of_father(home: Path) -> tuple[ChatStore, str, str]:
    store = ChatStore(get_db_path(home))
    chat = store.create_session("claude", "haiku", bot_id="father")
    question = store.add_message(chat.id, "user", "ask the team")
    return store, chat.id, question.id


@pytest.mark.parametrize(
    "prompt",
    [
        "Read the orders. When you are done, use vth chat send to report.\n" + "Detail. " * 300,
        "vth chat send is how you report back.\n" + "Detail. " * 300,
    ],
    ids=["in-a-sentence", "first-words"],
)
def test_a_long_prompt_that_only_names_the_send_keeps_its_words(
    prompt: str, tmp_path: Path
) -> None:
    store, chat, turn = _chat_of_father(tmp_path)
    transcript = _transcript(store, chat, turn)
    streamed = transcript.add(
        {"event": "agent", "key": "a", "name": "general-purpose", "text": prompt}
    )
    transcript.save(store.db_path, turn)
    [stored] = session_items(store.db_path, chat)

    assert streamed is not None
    assert streamed["text"] == stored["text"] and stored["text"].startswith(prompt[:60])


@pytest.mark.parametrize(
    "text",
    [
        "vth chat send --new -- new 'a very long task…",
        "cd /tmp && vth chat send --new 'a very long task…",
        "bash -lc 'vth chat send --new \"a very long task…",
    ],
    ids=["plain", "after-cd", "in-a-shell"],
)
def test_an_old_command_cut_before_its_bot_is_not_the_text(text: str, tmp_path: Path) -> None:
    db = get_db_path(tmp_path)
    _old_database(db, [_old_item("1", text)])

    ChatStore(db)
    [item] = session_items(db, "s_1", home=tmp_path)

    assert item["text"] == "a very long task…"


def _sent(store: ChatStore, sender: str, turn: str, words: str, answer: str | None) -> str:
    chat = store.create_session("claude", "haiku", bot_id="scout")
    store.add_message(chat.id, "user", words, by_agent=True, sender=("father", sender, turn))
    if answer is not None:
        store.add_message(chat.id, "assistant", answer)
    return chat.id


def _transcript(store: ChatStore, sender: str, turn: str) -> Transcript:
    return Transcript(
        home=None,
        clock=lambda: NOW,
        opened=lambda: handover.questions_of(store.db_path, sender, turn),
    )


def test_a_running_turn_gets_the_chat_as_soon_as_it_is_there(tmp_path: Path) -> None:
    store, chat, turn = _chat_of_father(tmp_path)
    transcript = _transcript(store, chat, turn)
    transcript.add(
        {"event": "agent", "key": "a", "name": "scout", "text": "cat x | " + command("-")}
    )
    transcript.save_changed(store.db_path, turn)
    work = {"state": "working", "activity": "agent", "since": STAMP, "beat": STAMP}
    store.change_work(chat, lambda _: {**work, "pid": os.getpid(), "turn": turn})

    [before] = session_items(store.db_path, chat, now=NOW)
    opened = _sent(store, chat, turn, "Check it", answer=None)
    [after] = session_items(store.db_path, chat, now=NOW)

    assert (before["text"], before["session_id"]) == ("A message to scout", None)
    assert (after["text"], after["session_id"]) == ("Check it", opened)
    assert stored_items(store.db_path, turn)[0]["asked"] is None, "a guess is not stored"


def test_only_a_chat_its_output_proves_is_stored_before_the_turn_ends(tmp_path: Path) -> None:
    store, chat, turn = _chat_of_father(tmp_path)
    first = _sent(store, chat, turn, "Check it", answer="no gaps")
    transcript = _transcript(store, chat, turn)
    for key, said in (("a", "no gaps"), ("b", "other")):
        transcript.add({"event": "agent", "key": key, "name": "scout", "text": command("Check it")})
        transcript.add({"event": "agent", "key": key, "state": "done", "output": said})
    transcript.save_changed(store.db_path, turn)

    proven, unsure = stored_items(store.db_path, turn)
    assert proven["asked"] is not None and unsure["asked"] is None

    second = _sent(store, chat, turn, "Check it", answer="other")
    transcript.save(store.db_path, turn)
    assert [item["session_id"] for item in session_items(store.db_path, chat)] == [first, second]


def test_a_read_that_fails_while_the_turn_runs_is_done_again(tmp_path: Path) -> None:
    store, chat, turn = _chat_of_father(tmp_path)
    opened = _sent(store, chat, turn, "Check it", answer="done")
    broken = [sqlite3.OperationalError("database is locked")]

    def read() -> list[handover.Question]:
        if broken:
            raise broken.pop()
        return handover.questions_of(store.db_path, chat, turn)

    transcript = Transcript(home=None, clock=lambda: NOW, opened=read)
    transcript.add({"event": "agent", "key": "a", "name": "scout", "text": command("Check it")})
    streamed = transcript.add({"event": "agent", "key": "a", "state": "done", "output": "done"})
    assert streamed is not None and streamed["session_id"] is None

    transcript.save(store.db_path, turn)

    assert session_items(store.db_path, chat)[0]["session_id"] == opened


@pytest.mark.parametrize("words", ["é" * 3000, "x" * 6000], ids=["multibyte", "long"])
def test_a_long_message_is_cut_and_still_finds_its_chat(words: str, tmp_path: Path) -> None:
    store, chat, turn = _chat_of_father(tmp_path)
    opened = _sent(store, chat, turn, words, answer="done")
    transcript = _transcript(store, chat, turn)
    transcript.add({"event": "agent", "key": "a", "name": "scout", "text": command(words)})
    transcript.add({"event": "agent", "key": "a", "state": "done", "output": ""})
    transcript.save(store.db_path, turn)

    [item] = session_items(store.db_path, chat)

    assert item["session_id"] == opened
    assert item["text"].endswith("…")
    assert len(json.dumps(item, ensure_ascii=False).encode()) <= 4096 + 64  # and its message_id
