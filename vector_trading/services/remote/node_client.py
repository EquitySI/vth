"""The main's calls to a worker it adds: pairing, the ready check and unpairing (Spec 28 3.2).

The only address dialled is the worker URL the person typed. ``https`` is pinned: the worker's
certificate is fetched without trusting it, its SHA-256 must equal the fingerprint the worker's
console showed, and the call then trusts that one certificate only, so the token is never sent to
another server. Plain ``http`` is allowed to a loopback address only. Proxy variables are ignored.
"""

from __future__ import annotations

import hashlib
import ipaddress
import secrets
import socket
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from vector_trading.errors import ConfigError
from vector_trading.services.remote import audit, nodes, remote_dir
from vector_trading.services.remote.store_v3 import NameTaken, check_name
from vector_trading.version import __version__

TIMEOUT_SECONDS = 10.0
PAIR_PATH = "/api/v1/remote/pair"
CLI_PATH = "/api/v1/cli"
UNPAIR_PATH = "/api/v1/remote/unpair"


class NodeUnreachable(ConfigError):  # type: ignore[misc]
    """The worker did not answer: its state is unverifiable, not stopped."""


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host}:{self.port}"


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_target(url: str) -> Target:
    """The scheme, host and port of a worker URL; refuses a path, a login or a query."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise ConfigError(
            f"'{url}' is not a worker URL such as https://192.168.1.20:8765"
        ) from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(f"'{url}' is not a worker URL such as https://192.168.1.20:8765")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ConfigError("a worker URL has no login, query or fragment")
    if parts.path not in ("", "/"):
        raise ConfigError("a worker URL has no path: give only https://HOST:PORT")
    if parts.scheme == "http" and not _loopback(parts.hostname):
        raise ConfigError(
            "plain http is allowed to this machine only; start the worker with "
            "vth serve --remote --tls and use https"
        )
    return Target(parts.scheme, parts.hostname, port or (443 if parts.scheme == "https" else 80))


def pinned_context(host: str, port: int, fingerprint: str, timeout: float) -> ssl.SSLContext:
    """A context that trusts exactly the certificate whose SHA-256 is ``fingerprint``."""
    probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    probe.check_hostname = False
    probe.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection((host, port), timeout=timeout) as raw,
        probe.wrap_socket(raw, server_hostname=host) as tls,
    ):
        der = tls.getpeercert(binary_form=True)
    seen = hashlib.sha256(der or b"").hexdigest()
    if seen != fingerprint:
        raise ConfigError(
            f"the certificate of {host}:{port} has fingerprint {seen}, not the pinned "
            f"{fingerprint}: check the address, or pair again with the fingerprint the "
            "worker's console shows"
        )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # the pin is the check: a self-signed certificate
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(cadata=der)
    context.verify_flags |= getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
    context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    return context


def _default_client(target: Target, fingerprint: str | None, timeout: float) -> httpx.Client:
    verify: ssl.SSLContext | bool = False
    if target.scheme == "https":
        if fingerprint is None:
            raise ConfigError("an https worker needs its pinned fingerprint")
        verify = pinned_context(target.host, target.port, fingerprint, timeout)
    return httpx.Client(base_url=target.url, verify=verify, timeout=timeout, trust_env=False)


#: Builds the HTTP client of one call; tests replace it with a client of a local app.
client_factory: Callable[[Target, str | None, float], httpx.Client] = _default_client


def _send(
    target: Target,
    fingerprint: str | None,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict[str, Any] | None = None,
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with client_factory(target, fingerprint, TIMEOUT_SECONDS) as client:
            return client.request(method, path, json=body, headers=headers)
    except (httpx.TransportError, OSError) as exc:
        raise NodeUnreachable(f"{target.url} did not answer ({type(exc).__name__})") from None


def _error_of(response: httpx.Response) -> tuple[str, str]:
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    return str(error.get("kind") or response.status_code), str(error.get("message") or "")


def _audit(home: Path, node_id: str | None, route: str, target: Target, **fields: Any) -> None:
    """One line of this home's audit log for a call to a worker (no token, no code)."""
    started = fields.pop("started")
    audit.AuditLog(remote_dir(home) / "audit.log").write(
        device_id=node_id,
        route=route,
        command=fields.get("command"),
        status=fields.get("status", 200),
        ok=fields.get("ok", True),
        code=fields.get("code"),
        reason=fields.get("reason"),
        duration_ms=int((time.monotonic() - started) * 1000),
        client=target.host,
    )


def add(
    home: Path, url: str, code: str, fingerprint: str | None, name: str | None = None
) -> dict[str, Any]:
    """Pair with the worker at ``url`` using the code its console showed; keep it as a node,
    named ``name`` (else the worker's own name)."""
    target = parse_target(url)
    if name is not None:
        name = check_name(name)
        for other in nodes.node_store(home).list_nodes():
            if not other["revoked"] and other["name"].lower() == name.lower():
                raise NameTaken(name, other["id"])
    if fingerprint is not None:
        fingerprint = fingerprint.strip().lower().replace(":", "")
        if not nodes.fingerprint_ok(fingerprint):
            raise ConfigError("--fp is the 64 hex digits the worker's console shows")
    if target.scheme == "https" and fingerprint is None:
        raise ConfigError("--fp is required for https: copy it from vth nodes pair-code")
    me = nodes.identity(home)
    nonce = secrets.token_urlsafe(24)
    started = time.monotonic()
    body = {
        "code": code,
        "device_name": nodes.node_name(),
        "platform": "worker",
        "node_id": me.node_id,
        "protocol": nodes.PROTOCOL,
        "version": __version__,
        "nonce": nonce,
    }
    try:
        response = _send(target, fingerprint, "POST", PAIR_PATH, body=body)
    except ConfigError as exc:
        kind = "UNREACHABLE" if isinstance(exc, NodeUnreachable) else "TLS_PIN"
        _audit(home, None, "node_add", target, status=0, ok=False, code=kind, started=started)
        raise
    if response.status_code != 200:
        kind, message = _error_of(response)
        _audit(
            home,
            None,
            "node_add",
            target,
            status=response.status_code,
            ok=False,
            code=kind,
            started=started,
        )
        raise _pair_error(response.status_code, kind, message)
    data = response.json()
    node, token = data.get("node"), str(data.get("token") or "")
    try:
        found = _check_answer(home, me, nonce, data, node)
    except ConfigError:
        if token:  # pairing made a device on the worker: take it away again
            _unpair(target, fingerprint, token)
        _audit(
            home, None, "node_add", target, status=200, ok=False, code="REFUSED", started=started
        )
        raise
    keep = {
        "id": found,
        "name": name or str(data["server"]["name"]),
        "url": target.url,
        "fingerprint": fingerprint,
        "public_key": node["public_key"],
        "device_id": data["device_id"],
        "version": node["version"],
        "protocol": int(node["protocol"]),
    }
    try:
        stored = nodes.node_store(home).add(keep, token, named=name is not None)
    except NameTaken:
        _unpair(target, fingerprint, token)
        raise
    _audit(home, found, "node_add", target, started=started)
    return stored


def _pair_error(status: int, kind: str, message: str) -> ConfigError:
    if status == 401:
        return ConfigError(
            "the worker refused the code: it is wrong, used or expired; make a new one at the "
            "worker with: vth nodes pair-code"
        )
    if status == 409 and kind == "VERSION_MISMATCH":
        return nodes.VersionRefused(message)
    if status == 422:
        return nodes.VersionRefused(
            "the worker does not pair workers: its vth is older than this one; update the worker"
        )
    return ConfigError(f"the worker refused the pairing ({status} {kind}): {message}".rstrip(": "))


def _check_answer(
    home: Path, me: nodes.Identity, nonce: str, data: dict[str, Any], node: Any
) -> str:
    """The worker's node id once its answer holds up; ConfigError otherwise."""
    if data.get("scope") != "worker" or not isinstance(node, dict):
        raise ConfigError("the address answered, but not as a vth worker")
    nodes.check_protocol(int(node.get("protocol") or 0), "worker", "main")
    node_id = str(node.get("node_id") or "")
    public_key = str(node.get("public_key") or "")
    if not nodes.verify(public_key, node_id, nonce, str(node.get("signature") or "")):
        raise ConfigError("the worker could not prove its node id; pairing stopped")
    if node_id == me.node_id:
        raise ConfigError(
            "the worker has this main's own node id: its home is a copy of this one. On the "
            f"worker, remove <home>/remote/{nodes.KEY_FILE} and make a new code"
        )
    known = nodes.node_store(home).get(node_id)
    if known is not None and not known["revoked"]:
        raise ConfigError(
            f"worker {node_id} is already added as {known['name']} at {known['url']}; when this "
            "is a copy of that home, remove <home>/remote/"
            f"{nodes.KEY_FILE} on it; to pair it again, first run: vth nodes revoke {node_id}"
        )
    return node_id


def _unpair(target: Target, fingerprint: str | None, token: str) -> bool:
    try:
        response = _send(target, fingerprint, "POST", UNPAIR_PATH, token=token)
    except ConfigError:
        return False
    return response.status_code == 200


def call(home: Path, node: dict[str, Any], argv: list[str]) -> dict[str, Any]:
    """Run a worker-scope command at a worker and return its envelope."""
    token = nodes.node_store(home).token(node["id"])
    if token is None:
        raise ConfigError(f"worker {node['id']} is revoked")
    target = parse_target(node["url"])
    started = time.monotonic()
    command = " ".join(argv[:2])
    try:
        response = _send(
            target, node["fingerprint"], "POST", CLI_PATH, token=token, body={"argv": argv}
        )
    except NodeUnreachable:
        _audit(
            home,
            node["id"],
            "node_cli",
            target,
            command=command,
            status=0,
            ok=False,
            code="UNREACHABLE",
            started=started,
        )
        raise
    kind = None if response.status_code == 200 else _error_of(response)[0]
    _audit(
        home,
        node["id"],
        "node_cli",
        target,
        command=command,
        status=response.status_code,
        ok=response.status_code == 200,
        code=kind,
        started=started,
    )
    if response.status_code == 401:
        raise NodeRevoked(f"worker {node['id']} no longer accepts this main's token")
    if response.status_code != 200:
        raise ConfigError(f"worker {node['id']} refused {command}: {kind}")
    envelope: dict[str, Any] = response.json()
    return envelope


class NodeRevoked(ConfigError):  # type: ignore[misc]
    """The worker revoked this main: its token is refused."""


def revoke(home: Path, node: dict[str, Any]) -> bool:
    """Unpair at the worker (best effort), then forget the token; True when the worker confirmed."""
    token = nodes.node_store(home).token(node["id"])
    confirmed = False
    target = parse_target(node["url"])
    started = time.monotonic()
    if token is not None:
        confirmed = _unpair(target, node["fingerprint"], token)
    nodes.node_store(home).revoke(node["id"])
    _audit(
        home,
        node["id"],
        "node_revoke",
        target,
        ok=True,
        reason=None if confirmed else "unverifiable",
        started=started,
    )
    return confirmed


__all__ = [
    "NodeRevoked",
    "NodeUnreachable",
    "Target",
    "add",
    "call",
    "client_factory",
    "parse_target",
    "pinned_context",
    "revoke",
]
