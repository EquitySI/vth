"""Home session and harness switch of the chat store (Spec 29 sections 5.2 and 5.3)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.bots.errors import BotConflict, BotForbidden
from vector_trading.services.chat.store import ChatStore, HomeDefaults

DEFAULTS = HomeDefaults(harness="claude", model="sonnet", reasoning="low")
OTHER = HomeDefaults(harness="qwen", model="qwen-max", reasoning=None)


@pytest.fixture
def store(tmp_path: Path) -> ChatStore:
    return ChatStore(tmp_path / "chat" / "chat.sqlite3")


def test_home_session_is_created_once_and_is_idempotent(store: ChatStore) -> None:
    first, created = store.home_session("analyst", DEFAULTS)
    again, created_again = store.home_session("analyst", OTHER)

    assert created is True
    assert created_again is False
    assert again.id == first.id
    assert first.home is True
    assert first.home_until is None
    assert first.title == "Home"
    assert (first.harness, first.model, first.reasoning) == ("claude", "sonnet", "low")
    assert first.bot_id == "analyst"
    assert first.conversation_id is None
    assert first.schedule_id is None
    assert store.get_home("analyst") == again
    assert store.get_home("other") is None


def test_each_bot_has_its_own_home(store: ChatStore) -> None:
    a, _ = store.home_session("a-bot", DEFAULTS)
    b, _ = store.home_session("b-bot", DEFAULTS)
    assert a.id != b.id


def test_two_connections_racing_for_the_first_home_get_one(tmp_path: Path) -> None:
    db = tmp_path / "chat" / "chat.sqlite3"
    ChatStore(db)
    ids: list[str] = []
    created_flags: list[bool] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(6)

    def worker() -> None:
        try:
            own = ChatStore(db)
            barrier.wait()
            sess, created = own.home_session("analyst", DEFAULTS)
            ids.append(sess.id)
            created_flags.append(created)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(set(ids)) == 1
    assert created_flags.count(True) == 1
    with sqlite3.connect(str(db)) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE bot_id = 'analyst' AND home = 1"
        ).fetchone()[0]
    assert count == 1


def test_the_unique_index_allows_one_current_home_per_bot(store: ChatStore) -> None:
    store.home_session("analyst", DEFAULTS)
    with sqlite3.connect(str(store.db_path)) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO sessions (id, harness, model, title, created_at, updated_at, bot_id, home)"
            " VALUES ('s_dup', 'claude', 'm', 'Home', 't', 't', 'analyst', 1)"
        )


def test_renew_is_atomic_and_keeps_the_old_home_as_a_session(store: ChatStore) -> None:
    old, _ = store.home_session("analyst", DEFAULTS)
    store.add_message(old.id, "user", "hello")

    new, previous = store.renew_home("analyst", OTHER, if_home=old.id)

    assert previous is not None
    assert previous.id == old.id
    assert previous.home is False
    assert previous.home_until is not None
    assert previous.home_until.endswith("Z")
    stamp = previous.home_until
    assert previous.title == f"Home until {stamp[:10]} {stamp[11:16]} UTC"
    assert previous.message_count == 1
    assert new.id != old.id
    assert new.home is True
    assert new.title == "Home"
    assert (new.harness, new.model, new.reasoning) == ("qwen", "qwen-max", None)
    homes = [s for s in store.list_sessions(bot_id="analyst") if s.home]
    assert [s.id for s in homes] == [new.id]
    assert store.get_home("analyst") == new


def test_renew_keeps_a_title_the_person_changed(store: ChatStore) -> None:
    old, _ = store.home_session("analyst", DEFAULTS)
    store.rename_session(old.id, "Weekly plan")

    _, previous = store.renew_home("analyst", DEFAULTS)

    assert previous is not None
    assert previous.title == "Weekly plan"
    assert previous.home_until is not None


def test_renew_without_a_home_creates_one(store: ChatStore) -> None:
    new, previous = store.renew_home("analyst", DEFAULTS)
    assert previous is None
    assert new.home is True


def test_a_stale_if_home_changes_nothing(store: ChatStore) -> None:
    old, _ = store.home_session("analyst", DEFAULTS)
    new, _ = store.renew_home("analyst", DEFAULTS, if_home=old.id)

    with pytest.raises(BotConflict) as exc:
        store.renew_home("analyst", DEFAULTS, if_home=old.id)

    assert exc.value.code == "BOT_CONFLICT"
    assert store.get_home("analyst") == new
    assert len([s for s in store.list_sessions(bot_id="analyst")]) == 2
    with pytest.raises(BotConflict):
        store.renew_home("nobody", DEFAULTS, if_home="s_none")


def test_a_home_older_than_the_bot_is_released(store: ChatStore) -> None:
    old, _ = store.home_session("analyst", DEFAULTS)

    same, created = store.home_session("analyst", DEFAULTS, "2000-01-01T00:00:00Z")
    assert (same.id, created) == (old.id, False)

    fresh, created = store.home_session("analyst", OTHER, "2999-01-01T00:00:00Z")
    assert created is True
    assert fresh.id != old.id
    assert fresh.harness == "qwen"
    released = store.get_session(old.id)
    assert released is not None
    assert released.home is False
    assert released.home_until is not None
    assert released.title.startswith("Home until ")


def test_deleting_the_home_is_refused_and_a_released_one_can_go(store: ChatStore) -> None:
    old, _ = store.home_session("analyst", DEFAULTS)
    store.add_message(old.id, "user", "keep me")

    with pytest.raises(BotForbidden) as exc:
        store.delete_session(old.id)
    assert exc.value.code == "BOT_FORBIDDEN"
    assert exc.value.reason == "home"
    assert "vth chat sessions renew --bot analyst" in str(exc.value)
    assert store.get_session(old.id) is not None
    assert len(store.get_messages(old.id)) == 1

    new, _ = store.renew_home("analyst", DEFAULTS)
    assert store.delete_session(old.id) is True
    assert store.get_session(old.id) is None
    assert store.delete_session("s_missing") is False
    with pytest.raises(BotForbidden):
        store.delete_session(new.id)


def test_renaming_the_home_is_allowed(store: ChatStore) -> None:
    home, _ = store.home_session("analyst", DEFAULTS)
    renamed = store.rename_session(home.id, "Desk")
    assert renamed.title == "Desk"
    assert renamed.home is True


def test_the_conversation_id_is_cleared_only_when_the_harness_differs(store: ChatStore) -> None:
    sess = store.create_session("claude", "sonnet", reasoning="low")
    store.update_session(sess.id, conversation_id="conv-1")

    same, reset = store.set_session_harness(sess.id, "claude", "opus", "high")
    assert reset is False
    assert same.conversation_id == "conv-1"
    assert (same.harness, same.model, same.reasoning) == ("claude", "opus", "high")

    switched, reset = store.set_session_harness(sess.id, "qwen", "qwen-max", None)
    assert reset is True
    assert switched.conversation_id is None
    assert (switched.harness, switched.model, switched.reasoning) == ("qwen", "qwen-max", None)
    assert store.get_session(sess.id) == switched


def test_set_session_harness_of_a_missing_session_fails(store: ChatStore) -> None:
    with pytest.raises(ConfigError):
        store.set_session_harness("s_missing", "claude", "m", None)


def test_messages_store_the_answering_harness_and_the_context(store: ChatStore) -> None:
    sess = store.create_session("claude", "sonnet")
    store.add_message(sess.id, "user", "hi", context={"url": "/alphas/a", "kind": "alpha"})
    store.add_message(sess.id, "assistant", "hello", harness="claude", model="sonnet")
    store.add_message(sess.id, "user", "plain")

    user, answer, plain = store.get_messages(sess.id)

    assert user.to_dict()["context"] == {"url": "/alphas/a", "kind": "alpha"}
    assert user.to_dict()["harness"] is None
    assert answer.to_dict()["harness"] == "claude"
    assert answer.to_dict()["model"] == "sonnet"
    assert answer.to_dict()["context"] is None
    assert plain.to_dict()["context"] is None


def test_session_dict_carries_home_fields(store: ChatStore) -> None:
    plain = store.create_session("claude", "sonnet")
    assert plain.to_dict()["home"] is False
    assert plain.to_dict()["home_until"] is None
    home, _ = store.home_session("analyst", DEFAULTS)
    assert home.to_dict()["home"] is True


def test_an_old_database_upgrades_with_home_off(tmp_path: Path) -> None:
    db = tmp_path / "chat" / "chat.sqlite3"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(str(db)) as conn:
        conn.executescript(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY, harness TEXT NOT NULL, model TEXT NOT NULL,
                conversation_id TEXT, title TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, reasoning TEXT, bot_id TEXT, schedule_id TEXT
            );
            CREATE TABLE messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL, usage TEXT
            );
            INSERT INTO sessions (id, harness, model, title, created_at, updated_at, bot_id)
            VALUES ('s_old', 'claude', 'sonnet', 'Home', '2026-01-01T00:00:00Z',
                    '2026-01-01T00:00:00Z', 'analyst');
            INSERT INTO messages (id, session_id, role, content, created_at)
            VALUES ('m_old', 's_old', 'user', 'earlier', '2026-01-01T00:00:00Z');
            """
        )

    store = ChatStore(db)

    old = store.get_session("s_old")
    assert old is not None
    assert old.home is False
    assert old.home_until is None
    assert store.get_home("analyst") is None
    (message,) = store.get_messages("s_old")
    assert message.content == "earlier"
    assert (message.harness, message.model, message.context) == (None, None, None)
    # An old session titled "Home" never becomes the Home, and a new one is created.
    home, created = store.home_session("analyst", DEFAULTS)
    assert created is True
    assert home.id != "s_old"
    with sqlite3.connect(str(db)) as conn:
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(sessions);").fetchall()}
    assert "idx_sessions_home" in indexes
    # Opening it again changes nothing.
    ChatStore(db)
    assert store.get_home("analyst") == home
