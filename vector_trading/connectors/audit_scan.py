"""The strict read of an order audit, for the send decision (Spec 33 section 5.6, CAP-06).

A home from before the send journal holds its sent ids only in the order audit: a ``submit``
row with ``sent: true``. ``OrderAudit.read`` skips a line it cannot parse, which is right for
listing and export but not for deciding whether an id may be sent: a damaged line may be the
only record of a send. ``scan_audit`` returns the rows it can trust and every damaged line by
number and the SHA-256 of its exact bytes, and the service refuses a send while any damaged
line is not acknowledged.

A person acknowledges a damaged line after checking at the venue, by hand, with one line in
``<home>/connectors/<connector>-<account>.audit-checked.jsonl``:
``{"v": 1, "line": <number>, "sha256": "<64 lowercase hex>"}`` with an optional string
``"note"``. A line clears only the damaged line with that number and that hash. A checked line
that is not exactly this shape clears nothing, and a checked file that cannot be read clears
nothing. No code writes the checked file, and nothing rewrites the audit.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors.errors import ConnectorConfigError

__all__ = [
    "AuditScan",
    "DamagedLine",
    "checked_lines",
    "damage_refusal",
    "read_audit",
    "scan_audit",
    "unchecked",
]

_ACTIONS: Final = frozenset({"submit", "cancel"})
_CHECKED_KEYS: Final = frozenset({"v", "line", "sha256"})
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_ROW_START: Final = re.compile(rb'\{"at":"')
_ID: Final = re.compile(r'"client_order_id":("(?:[^"\\]|\\.)*")')


@dataclass(frozen=True)
class DamagedLine:
    """One audit line that is not a complete row: its 1-based number and the hash of its bytes.

    The bytes are the line up to the complete rows joined to its end (a cut row the next write
    was appended to), so the hash stays the same when a row is joined to a cut last line.
    ``ids`` are the order ids still readable in them.
    """

    number: int
    sha256: str
    ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class AuditScan:
    """The rows of an audit that read cleanly and every line that did not."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    damaged: list[DamagedLine] = field(default_factory=list)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"duplicate key {key!r}")
        found[key] = value
    return found


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _object(raw: bytes) -> dict[str, Any]:
    """Strict JSON: UTF-8, one object, no duplicate key, no ``NaN`` or ``Infinity``."""
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_no_constant)
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def _row(raw: bytes) -> dict[str, Any] | None:
    """The row on one audit line, or ``None`` when the line is not a complete row."""
    try:
        row = _object(raw)
    except (ValueError, RecursionError):  # UnicodeDecodeError and JSONDecodeError included
        return None
    action = row.get("action")
    if not isinstance(row.get("at"), str) or not isinstance(action, str) or action not in _ACTIONS:
        return None
    if not isinstance(row.get("client_order_id"), str):
        return None
    if type(row.get("sent")) is not bool or type(row.get("dry_run")) is not bool:
        return None
    return row


def _lines(data: bytes) -> list[bytes]:
    """The lines of ``data`` split on ``\\n`` only; a last line without one is kept as is."""
    parts = data.split(b"\n")
    if parts and parts[-1] == b"":
        parts.pop()
    return [part[:-1] if part.endswith(b"\r") else part for part in parts]


def _visible_ids(raw: bytes) -> tuple[str, ...]:
    """Every complete ``client_order_id`` still readable in a damaged line (a glued row too)."""
    found: list[str] = []
    for match in _ID.finditer(raw.decode("utf-8", errors="replace")):
        try:
            value = json.loads(match.group(1))
        except ValueError:
            continue
        if isinstance(value, str) and value and value not in found:
            found.append(value)
    return tuple(found)


def _peel(raw: bytes) -> tuple[bytes, list[dict[str, Any]]]:
    """``raw`` without the complete rows joined to its end, and those rows in order.

    Every row starts with ``{"at":"`` and a JSON string cannot hold an unescaped ``"``, so a
    complete row of the audit's shape that ends the line is a row that was written whole.
    """
    joined: list[dict[str, Any]] = []
    while True:
        for match in _ROW_START.finditer(raw, 1):
            row = _row(raw[match.start() :])
            if row is not None:
                joined.insert(0, row)
                raw = raw[: match.start()]
                break
        else:
            return raw, joined


def scan_audit(data: bytes) -> AuditScan:
    """Every row of the audit bytes ``data`` and every damaged line.

    An empty line holds no byte of any row and is neither. Any other line that is not one
    complete row (cut, invalid UTF-8, another JSON shape, a ``sent`` or ``dry_run`` that is
    not a boolean) is damaged; complete rows joined to the end of a cut row are read as rows.
    """
    scan = AuditScan()
    for number, raw in enumerate(_lines(data), start=1):
        if raw == b"":
            continue
        row = _row(raw)
        if row is not None:
            scan.rows.append(row)
            continue
        damaged, joined = _peel(raw)
        row = _row(damaged)
        if row is None:
            digest = hashlib.sha256(damaged).hexdigest()
            scan.damaged.append(DamagedLine(number, digest, _visible_ids(damaged)))
        else:
            scan.rows.append(row)
        scan.rows.extend(joined)
    return scan


def _checked(raw: bytes) -> tuple[int, str] | None:
    try:
        entry = _object(raw)
    except (ValueError, RecursionError):
        return None
    if not _CHECKED_KEYS <= set(entry) <= _CHECKED_KEYS | {"note"}:
        return None
    version, number, digest = entry["v"], entry["line"], entry["sha256"]
    if type(version) is not int or version != 1:
        return None
    if type(number) is not int or number < 1:
        return None
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        return None
    if not isinstance(entry.get("note", ""), str):
        return None
    return number, digest


def read_audit(path: Path) -> AuditScan:
    """``scan_audit`` of the audit file; ``CONNECTOR_CONFIG`` when it exists and cannot be read."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return AuditScan()
    except OSError as exc:
        raise ConnectorConfigError(
            f"the order audit {path.name} cannot be read ({type(exc).__name__}), so no order id "
            "can be shown to be unsent. This call sent nothing. Make the file readable again "
            "without editing, emptying or deleting it.",
            field="order_audit",
        ) from None
    return scan_audit(data)


def checked_lines(path: Path) -> set[tuple[int, str]]:
    """The ``(line, sha256)`` pairs a person acknowledged; empty when the file is unreadable."""
    try:
        data = path.read_bytes()
    except OSError:
        return set()
    found: set[tuple[int, str]] = set()
    for raw in _lines(data):
        item = _checked(raw)
        if item is not None:
            found.add(item)
    return found


def unchecked(scan: AuditScan, checked_path: Path) -> list[DamagedLine]:
    """The damaged lines no line of the checked file matches by both number and hash."""
    checked = checked_lines(checked_path)
    return [line for line in scan.damaged if (line.number, line.sha256) not in checked]


def damage_refusal(
    audit: Path, checked: Path, order_id: str, damaged: list[DamagedLine]
) -> ConnectorConfigError:
    """Why a new id is not sent while the audit has a damaged line nobody has checked."""
    shown = "; ".join(f"line {item.number} sha256 {item.sha256}" for item in damaged[:5])
    more = f"; and {len(damaged) - 5} more" if len(damaged) > 5 else ""
    return ConnectorConfigError(
        f"order '{order_id}' was not sent: the order audit {audit.name} has {len(damaged)} "
        f"damaged line(s) ({shown}{more}). Such a line may be the only record of an order sent "
        "before the send journal existed, so this id cannot be shown to be unsent. This call "
        "sent nothing. Do not edit, empty or delete the audit. Check at the venue with "
        "open_orders and fills_since which orders exist, including any id the damaged line may "
        f"hold; then add one line per damaged line to {checked.name}: "
        '{"v": 1, "line": N, "sha256": "H"} with its number and hash (Spec 33 section 5.6).',
        field="order_audit",
        details={
            "client_order_id": order_id,
            "damaged": [{"line": item.number, "sha256": item.sha256} for item in damaged],
        },
    )
