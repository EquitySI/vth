"""Export keys of the live export: create, verify, record use and revoke (Spec 38 section 2).

A key is returned once, by :meth:`KeyStore.create`; only its SHA-256 hash is stored, and the
hash never leaves this module. No web types and no printing. Only ``create`` creates the
database file; every other call on a missing file reads as empty and writes nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeAlias

from vector_trading.errors import ConfigError
from vector_trading.services.origins import parse_origin

KEY_PREFIX = "vtk_"
KEY_RE = re.compile(r"^vtk_[A-Za-z0-9_-]{43}$")
TOPICS = ("orders", "accounts", "executions", "paper", "runs")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$")

MIN_EXPIRY = timedelta(days=1)
MAX_EXPIRY = timedelta(days=3650)
MAX_USES_PER_KEY = 50
MAX_USER_AGENT = 200
TOUCH_INTERVAL = timedelta(seconds=60)

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

SCHEMA = """
CREATE TABLE IF NOT EXISTS keys (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    hint TEXT NOT NULL,
    topics TEXT NOT NULL,
    origins TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT,
    revoked INTEGER NOT NULL DEFAULT 0,
    revoked_at TEXT,
    last_used_at TEXT,
    last_ip TEXT,
    last_origin TEXT,
    last_user_agent TEXT,
    last_route TEXT,
    use_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS key_uses (
    key_id TEXT NOT NULL REFERENCES keys(id) ON DELETE CASCADE,
    ip TEXT NOT NULL,
    origin TEXT NOT NULL,
    user_agent TEXT NOT NULL,
    route TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (key_id, ip, origin, user_agent, route)
);
"""

_SELECT_BY_HASH = """
SELECT
    key_hash,
    id,
    name,
    hint,
    topics,
    origins,
    created_at,
    expires_at,
    revoked,
    revoked_at,
    last_used_at,
    last_ip,
    last_origin,
    last_user_agent,
    last_route,
    use_count
FROM keys
WHERE key_hash = ?
"""

_SELECT_BY_ID = """
SELECT
    id,
    name,
    hint,
    topics,
    origins,
    created_at,
    expires_at,
    revoked,
    revoked_at,
    last_used_at,
    last_ip,
    last_origin,
    last_user_agent,
    last_route,
    use_count
FROM keys
WHERE id = ?
"""

_SELECT_ALL = """
SELECT
    id,
    name,
    hint,
    topics,
    origins,
    created_at,
    expires_at,
    revoked,
    revoked_at,
    last_used_at,
    last_ip,
    last_origin,
    last_user_agent,
    last_route,
    use_count
FROM keys
ORDER BY created_at DESC, rowid DESC
"""

_SELECT_LIVE_NAME = """
SELECT
    id
FROM keys
WHERE name = ?
    AND revoked = 0
"""

_INSERT_KEY = """
INSERT INTO keys (
    id,
    name,
    key_hash,
    hint,
    topics,
    origins,
    created_at,
    expires_at
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""

_REVOKE_ONE = """
UPDATE keys
SET
    revoked = 1,
    revoked_at = ?
WHERE id = ?
    AND revoked = 0
"""

_REVOKE_ACTIVE = """
UPDATE keys
SET
    revoked = 1,
    revoked_at = ?
WHERE revoked = 0
    AND (expires_at IS NULL OR expires_at > ?)
"""

_SELECT_ACTIVE_ORIGINS = """
SELECT
    origins
FROM keys
WHERE revoked = 0
    AND (expires_at IS NULL OR expires_at > ?)
"""

_SELECT_USE_SEEN = """
SELECT
    last_seen
FROM key_uses
WHERE key_id = ?
    AND ip = ?
    AND origin = ?
    AND user_agent = ?
    AND route = ?
"""

_UPDATE_LAST_USE = """
UPDATE keys
SET
    use_count = use_count + 1,
    last_used_at = ?,
    last_ip = ?,
    last_origin = ?,
    last_user_agent = ?,
    last_route = ?
WHERE id = ?
"""

_UPSERT_USE = """
INSERT INTO key_uses (
    key_id,
    ip,
    origin,
    user_agent,
    route,
    first_seen,
    last_seen,
    count
)
VALUES (?, ?, ?, ?, ?, ?, ?, 1)
ON CONFLICT (key_id, ip, origin, user_agent, route) DO UPDATE SET
    last_seen = excluded.last_seen,
    count = count + 1
"""

_TRIM_USES = """
DELETE FROM key_uses
WHERE key_id = ?
    AND rowid NOT IN (
        SELECT
            rowid
        FROM key_uses
        WHERE key_id = ?
        ORDER BY last_seen DESC, rowid DESC
        LIMIT ?
    )
"""

_SELECT_USES = """
SELECT
    key_id,
    ip,
    origin,
    user_agent,
    route,
    first_seen,
    last_seen,
    count
FROM key_uses
WHERE key_id = ?
ORDER BY last_seen DESC, rowid DESC
"""


@dataclass(frozen=True)
class ExportKey:
    """One export key as stored, without the key and without its hash."""

    id: str
    name: str
    hint: str
    topics: tuple[str, ...]
    origins: tuple[str, ...]
    created_at: str
    expires_at: str | None
    revoked: bool
    revoked_at: str | None
    last_used_at: str | None
    last_ip: str | None
    last_origin: str | None
    last_user_agent: str | None
    last_route: str | None
    use_count: int


@dataclass(frozen=True)
class KeyUse:
    """One client tuple (IP, ``Origin``, ``User-Agent``, route) seen with a key."""

    key_id: str
    ip: str
    origin: str
    user_agent: str
    route: str
    first_seen: str
    last_seen: str
    count: int


#: The method `KeyStore.list` hides the builtin inside the class, so its types are named here.
KeyList: TypeAlias = list[ExportKey]
UseList: TypeAlias = list[KeyUse]


def export_dir(home: Path) -> Path:
    """Return ``<home>/export``, ensuring the directory exists with mode 0700."""
    path = home.resolve() / "export"
    _private_dir(path)
    return path


def key_state(key: ExportKey, now: datetime) -> str:
    """``revoked``, ``expired`` (``now`` is not before ``expires_at``) or ``active``."""
    if key.revoked:
        return "revoked"
    if key.expires_at is not None and _utc(now) >= _parse_time(key.expires_at):
        return "expired"
    return "active"


def _private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        path.chmod(0o700)


def _utc(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("now must be a timezone-aware UTC datetime")
    return now.astimezone(UTC)


def _format_time(moment: datetime) -> str:
    return _utc(moment).strftime(_TIME_FORMAT)


def _parse_time(text: str) -> datetime:
    return datetime.strptime(text, _TIME_FORMAT).replace(tzinfo=UTC)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def _check_name(name: str) -> str:
    if not NAME_RE.fullmatch(name):
        raise ConfigError(
            f"{name!r} is not a valid key name: use 1 to 64 letters, digits, spaces, '.', '_' "
            "or '-', starting with a letter or digit"
        )
    return name


def _check_topics(topics: Sequence[str] | None) -> tuple[str, ...]:
    if topics is None:
        return tuple(sorted(TOPICS))
    if not topics:
        raise ConfigError(f"give at least one topic: {', '.join(TOPICS)}")
    for topic in topics:
        if topic not in TOPICS:
            raise ConfigError(f"{topic!r} is not a topic: use one of {', '.join(TOPICS)}")
    return tuple(sorted(set(topics)))


def _check_origins(origins: Sequence[str]) -> tuple[str, ...]:
    checked: set[str] = set()
    for item in origins:
        origin = parse_origin(item)
        if origin is None:
            raise ConfigError(
                f"{item!r} is not an allowed origin: list an exact http(s)://host[:port], "
                "with no path"
            )
        checked.add(origin)
    return tuple(sorted(checked))


def _check_expiry(expires_at: datetime | None, now: datetime) -> str | None:
    if expires_at is None:
        return None
    left = _utc(expires_at) - _utc(now)
    if left < MIN_EXPIRY or left > MAX_EXPIRY:
        raise ConfigError("the expiry must be 1 to 3650 days after creation")
    return _format_time(expires_at)


def _key_of(row: sqlite3.Row) -> ExportKey:
    return ExportKey(
        id=str(row["id"]),
        name=str(row["name"]),
        hint=str(row["hint"]),
        topics=tuple(json.loads(row["topics"])),
        origins=tuple(json.loads(row["origins"])),
        created_at=str(row["created_at"]),
        expires_at=row["expires_at"],
        revoked=bool(row["revoked"]),
        revoked_at=row["revoked_at"],
        last_used_at=row["last_used_at"],
        last_ip=row["last_ip"],
        last_origin=row["last_origin"],
        last_user_agent=row["last_user_agent"],
        last_route=row["last_route"],
        use_count=int(row["use_count"]),
    )


def _use_of(row: sqlite3.Row) -> KeyUse:
    return KeyUse(
        key_id=str(row["key_id"]),
        ip=str(row["ip"]),
        origin=str(row["origin"]),
        user_agent=str(row["user_agent"]),
        route=str(row["route"]),
        first_seen=str(row["first_seen"]),
        last_seen=str(row["last_seen"]),
        count=int(row["count"]),
    )


class KeyStore:
    """The export keys in ``<home>/export/keys.sqlite3``: a short-lived connection per call,
    under a lock, as the device store does."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self._lock = threading.Lock()

    def _connect(self) -> contextlib.closing[sqlite3.Connection]:
        """A connection to the existing file; ``mode=rw`` never creates it."""
        uri = self.path.as_uri() + "?mode=rw"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        return contextlib.closing(conn)

    @contextlib.contextmanager
    def _transaction(self, begin: str = "BEGIN IMMEDIATE;") -> Iterator[sqlite3.Connection]:
        """One transaction under the lock, committed on success and rolled back on error."""
        with self._lock, self._connect() as conn:
            conn.execute(begin)
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK;")
                raise
            conn.execute("COMMIT;")

    def _ensure_file(self) -> None:
        """Create the directory (0700) and the database file (0600), then the schema.

        SQLite gives its journal the mode of the database file, so no file here is readable
        by another user."""
        _private_dir(self.path.parent)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        os.close(os.open(self.path, flags, 0o600))
        if os.name == "posix":
            self.path.chmod(0o600)
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA)

    def _read(self, sql: str, params: tuple[Any, ...]) -> list[sqlite3.Row]:
        if not self.path.is_file():
            return []
        with self._transaction("BEGIN;") as conn:
            return list(conn.execute(sql, params).fetchall())

    def create(
        self,
        name: str,
        topics: Sequence[str] | None,
        origins: Sequence[str],
        expires_at: datetime | None,
        now: datetime,
    ) -> tuple[ExportKey, str]:
        """Create a key and return its row and the plain key, the only time it is seen."""
        created_at = _format_time(now)
        checked_name = _check_name(name)
        checked_topics = _check_topics(topics)
        checked_origins = _check_origins(origins)
        expires = _check_expiry(expires_at, now)

        self._ensure_file()
        with self._transaction() as conn:
            if conn.execute(_SELECT_LIVE_NAME, (checked_name,)).fetchone() is not None:
                raise ConfigError(f"a key named {checked_name!r} already exists; revoke it first")
            for attempt in range(3):
                key_id = "k_" + secrets.token_hex(5)
                key = KEY_PREFIX + secrets.token_urlsafe(32)
                try:
                    conn.execute(
                        _INSERT_KEY,
                        (
                            key_id,
                            checked_name,
                            _hash(key),
                            key[-4:],
                            json.dumps(list(checked_topics)),
                            json.dumps(list(checked_origins)),
                            created_at,
                            expires,
                        ),
                    )
                except sqlite3.IntegrityError:
                    if attempt == 2:
                        raise
                    continue
                row = conn.execute(_SELECT_BY_ID, (key_id,)).fetchone()
                return _key_of(row), key
        raise RuntimeError("failed to create a unique export key")

    def verify(self, presented: str, now: datetime) -> ExportKey | None:
        """The active key ``presented`` is; ``None`` for unknown, revoked, expired or malformed."""
        if not KEY_RE.fullmatch(presented):
            return None
        digest = _hash(presented)
        rows = self._read(_SELECT_BY_HASH, (digest,))
        if not rows:
            return None
        row = rows[0]
        if not hmac.compare_digest(str(row["key_hash"]), digest):
            return None
        key = _key_of(row)
        if key_state(key, now) != "active":
            return None
        return key

    def is_active(self, key_id: str, now: datetime) -> bool:
        """True while the key exists, is not revoked and ``now`` is before its expiry."""
        rows = self._read(_SELECT_BY_ID, (key_id,))
        return bool(rows) and key_state(_key_of(rows[0]), now) == "active"

    def touch(
        self,
        key_id: str,
        ip: str,
        origin: str | None,
        user_agent: str | None,
        route: str,
        now: datetime,
    ) -> None:
        """Record a use, at most once per client tuple per 60 s (Spec 38 section 2.3)."""
        seen = _format_time(now)
        client = (key_id, ip, origin or "", (user_agent or "")[:MAX_USER_AGENT], route)
        if not self.path.is_file():
            return
        with self._transaction() as conn:
            if conn.execute(_SELECT_BY_ID, (key_id,)).fetchone() is None:
                return
            last = conn.execute(_SELECT_USE_SEEN, client).fetchone()
            if last is not None and _utc(now) - _parse_time(last["last_seen"]) < TOUCH_INTERVAL:
                return
            conn.execute(_UPDATE_LAST_USE, (seen, *client[1:], key_id))
            conn.execute(_UPSERT_USE, (*client, seen, seen))
            conn.execute(_TRIM_USES, (key_id, key_id, MAX_USES_PER_KEY))

    def revoke(self, id_or_name: str, now: datetime) -> int:
        """Revoke a key by exact id, else by name among keys not revoked; the count revoked.

        A known id that is already revoked counts 0. No match raises :class:`ConfigError`.
        """
        revoked_at = _format_time(now)
        if not self.path.is_file():
            raise ConfigError(f"export key '{id_or_name}' not found")
        with self._transaction() as conn:
            key_id: str | None = None
            if conn.execute(_SELECT_BY_ID, (id_or_name,)).fetchone() is not None:
                key_id = id_or_name
            else:
                named = conn.execute(_SELECT_LIVE_NAME, (id_or_name,)).fetchone()
                if named is not None:
                    key_id = str(named["id"])
            if key_id is None:
                raise ConfigError(f"export key '{id_or_name}' not found")
            return conn.execute(_REVOKE_ONE, (revoked_at, key_id)).rowcount

    def revoke_all(self, now: datetime) -> int:
        """Revoke every active key; the count revoked."""
        revoked_at = _format_time(now)
        if not self.path.is_file():
            return 0
        with self._transaction() as conn:
            return conn.execute(_REVOKE_ACTIVE, (revoked_at, revoked_at)).rowcount

    def list(self) -> KeyList:
        """Every key, newest first."""
        return [_key_of(row) for row in self._read(_SELECT_ALL, ())]

    def uses(self, key_id: str) -> UseList:
        """The client tuples of a key, newest ``last_seen`` first."""
        return [_use_of(row) for row in self._read(_SELECT_USES, (key_id,))]

    def allowed_origins(self, now: datetime) -> frozenset[str]:
        """The union of the origins of the active keys."""
        rows = self._read(_SELECT_ACTIVE_ORIGINS, (_format_time(now),))
        return frozenset(origin for row in rows for origin in json.loads(row["origins"]))


__all__ = [
    "KEY_PREFIX",
    "KEY_RE",
    "NAME_RE",
    "TOPICS",
    "ExportKey",
    "KeyStore",
    "KeyUse",
    "export_dir",
    "key_state",
]
