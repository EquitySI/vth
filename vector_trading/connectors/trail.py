"""The account trail: who did what to an account, and the one log of it (Spec 33 section 14.6).

The order audit holds each order sent, dry-run, refused or cancelled. ``<stem>.events.jsonl``
(``account_files.account_stem``) holds what the audit cannot: each halt, resume, enable,
disable and sign-in, with its actor. ``ConnectorService`` appends the events under the account's
file lock; ``read_log`` merges the two files, newest first, and changes nothing (CCR-33-7).

An event line is ``{"v": 1, "at", "kind", "actor", "reason"}``, and ``enable`` adds ``caps``. No
secret, token, venue account number or venue message is written (Spec 33 D7): a reason is the
person's own words, cut to one bounded line with every secret value of the account masked.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import time
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors.account_files import account_file, lock_file
from vector_trading.connectors.audit_scan import read_audit
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.audit import format_audit_timestamp

__all__ = [
    "ACTORS",
    "EVENT_KINDS",
    "LOCK_WAIT",
    "LOG_KINDS",
    "LOG_LIMIT_DEFAULT",
    "LOG_LIMIT_MAX",
    "LOG_LIMIT_MIN",
    "REASON_LIMIT",
    "append_event",
    "check_actor",
    "clean_reason",
    "events_path",
    "orders_path",
    "read_events",
    "read_log",
]

logger = logging.getLogger(__name__)

EVENT_KINDS: Final = ("halt", "resume", "enable", "disable", "sign_in")
AUDIT_KINDS: Final = ("sent", "dry_run", "refused", "cancel")
LOG_KINDS: Final = (*AUDIT_KINDS, *EVENT_KINDS)
LOG_LIMIT_MIN: Final = 1
LOG_LIMIT_MAX: Final = 500
LOG_LIMIT_DEFAULT: Final = 100
#: The longest reason kept, in characters.
REASON_LIMIT: Final = 500
#: The longest an append waits for the account lock, in seconds; the halt it records is done.
LOCK_WAIT: Final = 5.0
_LOCK_POLL: Final = 0.05
_MASK: Final = "***"

#: Who an event or an order is for: the person (``user``), ``export`` (``vth export actions
#: confirm``), a bot (``bot:<id>``) or a paired device (``device:<id>``). ``live`` is the actor of
#: the live sessions of step 3 of section 14: they stay blocked, and nothing here writes it.
ACTORS: Final = re.compile(r"user|export|bot:[a-z0-9][a-z0-9-]{0,31}|device:[A-Za-z0-9_-]{1,64}")


def check_actor(actor: str) -> str:
    """``actor`` when it is one a service may write; ``ValueError`` otherwise (``live`` too)."""
    if not isinstance(actor, str) or ACTORS.fullmatch(actor) is None:
        raise ValueError(
            "invalid actor: use 'user', 'export', 'bot:<id>' or 'device:<id>' "
            "(the live sessions' 'live' is not written yet)"
        )
    return actor


def orders_path(root: Path, connector: str, account: str) -> Path:
    """``<root>/<stem>.orders.jsonl``: the order audit of one account."""
    return account_file(root, connector, account, ".orders.jsonl")


def events_path(root: Path, connector: str, account: str) -> Path:
    """``<root>/<stem>.events.jsonl``: the events of one account (``0600``)."""
    return account_file(root, connector, account, ".events.jsonl")


def clean_reason(reason: str | None, secrets: Iterable[str] = ()) -> str | None:
    """One bounded line of ``reason`` with every secret value masked; ``None`` when empty.

    The reason is free text a person typed (``--reason``, or a phone's "halted from <device>"):
    a credential typed into it by mistake must not reach the file.
    """
    if not reason:
        return None
    text = reason
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = text.replace(secret, _MASK)
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    text = " ".join(text.split())[:REASON_LIMIT].strip()
    return text or None


def _write(path: Path, line: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        handle.write(line)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(0o600)


def append_event(
    root: Path,
    connector: str,
    account: str,
    *,
    at: datetime,
    kind: str,
    actor: str,
    reason: str | None = None,
    caps: Mapping[str, Any] | None = None,
    secrets: Iterable[str] = (),
    lock_wait: float = LOCK_WAIT,
) -> None:
    """Append one event to the account's events file, under the account's file lock.

    The lock is the one ``submit`` and ``cancel`` hold (``<root>/locks/<stem>.lock``). The append
    waits for it up to ``lock_wait`` seconds (at most :data:`LOCK_WAIT`); a lock still held then
    does not stop the line: one ``O_APPEND`` write of a short line does not interleave, and the
    change it records (a halt above all) is already done.
    """
    if kind not in EVENT_KINDS:
        raise ValueError(f"invalid account event kind '{kind}'")
    entry: dict[str, Any] = {
        "v": 1,
        "at": format_audit_timestamp(at),
        "kind": kind,
        "actor": check_actor(actor),
        "reason": clean_reason(reason, secrets),
    }
    if caps is not None:
        entry["caps"] = dict(caps)
    line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n"
    lock = FileLock(lock_file(root, connector, account))
    held = lock.try_acquire()
    tries = int(max(0.0, min(lock_wait, LOCK_WAIT)) / _LOCK_POLL)
    while not held and tries > 0:
        time.sleep(_LOCK_POLL)
        tries -= 1
        held = lock.try_acquire()
    try:
        _write(events_path(root, connector, account), line)
    finally:
        lock.release()


def _event(raw: str) -> dict[str, Any] | None:
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(row, dict) or type(row.get("v")) is not int or row["v"] != 1:
        return None
    if not isinstance(row.get("at"), str) or row.get("kind") not in EVENT_KINDS:
        return None
    if not isinstance(row.get("actor"), str | None) or not isinstance(
        row.get("reason"), str | None
    ):
        return None
    return row


def read_events(path: Path) -> list[dict[str, Any]]:
    """Every event of the file, oldest first; a line that is not an event is skipped."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError:
        logger.warning("the events file %s cannot be read", path.name)
        return []
    return [row for line in text.splitlines() if (row := _event(line)) is not None]


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _audit_kind(row: Mapping[str, Any], error: str | None) -> str:
    """``cancel``, or for a submit ``refused`` (an error and nothing sent, or a repeat that sent
    nothing), ``sent`` (it left, whatever came back), else ``dry_run``."""
    if row.get("action") == "cancel":
        return "cancel"
    sent = row.get("sent") is True and row.get("dry_run") is False
    if sent:
        return "sent"
    if error is not None or row.get("dry_run") is False:
        return "refused"
    return "dry_run"


def _order_item(row: Mapping[str, Any]) -> dict[str, Any]:
    request = _mapping(row.get("request"))
    risk = _mapping(row.get("risk"))
    failure = _mapping(row.get("error"))
    error = _text(failure.get("code"))
    return {
        "at": row["at"],
        "kind": _audit_kind(row, error),
        "actor": _text(row.get("actor")),
        "client_order_id": _text(row.get("client_order_id")),
        "symbol": _text(request.get("symbol")),
        "side": _text(request.get("side")),
        "order_value": _text(risk.get("order_value")),
        "currency": _text(risk.get("currency")),
        "price_source": _text(risk.get("price_source")),
        "error": error,
        "reason": None,
    }


def _event_item(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "at": row["at"],
        "kind": row["kind"],
        "actor": row["actor"],
        "client_order_id": None,
        "symbol": None,
        "side": None,
        "order_value": None,
        "currency": None,
        "price_source": None,
        "error": None,
        "reason": row["reason"],
    }


def read_log(
    root: Path, connector: str, account: str, limit: int = LOG_LIMIT_DEFAULT
) -> dict[str, Any]:
    """``{"key", "items", "total"}``: the account's orders and events, newest first.

    ``limit`` is 1 to 500; ``total`` counts every item, whatever the limit. Items of one instant
    keep the file order, the later line first and an event before an order. It reads the two
    files and writes nothing.
    """
    if type(limit) is not int or not LOG_LIMIT_MIN <= limit <= LOG_LIMIT_MAX:
        raise ConnectorConfigError(
            f"--limit must be a whole number from {LOG_LIMIT_MIN} to {LOG_LIMIT_MAX}.",
            field="limit",
        )
    items = [_order_item(row) for row in read_audit(orders_path(root, connector, account)).rows]
    items.extend(_event_item(row) for row in read_events(events_path(root, connector, account)))
    ranked = sorted(enumerate(items), key=lambda pair: (pair[1]["at"], pair[0]), reverse=True)
    newest = [item for _, item in ranked]
    return {"key": f"{connector}:{account}", "items": newest[:limit], "total": len(newest)}
