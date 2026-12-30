"""The one HTTPS GET a plugin source makes to read a catalog, an entry text, a README or an image.

The host is ``raw.githubusercontent.com`` and nothing else: ``raw_path`` derives the path from the
``https://github.com/<owner>/<repo>`` URL of the shipped source entry, so no repository URL is
written here. A request sends the request line, ``Host``, ``User-Agent``, ``Accept-Encoding``,
``Connection`` and, when a copy is cached, ``If-None-Match``: no cookie, credential or identifier
of the machine, the person or the installed items. TLS is verified, a redirect is refused (never
followed), the body is read up to a cap and no further, and a request takes at most 10 seconds.
"""

from __future__ import annotations

import http.client
import re
import ssl
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.plugin_sources.base import FileTooLarge
from vector_trading.services.plugin_sources.network import unreachable

__all__ = [
    "CATALOG_BYTES",
    "IMAGE_BYTES",
    "RAW_BRANCH",
    "RAW_HOST",
    "README_BYTES",
    "TEXT_BYTES",
    "TIMEOUT_SECONDS",
    "RawHttp",
    "RawTransport",
    "Reply",
    "raw_path",
]

#: The only host a source reads a catalog, an entry text, a README or an image from.
RAW_HOST = "raw.githubusercontent.com"
RAW_BRANCH = "main"
CATALOG_BYTES = 1_000_000
IMAGE_BYTES = 400_000
TEXT_BYTES = 20_000
README_BYTES = 128_000
TIMEOUT_SECONDS = 10.0

_USER_AGENT = "vth-plugins"
_REPO = re.compile(r"/([A-Za-z0-9][A-Za-z0-9._-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)")
_REQUEST_PATH = re.compile(r"(?:/[A-Za-z0-9][A-Za-z0-9._-]*){1,12}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e]{1,128}"')
_LOOPBACK = ("127.0.0.1", "localhost", "::1")


@dataclass(frozen=True)
class Reply:
    """The answer to one GET: ``200`` with a ``body``, ``304`` without one, or ``404``."""

    status: int
    etag: str | None
    body: bytes


class RawTransport(Protocol):
    """What a source needs of the network: one conditional GET of a path of the pinned host."""

    def get(
        self, path: str, *, etag: str | None, limit: int, timeout: float = TIMEOUT_SECONDS
    ) -> Reply: ...


def raw_path(url: str, file_path: str, ref: str = RAW_BRANCH) -> str:
    """The request path of ``file_path`` (repository-relative) for the repository ``url`` at
    ``ref``: the default branch, or the 40-character commit of a release and nothing else.

    ``url`` must be ``https://github.com/<owner>/<repo>``: any other host is refused, so the raw
    host stays the one derived from the shipped source entry. ``ConfigError`` otherwise."""
    parts = urlsplit(url)
    match = _REPO.fullmatch(parts.path)
    if parts.scheme != "https" or parts.hostname != "github.com" or match is None:
        raise ConfigError(
            "a plugin source must be a github.com repository, https://github.com/<owner>/<repo>"
        )
    if ref != RAW_BRANCH and not _COMMIT.fullmatch(ref):
        raise ConfigError(f"{ref[:80]!r} is not a commit of the repository")
    path = f"/{match.group(1)}/{match.group(2)}/{ref}/{file_path}"
    if not _REQUEST_PATH.fullmatch(path) or ".." in file_path.split("/"):
        raise ConfigError(f"{file_path[:80]!r} is not a path of the repository")
    return path


class RawHttp:
    """The real transport. ``host`` is ``raw.githubusercontent.com``; a test may name a loopback
    host with ``secure=False`` to read a server of its own, and no other host is accepted."""

    def __init__(self, *, host: str = RAW_HOST, port: int = 443, secure: bool = True) -> None:
        if (secure and host != RAW_HOST) or (not secure and host not in _LOOPBACK):
            raise ConfigError(f"{host} is not {RAW_HOST}: a source reads from that host only")
        self.host, self.port, self.secure = host, port, secure

    def _connection(self, timeout: float) -> http.client.HTTPConnection:
        if self.secure:
            return http.client.HTTPSConnection(
                self.host, self.port, timeout=timeout, context=ssl.create_default_context()
            )
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def get(
        self, path: str, *, etag: str | None, limit: int, timeout: float = TIMEOUT_SECONDS
    ) -> Reply:
        """``200`` with at most ``limit`` bytes, ``304`` when ``etag`` still names the file, or
        ``404``. ``FileTooLarge`` when the body is larger than ``limit`` and ``ConfigError`` for a
        redirect; ``DataError`` when the host cannot be reached or answers anything else."""
        if not _REQUEST_PATH.fullmatch(path):
            raise ConfigError(f"{path[:80]!r} is not a path of the repository")
        headers = {"User-Agent": _USER_AGENT, "Accept-Encoding": "identity"}
        if etag is not None and _ETAG.fullmatch(etag):
            headers["If-None-Match"] = etag
        connection = self._connection(timeout)
        try:
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            status = response.status
            if 300 <= status < 400 and status != 304:
                raise ConfigError(
                    f"{RAW_HOST} answered {status} (a redirect); a source never follows one"
                )
            if status == 404:
                return Reply(404, None, b"")
            if status == 304:
                return Reply(304, etag, b"")
            if status != 200:
                raise DataError(f"{RAW_HOST} answered {status}")
            length = response.getheader("Content-Length")
            if length is not None and length.isdigit() and int(length) > limit:
                raise FileTooLarge(f"{path.rsplit('/', 1)[-1]} is larger than {limit} bytes")
            body = response.read(limit + 1)
            if len(body) > limit:
                raise FileTooLarge(f"{path.rsplit('/', 1)[-1]} is larger than {limit} bytes")
            return Reply(200, response.getheader("ETag"), body)
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            raise unreachable(RAW_HOST, exc) from None
        finally:
            connection.close()
