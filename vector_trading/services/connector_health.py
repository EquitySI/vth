"""The last health check of each connector account (UX11-15).

``connectors doctor`` keeps what it found in ``<stem>.health.json`` of the home's ``connectors``
folder, with the stem of ``account_files.account_stem``: when it ran, whether every check passed
and the names of the checks that failed. Never a detail, a fix text or a field value, so the file
holds nothing a doctor answer would not show.

A record names the account's key and ``created_at``: an account removed and added again under the
same name reads as never checked, and a file that cannot be read, or that belongs to another
account, reads the same. ``connectors accounts`` shows it as each row's ``health``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vector_trading.connectors.account_files import account_file
from vector_trading.services.bots.atomic import atomic_write

__all__ = ["Health", "health_path", "read", "record", "row"]

logger = logging.getLogger(__name__)

SUFFIX = ".health.json"
#: Bounds on what one record keeps: a venue names its own checks.
MAX_FAILED = 50
MAX_NAME = 64


@dataclass(frozen=True)
class Health:
    """One doctor run: ``at`` (UTC), ``ok`` (every check passed) and the failed checks' names."""

    at: datetime
    ok: bool
    failed: tuple[str, ...]


def health_path(root: Path, key: str) -> Path:
    """The record of ``<connector>:<account>`` under ``root`` (the home's ``connectors`` folder)."""
    connector, _, account = key.partition(":")
    return account_file(root, connector, account, SUFFIX)


def record(
    root: Path,
    key: str,
    created_at: str | None,
    at: datetime,
    checks: Iterable[Mapping[str, Any]],
) -> Health:
    """Keep the result of one doctor run of ``key``; returns what was kept."""
    rows = list(checks)
    failed = tuple(str(item["name"])[:MAX_NAME] for item in rows if not item["ok"])[:MAX_FAILED]
    health = Health(at=at, ok=not failed, failed=failed)
    document = {
        "key": key,
        "created_at": created_at,
        "at": _iso(at),
        "ok": health.ok,
        "failed": list(health.failed),
    }
    path = health_path(root, key)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(path, (json.dumps(document, sort_keys=True) + "\n").encode("utf-8"))
    return health


def read(root: Path, key: str, created_at: str | None) -> Health | None:
    """The last run of ``key``, or ``None``: never checked, recreated, or an unreadable file."""
    path = health_path(root, key)
    try:
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("the health record of %s cannot be read", key)
        return None
    try:
        if data["key"] != key or data["created_at"] != created_at:
            return None
        failed = data["failed"]
        if not isinstance(data["ok"], bool) or not all(isinstance(n, str) for n in failed):
            raise TypeError("a field has the wrong type")
        return Health(at=datetime.fromisoformat(data["at"]), ok=data["ok"], failed=tuple(failed))
    except (KeyError, TypeError, ValueError):
        logger.warning("the health record of %s is damaged", key)
        return None


def row(health: Health | None) -> dict[str, Any]:
    """The ``health`` of an account row: ``state`` is ``ok``, ``warning`` or ``unchecked``."""
    if health is None:
        return {"state": "unchecked", "at": None, "ok": None, "failed": []}
    return {
        "state": "ok" if health.ok else "warning",
        "at": _iso(health.at),
        "ok": health.ok,
        "failed": list(health.failed),
    }


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")
