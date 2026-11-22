"""SQLite storage for remote device sessions and one-time pair codes (Spec 30 §3.8)."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from vector_trading.errors import ConfigError
from vector_trading.services.remote import pairing

SCHEMA = """
CREATE TABLE IF NOT EXISTS pair_codes (
    id         TEXT PRIMARY KEY,
    code_hash  TEXT NOT NULL UNIQUE,
    label      TEXT,
    created    TEXT NOT NULL,
    expires    TEXT NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0 CHECK (used IN (0, 1)),
    used_at    TEXT,
    device_id  TEXT
);

CREATE TABLE IF NOT EXISTS devices (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    platform   TEXT NOT NULL CHECK (platform IN ('ios', 'android')),
    scope      TEXT NOT NULL CHECK (scope IN ('mobile')),
    label      TEXT,
    token_hash TEXT NOT NULL UNIQUE,
    created    TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    last_ip    TEXT NOT NULL,
    revoked    INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)),
    revoked_at TEXT
);
"""


@dataclass(frozen=True)
class PairCode:
    """Pairing code representation; code exists only in memory (Spec 30 §3.12)."""

    id: str
    code: str
    created: str
    expires: str
    label: str | None


@dataclass(frozen=True)
class Device:
    """Paired device record in SQLite (Spec 30 §3.12)."""

    id: str
    name: str
    platform: str
    scope: str
    label: str | None
    created: str
    last_seen: str
    last_ip: str
    revoked: int
    revoked_at: str | None


def _format_utc(dt: datetime) -> str:
    """Format aware datetime as UTC YYYY-MM-DDTHH:MM:SSZ."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(ts: str) -> datetime:
    """Parse UTC string formatted as YYYY-MM-DDTHH:MM:SSZ."""
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


class RemoteStore:
    """Thread-safe SQLite store for device tokens and pairing codes."""

    def __init__(
        self,
        path: Path,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = path.resolve()
        parent = self.path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                parent.chmod(0o700)

        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            cur = conn.execute("PRAGMA user_version;")
            row = cur.fetchone()
            user_ver = int(row[0]) if row else 0
            if user_ver == 0:
                conn.executescript(SCHEMA)
                conn.execute("PRAGMA user_version = 1;")
        if os.name == "posix" and self.path.is_file():
            with contextlib.suppress(OSError):
                self.path.chmod(0o600)

    def create_code(
        self,
        ttl_seconds: int = 300,
        label: str | None = None,
        new_code: Callable[[], str] = pairing.new_code,
    ) -> PairCode:
        """Create a new one-time pairing code. Clean old expired codes."""
        now = self._clock()
        created = _format_utc(now)
        expires = _format_utc(now + timedelta(seconds=ttl_seconds))
        purge_before = _format_utc(now - timedelta(seconds=86400))

        with self._lock, self._connect() as conn:
            # Delete codes expired older than 24h
            conn.execute("DELETE FROM pair_codes WHERE expires < ?", (purge_before,))

            # Insert code with collision retry (at most 3 attempts)
            for attempt in range(3):
                code = new_code()
                norm = pairing.normalize_code(code)
                if norm is None:
                    continue
                code_id = "pc_" + secrets.token_hex(5)
                code_hash = hashlib.sha256(norm.encode("ascii")).hexdigest()
                try:
                    conn.execute(
                        "INSERT INTO pair_codes (id, code_hash, label, created, expires, used) "
                        "VALUES (?, ?, ?, ?, ?, 0)",
                        (code_id, code_hash, label, created, expires),
                    )
                    return PairCode(
                        id=code_id,
                        code=code,
                        created=created,
                        expires=expires,
                        label=label,
                    )
                except sqlite3.IntegrityError:
                    if attempt == 2:
                        raise
        raise RuntimeError("failed to generate unique pairing code")

    def redeem(
        self,
        code: str,
        device_name: str,
        platform: str,
        client: str,
        new_token: Callable[[], str] = pairing.new_token,
    ) -> tuple[Device, str] | None:
        """Atomically redeem a pairing code in one transaction (Spec 30 §3.8)."""
        norm = pairing.normalize_code(code)
        if norm is None:
            return None
        target_hash = hashlib.sha256(norm.encode("ascii")).hexdigest()
        now = self._clock()
        now_iso = _format_utc(now)

        with self._lock, self._connect() as conn:
            conn.isolation_level = None  # manage transactions manually
            conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = conn.execute(
                    "SELECT id, label, code_hash FROM pair_codes "
                    "WHERE code_hash = ? AND used = 0 AND expires > ?",
                    (target_hash, now_iso),
                )
                row = cur.fetchone()
                if row is None or not hmac.compare_digest(row["code_hash"], target_hash):
                    conn.execute("ROLLBACK;")
                    return None

                code_id = str(row["id"])
                label = row["label"]

                device_id = "d_" + secrets.token_hex(5)
                token = new_token()
                token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()

                cur_up = conn.execute(
                    "UPDATE pair_codes SET used = 1, used_at = ?, device_id = ? "
                    "WHERE id = ? AND used = 0",
                    (now_iso, device_id, code_id),
                )
                if cur_up.rowcount != 1:
                    conn.execute("ROLLBACK;")
                    return None

                conn.execute(
                    "INSERT INTO devices (id, name, platform, scope, label, token_hash, "
                    "created, last_seen, last_ip, revoked) "
                    "VALUES (?, ?, ?, 'mobile', ?, ?, ?, ?, ?, 0)",
                    (
                        device_id,
                        device_name,
                        platform,
                        label,
                        token_hash,
                        now_iso,
                        now_iso,
                        client,
                    ),
                )
                conn.execute("COMMIT;")
                return (
                    Device(
                        id=device_id,
                        name=device_name,
                        platform=platform,
                        scope="mobile",
                        label=label,
                        created=now_iso,
                        last_seen=now_iso,
                        last_ip=client,
                        revoked=0,
                        revoked_at=None,
                    ),
                    token,
                )
            except Exception:
                conn.execute("ROLLBACK;")
                raise

    def device_for_token(self, token: str) -> Device | None:
        """Lookup active (revoked = 0) device by clear token (Spec 30 §3.2)."""
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "SELECT id, name, platform, scope, label, token_hash, "
                "created, last_seen, last_ip, revoked, revoked_at "
                "FROM devices WHERE token_hash = ? AND revoked = 0",
                (token_hash,),
            )
            row = cur.fetchone()
            if row is None or not hmac.compare_digest(row["token_hash"], token_hash):
                return None
            return Device(
                id=str(row["id"]),
                name=str(row["name"]),
                platform=str(row["platform"]),
                scope=str(row["scope"]),
                label=row["label"],
                created=str(row["created"]),
                last_seen=str(row["last_seen"]),
                last_ip=str(row["last_ip"]),
                revoked=int(row["revoked"]),
                revoked_at=row["revoked_at"],
            )

    def touch(self, device_id: str, client: str) -> None:
        """Apply the 60 s or IP change touch rule (Spec 30 §3.9)."""
        now = self._clock()
        now_iso = _format_utc(now)
        with self._lock, self._connect() as conn:
            cur = conn.execute("SELECT last_seen, last_ip FROM devices WHERE id = ?", (device_id,))
            row = cur.fetchone()
            if row is None:
                return

            last_seen_dt = _parse_utc(str(row["last_seen"]))
            last_ip = str(row["last_ip"])

            if last_ip != client or (now - last_seen_dt).total_seconds() >= 60.0:
                conn.execute(
                    "UPDATE devices SET last_seen = ?, last_ip = ? WHERE id = ?",
                    (now_iso, client, device_id),
                )

    def revoke(self, device_id: str) -> Device:
        """Revoke a device by id (Spec 30 §3.12). Raises ConfigError if unknown."""
        now_iso = _format_utc(self._clock())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "SELECT id, name, platform, scope, label, created, last_seen, last_ip, "
                "revoked, revoked_at FROM devices WHERE id = ?",
                (device_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise ConfigError(f"device '{device_id}' not found")

            if int(row["revoked"]) == 1:
                return Device(
                    id=str(row["id"]),
                    name=str(row["name"]),
                    platform=str(row["platform"]),
                    scope=str(row["scope"]),
                    label=row["label"],
                    created=str(row["created"]),
                    last_seen=str(row["last_seen"]),
                    last_ip=str(row["last_ip"]),
                    revoked=1,
                    revoked_at=row["revoked_at"],
                )

            conn.execute(
                "UPDATE devices SET revoked = 1, revoked_at = ? WHERE id = ?",
                (now_iso, device_id),
            )
            return Device(
                id=str(row["id"]),
                name=str(row["name"]),
                platform=str(row["platform"]),
                scope=str(row["scope"]),
                label=row["label"],
                created=str(row["created"]),
                last_seen=str(row["last_seen"]),
                last_ip=str(row["last_ip"]),
                revoked=1,
                revoked_at=now_iso,
            )

    def revoke_all(self) -> list[Device]:
        """Revoke all active devices. Returns the ones that were active (Spec 30 §3.12)."""
        now_iso = _format_utc(self._clock())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "SELECT id, name, platform, scope, label, created, last_seen, last_ip, "
                "revoked, revoked_at FROM devices WHERE revoked = 0"
            )
            active_rows = cur.fetchall()
            revoked_devices: list[Device] = [
                Device(
                    id=str(row["id"]),
                    name=str(row["name"]),
                    platform=str(row["platform"]),
                    scope=str(row["scope"]),
                    label=row["label"],
                    created=str(row["created"]),
                    last_seen=str(row["last_seen"]),
                    last_ip=str(row["last_ip"]),
                    revoked=1,
                    revoked_at=now_iso,
                )
                for row in active_rows
            ]
            conn.execute(
                "UPDATE devices SET revoked = 1, revoked_at = ? WHERE revoked = 0",
                (now_iso,),
            )
            return revoked_devices

    def devices(self) -> list[Device]:
        """List all devices, newest first (Spec 30 §3.12)."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "SELECT id, name, platform, scope, label, created, last_seen, last_ip, "
                "revoked, revoked_at FROM devices ORDER BY created DESC, rowid DESC"
            )
            return [
                Device(
                    id=str(r["id"]),
                    name=str(r["name"]),
                    platform=str(r["platform"]),
                    scope=str(r["scope"]),
                    label=r["label"],
                    created=str(r["created"]),
                    last_seen=str(r["last_seen"]),
                    last_ip=str(r["last_ip"]),
                    revoked=int(r["revoked"]),
                    revoked_at=r["revoked_at"],
                )
                for r in cur.fetchall()
            ]

    def pending_codes(self) -> int:
        """Count unused and not expired pairing codes (Spec 30 §3.12)."""
        now_iso = _format_utc(self._clock())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "SELECT COUNT(*) FROM pair_codes WHERE used = 0 AND expires > ?",
                (now_iso,),
            )
            row = cur.fetchone()
            return int(row[0]) if row else 0


__all__ = ["Device", "PairCode", "RemoteStore"]
