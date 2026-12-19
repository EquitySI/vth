"""SQLite storage for remote device sessions and one-time pair codes (Spec 30 §3.8)."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from vector_trading.errors import ConfigError
from vector_trading.services.remote import pairing, store_v3

#: The life of a pairing code in seconds (Spec 30 section 5.6).
MIN_CODE_TTL = 60
MAX_CODE_TTL = 900
#: A device not seen for this long is revoked by the next request with its token (section 3.9).
IDLE_LIMIT = timedelta(days=90)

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

#: Version 2 (distributed mode): laptops, desktops and workers pair too, each code names the scope
#: it grants, and the main keeps the workers it added (``nodes``, see ``remote/nodes.py``). SQLite
#: cannot change a CHECK, so ``devices`` is copied into a new table.
MIGRATION_2 = """
CREATE TABLE devices_v2 (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    platform   TEXT NOT NULL CHECK (platform IN ('ios', 'android', 'laptop', 'desktop', 'worker')),
    scope      TEXT NOT NULL CHECK (scope IN ('mobile', 'operator', 'worker')),
    label      TEXT,
    token_hash TEXT NOT NULL UNIQUE,
    created    TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    last_ip    TEXT NOT NULL,
    revoked    INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)),
    revoked_at TEXT,
    node_id    TEXT
);
INSERT INTO devices_v2 (id, name, platform, scope, label, token_hash, created, last_seen, last_ip,
                        revoked, revoked_at)
    SELECT id, name, platform, scope, label, token_hash, created, last_seen, last_ip, revoked,
           revoked_at FROM devices;
DROP TABLE devices;
ALTER TABLE devices_v2 RENAME TO devices;
ALTER TABLE pair_codes ADD COLUMN scope TEXT NOT NULL DEFAULT 'mobile'
    CHECK (scope IN ('mobile', 'operator', 'worker'));
CREATE TABLE IF NOT EXISTS nodes (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    url         TEXT NOT NULL,
    fingerprint TEXT,
    public_key  TEXT NOT NULL,
    token       TEXT,
    device_id   TEXT NOT NULL,
    version     TEXT NOT NULL,
    protocol    INTEGER NOT NULL,
    added       TEXT NOT NULL,
    checked     TEXT,
    verified    TEXT,
    state       TEXT NOT NULL DEFAULT 'connected',
    reason      TEXT,
    revoked     INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)),
    revoked_at  TEXT
);
"""
SCHEMA_VERSION = store_v3.SCHEMA_VERSION

#: The scope a pairing grants to each platform; a code redeems only for its own scope.
PLATFORM_SCOPE = {
    "ios": "mobile",
    "android": "mobile",
    "laptop": "operator",
    "desktop": "operator",
    "worker": "worker",
}


def _wal(conn: sqlite3.Connection, tries: int = 50) -> None:
    """Switch a store to WAL. The first switch of a fresh file needs it unlocked, and SQLite
    does not wait for that, so another first open is waited for here, up to about 5 seconds."""
    for attempt in range(tries):
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            return
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) or attempt == tries - 1:
                raise
            time.sleep(0.1)


@dataclass(frozen=True)
class PairCode:
    """Pairing code representation; code exists only in memory (Spec 30 §3.12)."""

    id: str
    code: str
    created: str
    expires: str
    label: str | None
    replaced: int = 0  # the earlier unused codes that creating this one ended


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
    node_id: str | None = None


def _format_utc(dt: datetime) -> str:
    """Format aware datetime as UTC YYYY-MM-DDTHH:MM:SSZ."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(ts: str) -> datetime:
    """Parse UTC string formatted as YYYY-MM-DDTHH:MM:SSZ."""
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def check_code_ttl(ttl_seconds: int) -> None:
    """Raise ConfigError for a code life outside 60 to 900 s."""
    if not MIN_CODE_TTL <= ttl_seconds <= MAX_CODE_TTL:
        raise ConfigError(f"--ttl must be between {MIN_CODE_TTL} and {MAX_CODE_TTL} seconds")


def idle_expires(device: Device) -> str | None:
    """When an unused device is revoked: ``last_seen`` plus 90 days; None once revoked."""
    if device.revoked:
        return None
    return _format_utc(_parse_utc(device.last_seen) + IDLE_LIMIT)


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
        _wal(conn)
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            # The version is read and both steps run in one write transaction: another first
            # open of the same file waits here, then reads the version this one wrote.
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute("PRAGMA user_version;").fetchone()
            user_ver = int(row[0]) if row else 0
            v3 = store_v3.MIGRATION_3
            steps = {0: (SCHEMA, MIGRATION_2, v3), 1: (MIGRATION_2, v3), 2: (v3,)}.get(user_ver, ())
            for script in steps:
                for statement in script.split(";"):
                    if statement.strip():
                        conn.execute(statement)
            if steps:
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
            conn.execute("COMMIT;")
        if os.name == "posix" and self.path.is_file():
            with contextlib.suppress(OSError):
                self.path.chmod(0o600)

    def create_code(
        self,
        ttl_seconds: int = 300,
        label: str | None = None,
        new_code: Callable[[], str] = pairing.new_code,
        scope: str = "mobile",
    ) -> PairCode:
        """Create a one-time pairing code for ``scope`` and end every earlier unused one (3.8)."""
        check_code_ttl(ttl_seconds)
        if scope not in set(PLATFORM_SCOPE.values()):
            raise ConfigError(f"unknown scope '{scope}'")
        now = self._clock()
        created = _format_utc(now)
        expires = _format_utc(now + timedelta(seconds=ttl_seconds))
        purge_before = _format_utc(now - timedelta(seconds=86400))

        with self._lock, self._connect() as conn:
            conn.isolation_level = None  # manage transactions manually
            # IMMEDIATE: two processes cannot both leave a live code behind.
            conn.execute("BEGIN IMMEDIATE;")
            try:
                # Delete codes expired older than 24h
                conn.execute("DELETE FROM pair_codes WHERE expires < ?", (purge_before,))
                replaced = conn.execute(
                    "UPDATE pair_codes SET expires = ? WHERE used = 0 AND expires > ?",
                    (created, created),
                ).rowcount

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
                            "INSERT INTO pair_codes "
                            "(id, code_hash, label, created, expires, used, scope) "
                            "VALUES (?, ?, ?, ?, ?, 0, ?)",
                            (code_id, code_hash, label, created, expires, scope),
                        )
                    except sqlite3.IntegrityError:
                        if attempt == 2:
                            raise
                        continue
                    conn.execute("COMMIT;")
                    return PairCode(
                        id=code_id,
                        code=code,
                        created=created,
                        expires=expires,
                        label=label,
                        replaced=replaced,
                    )
                raise RuntimeError("failed to generate unique pairing code")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

    def redeem(
        self,
        code: str,
        device_name: str,
        platform: str,
        client: str,
        new_token: Callable[[], str] = pairing.new_token,
        node_id: str | None = None,
    ) -> tuple[Device, str] | None:
        """Atomically redeem a pairing code in one transaction (Spec 30 §3.8).

        A code redeems only for a platform of its scope: a phone code never pairs a worker."""
        norm = pairing.normalize_code(code)
        scope = PLATFORM_SCOPE.get(platform)
        if norm is None or scope is None:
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
                    "WHERE code_hash = ? AND used = 0 AND expires > ? AND scope = ?",
                    (target_hash, now_iso, scope),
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
                    "created, last_seen, last_ip, revoked, node_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (
                        device_id,
                        device_name,
                        platform,
                        scope,
                        label,
                        token_hash,
                        now_iso,
                        now_iso,
                        client,
                        node_id,
                    ),
                )
                conn.execute("COMMIT;")
                return (
                    Device(
                        id=device_id,
                        name=device_name,
                        platform=platform,
                        scope=scope,
                        label=label,
                        created=now_iso,
                        last_seen=now_iso,
                        last_ip=client,
                        revoked=0,
                        revoked_at=None,
                        node_id=node_id,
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

    def revoke_idle(self, device: Device) -> bool:
        """Revoke ``device`` when it was not seen for 90 days; True when it is then revoked."""
        now = self._clock()
        if now - _parse_utc(device.last_seen) < IDLE_LIMIT:
            return False
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE devices SET revoked = 1, revoked_at = ? "
                "WHERE id = ? AND revoked = 0 AND last_seen = ?",
                (_format_utc(now), device.id, device.last_seen),
            )
            # Two requests may race: the one that did not write must refuse the token too.
            row = conn.execute("SELECT revoked FROM devices WHERE id = ?", (device.id,)).fetchone()
            return row is not None and int(row["revoked"]) == 1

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
                "revoked, revoked_at, node_id FROM devices ORDER BY created DESC, rowid DESC"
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
                    node_id=r["node_id"],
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


__all__ = [
    "IDLE_LIMIT",
    "MAX_CODE_TTL",
    "MIN_CODE_TTL",
    "PLATFORM_SCOPE",
    "SCHEMA_VERSION",
    "Device",
    "PairCode",
    "RemoteStore",
    "check_code_ttl",
    "idle_expires",
]
