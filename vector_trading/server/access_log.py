"""Keeps export keys out of the uvicorn access log (Spec 38 section 5.6)."""

from __future__ import annotations

import logging
from urllib.parse import unquote_plus

ACCESS_LOGGER = "uvicorn.access"
REDACTED = "REDACTED"
_PATH_ARG = 2


def redact_query(path: str) -> str:
    """``path`` with the value of every query parameter whose decoded name is ``key`` replaced."""
    base, sep, query = path.partition("?")
    if not sep:
        return path
    parts = []
    for part in query.split("&"):
        name, eq, _value = part.partition("=")
        if eq and unquote_plus(name) == "key":
            part = f"{name}={REDACTED}"
        parts.append(part)
    return f"{base}?{'&'.join(parts)}"


class RedactKeyFilter(logging.Filter):
    """Rewrites the path argument of uvicorn's access record; never drops a record.

    uvicorn logs ``'%s - "%s %s HTTP/%s" %d'`` with ``(client, method, path with query,
    http version, status)``."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) <= _PATH_ARG:
            return True
        path = args[_PATH_ARG]
        if isinstance(path, str):
            redacted = redact_query(path)
            if redacted != path:
                record.args = (*args[:_PATH_ARG], redacted, *args[_PATH_ARG + 1 :])
        return True


def install_access_log_filter() -> RedactKeyFilter:
    """Add the filter to the ``uvicorn.access`` logger once; later calls return the same one."""
    logger = logging.getLogger(ACCESS_LOGGER)
    for existing in logger.filters:
        if isinstance(existing, RedactKeyFilter):
            return existing
    added = RedactKeyFilter()
    logger.addFilter(added)
    return added


__all__ = ["REDACTED", "RedactKeyFilter", "install_access_log_filter", "redact_query"]
