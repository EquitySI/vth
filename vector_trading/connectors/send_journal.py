"""The send journal: each ``client_order_id`` reaches the venue at most once (Spec 33 D9, D11).

``<home>/connectors/<stem>.sends.jsonl`` (0600) holds one line per id the service handed to a
connector; ``<stem>`` is the account's file stem (``account_files.account_stem``: the name
``<connector>-<account>``, with every character other than ``a-z``, ``0-9`` and ``_`` escaped).
The service reads it and appends to it only while it holds the account lock, and the line is on
disk (``fsync``) before ``connector.submit`` runs. So a repeat from another process on the same
home, after a restart, or after a sender was killed at any point finds the id and is never sent
again, and the daily caps count it. The reach is that one home and that one
``<connector>:<account>`` name: another home, machine or account name on the same venue account
keeps its own journal (Spec 33 section 5.6).

A line is ``{"v": 1, "client_order_id", "at", "order_value", "request"}``: ``at`` is the service
clock as ``YYYY-MM-DDTHH:MM:SS.mmmZ`` in UTC (its date is the cap day), ``order_value`` the trusted
value the caps add up (a decimal string, never negative, or ``null``) and ``request`` the order
document (``null`` on a line written by hand during a recovery: that id is held, its content is
unknown). The reader is strict: a line that is not complete JSON of this shape, an ``at`` that is
not a real date and time in that format, a negative value, a version other than the integer 1 or
a last line without its newline makes it raise ``ConnectorConfigError`` with
``field = "send_journal"``, and nothing is sent. Nothing ever rewrites or truncates the file. The
file is opened in binary mode and read with ``lseek`` and ``read`` only, so it holds the same
bytes on every platform.

The audit rows of an older home (written before this file existed) still hold their ids: a
``submit`` row with ``sent: true`` reserves its id with the row's request and order value. An
older release could send one id again after a rejection, so the daily caps count each such row on
its own day and at its own value (``counted_sends``), not only the first one.

A journal is started only on an account whose audit shows no send. When ``reserve`` finds the
file missing or empty and the order audit of the same account (``<stem>.orders.jsonl`` next to
it) holds a ``submit`` row with ``sent: true``, it raises ``SendJournalMissing``
(``CONNECTOR_SEND_JOURNAL_MISSING``, ``field = "send_journal"``) and creates nothing: the ids and
the daily counts of the lost lines cannot be known, so nothing is sent until the journal is
restored, or the account is reconciled and its lines are written back by hand (Spec 33 section
5.6). The audit is read only on that path, without a lock of its own: the caller's account lock
is the one that orders it against every send of the account.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors.audit_scan import read_audit
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import OrderRequest
from vector_trading.services.bots.audit import format_audit_timestamp

__all__ = [
    "JOURNAL_VERSION",
    "NOT_PLACED",
    "Reservation",
    "SendJournal",
    "SendJournalMissing",
    "acknowledged",
    "answered",
    "counted_sends",
    "reservations",
    "same_order",
    "stored_ack",
    "without_result",
]

JOURNAL_VERSION: Final = 1
#: The venue or vth refused the order, so it is known not to be at the venue. No other code says so.
NOT_PLACED: Final = frozenset({"ORDER_CONSTRAINT", "ORDER_REJECTED"})
_KEYS: Final = frozenset({"v", "client_order_id", "at", "order_value", "request"})
#: The shape ``format_audit_timestamp`` writes; ``_timestamp`` also checks that the date is real.
_AT: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
_BINARY: Final[int] = getattr(os, "O_BINARY", 0)
#: The suffixes ``account_files`` gives the journal and the order audit of one account.
_JOURNAL_SUFFIX: Final = ".sends.jsonl"
_AUDIT_SUFFIX: Final = ".orders.jsonl"
_RECOVERY: Final = (
    "Nothing was sent. Do not delete or empty the journal: it is what keeps each order id from "
    "being sent twice. Halt the account, keep a copy of the file, reconcile with open_orders and "
    "fills_since, then repair the line as Spec 33 section 5.6 describes."
)


@dataclass(frozen=True)
class Reservation:
    """One id the service handed to a connector, or that an older audit row shows as sent."""

    client_order_id: str
    at: str
    order_value: Decimal | None
    request: Mapping[str, Any] | None


class SendJournalMissing(ConnectorConfigError):
    """The journal is missing or empty while the order audit holds sent orders of the account.

    ``details``: ``field`` (``send_journal``), ``journal`` and ``audit`` (the file names),
    ``state`` (``missing`` or ``empty``) and ``sent_rows`` (the audit's ``sent: true`` rows).
    """

    code = "CONNECTOR_SEND_JOURNAL_MISSING"

    def __init__(self, journal: Path, audit: Path, state: str, sent_rows: int) -> None:
        super().__init__(
            f"the send journal {journal.name} is {state}, but the order audit {audit.name} "
            f"holds {sent_rows} sent order(s) of this account, so no new journal is started and "
            "nothing was sent: a new journal would not hold the orders the earlier one held. "
            "Halt the account, then restore the journal from a copy, or reconcile with "
            "open_orders and fills_since and write one line per sent order back by hand "
            "(Spec 33 section 5.6). Keep the audit as it is.",
            field="send_journal",
            details={
                "journal": journal.name,
                "audit": audit.name,
                "state": state,
                "sent_rows": sent_rows,
            },
        )


def _unusable(path: Path, problem: str) -> ConnectorConfigError:
    return ConnectorConfigError(
        f"the send journal {path.name} {problem}. {_RECOVERY}", field="send_journal"
    )


def _value(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError("order_value is not a decimal string")
    number = Decimal(raw)
    if not number.is_finite():
        raise ValueError("order_value is not finite")
    if number < 0:
        raise ValueError("order_value is negative")
    return number


def _timestamp(raw: Any) -> str:
    """``raw`` when it is a real UTC time exactly as ``format_audit_timestamp`` writes it."""
    if not isinstance(raw, str) or _AT.fullmatch(raw) is None:
        raise ValueError("at is not YYYY-MM-DDTHH:MM:SS.mmmZ")
    datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S.%f%z")  # ValueError for 2026-02-30 or 25:00
    return raw


def _parse(raw: bytes) -> Reservation:
    row = json.loads(raw.decode("utf-8"))
    if not isinstance(row, dict):
        raise ValueError("not an object")
    version = row.get("v")
    if type(version) is not int or version != JOURNAL_VERSION:
        raise LookupError(json.dumps(version))
    if set(row) != _KEYS:
        raise ValueError("unexpected keys")
    order_id = row["client_order_id"]
    request = row["request"]
    if not isinstance(order_id, str) or not order_id:
        raise ValueError("client_order_id must be a string")
    if request is not None and not isinstance(request, dict):
        raise ValueError("request must be an object or null")
    return Reservation(order_id, _timestamp(row["at"]), _value(row["order_value"]), request)


class SendJournal:
    """The send journal of one account; the caller holds the account lock around every call."""

    def __init__(self, path: Path, audit: Path | None = None) -> None:
        self.path = path
        stem = path.name.removesuffix(_JOURNAL_SUFFIX)
        self.audit = audit if audit is not None else path.with_name(stem + _AUDIT_SUFFIX)

    def read(self) -> dict[str, Reservation]:
        """Every reserved id with its first line; ``ConnectorConfigError`` when unusable."""
        try:
            data = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise _unusable(self.path, f"cannot be read ({type(exc).__name__})") from None
        if data and not data.endswith(b"\n"):
            raise _unusable(self.path, "ends in a partial line (a write was cut off)")
        found: dict[str, Reservation] = {}
        for number, raw in enumerate(data.splitlines(), start=1):
            try:
                item = _parse(raw)
            except LookupError as exc:
                raise _unusable(
                    self.path, f"line {number} has version {exc}; this vth reads version 1"
                ) from None
            except (ValueError, InvalidOperation, UnicodeDecodeError):
                raise _unusable(self.path, f"line {number} is not a complete entry") from None
            found.setdefault(item.client_order_id, item)
        return found

    def reserve(
        self, client_order_id: str, at: datetime, order_value: Decimal | None, request: Any
    ) -> None:
        """Append one line and ``fsync`` the file and its folder; ``ConnectorConfigError`` when
        that fails.

        The caller has just read the file cleanly under the same lock, so the file ends in a
        newline; the last byte is checked again so an append never joins a partial line. Only
        calls that POSIX and Windows both have are used (no ``pread``). A missing or empty
        journal of an account whose audit shows a send is ``SendJournalMissing``, and nothing
        is created or written.
        """
        self._require_journal()
        entry = {
            "v": JOURNAL_VERSION,
            "client_order_id": client_order_id,
            "at": format_audit_timestamp(at),
            "order_value": None if order_value is None else str(order_value),
            "request": request,
        }
        line = (json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | _BINARY
            descriptor = os.open(self.path, flags, 0o600)
        except OSError as exc:
            raise _unusable(self.path, f"cannot be opened ({type(exc).__name__})") from None
        try:
            size = os.lseek(descriptor, 0, os.SEEK_END)
            if size and _last_byte(descriptor, size) != b"\n":
                raise _unusable(self.path, "ends in a partial line (a write was cut off)")
            view = memoryview(line)
            while view:
                written = os.write(descriptor, view)
                view = view[written:]
            os.fsync(descriptor)
        except OSError as exc:
            raise _unusable(self.path, f"cannot be written ({type(exc).__name__})") from None
        finally:
            os.close(descriptor)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                self.path.chmod(0o600)
            # Also when the file was there: the process that made it may have died before this.
            _fsync_directory(self.path.parent)

    def _require_journal(self) -> None:
        """Raise ``SendJournalMissing`` for a missing or empty journal the audit shows sends of."""
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            state = "missing"
        except OSError as exc:
            raise _unusable(self.path, f"cannot be opened ({type(exc).__name__})") from None
        else:
            if size:
                return
            state = "empty"
        sent = sum(1 for row in read_audit(self.audit).rows if _sent(row))
        if sent:
            raise SendJournalMissing(self.path, self.audit, state, sent)


def _sent(row: Mapping[str, Any]) -> bool:
    """Whether an audit row is a ``submit`` that reached the connector (``sent: true``)."""
    return bool(row.get("action") == "submit" and row.get("sent"))


def _last_byte(descriptor: int, size: int) -> bytes:
    os.lseek(descriptor, size - 1, os.SEEK_SET)
    return os.read(descriptor, 1)


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError as exc:
        raise _unusable(path, f"folder cannot be synced ({type(exc).__name__})") from None
    try:
        os.fsync(descriptor)
    except OSError as exc:
        raise _unusable(path, f"folder cannot be synced ({type(exc).__name__})") from None
    finally:
        os.close(descriptor)


def _legacy_value(row: Mapping[str, Any]) -> Decimal | None:
    raw = (row.get("risk") or {}).get("order_value")
    if raw is None:
        return None
    try:
        number = Decimal(str(raw))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def reservations(
    journal: Mapping[str, Reservation], audit_rows: Iterable[Mapping[str, Any]]
) -> dict[str, Reservation]:
    """The journal's ids, plus every id an older audit row shows as sent and the journal lacks."""
    found = dict(journal)
    for row in audit_rows:
        if row.get("action") != "submit" or not row.get("sent"):
            continue
        order_id = str(row.get("client_order_id") or "")
        if not order_id or order_id in found:
            continue
        request = row.get("request")
        found[order_id] = Reservation(
            order_id,
            str(row.get("at", "")),
            _legacy_value(row),
            request if isinstance(request, dict) else None,
        )
    return found


def counted_sends(
    journal: Mapping[str, Reservation], audit_rows: Iterable[Mapping[str, Any]]
) -> list[Reservation]:
    """Every send the daily caps count, each on its own day at its own value (CAP-04).

    Each journal line is one send. Each audit ``submit`` row with ``sent: true`` is one send
    too: an older release could resend an id the venue had rejected, and each time reached the
    venue. The one row left out is the row this release wrote for a journal line's own send:
    for an id the journal holds, the first row not before the line whose ``order_value`` and
    order content equal the line's. This release writes both from one request and one value,
    whatever the outcome. A row that differs counts: an older release's resend, or a row after
    a hand-written line (it has no request). An identical resend by an older release after
    this release died between its line and its row cannot be told apart and is left out.
    """
    found = list(journal.values())
    matched: set[str] = set()
    for row in audit_rows:
        if row.get("action") != "submit" or not row.get("sent"):
            continue
        order_id = str(row.get("client_order_id") or "")
        if not order_id:
            continue
        at = str(row.get("at", ""))
        value = _legacy_value(row)
        line = journal.get(order_id)
        if line is not None and order_id not in matched and _own_row(line, row, at, value):
            matched.add(order_id)
            continue
        found.append(Reservation(order_id, at, value, None))
    return found


def _own_row(line: Reservation, row: Mapping[str, Any], at: str, value: Decimal | None) -> bool:
    """Whether ``row`` can be the row this release wrote for ``line``'s send."""
    if at < line.at or line.request is None or line.order_value is None or value is None:
        return False
    if value != line.order_value:
        return False
    request = row.get("request")
    return isinstance(request, Mapping) and _same_document(line.request, request)


def _same_document(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    try:
        other = _order(second)
    except (TypeError, ValueError, InvalidOperation):
        return False
    return same_order(first, other) and other.client_order_id == first.get("client_order_id")


def _order(document: Mapping[str, Any]) -> OrderRequest:
    values = dict(document)
    for name in ("qty", "limit_price"):
        if values.get(name) is not None:
            values[name] = Decimal(str(values[name]))
    return OrderRequest(**values)


def answered(audit_rows: Iterable[Mapping[str, Any]]) -> set[str]:
    """The ids whose result the audit holds (SEND-R9): the venue's acknowledgement, or a definite
    refusal (:data:`NOT_PLACED`) of every send. The result of any other id is unknown, whatever its
    rows say: a code that vth does not know, or a send without an answer, is no refusal."""
    known: set[str] = set()
    refused: dict[str, bool] = {}
    for row in audit_rows:
        order_id = str(row.get("client_order_id") or "")
        if stored_ack((row,), order_id):
            known.add(order_id)
        elif _sent(row):
            error = row.get("error")
            code = error.get("code") if isinstance(error, Mapping) else None
            refused[order_id] = refused.get(order_id, True) and code in NOT_PLACED
    return known | {order_id for order_id, every in refused.items() if every}


def without_result(
    journal: Mapping[str, Reservation], audit_rows: Iterable[Mapping[str, Any]]
) -> list[Reservation]:
    """Every order this home handed over whose result vth does not know, oldest first
    (:func:`answered`). An order that the journal lacks comes from its audit row. It only reads."""
    rows = list(audit_rows)
    known = answered(rows)
    lines = [line for key, line in reservations(journal, rows).items() if key not in known]
    return sorted(lines, key=lambda line: line.at)


def acknowledged(audit_rows: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    """The venue's order id -> the ids of this home that an audit row gives it."""
    found: dict[str, set[str]] = {}
    for row in audit_rows:
        ack = row.get("result")
        if row.get("action") == "submit" and isinstance(ack, Mapping) and ack.get("venue_order_id"):
            order_id = str(row.get("client_order_id") or "")
            found.setdefault(str(ack["venue_order_id"]), set()).add(order_id)
    return found


def stored_ack(audit_rows: Iterable[Mapping[str, Any]], client_order_id: str) -> dict[str, Any]:
    """The venue's first acknowledgement of ``client_order_id`` in the audit, or ``{}``."""
    for row in audit_rows:
        if row.get("action") != "submit" or row.get("dry_run"):
            continue
        if row.get("client_order_id") != client_order_id:
            continue
        result = row.get("result")
        if isinstance(result, dict) and result.get("status") and result.get("submitted_at"):
            return dict(result)
    return {}


def same_order(stored: Mapping[str, Any], request: OrderRequest) -> bool:
    """Whether a reserved order document is ``request`` in every field but the id.

    Decimals compare by value (``100`` equals ``100.0``); a document that is not a valid order
    is never the same order.
    """
    try:
        other = _order(stored)
    except (TypeError, ValueError, InvalidOperation):
        return False
    return other.content_key() == request.content_key()
