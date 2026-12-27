"""The guarded WebSocket of a source (Spec 27 section 3.2).

``open_socket`` is the only way a source opens one: ``wss`` only, and only to a host that the class
names in ``hosts``, as ``Http`` does for a request. Anything else is refused before a socket opens,
and a redirect is never followed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final
from urllib.parse import urlsplit

from vector_trading.services.sources.base import Source, StreamError

if TYPE_CHECKING:
    from websockets.sync.client import ClientConnection

__all__ = ["open_socket"]

#: What a source may choose of its socket. Where the socket goes is not among them.
_OPTIONS: Final = frozenset(
    {
        "additional_headers",
        "close_timeout",
        "compression",
        "max_queue",
        "max_size",
        "open_timeout",
        "origin",
        "ping_interval",
        "ping_timeout",
        "subprotocols",
        "user_agent_header",
    }
)


def _refusal(source: Source, url: str, options: dict[str, Any]) -> str | None:
    """Why this socket is not opened, or ``None``."""
    try:
        address = urlsplit(url)
        host, _ = address.hostname or "", address.port  # a port that is no number raises
    except ValueError:
        return "the address cannot be read"
    if address.scheme != "wss":
        return f"it is not wss but {address.scheme or 'no scheme'}"
    if address.username is not None or address.password is not None:
        return "the address holds a user name or a password"
    named = frozenset(name.strip().lower() for name in source.hosts or ())
    if host not in named:
        return f"{host or 'no host'} is not a host it names ({', '.join(sorted(named)) or 'none'})"
    unknown = sorted(set(options) - _OPTIONS)
    return f"{', '.join(unknown)} is not an option of a source's socket" if unknown else None


def _connect(url: str, options: dict[str, Any]) -> ClientConnection:
    """Connect without following a redirect: newer releases of ``websockets`` follow one, also to
    another host, and older ones follow none."""
    from websockets.sync import client

    dialer: Any = getattr(client, "reconnect", None)
    if dialer is None:
        plain: ClientConnection = client.connect(url, **options)
        return plain

    class Direct(dialer):  # type: ignore[misc]
        def process_redirect(self, exc: Exception) -> Exception:
            return exc

    connection: ClientConnection = Direct(url, **options).connect()
    return connection


def open_socket(source: Source, url: str, **options: Any) -> ClientConnection:
    """A connected WebSocket of ``source`` to ``url``; ``options`` are those of ``websockets``
    that say how to talk, never where to. ``StreamError`` when the address is not allowed."""
    why = _refusal(source, url, options)
    if why is not None:
        raise StreamError(f"source '{source.id}' may not open this socket: {why}.")
    return _connect(url, options)
