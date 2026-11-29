"""The Host, Origin and read rules of the server guard (Spec 26 section 4.7).

Pure: no ASGI and no web framework, only the standard library, so a command line module can
import it without loading the server.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

from vector_trading.errors import ConfigError

_LABEL = re.compile(r"[a-z0-9_-]{1,63}")
_PORT = re.compile(r"[0-9]{1,5}")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_IPV4_LOOPBACK = ipaddress.ip_network("127.0.0.0/8")
_IPV6_LOOPBACK = ipaddress.ip_network("::1/128")
_MAX_VALUE = 255

HOST_KIND = "HOST_NOT_ALLOWED"
ORIGIN_KIND = "ORIGIN_NOT_ALLOWED"
READ_KIND = "CROSS_SITE_REQUEST"

#: Paths under this prefix take an export key, which decides a foreign origin (Spec 38 section 5).
EXPORT_PREFIX = "/api/v1/export/"
#: OAuth discovery paths an MCP client asks for; outside the prefix, they only answer 404.
OAUTH_DISCOVERY_PREFIXES = (
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-authorization-server",
)

_FETCH_SITE_REASONS = {
    "cross-site": "fetch_site_cross_site",
    "same-site": "fetch_site_same_site",
    "none": "fetch_site_none",
}


@dataclass(frozen=True)
class HostHeader:
    """A parsed ``Host``: the name in lower case with no trailing dot, IPv6 without brackets."""

    name: str
    port: int | None
    is_ip: bool


@dataclass(frozen=True)
class CallerRules:
    """What the guard allows: names (when checked), extra origins, and the read rule."""

    check_names: bool
    names: frozenset[str]
    origins: frozenset[str]
    check_reads: bool


@dataclass(frozen=True)
class ReadRequest:
    """A read under ``/api/``: every ``Sec-Fetch-Site`` value, and whether some
    ``X-Requested-By`` value is non-empty."""

    fetch_sites: list[str]
    marked: bool


@dataclass(frozen=True)
class Refusal:
    """Why a request is refused. ``value`` is the header as received, for ``details``."""

    status: int
    kind: str
    reason: str
    value: str


@dataclass(frozen=True)
class Defer:
    """A foreign origin on an export path: not refused here, the export key check decides.

    ``origin`` is the ``Origin`` as :func:`parse_origin` reads it."""

    origin: str


def is_export_path(path: str) -> bool:
    """True when the router path starts with ``EXPORT_PREFIX``, compared exactly and with case."""
    return path.startswith(EXPORT_PREFIX)


def _printable_ascii(value: str) -> bool:
    return all("!" <= c <= "~" for c in value)


def _parse_port(text: str) -> int | None:
    if not _PORT.fullmatch(text):
        return None
    port = int(text)
    return port if 1 <= port <= 65535 else None


def _parse_name(text: str) -> HostHeader | None:
    """A host without port or brackets: an IPv4 literal or a host name."""
    name = text.lower()
    if name.endswith("."):
        name = name[:-1]
    try:
        return HostHeader(str(ipaddress.IPv4Address(name)), None, True)
    except ValueError:
        pass
    if len(name) > 253:
        return None
    if not all(_LABEL.fullmatch(label) for label in name.split(".")):
        return None
    return HostHeader(name, None, False)


def parse_host_header(value: str) -> HostHeader | None:
    """Parse a ``Host`` value; ``None`` when it is not exactly ``host[:port]``."""
    if not value or not _printable_ascii(value) or "@" in value:
        return None
    if value.startswith("["):
        end = value.find("]")
        if end < 0:
            return None
        inner = value[1:end]
        rest = value[end + 1 :]
        if "%" in inner:
            return None
        try:
            address = ipaddress.IPv6Address(inner)
        except ValueError:
            return None
        port: int | None = None
        if rest:
            if not rest.startswith(":"):
                return None
            port = _parse_port(rest[1:])
            if port is None:
                return None
        return HostHeader(str(address), port, True)
    if "[" in value or "]" in value:
        return None
    text, sep, port_text = value.partition(":")
    port = None
    if sep:
        port = _parse_port(port_text)
        if port is None:
            return None
    host = _parse_name(text)
    if host is None:
        return None
    return HostHeader(host.name, port, host.is_ip)


def host_authority(host: HostHeader) -> str:
    """``name[:port]``, with an IPv6 address in brackets."""
    name = f"[{host.name}]" if ":" in host.name else host.name
    return name if host.port is None else f"{name}:{host.port}"


def is_loopback_literal(host: HostHeader) -> bool:
    """True only for an IPv4 address in 127.0.0.0/8 or the IPv6 address ::1.

    It compares networks on purpose: ``ipaddress``'s ``is_loopback`` is true for
    ``::ffff:127.0.0.1`` on some Python versions, which browsers reach without Fetch Metadata.
    """
    if not host.is_ip:
        return False
    address = ipaddress.ip_address(host.name)
    return address in _IPV4_LOOPBACK or address in _IPV6_LOOPBACK


def _origin_parts(value: str) -> tuple[str, HostHeader] | None:
    if not _printable_ascii(value):
        return None
    scheme, sep, authority = value.partition("://")
    scheme = scheme.lower()
    if not sep or scheme not in _DEFAULT_PORTS:
        return None
    if any(c in authority for c in "/?#@"):
        return None
    host = parse_host_header(authority)
    if host is None:
        return None
    return scheme, host


def _effective_port(scheme: str, host: HostHeader) -> int:
    return host.port if host.port is not None else _DEFAULT_PORTS[scheme]


def parse_origin(value: str) -> str | None:
    """``scheme://authority`` in lower case with the default port dropped; ``None`` for
    ``null``, another scheme, a path, a query, userinfo or a bad host."""
    parts = _origin_parts(value)
    if parts is None:
        return None
    scheme, host = parts
    if host.port == _DEFAULT_PORTS[scheme]:
        host = HostHeader(host.name, None, host.is_ip)
    return f"{scheme}://{host_authority(host)}"


def _items(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]


def _is_ip_entry(item: str) -> bool:
    """An IP literal as a user writes one: bare, or IPv6 in brackets, with no zone ID."""
    bracketed = item.startswith("[") and item.endswith("]")
    text = item[1:-1] if bracketed else item
    if "%" in text:
        return False
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return address.version == 6 or not bracketed


def parse_host_list(text: str) -> frozenset[str]:
    """A comma list of exact host names. An IP literal or ``localhost`` changes nothing."""
    names: set[str] = set()
    for item in _items(text):
        if _is_ip_entry(item):
            continue
        host = None if ":" in item else parse_host_header(item)
        if host is None:
            raise ConfigError(
                f"{item!r} is not an allowed host: list an exact host name of letters, digits, "
                "'-', '_' and '.', with no wildcard, port or scheme"
            )
        if not host.is_ip and host.name != "localhost":
            names.add(host.name)
    return frozenset(names)


def parse_origin_list(text: str) -> frozenset[str]:
    """A comma list of exact ``http(s)://host[:port]`` origins, never ``null``."""
    origins: set[str] = set()
    for item in _items(text):
        origin = parse_origin(item)
        if origin is None:
            raise ConfigError(
                f"{item!r} is not an allowed origin: list an exact http(s)://host[:port], "
                "with no path"
            )
        origins.add(origin)
    return frozenset(origins)


def _value(values: list[str]) -> str:
    return ", ".join(values)[:_MAX_VALUE]


def _judge_host(rules: CallerRules, hosts: list[str]) -> tuple[HostHeader | None, Refusal | None]:
    if not hosts:
        return None, Refusal(400, HOST_KIND, "host_missing", "")
    if len(hosts) > 1:
        return None, Refusal(400, HOST_KIND, "host_repeated", _value(hosts))
    host = parse_host_header(hosts[0])
    if host is None:
        return None, Refusal(400, HOST_KIND, "host_malformed", _value(hosts))
    if rules.check_names and not host.is_ip and host.name not in rules.names:
        return None, Refusal(400, HOST_KIND, "host_not_listed", _value(hosts))
    return host, None


def _judge_origin(
    rules: CallerRules, host: HostHeader, origins: list[str], export: bool
) -> Refusal | Defer | None:
    if not origins:
        return None
    if len(origins) > 1:
        return Refusal(403, ORIGIN_KIND, "origin_repeated", _value(origins))
    value = origins[0]
    if value.strip().lower() == "null":
        return Refusal(403, ORIGIN_KIND, "origin_null", _value(origins))
    parts = _origin_parts(value)
    if parts is None:
        return Refusal(403, ORIGIN_KIND, "origin_malformed", _value(origins))
    scheme, origin_host = parts
    own = origin_host.name == host.name and _effective_port(scheme, origin_host) == (
        _effective_port(scheme, host)
    )
    origin = parse_origin(value)
    if own or origin in rules.origins:
        return None
    if export and origin is not None:
        return Defer(origin)
    return Refusal(403, ORIGIN_KIND, "origin_not_listed", _value(origins))


def _judge_read(host: HostHeader, has_origin: bool, read: ReadRequest) -> Refusal | None:
    if has_origin or read.marked:
        return None
    sites = read.fetch_sites
    if len(sites) == 1 and sites[0] == "same-origin":
        return None
    if not sites and is_loopback_literal(host):
        return None
    if not sites:
        reason = "no_fetch_metadata"
    elif len(sites) > 1:
        reason = "fetch_site_invalid"
    else:
        reason = _FETCH_SITE_REASONS.get(sites[0], "fetch_site_invalid")
    return Refusal(403, READ_KIND, reason, _value(sites))


def judge(
    rules: CallerRules,
    hosts: list[str],
    origins: list[str],
    read: ReadRequest | None = None,
    path: str | None = None,
) -> Refusal | Defer | None:
    """Decide a request: Host count and syntax, Host name, Origin, then the read rule when
    ``rules.check_reads`` and ``read`` is given. ``None`` lets the request through.

    ``path`` is the router path of an HTTP request; ``None`` (a websocket handshake, or no path)
    is never an export path. On an export path a well-formed foreign ``Origin`` gives
    :class:`Defer` instead of a refusal; every other outcome is the same as on any path."""
    host, refusal = _judge_host(rules, hosts)
    if host is None:
        return refusal
    export = path is not None and is_export_path(path)
    outcome = _judge_origin(rules, host, origins, export)
    if outcome is not None:
        return outcome
    if rules.check_reads and read is not None:
        return _judge_read(host, bool(origins), read)
    return None


__all__ = [
    "EXPORT_PREFIX",
    "OAUTH_DISCOVERY_PREFIXES",
    "CallerRules",
    "Defer",
    "HostHeader",
    "ReadRequest",
    "Refusal",
    "host_authority",
    "is_export_path",
    "is_loopback_literal",
    "judge",
    "parse_host_header",
    "parse_host_list",
    "parse_origin",
    "parse_origin_list",
]
