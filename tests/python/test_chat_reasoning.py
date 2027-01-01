"""Tests for reasoning levels, the effort of a turn and the store migration."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

from tests.python.fake_harness import fake_harness, started
from tests.python.fake_harness_plugin import NAMES, made_harnesses
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import SendRequest
from vector_trading.services.chat.harness_contract import Failure
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harnesses import get_driver
from vector_trading.services.chat.store import ChatStore

__all__ = ["made_harnesses"]

pytestmark = pytest.mark.usefixtures("made_harnesses")
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the program is a script")

ANSWER = [{"type": "text", "text": "ok"}, {"type": "result"}]


@posix_only
@pytest.mark.parametrize("name", NAMES)
def test_the_effort_of_a_turn_reaches_the_program_and_none_is_not_named(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PluginDriver, "live_model_ids", lambda *_args, **_options: None)
    program = fake_harness(tmp_path, ANSWER)
    for effort in ("high", None):
        list(get_driver(name).send(str(program), SendRequest("hi", "s1", reasoning=effort)))
    asked, plain = (start["argv"] for start in started(program))
    assert asked[asked.index("--effort") + 1] == "high"
    assert "--effort" not in plain


@posix_only
def test_an_effort_that_the_plugin_refuses_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = fake_harness(tmp_path, ANSWER)
    driver = get_driver("qwen")
    assert isinstance(driver, PluginDriver)
    refused = Failure("said", "Qwen Code has no reasoning level")
    monkeypatch.setattr(type(driver.harness), "start", lambda _self, _turn: refused)
    with pytest.raises(ConfigError, match="has no reasoning level"):
        list(driver.send(str(program), SendRequest("hi", "s1", reasoning="high")))
    assert started(program) == []


def test_sqlite_store_migration_adds_reasoning(tmp_path: Path) -> None:
    db_path = tmp_path / "chat_legacy.sqlite3"

    # 1. Create legacy schema without reasoning column
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            harness TEXT NOT NULL,
            model TEXT NOT NULL,
            conversation_id TEXT,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            usage TEXT
        );
        INSERT INTO sessions VALUES (
            's_old', 'agy', 'gemini-3.8-flash-low', NULL, 'Old Session',
            '2026-11-20T10:00:00Z', '2026-11-20T10:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    # 2. Open store with new code (triggers safe migration)
    store = ChatStore(db_path)

    # Verify column was added
    conn2 = sqlite3.connect(str(db_path))
    cursor = conn2.execute("PRAGMA table_info(sessions);")
    columns = [row[1] for row in cursor.fetchall()]
    conn2.close()
    assert "reasoning" in columns

    # 3. Read legacy session
    old_session = store.get_session("s_old")
    assert old_session is not None
    assert old_session.id == "s_old"
    assert old_session.reasoning is None

    # 4. Update legacy session with reasoning
    store.update_session(old_session.id, reasoning="high")
    updated = store.get_session("s_old")
    assert updated is not None
    assert updated.reasoning == "high"

    # 5. Create new session with reasoning
    new_sess = store.create_session(
        harness="agy",
        model="gemini-3.8-flash-high",
        title="New Session",
        reasoning="medium",
    )
    assert new_sess.reasoning == "medium"
    fetched = store.get_session(new_sess.id)
    assert fetched is not None
    assert fetched.reasoning == "medium"
