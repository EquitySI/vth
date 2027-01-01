"""SQLite store for chat sessions, messages and full-text search.

Chat sessions and message history are kept in SQLite at ``<home>/chat/chat.sqlite3``.
Full-text search is accelerated via FTS5 if supported by the SQLite build, with an
automatic fallback to LIKE-based matching.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.bots.errors import BotConflict, BotForbidden
from vector_trading.services.chat import schema
from vector_trading.services.chat.records import (
    HOME_TITLE,
    HomeDefaults,
    Message,
    Session,
    parse_stamp,
    shown_work,
    stamp,
    stored_work,
)
from vector_trading.services.sqlite_wait import WAIT_SECONDS, begin_write

__all__ = ["ChatStore", "HomeDefaults", "Message", "Session"]

#: The sessions a read returns; the caller adds its WHERE and what follows it.
_SESSIONS = """
    SELECT s.id, s.harness, s.model, s.conversation_id, s.title, s.created_at, s.updated_at,
           s.reasoning, s.bot_id, s.schedule_id, s.home, s.home_until, s.conversation_cut,
           s.work_json, COUNT(m.id) as message_count
    FROM sessions s LEFT JOIN messages m ON s.id = m.session_id
"""


class ChatStore:
    """SQLite-backed conversation store."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._fts_available = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=WAIT_SECONDS)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextlib.contextmanager
    def _immediate(self) -> Iterator[sqlite3.Connection]:
        """One write transaction that takes the lock first (``BEGIN IMMEDIATE``)."""
        conn = self._connect()
        conn.isolation_level = None
        try:
            begin_write(conn)
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK;")
                raise
            conn.execute("COMMIT;")
        finally:
            conn.close()

    def _init_db(self) -> None:
        """Create or upgrade the tables, once, however many processes open the file at the same
        moment (the sidebar's calls do). An up-to-date file is only read."""
        with contextlib.closing(self._connect()) as conn:
            conn.isolation_level = None
            self._fts_available = schema.prepare(conn)

    def create_session(
        self,
        harness: str,
        model: str,
        title: str = "New chat",
        conversation_id: str | None = None,
        reasoning: str | None = None,
        bot_id: str | None = None,
        schedule_id: str | None = None,
    ) -> Session:
        """Create a new chat session."""
        now = datetime.now(UTC).isoformat()
        session = Session(
            id=f"s_{uuid.uuid4().hex[:12]}",
            harness=harness,
            model=model,
            conversation_id=conversation_id,
            title=title,
            created_at=now,
            updated_at=now,
            message_count=0,
            reasoning=reasoning,
            bot_id=bot_id,
            schedule_id=schedule_id,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions
                    (id, harness, model, conversation_id, title,
                     created_at, updated_at, reasoning, bot_id, schedule_id)
                VALUES (:id, :harness, :model, :conversation_id, :title,
                        :created_at, :updated_at, :reasoning, :bot_id, :schedule_id);
                """,
                vars(session),
            )
        return session

    @staticmethod
    def _session_from_row(row: sqlite3.Row) -> Session:
        return Session(
            id=row["id"],
            harness=row["harness"],
            model=row["model"],
            conversation_id=row["conversation_id"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=row["message_count"],
            reasoning=row["reasoning"],
            bot_id=row["bot_id"],
            schedule_id=row["schedule_id"],
            home=bool(row["home"]),
            home_until=row["home_until"],
            conversation_cut=bool(row["conversation_cut"]),
            work=shown_work(row["work_json"], datetime.now(UTC)),
        )

    @staticmethod
    def _read_session(conn: sqlite3.Connection, session_id: str) -> Session | None:
        row = conn.execute(f"{_SESSIONS} WHERE s.id = ? GROUP BY s.id;", (session_id,)).fetchone()
        return ChatStore._session_from_row(row) if row else None

    @staticmethod
    def _require_session(conn: sqlite3.Connection, session_id: str) -> Session:
        sess = ChatStore._read_session(conn, session_id)
        if sess is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")
        return sess

    def get_session(self, session_id: str) -> Session | None:
        """Retrieve a session by its ID."""
        with self._connect() as conn:
            return self._read_session(conn, session_id)

    def list_sessions(self, limit: int = 100, bot_id: str | None = None) -> list[Session]:
        """List sessions ordered by most recently updated."""
        with self._connect() as conn:
            rows = conn.execute(
                f"{_SESSIONS} WHERE ? IS NULL OR s.bot_id = ? "
                "GROUP BY s.id ORDER BY s.updated_at DESC LIMIT ?;",
                (bot_id, bot_id, limit),
            ).fetchall()
            return [self._session_from_row(row) for row in rows]

    def rename_session(self, session_id: str, new_title: str) -> Session:
        """Rename a session."""
        return self.update_session(session_id, title=new_title)

    def update_session(
        self,
        session_id: str,
        conversation_id: str | None = None,
        title: str | None = None,
        model: str | None = None,
        reasoning: str | None = None,
    ) -> Session:
        """Update session conversation_id, title, model, or reasoning.

        A ``conversation_id`` given here is one whose turn ended well.
        """
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            # Check session exists
            existing = conn.execute(
                "SELECT conversation_id, title, model, reasoning FROM sessions WHERE id = ?;",
                (session_id,),
            ).fetchone()
            if not existing:
                raise ConfigError(f"Chat session '{session_id}' not found.")

            new_conv = (
                conversation_id if conversation_id is not None else existing["conversation_id"]
            )
            new_title = title if title is not None else existing["title"]
            new_model = model if model is not None else existing["model"]
            new_reasoning = reasoning if reasoning is not None else existing["reasoning"]
            ended_well = conversation_id is not None

            conn.execute(
                """
                UPDATE sessions
                SET conversation_id = ?, title = ?, model = ?, reasoning = ?, updated_at = ?,
                    conversation_cut = CASE WHEN ? THEN 0 ELSE conversation_cut END
                WHERE id = ?;
                """,
                (new_conv, new_title, new_model, new_reasoning, now, ended_well, session_id),
            )

        sess = self.get_session(session_id)
        if sess is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")
        return sess

    def change_work(
        self,
        session_id: str,
        change: Callable[[dict[str, Any] | None], dict[str, Any] | None],
        bot_id: str | None = None,
    ) -> None:
        """Write what ``change`` makes of the session's stored work; ``None`` writes nothing.

        ``updated_at`` stays, or the list would move at every step of a turn. With ``bot_id`` only
        a session of that bot is changed.
        """
        with self._immediate() as conn:
            row = conn.execute(
                "SELECT work_json FROM sessions WHERE id = ? AND (? IS NULL OR bot_id = ?);",
                (session_id, bot_id, bot_id),
            ).fetchone()
            work = None if row is None else change(stored_work(row["work_json"]))
            if work is not None:
                conn.execute(
                    "UPDATE sessions SET work_json = ? WHERE id = ?;",
                    (json.dumps(work), session_id),
                )

    def keep_conversation(self, session: Session, conversation_id: str) -> None:
        """Store the conversation of a turn of ``session`` that was stopped or failed.

        Only while the session is as the turn found it: a harness changed since, the id another
        turn stored or a deleted session wins, and none of them is an error here.
        """
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET conversation_id = ?, conversation_cut = 1, updated_at = ?
                WHERE id = ? AND harness = ? AND conversation_id IS ?;
                """,
                (
                    conversation_id,
                    datetime.now(UTC).isoformat(),
                    session.id,
                    session.harness,
                    session.conversation_id,
                ),
            )

    @staticmethod
    def _insert_home(
        conn: sqlite3.Connection, bot_id: str, defaults: HomeDefaults, moment: datetime
    ) -> str:
        session_id = f"s_{uuid.uuid4().hex[:12]}"
        now = moment.isoformat()
        conn.execute(
            """
            INSERT INTO sessions
                (id, harness, model, conversation_id, title, created_at, updated_at,
                 reasoning, bot_id, schedule_id, home, home_until)
            VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, NULL, 1, NULL);
            """,
            (
                session_id,
                defaults.harness,
                defaults.model,
                HOME_TITLE,
                now,
                now,
                defaults.reasoning,
                bot_id,
            ),
        )
        return session_id

    @staticmethod
    def _release_home(conn: sqlite3.Connection, session_id: str, moment: datetime) -> None:
        """Make a Home an ordinary session; the title records the day it ended, if untouched."""
        until = stamp(moment)
        label = f"{HOME_TITLE} until {moment.astimezone(UTC).strftime('%Y-%m-%d %H:%M')} UTC"
        conn.execute(
            """
            UPDATE sessions
            SET home = 0,
                home_until = ?,
                title = CASE WHEN title = ? THEN ? ELSE title END
            WHERE id = ?;
            """,
            (until, HOME_TITLE, label, session_id),
        )

    @staticmethod
    def _current_home(conn: sqlite3.Connection, bot_id: str) -> Session | None:
        row = conn.execute(
            "SELECT id FROM sessions WHERE bot_id = ? AND home = 1;", (bot_id,)
        ).fetchone()
        return ChatStore._read_session(conn, row["id"]) if row else None

    def home_session(
        self,
        bot_id: str,
        defaults: HomeDefaults,
        bot_created_at: str | None = None,
    ) -> tuple[Session, bool]:
        """The Home of a bot and whether this call created it (Spec 29 section 5.2).

        A Home older than the bot (``bot_created_at``) belongs to an earlier bot with the same id:
        it is released and a new one is created.
        """
        created_after = parse_stamp(bot_created_at) if bot_created_at else None
        for _attempt in range(2):
            try:
                with self._immediate() as conn:
                    current = self._current_home(conn, bot_id)
                    now = datetime.now(UTC)
                    if current is not None:
                        born = parse_stamp(current.created_at)
                        if born is None or created_after is None or born >= created_after:
                            return current, False
                        self._release_home(conn, current.id, now)
                    session_id = self._insert_home(conn, bot_id, defaults, now)
                    return self._require_session(conn, session_id), True
            except sqlite3.IntegrityError:
                continue
        existing = self.get_home(bot_id)
        if existing is None:  # pragma: no cover - the unique index names a row that exists
            raise ConfigError(f"The Home session of bot '{bot_id}' could not be created.")
        return existing, False

    def get_home(self, bot_id: str) -> Session | None:
        """The current Home session of a bot, or ``None`` before the first request."""
        with self._connect() as conn:
            return self._current_home(conn, bot_id)

    def renew_home(
        self,
        bot_id: str,
        defaults: HomeDefaults,
        if_home: str | None = None,
    ) -> tuple[Session, Session | None]:
        """End the current Home and start a new one; returns ``(new_home, previous)``.

        When ``if_home`` is not the id of the current Home, nothing changes: :class:`BotConflict`.
        """
        with self._immediate() as conn:
            current = self._current_home(conn, bot_id)
            if if_home is not None and (current is None or current.id != if_home):
                raise BotConflict(
                    f"session '{if_home}' is not the current Home of bot '{bot_id}'",
                    reason="home",
                )
            now = datetime.now(UTC)
            previous: Session | None = None
            if current is not None:
                self._release_home(conn, current.id, now)
                previous = self._require_session(conn, current.id)
            session_id = self._insert_home(conn, bot_id, defaults, now)
            return self._require_session(conn, session_id), previous

    def set_session_harness(
        self,
        session_id: str,
        harness: str,
        model: str,
        reasoning: str | None,
    ) -> tuple[Session, bool]:
        """Store the harness, model and reasoning of a session.

        A conversation id belongs to one harness, so it is cleared when the harness differs; the
        new harness does not see earlier messages. Returns the session and whether it was reset.
        """
        now = datetime.now(UTC).isoformat()
        with self._immediate() as conn:
            row = conn.execute(
                "SELECT harness FROM sessions WHERE id = ?;", (session_id,)
            ).fetchone()
            if row is None:
                raise ConfigError(f"Chat session '{session_id}' not found.")
            reset = row["harness"] != harness
            conn.execute(
                """
                UPDATE sessions
                SET harness = ?, model = ?, reasoning = ?, updated_at = ?,
                    conversation_id = CASE WHEN ? THEN NULL ELSE conversation_id END
                WHERE id = ?;
                """,
                (harness, model, reasoning, now, 1 if reset else 0, session_id),
            )
            return self._require_session(conn, session_id), reset

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all its messages.

        The current Home of a bot is never deleted: it is renewed with :meth:`renew_home`
        (Spec 29 section 5.2).
        """
        with self._connect() as conn:
            home = conn.execute(
                "SELECT bot_id FROM sessions WHERE id = ? AND home = 1;", (session_id,)
            ).fetchone()
            if home is not None:
                raise BotForbidden(
                    f"session '{session_id}' is the Home of bot '{home['bot_id']}' and is kept; "
                    f"renew it with: vth chat sessions renew --bot {home['bot_id']}",
                    reason="home",
                )
            if self._fts_available:
                with contextlib.suppress(sqlite3.OperationalError):
                    conn.execute("DELETE FROM messages_fts WHERE session_id = ?;", (session_id,))
            res = conn.execute("DELETE FROM sessions WHERE id = ?;", (session_id,))
            return res.rowcount > 0

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        usage: dict[str, Any] | None = None,
        harness: str | None = None,
        model: str | None = None,
        context: dict[str, Any] | None = None,
        thread_usage: tuple[str | None, dict[str, Any] | None] = (None, None),
        files: list[dict[str, Any]] | None = None,
        by_agent: bool | None = None,
        sender: tuple[str, str | None, str | None] | None = None,
    ) -> Message:
        """Add a message to a session.

        An answer records the ``harness`` and ``model`` that gave it; a prompt that went out with
        page context records that ``context`` beside the text, which stays as typed.
        ``thread_usage`` is the harness conversation and its token total after this answer; it is
        for ``thread_usage()`` only and in no message. A question keeps the ``files`` sent with it
        (``attachments.py``), whether an agent sent it and which one (``handover.sent_from``).
        """
        msg_id = f"m_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()
        usage_json = json.dumps(usage) if usage is not None else None
        context_json = json.dumps(context) if context is not None else None
        conversation_id, total = thread_usage
        total_json = json.dumps([conversation_id, total]) if conversation_id and total else None

        with self._connect() as conn:
            sess = conn.execute("SELECT id FROM sessions WHERE id = ?;", (session_id,)).fetchone()
            if not sess:
                raise ConfigError(f"Chat session '{session_id}' not found.")

            conn.execute(
                """
                INSERT INTO messages
                    (id, session_id, role, content, created_at, usage, harness, model, context_json,
                    thread_usage, files_json, by_agent, from_bot, from_session, from_turn)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    msg_id,
                    session_id,
                    role,
                    content,
                    now,
                    usage_json,
                    harness,
                    model,
                    context_json,
                    total_json,
                    json.dumps(files) if files is not None else None,
                    by_agent,
                    *(sender or (None, None, None)),
                ),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?;", (now, session_id))
            if self._fts_available:
                with contextlib.suppress(sqlite3.OperationalError):
                    conn.execute(
                        "INSERT INTO messages_fts (message_id, session_id, content) "
                        "VALUES (?, ?, ?);",
                        (msg_id, session_id, content),
                    )

        return Message(
            id=msg_id,
            session_id=session_id,
            role=role,
            content=content,
            created_at=now,
            usage=usage,
            harness=harness,
            model=model,
            context=context,
        )

    def thread_usage(self, session_id: str, conversation_id: str | None) -> dict[str, Any] | None:
        """The token total of a harness conversation after its last stored answer, when known."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT thread_usage FROM messages WHERE session_id = ? "
                "AND thread_usage IS NOT NULL ORDER BY created_at DESC, rowid DESC LIMIT 1;",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        counted, total = json.loads(row["thread_usage"])
        return total if counted == conversation_id else None

    def get_messages(self, session_id: str) -> list[Message]:
        """Get all messages for a session in chronological order."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, created_at, usage, harness, model,
                       context_json
                FROM messages
                WHERE session_id = ?
                ORDER BY created_at ASC;
                """,
                (session_id,),
            ).fetchall()
            return [
                Message(
                    id=row["id"],
                    session_id=row["session_id"],
                    role=row["role"],
                    content=row["content"],
                    created_at=row["created_at"],
                    usage=json.loads(row["usage"]) if row["usage"] else None,
                    harness=row["harness"],
                    model=row["model"],
                    context=json.loads(row["context_json"]) if row["context_json"] else None,
                )
                for row in rows
            ]

    def search(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Search across messages and session titles."""
        clean_query = query.strip()
        if not clean_query:
            return []

        columns = (
            "m.id, m.session_id, m.role, m.content, m.created_at, "
            "s.title as session_title, s.harness, s.model, s.bot_id"
        )
        rows: list[sqlite3.Row] = []
        with self._connect() as conn:
            if self._fts_available:
                try:
                    escaped_query = clean_query.replace('"', '""')
                    rows = conn.execute(
                        f"""
                        SELECT {columns}
                        FROM messages_fts f
                        JOIN messages m ON f.message_id = m.id
                        JOIN sessions s ON m.session_id = s.id
                        WHERE messages_fts MATCH ?
                        ORDER BY m.created_at DESC
                        LIMIT ?;
                        """,  # noqa: S608 - the columns are a constant
                        (f'"{escaped_query}"', limit),
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if not rows:
                like_pat = f"%{clean_query}%"
                rows = conn.execute(
                    f"""
                    SELECT {columns}
                    FROM messages m
                    JOIN sessions s ON m.session_id = s.id
                    WHERE m.content LIKE ? OR s.title LIKE ?
                    ORDER BY m.created_at DESC
                    LIMIT ?;
                    """,  # noqa: S608 - the columns are a constant
                    (like_pat, like_pat, limit),
                ).fetchall()
        return [
            {
                "message_id": r["id"],
                "session_id": r["session_id"],
                "session_title": r["session_title"],
                "harness": r["harness"],
                "model": r["model"],
                "role": r["role"],
                "content": r["content"],
                "created_at": r["created_at"],
                "bot_id": r["bot_id"],
            }
            for r in rows
        ]
