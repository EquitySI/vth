"""Node identity and the workers a main has added (distributed mode, Spec 28 section 3.2).

Every home has a node id and an Ed25519 key pair, made on first use: the key is
``<home>/remote/node_key.pem`` (mode 0600) and the id is ``n_`` and the first 16 hex digits of the
SHA-256 of the public key. A copied home keeps the key, so it has the same id: the main refuses a
worker whose id is its own or another added worker's, and says how to give the copy its own.

The main keeps each worker it added in the ``nodes`` table of ``remote.sqlite3``: its URL, the
pinned fingerprint of its TLS certificate, its public key and the token the worker issued. The
token never leaves the main: no command prints it and no log line holds it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from vector_trading.errors import ConfigError
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.remote.store_v3 import NameTaken, check_name
from vector_trading.version import __version__

#: The node protocol this build speaks, and the range of a peer's it accepts.
PROTOCOL = 1
MIN_PROTOCOL = 1
MAX_PROTOCOL = 1
KEY_FILE = "node_key.pem"
NODE_ID_PREFIX = "n_"
STATES = ("checking", "connected", "reconnecting", "incompatible", "revoked", "unverifiable")
#: How many jobs a worker runs at once (``node_server.MAX_RUNNING``): one in v1.
CAPACITY = 1


class VersionRefused(ConfigError):  # type: ignore[misc]
    """A peer speaks a node protocol outside this build's range; says which side to update."""


@dataclass(frozen=True)
class Identity:
    node_id: str
    public_key: str  # base64 of the raw 32-byte Ed25519 public key
    private_key: Ed25519PrivateKey

    def sign(self, nonce: str) -> str:
        return base64.b64encode(self.private_key.sign(nonce.encode("utf-8"))).decode("ascii")


def node_id_of(public_key: str) -> str:
    raw = base64.b64decode(public_key, validate=True)
    return NODE_ID_PREFIX + hashlib.sha256(raw).hexdigest()[:16]


def verify(public_key: str, node_id: str, nonce: str, signature: str) -> bool:
    """True when ``public_key`` has id ``node_id`` and signed ``nonce``."""
    try:
        if node_id_of(public_key) != node_id:
            return False
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        key.verify(base64.b64decode(signature, validate=True), nonce.encode("utf-8"))
    except (InvalidSignature, ValueError):
        return False
    return True


def identity(home: Path) -> Identity:
    """This home's node identity, made on first use."""
    from vector_trading.services.remote import remote_dir

    path = remote_dir(home) / KEY_FILE
    key: Ed25519PrivateKey | None = None
    if path.is_file():
        loaded = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(loaded, Ed25519PrivateKey):
            raise ConfigError(f"{path} is not an Ed25519 key; remove it to make a new identity")
        key = loaded
    else:
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(path, flags, 0o600)
        except FileExistsError:  # another process made it first: use that one
            return identity(home)
        with os.fdopen(fd, "wb") as handle:
            handle.write(pem)
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    public = base64.b64encode(raw).decode("ascii")
    return Identity(node_id_of(public), public, key)


def node_name() -> str:
    return socket.gethostname()[:64] or "vth"


def os_name() -> str:
    """This machine's operating system and release, as a worker reports it."""
    return f"{platform.system()} {platform.release()}".strip()[:64] or "unknown"


def facts_of(report: dict[str, Any]) -> dict[str, Any]:
    """What the main keeps of a worker's ready report: counts and versions, not the lists."""
    spool = report.get("spool") if isinstance(report.get("spool"), dict) else {}
    span = report.get("protocol_range")
    protocol = (
        {"min": int(span[0]), "max": int(span[1])}
        if isinstance(span, list) and len(span) == 2
        else None
    )
    return {
        "version": report.get("version"),
        "protocol": protocol,
        "os": report.get("os"),
        "capacity": int(report.get("capacity") or CAPACITY),
        "datasets": len(report.get("datasets") or []),
        "plugins": len(report.get("plugins") or []),
        "spool": {
            "count": int(spool.get("waiting") or 0),
            "bytes": int(spool.get("bytes") or 0),
            "cap": int(spool.get("cap_bytes") or 0),
        }
        if spool
        else None,
    }


def check_protocol(peer: int, peer_role: str, own_role: str) -> None:
    """Refuse a peer protocol outside this build's range, naming the side to update."""
    own = f"this {own_role} speaks {MIN_PROTOCOL} to {MAX_PROTOCOL} (vth {__version__})"
    if peer < MIN_PROTOCOL:
        raise VersionRefused(
            f"the {peer_role} speaks node protocol {peer} and {own}: update the {peer_role}"
        )
    if peer > MAX_PROTOCOL:
        raise VersionRefused(
            f"the {peer_role} speaks node protocol {peer} and {own}: update the {own_role}"
        )


def credential_reasons(home: Path, env: dict[str, str]) -> list[str]:
    """Why this home cannot be a worker, one line per kind of credential it holds: a connectors
    key or account file that could sign in to a venue, and a bot secret (a secret file or the bot
    secrets key, Spec 32 section 7.9)."""
    from vector_trading.services.bots.secrets import KEY_ENV, any_bot_secrets

    folder = home / "connectors"
    reasons: list[str] = []
    if (
        env.get("VT_CONNECTORS_KEY")
        or (folder / "key").is_file()
        or (folder.is_dir() and any(folder.glob("*.enc")))
    ):
        reasons.append("this home holds venue credentials; a worker keeps none")
    if env.get(KEY_ENV) or any_bot_secrets(home):
        reasons.append("this home holds bot secrets; a worker keeps none")
    return reasons


def holds_credentials(home: Path, env: dict[str, str]) -> bool:
    """True when this home holds a credential a worker must not (:func:`credential_reasons`)."""
    return bool(credential_reasons(home, env))


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


_COLUMNS = (
    "id, name, url, fingerprint, public_key, device_id, version, protocol, added, checked, "
    "verified, state, reason, revoked, revoked_at, last_ready, last_ready_at"
)


def _facts(text: Any) -> dict[str, Any] | None:
    try:
        found = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _row(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "url": row["url"],
        "fingerprint": row["fingerprint"],
        "public_key": row["public_key"],
        "device_id": row["device_id"],
        "version": row["version"],
        "protocol": int(row["protocol"]),
        "added": row["added"],
        "checked": row["checked"],
        "verified": row["verified"],
        "state": "revoked" if int(row["revoked"]) else row["state"],
        "reason": row["reason"],
        "revoked": bool(int(row["revoked"])),
        "revoked_at": row["revoked_at"],
        "last_ready": _facts(row["last_ready"]),
        "last_ready_at": row["last_ready_at"],
    }


def view(node: dict[str, Any]) -> dict[str, Any]:
    """A worker as ``nodes list`` and ``nodes status`` show it: no key, and the facts of its last
    good ready report as of ``last_ready_at`` (``facts_current`` false when it did not answer
    since)."""
    facts = node.get("last_ready") or {}
    shown = {k: v for k, v in node.items() if k not in ("public_key", "last_ready")}
    shown.update(
        os=facts.get("os"),
        capacity=int(facts.get("capacity") or CAPACITY),
        facts={k: facts.get(k) for k in ("version", "protocol", "os", "datasets", "plugins")}
        if facts
        else None,
        facts_current=bool(facts) and node["state"] == "connected",
        spool=facts.get("spool"),
    )
    return shown


class NodeStore:
    """The ``nodes`` table of a main's ``remote.sqlite3``."""

    def __init__(self, store: RemoteStore) -> None:
        self._store = store

    def add(self, node: dict[str, Any], token: str, named: bool = False) -> dict[str, Any]:
        """Keep a worker that was just paired (a revoked row of the same id is replaced).

        ``named``: the person gave the name, and another active worker's name refuses it;
        else a taken name gets the end of the node id."""
        now = _now()
        with self._store._lock, self._store._connect() as conn:
            other = _holder(conn, node["name"], node["id"])
            if other is not None and named:
                raise NameTaken(node["name"], other)
            if other is not None:
                node = {**node, "name": f"{node['name'][:58]}-{node['id'][-4:]}"}
            conn.execute("DELETE FROM nodes WHERE id = ? AND revoked = 1", (node["id"],))
            conn.execute(
                "INSERT INTO nodes (id, name, url, fingerprint, public_key, token, device_id, "
                "version, protocol, added, checked, verified, state) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'connected')",
                (
                    node["id"],
                    node["name"],
                    node["url"],
                    node["fingerprint"],
                    node["public_key"],
                    token,
                    node["device_id"],
                    node["version"],
                    node["protocol"],
                    now,
                    now,
                    now,
                ),
            )
        found = self.get(node["id"])
        if found is None:  # the insert above makes it
            raise ConfigError(f"node '{node['id']}' was not stored")
        return found

    def get(self, node_id: str) -> dict[str, Any] | None:
        with self._store._lock, self._store._connect() as conn:
            sql = f"SELECT {_COLUMNS} FROM nodes WHERE id = ?"  # noqa: S608 - fixed columns
            row = conn.execute(sql, (node_id,)).fetchone()
        return None if row is None else _row(row)

    def list_nodes(self) -> list[dict[str, Any]]:
        with self._store._lock, self._store._connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM nodes ORDER BY added DESC, rowid DESC"  # noqa: S608
            ).fetchall()
        return [_row(r) for r in rows]

    def active_with_url(self, url: str) -> list[dict[str, Any]]:
        return [n for n in self.list_nodes() if n["url"] == url and not n["revoked"]]

    def token(self, node_id: str) -> str | None:
        """The token of an active worker, for a call to it; never shown."""
        with self._store._lock, self._store._connect() as conn:
            row = conn.execute(
                "SELECT token FROM nodes WHERE id = ? AND revoked = 0", (node_id,)
            ).fetchone()
        return None if row is None or row["token"] is None else str(row["token"])

    def checked(
        self, node_id: str, state: str, reason: str | None, version: str | None = None
    ) -> None:
        """Record a check: ``verified`` moves only when the worker answered as expected."""
        now = _now()
        verified = now if state == "connected" else None
        with self._store._lock, self._store._connect() as conn:
            conn.execute(
                "UPDATE nodes SET checked = ?, state = ?, reason = ?, "
                "verified = COALESCE(?, verified), version = COALESCE(?, version) "
                "WHERE id = ? AND revoked = 0",
                (now, state, reason, verified, version, node_id),
            )

    def rename(self, node_id: str, name: str) -> dict[str, Any]:
        """Give an active worker a name no other active worker has."""
        name = check_name(name)
        with self._store._lock, self._store._connect() as conn:
            other = _holder(conn, name, node_id)
            if other is not None:
                raise NameTaken(name, other)
            changed = conn.execute(
                "UPDATE nodes SET name = ? WHERE id = ? AND revoked = 0", (name, node_id)
            ).rowcount
        found = self.get(node_id)
        if found is None:
            raise ConfigError(f"node '{node_id}' not found; list them with: vth nodes list")
        if not changed:
            raise ConfigError(f"worker {node_id} is revoked; a revoked worker keeps its name")
        return found

    def ready_seen(self, node_id: str, report: dict[str, Any]) -> None:
        """Keep the facts of a good ready report and when it came."""
        facts = json.dumps(facts_of(report), sort_keys=True)
        with self._store._lock, self._store._connect() as conn:
            conn.execute(
                "UPDATE nodes SET last_ready = ?, last_ready_at = ? WHERE id = ? AND revoked = 0",
                (facts, _now(), node_id),
            )

    def revoke(self, node_id: str) -> dict[str, Any]:
        """Forget the token of a worker and mark it revoked."""
        now = _now()
        with self._store._lock, self._store._connect() as conn:
            conn.execute(
                "UPDATE nodes SET revoked = 1, revoked_at = ?, token = NULL, state = 'revoked' "
                "WHERE id = ? AND revoked = 0",
                (now, node_id),
            )
        found = self.get(node_id)
        if found is None:
            raise ConfigError(f"node '{node_id}' not found")
        return found


def _holder(conn: Any, name: str, node_id: str) -> str | None:
    """The active worker other than ``node_id`` named ``name`` (case ignored), if any."""
    row = conn.execute(
        "SELECT id FROM nodes WHERE revoked = 0 AND id != ? AND lower(name) = lower(?)",
        (node_id, name),
    ).fetchone()
    return None if row is None else str(row["id"])


def node_store(home: Path) -> NodeStore:
    from vector_trading.services.remote import remote_dir

    return NodeStore(RemoteStore(remote_dir(home) / "remote.sqlite3"))


def fingerprint_ok(value: str) -> bool:
    return len(value) == 64 and all(c in "0123456789abcdef" for c in value)


__all__ = [
    "CAPACITY",
    "KEY_FILE",
    "MAX_PROTOCOL",
    "MIN_PROTOCOL",
    "PROTOCOL",
    "STATES",
    "Identity",
    "NodeStore",
    "VersionRefused",
    "check_protocol",
    "credential_reasons",
    "facts_of",
    "fingerprint_ok",
    "holds_credentials",
    "identity",
    "node_id_of",
    "node_name",
    "node_store",
    "os_name",
    "verify",
    "view",
]
