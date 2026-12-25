"""The ``alpha_evals`` records in ``chat.sqlite3`` and the switch file (Spec 29 section 9).

A record belongs to the chat session of its turn and is deleted with it. Its state only moves
along :data:`MOVES`; the switch that turns evaluations on lives in ``<home>/evals/settings.json``
and is off when that file is missing or unreadable.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.sqlite_wait import WAIT_SECONDS

__all__ = [
    "LOCK_WAIT_SECONDS",
    "MOVES",
    "STALE_SECONDS",
    "STATES",
    "TURN_SECONDS",
    "EvalStore",
    "NewRecord",
    "enabled",
    "evals_dir",
    "public",
    "set_enabled",
    "utc_now",
]

#: The time a turn's steps may take together.
TURN_SECONDS = 600
#: How long a supervisor waits for another one's lock.
LOCK_WAIT_SECONDS = 1800
#: A ``running`` record older than this lost its supervisor.
STALE_SECONDS = 900

STATES = ("queued", "running", "done", "failed", "timeout", "skipped")
#: State -> the states it may move to.
MOVES: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "skipped", "failed"}),
    "running": frozenset({"done", "failed", "timeout"}),
}
INTERRUPTED = "interrupted"
NEVER_STARTED = "never started"

_FIELDS = (
    "message_id",
    "reason",
    "benchmark_run_id",
    "request_json",
    "check_json",
    "before_json",
    "after_json",
)
_JSON_FIELDS = ("check_json", "before_json", "after_json")


def utc_now() -> datetime:
    return datetime.now(UTC)


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def evals_dir(home: Path) -> Path:
    """``<home>/evals``: the switch, the lock and the turn folders."""
    return home / "evals"


def _settings_path(home: Path) -> Path:
    return evals_dir(home) / "settings.json"


def enabled(home: Path) -> bool:
    """Whether a person turned evaluations on; a missing or unreadable file means off."""
    try:
        doc = json.loads(_settings_path(home).read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get("v") == 1 and doc.get("enabled") is True


def set_enabled(home: Path, on: bool) -> None:
    """Write the switch, mode 0600, in a 0700 folder."""
    folder = evals_dir(home)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            folder.chmod(0o700)
    body = json.dumps({"v": 1, "enabled": bool(on)}).encode("utf-8")
    atomic_write(_settings_path(home), body)


@dataclass(frozen=True)
class NewRecord:
    """One record of a turn as :meth:`EvalStore.add_turn` writes it."""

    file: str
    alpha: str
    change: str
    before_hash: str | None
    after_hash: str | None
    state: str
    reason: str | None


class EvalStore:
    """The ``alpha_evals`` table of ``chat.sqlite3``."""

    def __init__(self, db_path: Path, clock: Callable[[], datetime] = utc_now) -> None:
        ChatStore(db_path)
        self.db_path = db_path
        self.clock = clock
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alpha_evals (
                    id TEXT PRIMARY KEY,
                    turn_id TEXT NOT NULL,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    message_id TEXT,
                    bot_id TEXT,
                    schedule_id TEXT,
                    origin TEXT NOT NULL,
                    file TEXT NOT NULL,
                    alpha TEXT NOT NULL,
                    change TEXT NOT NULL,
                    before_hash TEXT,
                    after_hash TEXT,
                    state TEXT NOT NULL,
                    reason TEXT,
                    benchmark_run_id TEXT,
                    request_json TEXT,
                    check_json TEXT,
                    before_json TEXT,
                    after_json TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_alpha_evals_session "
                "ON alpha_evals(session_id, created_at);"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_alpha_evals_turn ON alpha_evals(turn_id);")

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=WAIT_SECONDS)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def add_turn(
        self,
        records: Iterable[NewRecord],
        *,
        session_id: str,
        message_id: str | None,
        bot_id: str | None,
        schedule_id: str | None,
        origin: str,
        turn_id: str | None = None,
    ) -> str:
        """Write every record of one turn in one transaction; return the turn id."""
        turn = turn_id or uuid.uuid4().hex
        now = _stamp(self.clock())
        with contextlib.closing(self._connect()) as conn, conn:
            for r in records:
                if r.state not in ("queued", "skipped", "failed"):
                    raise ConfigError(f"a record cannot be created as '{r.state}'.")
                done = None if r.state == "queued" else now
                conn.execute(
                    "INSERT INTO alpha_evals (id, turn_id, session_id, message_id, bot_id, "
                    "schedule_id, origin, file, alpha, change, before_hash, after_hash, "
                    "state, reason, created_at, finished_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex[:16],
                        turn,
                        session_id,
                        message_id,
                        bot_id,
                        schedule_id,
                        origin,
                        r.file,
                        r.alpha,
                        r.change,
                        r.before_hash,
                        r.after_hash,
                        r.state,
                        r.reason,
                        now,
                        done,
                    ),
                )
        return turn

    def rows(self, session_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """The newest records first, of one session or of all."""
        sql = "SELECT * FROM alpha_evals"
        args: list[Any] = []
        if session_id is not None:
            sql += " WHERE session_id = ?"
            args.append(session_id)
        sql += " ORDER BY created_at DESC, turn_id, file, alpha LIMIT ?"
        args.append(int(limit))
        with contextlib.closing(self._connect()) as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def turn_rows(self, turn_id: str) -> list[dict[str, Any]]:
        """The records of one turn, by file then name."""
        with contextlib.closing(self._connect()) as conn:
            found = conn.execute(
                "SELECT * FROM alpha_evals WHERE turn_id = ? ORDER BY file, alpha", (turn_id,)
            ).fetchall()
        return [dict(r) for r in found]

    def move(self, record_id: str, state: str, **fields: Any) -> None:
        """Move one record to ``state``; refuse a move :data:`MOVES` does not allow."""
        unknown = set(fields) - set(_FIELDS)
        if unknown:
            raise ConfigError(f"unknown record fields: {sorted(unknown)}")
        now = _stamp(self.clock())
        with contextlib.closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT state FROM alpha_evals WHERE id = ?", (record_id,)
            ).fetchone()
            if row is None:
                raise ConfigError(f"no evaluation record '{record_id}'.")
            if state not in MOVES.get(row["state"], frozenset()):
                raise ConfigError(f"an evaluation cannot move from {row['state']} to {state}.")
            sets = {"state": state, **fields}
            for key in _JSON_FIELDS:
                if key in sets and not isinstance(sets[key], str | None):
                    sets[key] = json.dumps(sets[key], sort_keys=True)
            if state == "running":
                sets["started_at"] = now
            else:
                sets["finished_at"] = now
            names = ", ".join(f"{k} = ?" for k in sets)
            conn.execute(
                f"UPDATE alpha_evals SET {names} WHERE id = ? AND state = ?",  # noqa: S608
                (*sets.values(), record_id, row["state"]),
            )

    def mark_stale(self) -> int:
        """Fail ``running`` records older than :data:`STALE_SECONDS` ("interrupted") and
        ``queued`` ones older than :data:`LOCK_WAIT_SECONDS` + :data:`TURN_SECONDS` ("never
        started"); return how many moved."""
        now = self.clock()
        limits = {
            "running": (now - timedelta(seconds=STALE_SECONDS), "started_at", INTERRUPTED),
            "queued": (
                now - timedelta(seconds=LOCK_WAIT_SECONDS + TURN_SECONDS),
                "created_at",
                NEVER_STARTED,
            ),
        }
        moved = 0
        with contextlib.closing(self._connect()) as conn:
            found = conn.execute(
                "SELECT id, state, created_at, started_at FROM alpha_evals "
                "WHERE state IN ('queued', 'running')"
            ).fetchall()
        for row in found:
            cutoff, column, reason = limits[row["state"]]
            at = _parse(row[column]) or _parse(row["created_at"])
            if at is not None and at < cutoff:
                with contextlib.suppress(ConfigError):
                    self.move(row["id"], "failed", reason=reason)
                    moved += 1
        return moved

    def open_turns(self) -> set[str]:
        """The turns that still have a ``queued`` or ``running`` record."""
        with contextlib.closing(self._connect()) as conn:
            found = conn.execute(
                "SELECT DISTINCT turn_id FROM alpha_evals WHERE state IN ('queued', 'running')"
            ).fetchall()
        return {r["turn_id"] for r in found}


def public(row: dict[str, Any]) -> dict[str, Any]:
    """A record as ``vth alphas evals`` shows it: the benchmark as ``{run_id, dataset,
    profile}`` instead of the whole request, and the results as objects."""
    out = {k: v for k, v in row.items() if k not in ("request_json", *_JSON_FIELDS)}
    request: dict[str, Any] = {}
    with contextlib.suppress(TypeError, ValueError):
        loaded = json.loads(row.get("request_json") or "null")
        if isinstance(loaded, dict):
            request = loaded
    out["benchmark"] = (
        {
            "run_id": row.get("benchmark_run_id"),
            "dataset": request.get("dataset"),
            "profile": request.get("profile"),
        }
        if row.get("benchmark_run_id")
        else None
    )
    for key in _JSON_FIELDS:
        value = None
        with contextlib.suppress(TypeError, ValueError):
            value = json.loads(row.get(key) or "null")
        out[key.removesuffix("_json")] = value
    return out
