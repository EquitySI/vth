"""Spec 38 section 3: export events, the topic table and the projections of every row type."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors.credentials import AccountDocument, PendingStep
from vector_trading.connectors.errors import OrderRejected
from vector_trading.connectors.models import (
    Environment,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import OrderAudit
from vector_trading.services import paper
from vector_trading.services.execution import ExecutionRuntime, ParentOrder, PriceRule, Slice
from vector_trading.services.execution.journal import plan_document
from vector_trading.services.execution.models import Window
from vector_trading.services.export import TOPICS, ExportEvent
from vector_trading.services.export.events import (
    account_changes,
    account_snapshot,
    account_view,
    event_from_change,
    execution_change,
    order_change,
    paper_change,
    run_changes,
    run_view,
)
from vector_trading.services.store import Store

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
CANARY = "sk-live-0123456789abcdef-FAKE"
POISON_KEYS = (
    "fields",
    "session",
    "note",
    "message",
    "details",
    "reason",
    "warnings",
    "options",
    "password",
)
POISON = {name: f"poison-{name}-{CANARY}" for name in POISON_KEYS}

#: A literal copy of table 3.1 of Spec 38.
TABLE = {
    "orders": (
        ("order.submit", "order.cancel"),
        (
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
        ),
    ),
    "accounts": (
        (
            "account.snapshot",
            "account.changed",
            "account.halted",
            "account.resumed",
            "account.removed",
        ),
        (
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
        ),
    ),
    "executions": (
        (
            "exec.plan",
            "exec.run_started",
            "exec.slice_sent",
            "exec.slice_duplicate",
            "exec.slice_skipped",
            "exec.slice_failed",
            "exec.cancel_sent",
            "exec.run_done",
            "exec.run_expired",
            "exec.run_stopped",
        ),
        (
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
        ),
    ),
    "paper": (
        ("paper.session", "paper.fill", "paper.equity", "paper.event", "paper.control"),
        (
            "id",
            "started_at",
            "alpha",
            "profile",
            "feed",
            "interval",
            "fill_id",
            "client_id",
            "datetime",
            "symbol",
            "side",
            "qty",
            "price",
            "fee",
            "pnl",
            "cash",
            "positions_value",
            "equity",
            "drawdown",
            "at",
            "code",
            "state",
            "flatten_on_stop",
            "clear_breaker",
            "updated_at",
            "updated_by",
        ),
    ),
    "runs": (
        ("run.created", "run.state", "run.deleted"),
        ("id", "kind", "alpha", "dataset", "profile", "state", "created", "duration_ms"),
    ),
}


def test_topics_equal_a_literal_copy_of_table_3_1() -> None:
    assert list(TOPICS) == list(TABLE)
    for name, (kinds, fields) in TABLE.items():
        spec = TOPICS[name]
        assert spec.name == name
        assert spec.kinds == kinds
        assert spec.fields == fields


def test_topics_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        TOPICS["chat"] = TOPICS["runs"]  # type: ignore[index]


def test_export_event_json_is_compact_and_keeps_non_ascii() -> None:
    event = ExportEvent("a1b2c3-7", "orders", "order.submit", "2026-11-27T09:00:00Z", {"x": "é"})
    assert event.to_dict() == {
        "id": "a1b2c3-7",
        "topic": "orders",
        "kind": "order.submit",
        "at": "2026-11-27T09:00:00Z",
        "data": {"x": "é"},
    }
    assert event.to_json() == (
        '{"id":"a1b2c3-7","topic":"orders","kind":"order.submit",'
        '"at":"2026-11-27T09:00:00Z","data":{"x":"é"}}'
    )


# ------------------------------------------------------------------------------- orders


def _request(note: str = "") -> OrderRequest:
    return OrderRequest(
        client_order_id="cid-1",
        symbol="BTCUSDT",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("0.010"),
        limit_price=Decimal("31000.50"),
        tif=TimeInForce.GTC,
        note=note,
    )


RISK = {
    "ok": False,
    "cap": "1000",
    "order_value": "310.005",
    "price": "31000.50",
    "price_source": "limit",
    "quote": {"bid": "31000", "ask": "31001"},
    "checks": [
        {"name": "max_order_value", "ok": True, "detail": "310.005 <= 1000"},
        {"name": "live_enabled", "ok": False, "detail": "live is off"},
        {"name": "halt", "ok": False, "detail": "halted by ops"},
    ],
}


def _audit_rows(tmp_path: Path, **overrides: Any) -> list[dict[str, Any]]:
    audit = OrderAudit(tmp_path / "fake-main.orders.jsonl")
    write: dict[str, Any] = {
        "at": T0,
        "action": "submit",
        "account": "fake:main",
        "environment": Environment.SANDBOX,
        "dry_run": False,
        "client_order_id": "cid-1",
        "request": _request(),
        "risk": RISK,
        "sent": True,
        "result": None,
        "error": None,
        "latency_ms": 42,
    }
    write.update(overrides)
    audit.write(**write)
    return audit.read()


def test_order_submit_row_with_an_ack(tmp_path: Path) -> None:
    ack = {
        "client_order_id": "cid-1",
        "venue_order_id": "v-9",
        "status": "NEW",
        "submitted_at": "2026-11-27T09:00:00Z",
        "warnings": ["thin book"],
        "duplicate": False,
    }
    (row,) = _audit_rows(tmp_path, result=ack)
    assert order_change(row) == (
        "order.submit",
        "2026-11-27T09:00:00.000Z",
        {
            "account": "fake:main",
            "environment": "SANDBOX",
            "dry_run": False,
            "client_order_id": "cid-1",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "LIMIT",
            "qty": "0.010",
            "limit_price": "31000.50",
            "tif": "GTC",
            "reduce_only": False,
            "risk_ok": False,
            "risk_failed": ["halt", "live_enabled"],
            "sent": True,
            "latency_ms": 42,
            "ok": True,
            "status": "NEW",
            "venue_order_id": "v-9",
            "submitted_at": "2026-11-27T09:00:00Z",
            "duplicate": False,
        },
    )


def test_order_dry_run_row_carries_would_submit(tmp_path: Path) -> None:
    (row,) = _audit_rows(tmp_path, dry_run=True, sent=False, result={"would_submit": True})
    change = order_change(row)
    assert change is not None
    _, _, data = change
    assert data["dry_run"] is True
    assert data["would_submit"] is True
    assert data["ok"] is True
    assert "status" not in data


def test_order_error_row_has_the_code_and_not_ok(tmp_path: Path) -> None:
    error = OrderRejected(f"venue said no: {CANARY}", venue_code="-2010")
    (row,) = _audit_rows(tmp_path, error=error)
    change = order_change(row)
    assert change is not None
    _, _, data = change
    assert data["ok"] is False
    assert data["error_code"] == "ORDER_REJECTED"
    assert CANARY not in json.dumps(data)


def test_order_cancel_row(tmp_path: Path) -> None:
    result = {"key": "fake:main", "client_order_id": "cid-1", "canceled": True}
    (row,) = _audit_rows(tmp_path, action="cancel", request=None, risk={}, result=result)
    assert order_change(row) == (
        "order.cancel",
        "2026-11-27T09:00:00.000Z",
        {
            "account": "fake:main",
            "environment": "SANDBOX",
            "dry_run": False,
            "client_order_id": "cid-1",
            "risk_ok": False,
            "risk_failed": [],
            "sent": True,
            "latency_ms": 42,
            "ok": True,
            "canceled": True,
        },
    )


@pytest.mark.parametrize(
    "row",
    [
        {"action": "submit"},
        {"at": "", "action": "submit"},
        {"at": "2026-11-27T09:00:00.000Z"},
        {"at": "2026-11-27T09:00:00.000Z", "action": "amend"},
        {"at": 5, "action": "submit"},
    ],
)
def test_order_row_without_time_or_known_kind_gives_none(row: dict[str, Any]) -> None:
    assert order_change(row) is None


# --------------------------------------------------------------------------- executions

WINDOW = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=5))
PARENT = ParentOrder(
    parent_id="p-1",
    account="fake:main",
    symbol="BTCUSDT",
    side=Side.BUY,
    qty=Decimal("0.03"),
    limit_price=None,
    window=WINDOW,
    algo="even-slices",
    options={"note": POISON["note"]},
)
SLICES = tuple(
    Slice(index, T0 + timedelta(minutes=5 * index), Decimal("0.01"), PriceRule.MARKET, None)
    for index in range(3)
)


def _journal_row(kind: str, **fields: Any) -> dict[str, Any]:
    return ExecutionRuntime._row(kind, PARENT, 1, T0, **fields)


def test_execution_plan_row() -> None:
    row = plan_document(parent=PARENT, slices=SLICES, attempt=1, at=T0, profile="default")
    assert execution_change(row, "fake:main") == (
        "exec.plan",
        "2026-11-27T09:00:00Z",
        {
            "account": "fake:main",
            "parent_id": "p-1",
            "attempt": 1,
            "symbol": "BTCUSDT",
            "side": "BUY",
            "qty": "0.03",
            "algo": "even-slices",
            "window_start": "2026-11-27T09:00:00Z",
            "window_end": "2026-11-27T09:30:00Z",
            "window_interval_s": 300,
            "slice_count": 3,
            "profile": "default",
        },
    )


@pytest.mark.parametrize(
    ("kind", "fields", "expected"),
    [
        ("run_started", {"dry_run": False, "profile": "p"}, {"dry_run": False, "profile": "p"}),
        (
            "slice_sent",
            {
                "index": 0,
                "client_order_id": "p-1-0",
                "qty": "0.01",
                "price": None,
                "reference_price": "31000",
                "order_status": "NEW",
                "duplicate": False,
            },
            {
                "index": 0,
                "client_order_id": "p-1-0",
                "qty": "0.01",
                "price": None,
                "reference_price": "31000",
                "order_status": "NEW",
                "duplicate": False,
            },
        ),
        (
            "slice_duplicate",
            {"index": 1, "client_order_id": "p-1-1", "duplicate": True},
            {"index": 1, "client_order_id": "p-1-1", "duplicate": True},
        ),
        (
            "slice_skipped",
            {
                "index": 2,
                "client_order_id": "p-1-2",
                "qty": "0.01",
                "code": "CONSTRAINT_VIOLATION",
                "field": "qty",
                "message": POISON["message"],
            },
            {
                "index": 2,
                "client_order_id": "p-1-2",
                "qty": "0.01",
                "code": "CONSTRAINT_VIOLATION",
                "field": "qty",
            },
        ),
        (
            "slice_failed",
            {
                "index": 2,
                "client_order_id": "p-1-2",
                "code": "ORDER_REJECTED",
                "message": POISON["message"],
                "details": {"venue_code": "-1", "password": CANARY},
            },
            {"index": 2, "client_order_id": "p-1-2", "code": "ORDER_REJECTED"},
        ),
        (
            "cancel_sent",
            {"client_order_id": "p-1-0", "before_slice": 1},
            {"client_order_id": "p-1-0", "before_slice": 1},
        ),
        (
            "run_done",
            {"filled_qty": "0.03", "unfilled_qty": "0"},
            {"filled_qty": "0.03", "unfilled_qty": "0"},
        ),
        (
            "run_expired",
            {"filled_qty": "0.02", "unfilled_qty": "0.01"},
            {"filled_qty": "0.02", "unfilled_qty": "0.01"},
        ),
        (
            "run_stopped",
            {
                "code": "HALTED",
                "message": POISON["message"],
                "reason": POISON["reason"],
                "halted": True,
            },
            {"code": "HALTED", "halted": True},
        ),
    ],
)
def test_execution_journal_rows(
    kind: str, fields: dict[str, Any], expected: dict[str, Any]
) -> None:
    change = execution_change(_journal_row(kind, **fields), "fake:main")
    assert change == (
        f"exec.{kind}",
        "2026-11-27T09:00:00Z",
        {"account": "fake:main", "parent_id": "p-1", "attempt": 1, **expected},
    )


@pytest.mark.parametrize(
    "row",
    [
        {"row": "plan"},
        {"at": "2026-11-27T09:00:00Z"},
        {"at": "2026-11-27T09:00:00Z", "row": "run_paused"},
    ],
)
def test_execution_row_without_time_or_known_kind_gives_none(row: dict[str, Any]) -> None:
    assert execution_change(row, "fake:main") is None


# ----------------------------------------------------------------------------- accounts


def _document(**overrides: Any) -> AccountDocument:
    values: dict[str, Any] = {
        "connector": "fake",
        "account": "main",
        "environment": Environment.SANDBOX,
        "created_at": T0 - timedelta(days=1),
        "updated_at": T0,
        "fields": {"api_key": "public-key-1234", "password": CANARY},
        "session": {"token": CANARY, "expires_at": "2026-11-28T09:00:00Z"},
        "authenticated_at": T0,
        "live_enabled": True,
        "max_order_value": Decimal("1000"),
        "max_orders_per_day": 20,
        "max_notional_per_day": Decimal("5000.5"),
    }
    values.update(overrides)
    return AccountDocument(**values)


def _view(document: AccountDocument, halted: bool = False) -> dict[str, Any]:
    return {**document.redacted(), "halted": halted}


def test_account_view_of_a_redacted_document() -> None:
    assert account_view(_view(_document())) == {
        "account": "fake:main",
        "connector": "fake",
        "environment": "SANDBOX",
        "live_enabled": True,
        "halted": False,
        "authenticated_at": "2026-11-27T09:00:00Z",
        "max_order_value": "1000",
        "max_orders_per_day": 20,
        "max_notional_per_day": "5000.5",
        "updated_at": "2026-11-27T09:00:00Z",
        "session_present": True,
        "session_expires_at": "2026-11-28T09:00:00Z",
        "auth_pending": False,
    }


def test_account_view_pending_step_is_only_a_flag() -> None:
    pending = PendingStep(step_id="otp-secret-step", started_at=T0)
    data = account_view(_view(_document(pending=pending, session={})))
    assert data["auth_pending"] is True
    assert data["session_present"] is False
    assert data["session_expires_at"] is None
    assert "otp-secret-step" not in json.dumps(data)


def test_account_changes_new_changed_halted_resumed_and_removed() -> None:
    main = _document()
    alt = _document(account="alt")
    later = T0 + timedelta(minutes=1)
    previous = {"fake:main": _view(main), "fake:alt": _view(alt)}
    current = {
        "fake:main": _view(main, halted=True),
        "fake:new": _view(_document(account="new", updated_at=later)),
    }
    changes = account_changes(previous, current)
    assert [(kind, at, data["account"]) for kind, at, data in changes] == [
        ("account.removed", "2026-11-27T09:00:00Z", "fake:alt"),
        ("account.halted", "2026-11-27T09:00:00Z", "fake:main"),
        ("account.changed", "2026-11-27T09:01:00Z", "fake:new"),
    ]
    resumed = account_changes(current, {"fake:main": _view(main)})
    assert [kind for kind, _, _ in resumed] == ["account.resumed", "account.removed"]


def test_account_halted_carries_the_halt_time_and_no_extra_change() -> None:
    """A halt stamps ``updated_at``: ``account.halted`` is at the halt time, and the stamp is no
    ``account.changed`` of its own; another change in the same poll still is."""
    halt_time = T0 + timedelta(minutes=7)
    before = {"fake:main": _view(_document())}
    after = {"fake:main": _view(_document(updated_at=halt_time), halted=True)}
    changes = account_changes(before, after)
    assert [(kind, at) for kind, at, _ in changes] == [("account.halted", "2026-11-27T09:07:00Z")]
    assert changes[0][2]["updated_at"] == "2026-11-27T09:07:00Z"

    capped = {"fake:main": _view(_document(updated_at=halt_time, max_orders_per_day=5), True)}
    assert [kind for kind, _, _ in account_changes(before, capped)] == [
        "account.halted",
        "account.changed",
    ]
    # Without a halt, a new updated_at alone is still a change.
    touched = {"fake:main": _view(_document(updated_at=halt_time))}
    assert [kind for kind, _, _ in account_changes(before, touched)] == ["account.changed"]


def test_halt_stamps_the_document_with_its_time(tmp_path: Path) -> None:
    """``ConnectorService.halt`` saves the halt time as ``updated_at``; the view the export reads
    then gives ``account.halted`` at that time. A second halt stamps nothing."""
    from vector_trading.connectors.fake import FakeConnector
    from vector_trading.connectors.service import AccountRef, ConnectorService

    clock = [T0]
    service = ConnectorService(tmp_path, clock=lambda: clock[0], connectors={"fake": FakeConnector})
    service.add_account(
        "fake:main", environment="sandbox", fields={"api_key": "k", "api_secret": CANARY}
    )

    def views() -> dict[str, dict[str, Any]]:
        out = {}
        for document in service.store.list():
            ref = AccountRef(document.connector, document.account)
            out[document.key] = {
                **document.redacted(),
                "halted": service.halt_path(ref).exists(),
            }
        return out

    before = views()
    clock[0] = T0 + timedelta(hours=2, seconds=3)
    service.halt("fake:main", reason=f"ops {CANARY}")
    after = views()
    changes = account_changes(before, after)
    assert [(kind, at) for kind, at, _ in changes] == [("account.halted", "2026-11-27T11:00:03Z")]
    assert CANARY not in json.dumps(changes)
    stored = service.store.load("fake", "main")
    assert stored is not None
    assert stored.updated_at == clock[0]
    assert stored.fields == {"api_key": "k", "api_secret": CANARY}

    clock[0] = T0 + timedelta(hours=3)
    service.halt("fake:main", reason="again")
    again = service.store.load("fake", "main")
    assert again is not None
    assert again.updated_at == T0 + timedelta(hours=2, seconds=3)
    assert account_changes(after, views()) == []


def test_account_changes_ignore_differences_outside_the_table() -> None:
    before = _view(_document())
    after = _view(_document(fields={"api_key": "rotated", "password": "other"}))
    assert account_changes({"fake:main": before}, {"fake:main": after}) == []
    capped = _view(_document(max_orders_per_day=5, updated_at=T0 + timedelta(seconds=5)))
    changes = account_changes({"fake:main": before}, {"fake:main": capped})
    assert [(kind, data["max_orders_per_day"]) for kind, _, data in changes] == [
        ("account.changed", 5)
    ]


def test_account_snapshot_walks_sorted_keys() -> None:
    current = {
        "fake:main": _view(_document()),
        "fake:alt": _view(_document(account="alt"), halted=True),
    }
    snapshot = account_snapshot(current)
    assert [(kind, data["account"], data["halted"]) for kind, _, data in snapshot] == [
        ("account.snapshot", "fake:alt", True),
        ("account.snapshot", "fake:main", False),
    ]


def test_account_view_without_updated_at_gives_no_change() -> None:
    view = _view(_document())
    del view["updated_at"]
    assert account_snapshot({"fake:main": view}) == []


# -------------------------------------------------------------------------------- paper


@pytest.fixture
def paper_db() -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(paper.SCHEMA)
        poison = json.dumps(POISON)
        conn.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "s-1",
                "2026-11-27T09:00:00Z",
                "momo",
                poison,
                "default",
                "binance",
                "1h",
                poison,
                poison,
                1000.0,
                5,
            ),
        )
        conn.execute(
            "INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "f-1",
                "c-1",
                "2026-11-27T10:00:00Z",
                "BTCUSDT",
                "BUY",
                0.01,
                31000.5,
                0.31,
                0.0,
                POISON["reason"],
            ),
        )
        conn.execute(
            "INSERT INTO equity VALUES (?,?,?,?,?,?)",
            ("2026-11-27T10:00:00Z", 9690.0, 310.0, 10000.0, 0.0, 1),
        )
        conn.execute(
            "INSERT INTO events (at, code, details) VALUES (?,?,?)",
            ("2026-11-27T10:00:01Z", "ALPHA_ERROR", poison),
        )
        conn.execute(
            "INSERT INTO control VALUES (1, 'paused', 1, 0, '2026-11-27T10:00:02Z', 'cli')"
        )
        conn.execute("INSERT INTO account VALUES (1, ?)", (poison,))
        yield conn


def _paper_row(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    row = conn.execute(f"SELECT * FROM {table}").fetchone()  # noqa: S608 - fixed names
    return dict(row)


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (
            "sessions",
            (
                "paper.session",
                "2026-11-27T09:00:00Z",
                {
                    "id": "s-1",
                    "started_at": "2026-11-27T09:00:00Z",
                    "alpha": "momo",
                    "profile": "default",
                    "feed": "binance",
                    "interval": "1h",
                },
            ),
        ),
        (
            "fills",
            (
                "paper.fill",
                "2026-11-27T10:00:00Z",
                {
                    "fill_id": "f-1",
                    "client_id": "c-1",
                    "datetime": "2026-11-27T10:00:00Z",
                    "symbol": "BTCUSDT",
                    "side": "BUY",
                    "qty": 0.01,
                    "price": 31000.5,
                    "fee": 0.31,
                    "pnl": 0.0,
                },
            ),
        ),
        (
            "equity",
            (
                "paper.equity",
                "2026-11-27T10:00:00Z",
                {
                    "datetime": "2026-11-27T10:00:00Z",
                    "cash": 9690.0,
                    "positions_value": 310.0,
                    "equity": 10000.0,
                    "drawdown": 0.0,
                },
            ),
        ),
        (
            "events",
            (
                "paper.event",
                "2026-11-27T10:00:01Z",
                {"id": 1, "at": "2026-11-27T10:00:01Z", "code": "ALPHA_ERROR"},
            ),
        ),
        (
            "control",
            (
                "paper.control",
                "2026-11-27T10:00:02Z",
                {
                    "state": "paused",
                    "flatten_on_stop": 1,
                    "clear_breaker": 0,
                    "updated_at": "2026-11-27T10:00:02Z",
                    "updated_by": "cli",
                },
            ),
        ),
    ],
)
def test_paper_rows(
    paper_db: sqlite3.Connection, table: str, expected: tuple[str, str, dict[str, Any]]
) -> None:
    assert paper_change(table, _paper_row(paper_db, table)) == expected


def test_paper_tables_outside_the_table_give_none(paper_db: sqlite3.Connection) -> None:
    assert paper_change("account", _paper_row(paper_db, "account")) is None
    assert paper_change("bars", {"datetime": "2026-11-27T10:00:00Z"}) is None
    assert paper_change("fills", {"fill_id": "f-2"}) is None


def test_paper_non_finite_float_is_dropped() -> None:
    change = paper_change("equity", {"datetime": "2026-11-27T10:00:00Z", "drawdown": float("nan")})
    assert change == ("paper.equity", "2026-11-27T10:00:00Z", {"datetime": "2026-11-27T10:00:00Z"})


# --------------------------------------------------------------------------------- runs


def _runs(path: Path) -> dict[str, dict[str, Any]]:
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return {row["id"]: dict(row) for row in conn.execute("SELECT * FROM runs")}


def test_run_changes_created_state_and_deleted(tmp_path: Path) -> None:
    path = tmp_path / "vt.sqlite"
    store = Store(path)
    store.create_run(
        "r-1",
        "backtest",
        {"alpha": "momo", "password": CANARY},
        alpha="momo",
        source_hash="h" * 64,
        dataset="btc-1h",
        dataset_fingerprint="f" * 16,
        profile="default",
    )
    first = _runs(path)
    created = first["r-1"]["created"]
    assert run_changes({}, first) == [
        (
            "run.created",
            created,
            {
                "id": "r-1",
                "kind": "backtest",
                "alpha": "momo",
                "dataset": "btc-1h",
                "profile": "default",
                "state": "running",
                "created": created,
                "duration_ms": None,
            },
        )
    ]
    assert run_changes(first, first) == []
    store.finish_run("r-1", "failed", 1250, metrics={"sharpe": 1.0}, error=POISON["message"])
    second = _runs(path)
    ((kind, _, data),) = run_changes(first, second)
    assert (kind, data["state"], data["duration_ms"]) == ("run.state", "failed", 1250)
    assert store.delete_run("r-1")
    assert run_changes(second, _runs(path)) == [("run.deleted", created, run_view(second["r-1"]))]


# ------------------------------------------------------------------------------- poison


def _poisoned(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, **POISON, "credential": CANARY}


def _all_changes(tmp_path: Path, paper_db: sqlite3.Connection) -> list[tuple[str, Any]]:
    """One change of every row type, each built from a row that also holds the poison keys."""
    risk = {**RISK, "cap": CANARY, "checks": [{"name": "halt", "ok": False, "detail": CANARY}]}
    (order,) = _audit_rows(
        tmp_path,
        request=_request(note=POISON["note"]),
        risk=risk,
        result={"status": "NEW", "warnings": [CANARY], "raw": {"password": CANARY}},
    )
    order["request"] = _poisoned(order["request"])
    order["result"] = _poisoned(order["result"])
    (failed,) = _audit_rows(
        tmp_path / "err", error=OrderRejected(CANARY, details={"password": CANARY})
    )
    failed["error"] = _poisoned(failed["error"])
    plan = plan_document(parent=PARENT, slices=SLICES, attempt=1, at=T0, profile="default")
    plan["window"] = _poisoned(plan["window"])
    clean = _view(_document(pending=PendingStep(CANARY, T0)))
    view = {**_poisoned(clean), "session": _poisoned(clean["session"])}
    changes: list[tuple[str, Any]] = [
        ("orders", order_change(_poisoned(order))),
        ("orders", order_change(_poisoned(failed))),
        ("executions", execution_change(_poisoned(plan), "fake:main")),
        ("executions", execution_change(_poisoned(_journal_row("slice_failed")), "fake:main")),
    ]
    changes += [("accounts", change) for change in account_snapshot({"fake:main": view})]
    changes += [
        ("accounts", change)
        for change in account_changes({}, {"fake:main": view})
        + account_changes({"fake:main": view}, {})
    ]
    for table in ("sessions", "fills", "equity", "events", "control"):
        changes.append(("paper", paper_change(table, _poisoned(_paper_row(paper_db, table)))))
    run = {
        "id": "r-1",
        "kind": "backtest",
        "state": "done",
        "created": "2026-11-27T09:00:00Z",
        "request_json": json.dumps(POISON),
        "error": CANARY,
    }
    changes += [("runs", change) for change in run_changes({}, {"r-1": _poisoned(run)})]
    return changes


def test_poison_rows_leak_nothing(tmp_path: Path, paper_db: sqlite3.Connection) -> None:
    changes = _all_changes(tmp_path, paper_db)
    topics = {topic for topic, _ in changes}
    assert topics == set(TOPICS)
    for topic, change in changes:
        assert change is not None, topic
        kind, _, data = change
        assert kind in TOPICS[topic].kinds
        assert set(data) <= set(TOPICS[topic].fields), (
            topic,
            set(data) - set(TOPICS[topic].fields),
        )
        event = event_from_change("a1b2c3-1", topic, change)
        assert event is not None
        text = event.to_json()
        assert CANARY not in text
        assert "poison" not in text
        for value in data.values():
            assert value is None or isinstance(value, str | int | float | list)


def test_projections_never_share_a_mapping_with_the_row(tmp_path: Path) -> None:
    (row,) = _audit_rows(tmp_path, result={"status": "NEW"})
    change = order_change(row)
    assert change is not None
    _, _, data = change
    data["status"] = "changed"
    data["symbol"] = "changed"
    assert row["result"]["status"] == "NEW"
    assert row["request"]["symbol"] == "BTCUSDT"
    view = _view(_document())
    data = account_view(view)
    assert data is not view
    assert all(value is not view["session"] for value in data.values())


def test_event_from_change_keeps_only_the_topic_fields() -> None:
    change = (
        "order.submit",
        "2026-11-27T09:00:00Z",
        {
            "symbol": "X",
            "note": CANARY,
            "risk_failed": ["halt", 3, {"a": CANARY}],
            "qty": Decimal("1"),
        },
    )
    event = event_from_change("b-1", "orders", change)
    assert event is not None
    assert event.data == {"symbol": "X", "risk_failed": ["halt"]}
    assert event_from_change("b-1", "orders", ("run.created", "t", {})) is None
    assert event_from_change("b-1", "chat", ("order.submit", "t", {})) is None
