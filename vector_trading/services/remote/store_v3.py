"""Version 3 of ``remote.sqlite3`` (UX11-01) and the reads and writes it adds.

- ``nodes.last_ready`` and ``nodes.last_ready_at``: the facts of a worker's last good ready report
  (version, protocol range, OS, capacity, dataset and plugin counts, spool), so a worker that does
  not answer still shows what was true then, marked as of that time.
- ``devices.refused_at``: when a revoked device last dialed in with its old token and was refused.

``nodes.name`` exists since version 2; from version 3 a person names a worker (``nodes add
--name``, ``nodes rename``) and two active workers never share a name. The check is in code, not
an index, so a home whose workers already share a host name still opens.

The migration runs in the ``BEGIN IMMEDIATE`` transaction of ``RemoteStore._init_db``, with the
earlier steps, so two first opens never run it twice.
"""

from __future__ import annotations

import hashlib
import hmac
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.remote import pairing

SCHEMA_VERSION = 3

MIGRATION_3 = """
ALTER TABLE nodes ADD COLUMN last_ready TEXT;
ALTER TABLE nodes ADD COLUMN last_ready_at TEXT;
ALTER TABLE devices ADD COLUMN refused_at TEXT
"""

#: ``remote pair`` makes at most this many codes in :data:`CODE_WINDOW` (a code guessed by
#: making codes until one is typed is no faster than a guessed code).
CODE_LIMIT = 5
CODE_WINDOW = timedelta(seconds=60)

_FMT = "%Y-%m-%dT%H:%M:%SZ"


class NameTaken(ConfigError):  # type: ignore[misc]
    """Another active worker has this name (``NAME_TAKEN``)."""

    def __init__(self, name: str, other: str) -> None:
        super().__init__(f"the name '{name}' is taken by worker {other}; choose another")
        self.details = {"name": name, "node_id": other}


class CodesTooOften(ConfigError):  # type: ignore[misc]
    """``remote pair`` made too many codes lately (``PAIR_RATE_LIMITED``)."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            f"too many pairing codes were made in the last {int(CODE_WINDOW.total_seconds())} s; "
            f"try again in {retry_after} s"
        )
        self.details = {"retry_after": retry_after}
        self.retry_after = retry_after


def check_name(raw: str, what: str = "name") -> str:
    """A name of 1 to 64 characters after trimming, with no control character."""
    name = raw.strip()
    if not 1 <= len(name) <= 64 or any(unicodedata.category(c) == "Cc" for c in name):
        raise ConfigError(f"the {what} must be 1 to 64 characters, with no control character")
    return name


def _now(store: Any) -> str:
    return str(store._clock().strftime(_FMT))


# -- devices --------------------------------------------------------------------------------------


def rename_device(store: Any, device_id: str, name: str) -> dict[str, Any]:
    """Give a paired device a new name; returns its id, old and new name."""
    name = check_name(name)
    with store._lock, store._connect() as conn:
        row = conn.execute("SELECT name FROM devices WHERE id = ?", (device_id,)).fetchone()
        if row is None:
            raise ConfigError(f"device '{device_id}' not found")
        conn.execute("UPDATE devices SET name = ? WHERE id = ?", (name, device_id))
    return {"id": device_id, "name": name, "was": str(row["name"])}


def refused_times(store: Any) -> dict[str, str | None]:
    """``refused_at`` of every device, by id."""
    with store._lock, store._connect() as conn:
        rows = conn.execute("SELECT id, refused_at FROM devices").fetchall()
    return {str(r["id"]): r["refused_at"] for r in rows}


def refuse_revoked(store: Any, token: str) -> dict[str, Any] | None:
    """The revoked device that holds ``token``, its ``refused_at`` set to now; None when no
    device holds it (a wrong token says nothing about any device)."""
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    now = _now(store)
    with store._lock, store._connect() as conn:
        row = conn.execute(
            "SELECT id, name, token_hash, revoked_at FROM devices "
            "WHERE token_hash = ? AND revoked = 1",
            (token_hash,),
        ).fetchone()
        if row is None or not hmac.compare_digest(str(row["token_hash"]), token_hash):
            return None
        conn.execute("UPDATE devices SET refused_at = ? WHERE id = ?", (now, row["id"]))
    return {"id": str(row["id"]), "revoked_at": row["revoked_at"], "refused_at": now}


# -- codes ----------------------------------------------------------------------------------------


def code_retry_after(store: Any) -> int:
    """Seconds until ``remote pair`` may make another code; 0 when it may now."""
    now = store._clock()
    since = (now - CODE_WINDOW).strftime(_FMT)
    with store._lock, store._connect() as conn:
        rows = conn.execute(
            "SELECT created FROM pair_codes WHERE created > ? AND scope != 'worker' "
            "ORDER BY created DESC LIMIT ?",
            (since, CODE_LIMIT),
        ).fetchall()
    if len(rows) < CODE_LIMIT:
        return 0
    oldest = datetime.strptime(str(rows[-1]["created"]), _FMT).replace(tzinfo=UTC)
    left = (oldest + CODE_WINDOW - now).total_seconds()
    return max(1, int(left) + (1 if left % 1 else 0))


def code_answer(store: Any, code: str | None, platform: str) -> str:
    """Why a code did not redeem: ``used``, ``expired`` or ``wrong`` (unknown, malformed or of
    another scope: a code of another scope says nothing more than a wrong one)."""
    from vector_trading.services.remote.store import PLATFORM_SCOPE

    norm = pairing.normalize_code(code) if code else None
    if norm is None:
        return "wrong"
    code_hash = hashlib.sha256(norm.encode("ascii")).hexdigest()
    with store._lock, store._connect() as conn:
        row = conn.execute(
            "SELECT code_hash, used, expires, scope FROM pair_codes WHERE code_hash = ?",
            (code_hash,),
        ).fetchone()
    if row is None or not hmac.compare_digest(str(row["code_hash"]), code_hash):
        return "wrong"
    if row["scope"] != PLATFORM_SCOPE.get(platform):
        return "wrong"
    if int(row["used"]):
        return "used"
    if str(row["expires"]) <= _now(store):
        return "expired"
    return "wrong"


def code_seconds_left(store: Any, code: str | None, platform: str) -> int | None:
    """Seconds left on an unused code of ``platform``'s scope; None when it would not redeem."""
    from vector_trading.services.remote.store import PLATFORM_SCOPE

    norm = pairing.normalize_code(code) if code else None
    if norm is None:
        return None
    code_hash = hashlib.sha256(norm.encode("ascii")).hexdigest()
    with store._lock, store._connect() as conn:
        row = conn.execute(
            "SELECT expires FROM pair_codes WHERE code_hash = ? AND used = 0 AND scope = ?",
            (code_hash, PLATFORM_SCOPE.get(platform)),
        ).fetchone()
    if row is None:
        return None
    expires = datetime.strptime(str(row["expires"]), _FMT).replace(tzinfo=UTC)
    left = int((expires - store._clock()).total_seconds())
    return left if left > 0 else None


__all__ = [
    "CODE_LIMIT",
    "CODE_WINDOW",
    "MIGRATION_3",
    "SCHEMA_VERSION",
    "CodesTooOften",
    "NameTaken",
    "check_name",
    "code_answer",
    "code_retry_after",
    "code_seconds_left",
    "refuse_revoked",
    "refused_times",
    "rename_device",
]
