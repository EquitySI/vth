"""The chat database upgrade that adds ``harness`` and the other columns runs once, however many
processes open the database at the same time (the sidebar's ``bots list`` and ``chat sessions list``
calls).

The sidebar once said "Bots did not load: duplicate column name: harness": two processes read the
table's columns, both saw ``harness`` missing and both ran ``ALTER TABLE ... ADD COLUMN``.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat.store import ChatStore

PROCESSES = 8
ROUNDS = 3

# Both schemas are from before the columns were added: the sessions table has neither the
# reasoning, bot, schedule and home columns, and the messages table has no harness, model or
# context column. ``messages_only`` keeps the sessions table up to date, so the only column that
# is missing is the one the sidebar's error named.
_SESSIONS_OLD = """
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    harness TEXT NOT NULL,
    model TEXT NOT NULL,
    conversation_id TEXT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""
_SESSIONS_CURRENT = """
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    harness TEXT NOT NULL,
    model TEXT NOT NULL,
    conversation_id TEXT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reasoning TEXT,
    bot_id TEXT,
    schedule_id TEXT,
    home INTEGER NOT NULL DEFAULT 0,
    home_until TEXT
);
"""
_MESSAGES_OLD = """
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    usage TEXT
);
"""

# One child: import everything first, wait for the start file, then read the bots list and the
# chat sessions list in process the way the sidebar does, and print what each call answered.
_CHILD = """
import json
import sys
import time
from pathlib import Path

from typer.testing import CliRunner

from vector_trading.cli.main import app

home, ready, go = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
ready.write_text("ready", encoding="utf-8")
while not go.exists():
    time.sleep(0.0005)
answers = []
for args in (["bots", "list"], ["chat", "sessions", "list"]):
    result = CliRunner().invoke(app, [*args, "--json", "--home", home])
    answers.append({"args": args, "code": result.exit_code, "out": result.stdout,
                    "err": result.stderr})
print(json.dumps(answers))
"""


def _make_old_home(home: Path, *, sessions: str) -> None:
    (home / "alphas").mkdir(parents=True)
    (home / "chat").mkdir()
    with sqlite3.connect(home / "chat" / "chat.sqlite3") as conn:
        conn.executescript(sessions + _MESSAGES_OLD)
    conn.close()


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    repo = str(Path(__file__).resolve().parents[2])
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = repo if not existing else repo + os.pathsep + existing
    return env


def _run_together(home: Path, workdir: Path) -> list[dict[str, object]]:
    """Start ``PROCESSES`` children that all open ``home`` at the same moment."""
    go = workdir / "go"
    children: list[tuple[subprocess.Popen[str], Path]] = []
    for index in range(PROCESSES):
        ready = workdir / f"ready-{index}"
        process = subprocess.Popen(
            [sys.executable, "-c", _CHILD, str(home), str(ready), str(go)],
            env=_child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        children.append((process, ready))
    try:
        deadline = time.monotonic() + 60.0
        for process, ready in children:
            while not ready.exists():
                if process.poll() is not None:
                    pytest.fail(f"a child exited before the start: {process.communicate()}")
                if time.monotonic() > deadline:
                    pytest.fail("the children did not get ready in time")
                time.sleep(0.01)
        go.write_text("go", encoding="utf-8")
        answers: list[dict[str, object]] = []
        for process, _ in children:
            stdout, stderr = process.communicate(timeout=60.0)
            assert process.returncode == 0, stderr
            answers.extend(json.loads(stdout))
        return answers
    finally:
        for process, _ in children:
            if process.poll() is None:
                process.kill()
                process.communicate()


@pytest.mark.parametrize("sessions", [_SESSIONS_OLD, _SESSIONS_CURRENT], ids=["all", "messages"])
def test_several_processes_list_bots_on_a_home_without_the_harness_column(
    tmp_path: Path, sessions: str
) -> None:
    for round_number in range(ROUNDS):
        workdir = tmp_path / f"round-{round_number}"
        workdir.mkdir()
        home = workdir / "home"
        _make_old_home(home, sessions=sessions)

        answers = _run_together(home, workdir)

        assert len(answers) == PROCESSES * 2
        for answer in answers:
            assert answer["code"] == 0, answer
            assert "duplicate column name" not in str(answer["err"]) + str(answer["out"])
            assert json.loads(str(answer["out"]))["ok"] is True

        with sqlite3.connect(home / "chat" / "chat.sqlite3") as conn:
            messages = {row[1] for row in conn.execute("PRAGMA table_info(messages);")}
            sessions_columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions);")}
        conn.close()
        assert {"harness", "model", "context_json"} <= messages
        assert {"reasoning", "bot_id", "schedule_id", "home", "home_until"} <= sessions_columns


# -- a busy disk ---------------------------------------------------------------------------------
#
# A commit waits for the disk while it holds the lock, so on a busy one the callers behind it wait
# longer than the 5 s that SQLite and the bots lock gave them. The tests hold the lock that long.

HELD_SECONDS = 5.5


def test_an_old_database_opens_behind_a_slow_writer(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _make_old_home(home, sessions=_SESSIONS_OLD)
    db = home / "chat" / "chat.sqlite3"
    with sqlite3.connect(db, isolation_level=None) as writer:
        writer.execute("BEGIN IMMEDIATE;")
        with ThreadPoolExecutor(max_workers=4) as pool:
            opened = [pool.submit(ChatStore, db) for _ in range(4)]
            time.sleep(HELD_SECONDS)
            writer.execute("ROLLBACK;")
            assert [one.result().list_sessions() for one in opened] == [[], [], [], []]
    writer.close()


def test_a_chat_is_read_and_written_behind_a_slow_writer(tmp_path: Path) -> None:
    """A commit that waits for the disk keeps the readers out too (``EXCLUSIVE``)."""
    store = ChatStore(tmp_path / "chat.sqlite3")
    chat = store.create_session(harness="agy", model="m", title="before").id
    with sqlite3.connect(store.db_path, isolation_level=None) as writer:
        writer.execute("BEGIN EXCLUSIVE;")
        with ThreadPoolExecutor(max_workers=2) as pool:
            read = pool.submit(store.get_session, chat)
            added = pool.submit(store.add_message, chat, "user", "hello")
            time.sleep(HELD_SECONDS)
            writer.execute("ROLLBACK;")
            found = read.result()
            added.result()
    writer.close()
    assert found is not None and found.title == "before"
    assert [m.content for m in store.get_messages(chat)] == ["hello"]


def test_an_old_database_is_upgraded_in_one_write_transaction(tmp_path: Path) -> None:
    """One commit, so the callers wait for the disk once and not once for each statement."""
    from vector_trading.services.chat import schema

    home = tmp_path / "home"
    _make_old_home(home, sessions=_SESSIONS_OLD)
    run: list[str] = []
    conn = sqlite3.connect(home / "chat" / "chat.sqlite3", isolation_level=None)
    conn.set_trace_callback(run.append)
    for commits in (1, 0):  # the second time nothing is missing, and nothing is written
        run.clear()
        schema.prepare(conn)
        assert sum(sql.startswith("COMMIT") for sql in run) == commits
        assert any(sql.startswith("BEGIN IMMEDIATE") for sql in run) is bool(commits)
    conn.close()


def test_the_first_bots_list_waits_for_the_process_that_sets_up_the_home(tmp_path: Path) -> None:
    root = bots_root(tmp_path)
    held = threading.Event()

    def set_up() -> None:
        with bots_lock(root):
            held.set()
            time.sleep(HELD_SECONDS)

    with ThreadPoolExecutor(max_workers=1) as pool:
        other = pool.submit(set_up)
        assert held.wait(60)
        store = BotStore(tmp_path, lambda: datetime(2026, 12, 25, tzinfo=UTC))
        store.ensure_father()
        assert other.done()
    assert [bot["id"] for bot in store.list()] == ["father"]


# -- the upgrade steps -------------------------------------------------------------------------


def test_opening_an_upgraded_database_again_changes_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _make_old_home(home, sessions=_SESSIONS_OLD)
    db = home / "chat" / "chat.sqlite3"

    ChatStore(db)
    with sqlite3.connect(db) as conn:
        before = conn.execute("SELECT sql FROM sqlite_master ORDER BY name;").fetchall()
    conn.close()
    ChatStore(db)
    with sqlite3.connect(db) as conn:
        after = conn.execute("SELECT sql FROM sqlite_master ORDER BY name;").fetchall()
    conn.close()

    assert before == after


def test_a_column_another_process_added_first_counts_as_done(tmp_path: Path) -> None:
    """The upgrade treats "duplicate column name" as the column being there already."""
    from vector_trading.services.chat.schema import add_missing_columns

    class Late:
        """A connection whose column check is stale: the column was added just after it."""

        def __init__(self) -> None:
            self.run: list[str] = []

        def execute(self, sql: str) -> sqlite3.Cursor:
            self.run.append(sql)
            if sql.startswith("ALTER"):
                raise sqlite3.OperationalError("duplicate column name: harness")
            return sqlite3.connect(":memory:").execute("SELECT 1 WHERE 0;")

    conn = Late()
    add_missing_columns(conn, "messages", set(), (("harness", "TEXT"),))  # type: ignore[arg-type]

    assert conn.run == ["ALTER TABLE messages ADD COLUMN harness TEXT;"]

    class Broken(Late):
        def execute(self, sql: str) -> sqlite3.Cursor:
            if sql.startswith("ALTER"):
                raise sqlite3.OperationalError("disk I/O error")
            return super().execute(sql)

    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        add_missing_columns(Broken(), "messages", set(), (("harness", "TEXT"),))  # type: ignore[arg-type]
