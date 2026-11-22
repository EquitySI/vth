"""Pairing link vtpair:// format and parsing (Spec 30 §5.7)."""

from __future__ import annotations

import unicodedata
import urllib.parse

from vector_trading.services.remote import pairing

_FP_CHARS = frozenset("0123456789abcdef")


def _valid_fingerprint(fp: str) -> bool:
    return len(fp) == 64 and all(char in _FP_CHARS for char in fp)


def build_link(
    host: str, port: int, code: str, name: str | None = None, fp: str | None = None
) -> str:
    """Build a vtpair:// pairing link according to Spec 30 §5.7.

    The code is written without the dash. An IPv6 address is enclosed in brackets.
    ``fp`` is the SHA-256 of the server certificate (DER) for an HTTPS server.
    """
    norm_code = pairing.normalize_code(code)
    if norm_code is None:
        raise ValueError(f"invalid pairing code: {code}")

    if not (1 <= port <= 65535):
        raise ValueError(f"invalid port: {port}")

    if fp is not None and not _valid_fingerprint(fp):
        raise ValueError("fp must be 64 lowercase hex characters")

    host_clean = host.strip("[]")
    host_part = f"[{host_clean}]" if ":" in host_clean else host_clean

    name_str = name if name is not None else host_clean
    if any(unicodedata.category(c).startswith("C") for c in name_str):
        raise ValueError("name contains control characters")
    if len(name_str) > 64:
        raise ValueError("name exceeds 64 characters")

    quoted_name = urllib.parse.quote(name_str, safe="")
    link = f"vtpair://{host_part}:{port}?code={norm_code}&name={quoted_name}"
    if fp is not None:
        link = f"{link}&fp={fp}"
    if len(link) > 512:
        raise ValueError("link exceeds 512 characters")
    return link


def parse_link(link: str) -> dict[str, str]:
    """Parse a vtpair:// link according to Spec 30 §5.7.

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
    raw_query = parsed.query
    query_items = [item.split("=", 1) for item in raw_query.split("&") if item]
    keys = [item[0] for item in query_items]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate query parameters not allowed")

    query_params = dict(query_items)
    raw_code = query_params.get("code")
    if not raw_code:
        raise ValueError("missing required code parameter")

    norm_code = pairing.normalize_code(raw_code)
    if norm_code is None:
        raise ValueError(f"invalid pairing code: {raw_code}")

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
        "code": norm_code,
        "name": decoded_name,
    }

    fp = query_params.get("fp")
    if fp is not None:
        if len(fp) != 64 or not all(c in "0123456789abcdef" for c in fp):
            raise ValueError("fp must be 64 lowercase hex characters")
        result["fp"] = fp

    return result


__all__ = ["build_link", "parse_link"]
