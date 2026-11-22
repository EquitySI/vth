"""SQLite storage for remote device sessions and one-time pair codes."""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS pair_codes (
    id TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    created TEXT NOT NULL,
    expires TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    label TEXT
);
CREATE INDEX IF NOT EXISTS idx_pair_codes_hash ON pair_codes(code_hash);

CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    platform TEXT NOT NULL,
    scope TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_ip TEXT,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_devices_token_hash ON devices(token_hash);
"""

SQL_SELECT_BY_HASH = (
    "SELECT id, name, platform, scope, token_hash, created, last_seen, last_ip, revoked "
    "FROM devices WHERE token_hash = ? AND revoked = 0"
)

SQL_SELECT_BY_ID = (
    "SELECT id, name, platform, scope, token_hash, created, last_seen, last_ip, revoked "
    "FROM devices WHERE id = ?"
)

SQL_SELECT_ALL = (
    "SELECT id, name, platform, scope, token_hash, created, last_seen, last_ip, revoked "
    "FROM devices ORDER BY created DESC"
)


@dataclass(frozen=True)
class PairCodeRow:
    id: str
    code_hash: str
    created: str
    expires: str
    used: int
    label: str | None


@dataclass(frozen=True)
class DeviceRow:
    id: str
    name: str
    platform: str
    scope: str
    token_hash: str
    created: str
    last_seen: str
    last_ip: str | None
    revoked: int


class RemoteStore:
    """Thread-safe access to <home>/remote/remote.sqlite3."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA)

    def create_pair_code(
        self, code: str, ttl_seconds: int = 300, label: str | None = None
    ) -> PairCodeRow:
        code_id = "pc_" + uuid.uuid4().hex[:10]
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        now = datetime.now(UTC)
        created = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        expires = (now + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO pair_codes (id, code_hash, created, expires, used, label) "
                "VALUES (?, ?, ?, ?, 0, ?)",
                (code_id, code_hash, created, expires, label),
            )
        return PairCodeRow(
            id=code_id,
            code_hash=code_hash,
            created=created,
            expires=expires,
            used=0,
            label=label,
        )

    def consume_pair_code(self, code: str) -> PairCodeRow | None:
        """Atomically find, verify, and mark a code as used if valid and unexpired."""
        target_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "SELECT id, code_hash, created, expires, used, label FROM pair_codes "
                "WHERE used = 0 AND expires > ?",
                (now_iso,),
            )
            matched_id: str | None = None
            matched_row: PairCodeRow | None = None
            for row in cursor.fetchall():
                if hmac.compare_digest(row["code_hash"], target_hash):
                    matched_id = str(row["id"])
                    matched_row = PairCodeRow(
                        id=str(row["id"]),
                        code_hash=str(row["code_hash"]),
                        created=str(row["created"]),
                        expires=str(row["expires"]),
                        used=1,
                        label=row["label"],
                    )
                    break
            if matched_id is None or matched_row is None:
                return None
            cur = conn.execute(
                "UPDATE pair_codes SET used = 1 WHERE id = ? AND used = 0",
                (matched_id,),
            )
            if cur.rowcount != 1:
                return None
            return matched_row

    def create_device(
        self,
        name: str,
        platform: str,
        scope: str,
        token: str,
        client_ip: str | None = None,
    ) -> DeviceRow:
        """Create a new device session. Only the token hash is stored, never plain text."""
        device_id = "d_" + uuid.uuid4().hex[:10]
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO devices (id, name, platform, scope, token_hash, created, "
                "last_seen, last_ip, revoked) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (device_id, name, platform, scope, token_hash, now_iso, now_iso, client_ip),
            )
        return DeviceRow(
            id=device_id,
            name=name,
            platform=platform,
            scope=scope,
            token_hash=token_hash,
            created=now_iso,
            last_seen=now_iso,
            last_ip=client_ip,
            revoked=0,
        )

    def get_device_by_token(self, token: str) -> DeviceRow | None:
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._lock, self._connect() as conn:
            cursor = conn.execute(SQL_SELECT_BY_HASH, (token_hash,))
            row = cursor.fetchone()
            if row is None:
                return None
            if not hmac.compare_digest(row["token_hash"], token_hash):
                return None
            return DeviceRow(
                id=str(row["id"]),
                name=str(row["name"]),
                platform=str(row["platform"]),
                scope=str(row["scope"]),
                token_hash=str(row["token_hash"]),
                created=str(row["created"]),
                last_seen=str(row["last_seen"]),
                last_ip=row["last_ip"],
                revoked=int(row["revoked"]),
            )

    def get_device(self, device_id: str) -> DeviceRow | None:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(SQL_SELECT_BY_ID, (device_id,))
            row = cursor.fetchone()
            if row is None:
                return None
            return DeviceRow(
                id=str(row["id"]),
                name=str(row["name"]),
                platform=str(row["platform"]),
                scope=str(row["scope"]),
                token_hash=str(row["token_hash"]),
                created=str(row["created"]),
                last_seen=str(row["last_seen"]),
                last_ip=row["last_ip"],
                revoked=int(row["revoked"]),
            )

    def list_devices(self) -> list[DeviceRow]:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(SQL_SELECT_ALL)
            return [
                DeviceRow(
                    id=str(r["id"]),
                    name=str(r["name"]),
                    platform=str(r["platform"]),
                    scope=str(r["scope"]),
                    token_hash=str(r["token_hash"]),
                    created=str(r["created"]),
                    last_seen=str(r["last_seen"]),
                    last_ip=r["last_ip"],
                    revoked=int(r["revoked"]),
                )
                for r in cursor.fetchall()
            ]

    def revoke_device(self, device_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (device_id,))
            return cur.rowcount > 0

    def revoke_all_devices(self) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE devices SET revoked = 1 WHERE revoked = 0")
            return cur.rowcount

    def touch_device(self, device_id: str, client_ip: str | None = None) -> None:
        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock, self._connect() as conn:
            if client_ip is not None:
                conn.execute(
                    "UPDATE devices SET last_seen = ?, last_ip = ? WHERE id = ?",
                    (now_iso, client_ip, device_id),
                )
            else:
                conn.execute(
                    "UPDATE devices SET last_seen = ? WHERE id = ?",
                    (now_iso, device_id),
                )


__all__ = ["DeviceRow", "PairCodeRow", "RemoteStore"]
