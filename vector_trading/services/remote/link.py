"""The short ``/pair`` link and the ``vtpair://`` app link (Spec 30 §5.7). Neither has a code."""

from __future__ import annotations

import re
import unicodedata
import urllib.parse

_FP_CHARS = frozenset("0123456789abcdef")
#: A host name, an IPv4 address or an IPv6 address (with an optional zone); nothing that could
#: end the authority part of a URL.
_HOST_RE = re.compile(r"[A-Za-z0-9_.-]{1,253}|[0-9A-Fa-f:.]{2,45}(%[A-Za-z0-9_.-]{1,64})?")


def _valid_fingerprint(fp: str) -> bool:
    return len(fp) == 64 and all(char in _FP_CHARS for char in fp)


def _authority(host: str, port: int) -> str:
    """``host:port`` with an IPv6 address in brackets. Raises ValueError."""
    clean = host.removeprefix("[").removesuffix("]")
    if _HOST_RE.fullmatch(clean) is None:
        raise ValueError(f"invalid host: {host!r}")
    if not (1 <= port <= 65535):
        raise ValueError(f"invalid port: {port}")
    shown = f"[{clean}]" if ":" in clean else clean
    return f"{shown}:{port}"


def build_short_link(scheme: str, host: str, port: int) -> str:
    """The link the PC shows, ``<scheme>://<host>:<port>/pair`` (Spec 30 §5.7)."""
    if scheme not in ("http", "https"):
        raise ValueError(f"invalid scheme: {scheme}")
    return f"{scheme}://{_authority(host, port)}/pair"


def build_link(host: str, port: int, name: str | None = None, fp: str | None = None) -> str:
    """Build the ``vtpair://`` app link (Spec 30 §5.7).

    An IPv6 address is enclosed in brackets. ``fp`` is the SHA-256 of the server certificate
    (DER) for an HTTPS server.
    """
    authority = _authority(host, port)

    if fp is not None and not _valid_fingerprint(fp):
        raise ValueError("fp must be 64 lowercase hex characters")

    name_str = name if name is not None else host.removeprefix("[").removesuffix("]")
    if any(unicodedata.category(c).startswith("C") for c in name_str):
        raise ValueError("name contains control characters")
    if len(name_str) > 64:
        raise ValueError("name exceeds 64 characters")

    link = f"vtpair://{authority}?name={urllib.parse.quote(name_str, safe='')}"
    if fp is not None:
        link = f"{link}&fp={fp}"
    if len(link) > 512:
        raise ValueError("link exceeds 512 characters")
    return link


def parse_link(link: str) -> dict[str, str]:
    """Parse a ``vtpair://`` link (Spec 30 §5.7). A ``code`` key is ignored.

    Raises ValueError if invalid.
    """
    if len(link) > 512:
        raise ValueError("link exceeds 512 characters")

    parsed = urllib.parse.urlsplit(link)
    if parsed.scheme.lower() != "vtpair":
        raise ValueError("invalid scheme: must be vtpair")

    if parsed.username or parsed.password:
        raise ValueError("userinfo is not allowed")

    if parsed.path not in ("", "/"):
        raise ValueError("path must be empty or /")

    if parsed.fragment:
        raise ValueError("fragment is not allowed")

    if not parsed.hostname or parsed.port is None:
        raise ValueError("missing host or port")

    if not (1 <= parsed.port <= 65535):
        raise ValueError("port must be between 1 and 65535")

    # Check for duplicate query keys
    query_items = [item.split("=", 1) for item in parsed.query.split("&") if item]
    keys = [item[0] for item in query_items]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate query parameters not allowed")

    query_params = {item[0]: item[1] if len(item) == 2 else "" for item in query_items}
    name = query_params.get("name")
    if name is not None:
        decoded_name = urllib.parse.unquote(name)
        if any(unicodedata.category(c).startswith("C") for c in decoded_name):
            raise ValueError("name contains control characters")
        if len(decoded_name) > 64:
            raise ValueError("name exceeds 64 characters")
    else:
        decoded_name = parsed.hostname

    result: dict[str, str] = {
        "scheme": "vtpair",
        "host": parsed.hostname,
        "port": str(parsed.port),
        "name": decoded_name,
    }

    fp = query_params.get("fp")
    if fp is not None:
        if not _valid_fingerprint(fp):
            raise ValueError("fp must be 64 lowercase hex characters")
        result["fp"] = fp

    return result


__all__ = ["build_link", "build_short_link", "parse_link"]
