"""The main's calls to a worker's node routes (DIST-04, DIST-05).

The only address dialled is the worker URL a person added with ``vth nodes add``; ``https`` is
pinned to the fingerprint kept with it, and plain ``http`` reaches a loopback address only
(``node_client.parse_target``). The worker's token travels in the ``Authorization`` header and is
never logged. Each job and dataset call writes one line to the main's ``audit.log``.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

from vector_trading.errors import ConfigError
from vector_trading.services.remote import node_client, nodes

NODE_PATH = "/api/v1/node"
#: The node protocol of the main, on every call: a worker outside its range refuses (DIST-08).
PROTOCOL_HEADER = "X-VT-Node-Protocol"
CHUNK_BYTES = 8 << 20
TIMEOUT_SECONDS = 30.0


class WorkerRefused(ConfigError):  # type: ignore[misc]
    """The worker answered with a refusal; ``kind`` is its error kind."""

    def __init__(self, kind: str, message: str, status: int) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.details = {"kind": kind}


class Link:
    """One open connection to a worker, with its token."""

    def __init__(self, home: Path, node: dict[str, Any], client: httpx.Client, token: str):
        self.home = home
        self.node = node
        self._client = client
        self._token = token

    def call(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        content: bytes | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}", PROTOCOL_HEADER: str(nodes.PROTOCOL)}
        try:
            response = self._client.request(
                method, NODE_PATH + path, json=body, content=content, params=params, headers=headers
            )
        except (httpx.TransportError, OSError) as exc:
            raise node_client.NodeUnreachable(
                f"worker {self.node['id']} did not answer ({type(exc).__name__})"
            ) from None
        if response.status_code == 401:
            raise node_client.NodeRevoked(f"worker {self.node['id']} no longer accepts this main")
        if response.status_code >= 400:
            kind, message = _error_of(response)
            if kind == "VERSION_MISMATCH":
                raise nodes.VersionRefused(message)
            raise WorkerRefused(kind, message or f"worker refused ({kind})", response.status_code)
        return response

    def json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        data: dict[str, Any] = self.call(method, path, **kwargs).json()
        return data

    def audit(self, route: str, ok: bool, code: str | None, started: float, command: str) -> None:
        node_client._audit(
            self.home,
            self.node["id"],
            route,
            node_client.parse_target(self.node["url"]),
            command=command,
            status=200 if ok else 0,
            ok=ok,
            code=code,
            started=started,
        )


def _error_of(response: httpx.Response) -> tuple[str, str]:
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    return str(error.get("kind") or response.status_code), str(error.get("message") or "")


@contextmanager
def link(home: Path, node: dict[str, Any]) -> Iterator[Link]:
    """An open link to an active worker; refuses a revoked one."""
    token = nodes.node_store(home).token(node["id"])
    if token is None:
        raise node_client.NodeRevoked(f"worker {node['id']} is revoked")
    target = node_client.parse_target(node["url"])
    try:
        client = node_client.client_factory(target, node.get("fingerprint"), TIMEOUT_SECONDS)
    except (httpx.TransportError, OSError) as exc:
        raise node_client.NodeUnreachable(
            f"worker {node['id']} did not answer ({type(exc).__name__})"
        ) from None
    with client:
        yield Link(home, node, client, token)


def _logged(
    home: Path,
    node: dict[str, Any],
    route: str,
    command: str,
    method: str,
    path: str,
    **kwargs: Any,
) -> dict[str, Any]:
    started = time.monotonic()
    with link(home, node) as open_link:
        try:
            data = open_link.json(method, path, **kwargs)
        except WorkerRefused as exc:
            open_link.audit(route, False, exc.kind, started, command)
            raise
        open_link.audit(route, True, None, started, command)
    return data


def submit(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    body = {"job_id": job_id, "spec": spec}
    return _logged(home, node, "node_job", spec["kind"], "POST", "/jobs", body=body)


def status(home: Path, node: dict[str, Any], job_id: str) -> dict[str, Any]:
    with link(home, node) as open_link:
        return open_link.json("GET", f"/jobs/{job_id}")


def cancel(home: Path, node: dict[str, Any], job_id: str) -> dict[str, Any]:
    return _logged(home, node, "node_cancel", "cancel", "POST", f"/jobs/{job_id}/cancel")


def acknowledge(home: Path, node: dict[str, Any], job_id: str) -> dict[str, Any]:
    """Tell the worker the result is imported, so it frees its spool."""
    return _logged(home, node, "node_ack", "ack", "DELETE", f"/jobs/{job_id}")


def fetch_result(
    home: Path, node: dict[str, Any], job_id: str, part: Path, size: int, progress: Any = None
) -> Path:
    """Download a result bundle into ``part``, resuming from the bytes already there."""
    part.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    started = time.monotonic()
    with link(home, node) as open_link, part.open("ab") as out:
        while have < size:
            response = open_link.call(
                "GET", f"/jobs/{job_id}/result", params={"offset": have, "limit": CHUNK_BYTES}
            )
            chunk = response.content
            if not chunk:
                raise ConfigError(f"worker {node['id']} sent an empty piece of the result")
            out.write(chunk)
            have += len(chunk)
            if progress is not None:
                progress(have, size)
        open_link.audit("node_result", True, None, started, "result")
    return part


__all__ = [
    "CHUNK_BYTES",
    "NODE_PATH",
    "PROTOCOL_HEADER",
    "Link",
    "WorkerRefused",
    "acknowledge",
    "cancel",
    "fetch_result",
    "link",
    "status",
    "submit",
]
