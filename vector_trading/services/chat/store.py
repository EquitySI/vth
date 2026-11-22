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
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

__all__ = ["ChatStore", "Message", "Session"]


@dataclass(frozen=True)
class Session:
    """A chat session with an agent CLI harness."""

    id: str
    harness: str
    model: str
    conversation_id: str | None
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0
    reasoning: str | None = None
    bot_id: str | None = None
    schedule_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "harness": self.harness,
            "model": self.model,
            "reasoning": self.reasoning,
            "conversation_id": self.conversation_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "message_count": self.message_count,
            "bot_id": self.bot_id,
            "schedule_id": self.schedule_id,
        }


@dataclass(frozen=True)
class Message:
    """A single message within a chat session."""

    id: str
    session_id: str
    role: str
    content: str
    created_at: str
    usage: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
            "usage": self.usage,
        }


class ChatStore:
    """SQLite-backed conversation store."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._fts_available = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    harness TEXT NOT NULL,
                    model TEXT NOT NULL,
                    conversation_id TEXT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    reasoning TEXT,
                    bot_id TEXT,
                    schedule_id TEXT
                );
                """
            )
            # Safe schema migration for pre-existing databases lacking reasoning or bot_id column
            cursor = conn.execute("PRAGMA table_info(sessions);")
            columns = {row["name"] for row in cursor.fetchall()}
            if "reasoning" not in columns:
                conn.execute("ALTER TABLE sessions ADD COLUMN reasoning TEXT;")
            if "bot_id" not in columns:
                conn.execute("ALTER TABLE sessions ADD COLUMN bot_id TEXT;")
            if "schedule_id" not in columns:
                conn.execute("ALTER TABLE sessions ADD COLUMN schedule_id TEXT;")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_bot ON sessions(bot_id, updated_at);"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    usage TEXT
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_session "
                "ON messages(session_id, created_at);"
            )

            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                        message_id UNINDEXED,
                        session_id UNINDEXED,
                        content
                    );
                    """
                )
                self._fts_available = True
            except sqlite3.OperationalError:
                self._fts_available = False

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
        session_id = f"s_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions
                    (id, harness, model, conversation_id, title,
                     created_at, updated_at, reasoning, bot_id, schedule_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    session_id,
                    harness,
                    model,
                    conversation_id,
                    title,
                    now,
                    now,
                    reasoning,
                    bot_id,
                    schedule_id,
                ),
            )
        return Session(
            id=session_id,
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

    def get_session(self, session_id: str) -> Session | None:
        """Retrieve a session by its ID."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT s.id, s.harness, s.model, s.conversation_id, s.title,
                       s.created_at, s.updated_at, s.reasoning, s.bot_id, s.schedule_id,
                       COUNT(m.id) as message_count
                FROM sessions s
                LEFT JOIN messages m ON s.id = m.session_id
                WHERE s.id = ?
                GROUP BY s.id;
                """,
                (session_id,),
            ).fetchone()
            if not row:
                return None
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
            )

    def list_sessions(self, limit: int = 100, bot_id: str | None = None) -> list[Session]:
        """List sessions ordered by most recently updated."""
        with self._connect() as conn:
            if bot_id is not None:
                rows = conn.execute(
                    """
                    SELECT s.id, s.harness, s.model, s.conversation_id, s.title,
                           s.created_at, s.updated_at, s.reasoning, s.bot_id, s.schedule_id,
                           COUNT(m.id) as message_count
                    FROM sessions s
                    LEFT JOIN messages m ON s.id = m.session_id
                    WHERE s.bot_id = ?
                    GROUP BY s.id
                    ORDER BY s.updated_at DESC
                    LIMIT ?;
                    """,
                    (bot_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT s.id, s.harness, s.model, s.conversation_id, s.title,
                           s.created_at, s.updated_at, s.reasoning, s.bot_id, s.schedule_id,
                           COUNT(m.id) as message_count
                    FROM sessions s
                    LEFT JOIN messages m ON s.id = m.session_id
                    GROUP BY s.id
                    ORDER BY s.updated_at DESC
                    LIMIT ?;
                    """,
                    (limit,),
                ).fetchall()
            return [
                Session(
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
                )
                for row in rows
            ]

    def rename_session(self, session_id: str, new_title: str) -> Session:
        """Rename a session."""
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            res = conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?;",
                (new_title, now, session_id),
            )
            if res.rowcount == 0:
                raise ConfigError(f"Chat session '{session_id}' not found.")
        sess = self.get_session(session_id)
        if sess is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")
        return sess

    def update_session(
        self,
        session_id: str,
        conversation_id: str | None = None,
        title: str | None = None,
        model: str | None = None,
        reasoning: str | None = None,
    ) -> Session:
        """Update session conversation_id, title, model, or reasoning."""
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

            conn.execute(
                """
                UPDATE sessions
                SET conversation_id = ?, title = ?, model = ?, reasoning = ?, updated_at = ?
                WHERE id = ?;
                """,
                (new_conv, new_title, new_model, new_reasoning, now, session_id),
            )

        sess = self.get_session(session_id)
        if sess is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")
        return sess

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all its messages."""
        with self._connect() as conn:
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
    ) -> Message:
        """Add a message to a session."""
        msg_id = f"m_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()
        usage_json = json.dumps(usage) if usage is not None else None

        with self._connect() as conn:
            sess = conn.execute("SELECT id FROM sessions WHERE id = ?;", (session_id,)).fetchone()
            if not sess:
                raise ConfigError(f"Chat session '{session_id}' not found.")

            conn.execute(
                """
                INSERT INTO messages (id, session_id, role, content, created_at, usage)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (msg_id, session_id, role, content, now, usage_json),
            )
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?;",
                (now, session_id),
            )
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
        )

    def get_messages(self, session_id: str) -> list[Message]:
        """Get all messages for a session in chronological order."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, created_at, usage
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
                )
                for row in rows
            ]

    def search(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Search across messages and session titles."""
        clean_query = query.strip()
        if not clean_query:
            return []

        results: list[dict[str, Any]] = []
        with self._connect() as conn:
            if self._fts_available:
                try:
                    escaped_query = clean_query.replace('"', '""')
                    safe_query = f'"{escaped_query}"'
                    rows = conn.execute(
                        """
                        SELECT m.id, m.session_id, m.role, m.content, m.created_at,
                               s.title as session_title, s.harness, s.model, s.bot_id
                        FROM messages_fts f
                        JOIN messages m ON f.message_id = m.id
                        JOIN sessions s ON m.session_id = s.id
                        WHERE messages_fts MATCH ?
                        ORDER BY m.created_at DESC
                        LIMIT ?;
                        """,
                        (safe_query, limit),
                    ).fetchall()
                    for r in rows:
                        results.append(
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
                        )
                    if results:
                        return results
                except sqlite3.OperationalError:
                    pass

            like_pat = f"%{clean_query}%"
            rows = conn.execute(
                """
                SELECT m.id, m.session_id, m.role, m.content, m.created_at,
                       s.title as session_title, s.harness, s.model, s.bot_id
                FROM messages m
                JOIN sessions s ON m.session_id = s.id
                WHERE m.content LIKE ? OR s.title LIKE ?
                ORDER BY m.created_at DESC
                LIMIT ?;
                """,
                (like_pat, like_pat, limit),
            ).fetchall()
            for r in rows:
                results.append(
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
                )
        return results
