"""Export events and the projections that build them from store rows (Spec 38 sections 3 and 4.3).

Pure: no I/O, no clock. Every projection builds a new dict from the named keys of table 3.1 and
never copies a mapping, so a row that grows a field (a note, a message, a credential) cannot leak
it. A row without its time field or kind gives ``None``; the caller counts it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

__all__ = [
    "TOPICS",
    "Change",
    "ExportEvent",
    "TopicSpec",
    "account_changes",
    "account_snapshot",
    "account_view",
    "event_from_change",
    "execution_change",
    "order_change",
    "paper_change",
    "run_changes",
    "run_view",
]

#: ``(kind, at, data)``: one change a source saw, before the feed gives it an id.
Change = tuple[str, str, dict[str, Any]]


@dataclass(frozen=True)
class ExportEvent:
    """One event of the feed; a snapshot event has the id ``""``."""

    id: str
    topic: str
    kind: str
    at: str
    data: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """``{"id", "topic", "kind", "at", "data"}``."""
        return {
            "id": self.id,
            "topic": self.topic,
            "kind": self.kind,
            "at": self.at,
            "data": dict(self.data),
        }

    def to_json(self) -> str:
        """The compact JSON of :meth:`to_dict`, non-ASCII kept as is."""
        return json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class TopicSpec:
    """One row of table 3.1: the kinds a topic sends and the only fields its ``data`` may hold."""

    name: str
    kinds: tuple[str, ...]
    fields: tuple[str, ...]


_ORDER_FIELDS: Final = (
    "account",
    "environment",
    "dry_run",
    "client_order_id",
    "symbol",
    "side",
    "type",
    "qty",
    "limit_price",
    "tif",
    "reduce_only",
    "risk_ok",
    "risk_failed",
    "sent",
    "latency_ms",
    "ok",
    "status",
    "venue_order_id",
    "submitted_at",
    "duplicate",
    "would_submit",
    "canceled",
    "error_code",
)
_ACCOUNT_FIELDS: Final = (
    "account",
    "connector",
    "environment",
    "live_enabled",
    "halted",
    "session_present",
    "session_expires_at",
    "auth_pending",
    "authenticated_at",
    "max_order_value",
    "max_orders_per_day",
    "max_notional_per_day",
    "updated_at",
)
_EXECUTION_ROWS: Final = (
    "plan",
    "run_started",
    "slice_sent",
    "slice_duplicate",
    "slice_skipped",
    "slice_failed",
    "cancel_sent",
    "run_done",
    "run_expired",
    "run_stopped",
)
_EXECUTION_FIELDS: Final = (
    "account",
    "parent_id",
    "attempt",
    "symbol",
    "side",
    "qty",
    "algo",
    "window_start",
    "window_end",
    "window_interval_s",
    "slice_count",
    "profile",
    "dry_run",
    "index",
    "client_order_id",
    "price",
    "reference_price",
    "order_status",
    "duplicate",
    "code",
    "field",
    "before_slice",
    "filled_qty",
    "unfilled_qty",
    "halted",
)
#: The fields the execution rows carry under their own name.
_EXECUTION_COPIED: Final = tuple(
    name
    for name in _EXECUTION_FIELDS
    if name not in {"account", "window_start", "window_end", "window_interval_s", "slice_count"}
)

#: Paper table -> (kind, time field, fields of that kind).
_PAPER: Final[Mapping[str, tuple[str, str, tuple[str, ...]]]] = MappingProxyType(
    {
        "sessions": (
            "paper.session",
            "started_at",
            ("id", "started_at", "alpha", "profile", "feed", "interval"),
        ),
        "fills": (
            "paper.fill",
            "datetime",
            ("fill_id", "client_id", "datetime", "symbol", "side", "qty", "price", "fee", "pnl"),
        ),
        "equity": (
            "paper.equity",
            "datetime",
            ("datetime", "cash", "positions_value", "equity", "drawdown"),
        ),
        "events": ("paper.event", "at", ("id", "at", "code")),
        "control": (
            "paper.control",
            "updated_at",
            ("state", "flatten_on_stop", "clear_breaker", "updated_at", "updated_by"),
        ),
    }
)

_RUN_FIELDS: Final = (
    "id",
    "kind",
    "alpha",
    "dataset",
    "profile",
    "state",
    "created",
    "duration_ms",
)


def _union(groups: Iterable[tuple[str, ...]]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for group in groups:
        for name in group:
            seen.setdefault(name, None)
    return tuple(seen)


#: Table 3.1 of Spec 38. Adding a kind or a field needs a change of that table.
TOPICS: Final[Mapping[str, TopicSpec]] = MappingProxyType(
    {
        "orders": TopicSpec("orders", ("order.submit", "order.cancel"), _ORDER_FIELDS),
        "accounts": TopicSpec(
            "accounts",
            (
                "account.snapshot",
                "account.changed",
                "account.halted",
                "account.resumed",
                "account.removed",
            ),
            _ACCOUNT_FIELDS,
        ),
        "executions": TopicSpec(
            "executions", tuple(f"exec.{row}" for row in _EXECUTION_ROWS), _EXECUTION_FIELDS
        ),
        "paper": TopicSpec(
            "paper",
            tuple(kind for kind, _, _ in _PAPER.values()),
            _union(fields for _, _, fields in _PAPER.values()),
        ),
        "runs": TopicSpec("runs", ("run.created", "run.state", "run.deleted"), _RUN_FIELDS),
    }
)


# ---------------------------------------------------------------------------------- values


def _scalar(value: Any) -> bool:
    """``str``, ``int``, ``bool``, ``None`` and finite ``float``; a NaN is not valid JSON."""
    if value is None or isinstance(value, str | int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _put(data: dict[str, Any], name: str, value: Any) -> None:
    if _scalar(value):
        data[name] = value


def _pick(data: dict[str, Any], source: Mapping[str, Any], names: Iterable[str]) -> None:
    for name in names:
        if name in source:
            _put(data, name, source[name])


def _object(row: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = row.get(name)
    return value if isinstance(value, Mapping) else {}


def _time(row: Mapping[str, Any], name: str) -> str | None:
    value = row.get(name)
    return value if isinstance(value, str) and value else None


# ------------------------------------------------------------------------------ projections


def order_change(row: Mapping[str, Any]) -> Change | None:
    """An ``orders`` change from one row of ``<connector>-<account>.orders.jsonl``."""
    at = _time(row, "at")
    action = row.get("action")
    kind = f"order.{action}" if isinstance(action, str) else ""
    if at is None or kind not in TOPICS["orders"].kinds:
        return None
    data: dict[str, Any] = {}
    _pick(data, row, ("account", "environment", "dry_run", "client_order_id"))
    _pick(
        data,
        _object(row, "request"),
        ("symbol", "side", "type", "qty", "limit_price", "tif", "reduce_only"),
    )
    risk = _object(row, "risk")
    if "ok" in risk:
        _put(data, "risk_ok", risk["ok"])
    checks = risk.get("checks")
    if isinstance(checks, list):
        data["risk_failed"] = sorted(
            check["name"]
            for check in checks
            if isinstance(check, Mapping)
            and check.get("ok") is False
            and isinstance(check.get("name"), str)
        )
    _pick(data, row, ("sent", "latency_ms"))
    result = row.get("result")
    data["ok"] = isinstance(result, Mapping)
    if isinstance(result, Mapping):
        _pick(
            data,
            result,
            ("status", "venue_order_id", "submitted_at", "duplicate", "would_submit", "canceled"),
        )
    error = _object(row, "error")
    if "code" in error:
        _put(data, "error_code", error["code"])
    return kind, at, data


def execution_change(row: Mapping[str, Any], account: str) -> Change | None:
    """An ``executions`` change from one row of an account's ``.exec.jsonl`` journal."""
    at = _time(row, "at")
    name = row.get("row")
    kind = f"exec.{name}" if isinstance(name, str) else ""
    if at is None or kind not in TOPICS["executions"].kinds:
        return None
    data: dict[str, Any] = {}
    _put(data, "account", account)
    _pick(data, row, _EXECUTION_COPIED)
    window = row.get("window")
    if isinstance(window, Mapping):
        if "start" in window:
            _put(data, "window_start", window["start"])
        if "end" in window:
            _put(data, "window_end", window["end"])
        if "interval" in window:
            _put(data, "window_interval_s", window["interval"])
    slices = row.get("slices")
    if isinstance(slices, list):
        data["slice_count"] = len(slices)
    return kind, at, data


def account_view(view: Mapping[str, Any]) -> dict[str, Any]:
    """The ``accounts`` data of one ``AccountDocument.redacted()`` view plus its ``halted`` flag."""
    data: dict[str, Any] = {}
    if "key" in view:
        _put(data, "account", view["key"])
    _pick(
        data,
        view,
        (
            "connector",
            "environment",
            "live_enabled",
            "halted",
            "authenticated_at",
            "max_order_value",
            "max_orders_per_day",
            "max_notional_per_day",
            "updated_at",
        ),
    )
    session = view.get("session")
    if isinstance(session, Mapping):
        _put(data, "session_present", session.get("present"))
        _put(data, "session_expires_at", session.get("expires_at"))
    data["auth_pending"] = view.get("pending") is not None
    return data


def _account_change(kind: str, view: Mapping[str, Any]) -> Change | None:
    data = account_view(view)
    at = _time(data, "updated_at")
    return None if at is None else (kind, at, data)


def account_changes(
    previous: Mapping[str, Mapping[str, Any]], current: Mapping[str, Mapping[str, Any]]
) -> list[Change]:
    """The changes between two sets of views keyed by account key, walked in sorted key order.

    A new key is ``account.changed`` and a missing one ``account.removed``; ``halted`` turning
    true or false is ``account.halted`` or ``account.resumed``, and any other difference of the
    projected fields is ``account.changed``. ``at`` is the view's ``updated_at``, which a halt
    stamps with its own time, so ``account.halted`` carries the halt time and that stamp alone
    is no ``account.changed``.
    """
    changes: list[Change] = []
    for key in sorted(set(previous) | set(current)):
        if key not in current:
            kinds = ["account.removed"]
        elif key not in previous:
            kinds = ["account.changed"]
        else:
            kinds = _account_kinds(account_view(previous[key]), account_view(current[key]))
        view = current.get(key, previous.get(key, {}))
        for kind in kinds:
            change = _account_change(kind, view)
            if change is not None:
                changes.append(change)
    return changes


def _account_kinds(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    kinds: list[str] = []
    was = before.get("halted") is True
    now = after.get("halted") is True
    if now and not was:
        kinds.append("account.halted")
    elif was and not now:
        kinds.append("account.resumed")
    # A halt stamps updated_at with its time; that stamp is part of the halt, not a change.
    skip = {"halted", "updated_at"} if kinds else {"halted"}
    others = {name: value for name, value in before.items() if name not in skip}
    if others != {name: value for name, value in after.items() if name not in skip}:
        kinds.append("account.changed")
    return kinds


def account_snapshot(current: Mapping[str, Mapping[str, Any]]) -> list[Change]:
    """One ``account.snapshot`` per view, in sorted key order."""
    changes: list[Change] = []
    for key in sorted(current):
        change = _account_change("account.snapshot", current[key])
        if change is not None:
            changes.append(change)
    return changes


def paper_change(table: str, row: Mapping[str, Any]) -> Change | None:
    """A ``paper`` change from one row of ``sessions``, ``fills``, ``equity``, ``events`` or
    ``control`` in ``paper.sqlite3``."""
    entry = _PAPER.get(table)
    if entry is None:
        return None
    kind, time_field, fields = entry
    at = _time(row, time_field)
    if at is None:
        return None
    data: dict[str, Any] = {}
    _pick(data, row, fields)
    return kind, at, data


def run_view(row: Mapping[str, Any]) -> dict[str, Any]:
    """The ``runs`` data of one row of the ``runs`` table."""
    data: dict[str, Any] = {}
    _pick(data, row, _RUN_FIELDS)
    return data


def _run_change(kind: str, row: Mapping[str, Any]) -> Change | None:
    data = run_view(row)
    at = _time(data, "created")
    return None if at is None else (kind, at, data)


def run_changes(
    previous: Mapping[str, Mapping[str, Any]], current: Mapping[str, Mapping[str, Any]]
) -> list[Change]:
    """The changes between two sets of ``runs`` rows keyed by run id, walked in sorted id order.

    A new id is ``run.created``, a missing one ``run.deleted``, and any difference of the
    projected fields ``run.state``. ``at`` is the run's ``created``.
    """
    changes: list[Change] = []
    for run_id in sorted(set(previous) | set(current)):
        if run_id not in current:
            change = _run_change("run.deleted", previous[run_id])
        elif run_id not in previous:
            change = _run_change("run.created", current[run_id])
        elif run_view(previous[run_id]) != run_view(current[run_id]):
            change = _run_change("run.state", current[run_id])
        else:
            continue
        if change is not None:
            changes.append(change)
    return changes


# ---------------------------------------------------------------------------------- events


def event_from_change(event_id: str, topic: str, change: Change) -> ExportEvent | None:
    """The event of one source change, or ``None`` for an unknown topic or kind.

    The feed's last guard of table 3.1: ``data`` keeps only the topic's fields, again built from
    named keys.
    """
    spec = TOPICS.get(topic)
    kind, at, raw = change
    if spec is None or kind not in spec.kinds or not isinstance(at, str):
        return None
    data: dict[str, Any] = {}
    for name in spec.fields:
        if name not in raw:
            continue
        value = raw[name]
        if name == "risk_failed" and isinstance(value, list):
            data[name] = [item for item in value if isinstance(item, str)]
        else:
            _put(data, name, value)
    return ExportEvent(id=event_id, topic=topic, kind=kind, at=at, data=data)
