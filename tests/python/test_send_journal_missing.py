"""A send journal is started only on an account whose order audit shows no send (Spec 33 5.6).

A missing or empty journal next to an audit with ``sent: true`` rows is
``CONNECTOR_SEND_JOURNAL_MISSING``: nothing is created, reserved or sent. A fresh account, and an
audit with only ``sent: false`` rows, start the journal as before. Fake connectors, temp homes.
"""

from __future__ import annotations

import asyncio
import functools
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors.account_files import account_file
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorConfigError, ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.send_journal import (
    SendJournal,
    SendJournalMissing,
    reservations,
)
from vector_trading.connectors.service import ConnectorService

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-not-a-real-one"}
CODE = "CONNECTOR_SEND_JOURNAL_MISSING"


def order(client_order_id: str, qty: str = "0.01") -> dict[str, str]:
    return {
        "client_order_id": client_order_id,
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "MARKET",
        "qty": qty,
    }


def journal_path(home: Path, account: str = "main") -> Path:
    return account_file(home, "fake", account, ".sends.jsonl")


def audit_path(home: Path, account: str = "main") -> Path:
    return account_file(home, "fake", account, ".orders.jsonl")


def write_audit(path: Path, *rows: tuple[str, bool]) -> None:
    """One ``submit`` row per ``(client_order_id, sent)``, as the service writes them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for order_id, sent in rows:
            row = {
                "at": "2026-11-23T09:00:00.000Z",
                "action": "submit",
                "client_order_id": order_id,
                "dry_run": False,
                "request": order(order_id),
                "risk": {"order_value": "310.0005"},
                "sent": sent,
            }
            handle.write(json.dumps(row) + "\n")


def reserve(journal: SendJournal, order_id: str) -> None:
    journal.reserve(order_id, T0, Decimal("310.0005"), order(order_id))


# ---------------------------------------------------------------------- the journal alone


def test_a_missing_journal_with_sent_audit_rows_is_refused_and_not_created(
    tmp_path: Path,
) -> None:
    write_audit(audit_path(tmp_path), ("old-1", True), ("old-1", True), ("old-2", False))
    journal = SendJournal(journal_path(tmp_path))
    with pytest.raises(SendJournalMissing) as caught:
        reserve(journal, "new-1")
    error = caught.value
    assert isinstance(error, ConnectorConfigError)
    assert error.code == CODE
    assert error.exit_code == 1
    assert error.field == "send_journal"
    assert error.details == {
        "field": "send_journal",
        "journal": "fake-main.sends.jsonl",
        "audit": "fake-main.orders.jsonl",
        "state": "missing",
        "sent_rows": 2,
    }
    message = str(error)
    assert "fake-main.sends.jsonl is missing" in message
    assert "nothing was sent" in message
    assert "restore the journal" in message
    assert "open_orders and fills_since" in message
    assert "delete" not in message.lower()
    assert not journal.path.exists()


def test_an_empty_journal_with_a_sent_audit_row_is_refused_and_stays_empty(
    tmp_path: Path,
) -> None:
    write_audit(audit_path(tmp_path), ("old-1", True))
    journal = SendJournal(journal_path(tmp_path))
    journal.path.write_bytes(b"")
    with pytest.raises(SendJournalMissing) as caught:
        reserve(journal, "new-1")
    assert caught.value.details["state"] == "empty"
    assert caught.value.details["sent_rows"] == 1
    assert journal.path.read_bytes() == b""


def test_a_missing_journal_with_only_unsent_audit_rows_is_created(tmp_path: Path) -> None:
    write_audit(audit_path(tmp_path), ("old-1", False), ("old-2", False))
    journal = SendJournal(journal_path(tmp_path))
    reserve(journal, "new-1")
    assert list(journal.read()) == ["new-1"]


def test_a_fresh_account_without_an_audit_starts_its_journal(tmp_path: Path) -> None:
    journal = SendJournal(journal_path(tmp_path / "connectors"))
    reserve(journal, "new-1")
    reserve(journal, "new-2")
    assert list(journal.read()) == ["new-1", "new-2"]
    assert (journal.path.stat().st_mode & 0o777) == 0o600


def test_an_empty_audit_and_an_empty_journal_start_the_journal(tmp_path: Path) -> None:
    audit_path(tmp_path).write_bytes(b"")
    journal = SendJournal(journal_path(tmp_path))
    journal.path.write_bytes(b"")
    reserve(journal, "new-1")
    assert list(journal.read()) == ["new-1"]


def test_a_journal_with_lines_appends_and_the_audit_ids_stay_held(tmp_path: Path) -> None:
    journal = SendJournal(journal_path(tmp_path))
    reserve(journal, "first")
    write_audit(audit_path(tmp_path), ("old-1", True))
    reserve(journal, "second")
    assert list(journal.read()) == ["first", "second"]
    rows = [json.loads(line) for line in audit_path(tmp_path).read_text().splitlines()]
    held = reservations(journal.read(), rows)
    assert set(held) == {"first", "second", "old-1"}
    assert held["old-1"].order_value == Decimal("310.0005")


def test_another_accounts_sent_rows_do_not_block_this_account(tmp_path: Path) -> None:
    write_audit(audit_path(tmp_path, "other"), ("old-1", True))
    journal = SendJournal(journal_path(tmp_path))
    reserve(journal, "new-1")
    assert list(journal.read()) == ["new-1"]
    other = SendJournal(journal_path(tmp_path, "other"))
    with pytest.raises(SendJournalMissing):
        reserve(other, "new-1")
    assert not other.path.exists()


def test_a_journal_link_to_nowhere_counts_as_missing(tmp_path: Path) -> None:
    write_audit(audit_path(tmp_path), ("old-1", True))
    journal = SendJournal(journal_path(tmp_path))
    target = tmp_path / "gone.jsonl"
    journal.path.symlink_to(target)
    with pytest.raises(SendJournalMissing) as caught:
        reserve(journal, "new-1")
    assert caught.value.details["state"] == "missing"
    assert not target.exists()


def test_an_unreadable_audit_with_a_missing_journal_refuses(tmp_path: Path) -> None:
    audit_path(tmp_path).mkdir(parents=True)
    journal = SendJournal(journal_path(tmp_path))
    with pytest.raises(ConnectorConfigError) as caught:
        reserve(journal, "new-1")
    assert caught.value.field == "order_audit"
    assert not journal.path.exists()


def test_a_damaged_journal_keeps_its_own_refusal(tmp_path: Path) -> None:
    write_audit(audit_path(tmp_path), ("old-1", True))
    journal = SendJournal(journal_path(tmp_path))
    journal.path.write_bytes(b'{"v":1')
    with pytest.raises(ConnectorConfigError) as caught:
        journal.read()
    assert caught.value.code == "CONNECTOR_CONFIG"
    with pytest.raises(ConnectorConfigError) as appended:
        reserve(journal, "new-1")
    assert appended.value.code == "CONNECTOR_CONFIG"
    assert "partial line" in str(appended.value)
    assert journal.path.read_bytes() == b'{"v":1'


def test_the_audit_path_can_be_given(tmp_path: Path) -> None:
    audit = tmp_path / "elsewhere.orders.jsonl"
    write_audit(audit, ("old-1", True))
    journal = SendJournal(journal_path(tmp_path), audit=audit)
    assert journal.audit == audit
    with pytest.raises(SendJournalMissing) as caught:
        reserve(journal, "new-1")
    assert caught.value.details["audit"] == "elsewhere.orders.jsonl"


# ---------------------------------------------------------------------- through the service


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


def make(home: Path, store: MemoryStore) -> ConnectorService:
    return ConnectorService(
        home,
        store=store,
        clock=Clock(),
        monotonic=lambda: 0.0,
        connectors={"fake": FakeConnector},
    )


async def ready(home: Path, store: MemoryStore) -> ConnectorService:
    svc = make(home, store)
    svc.add_account(
        "fake:main",
        environment="sandbox",
        fields=CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    await svc.auth("fake:main")
    return svc


def writes(svc: ConnectorService) -> int:
    count: int = svc._open["fake:main"].transport.writes
    return count


@sync
async def test_a_submit_after_the_journal_is_lost_is_refused_and_reaches_no_venue(
    tmp_path: Path,
) -> None:
    svc = await ready(tmp_path, MemoryStore())
    first = await svc.submit("fake:main", order("c1"), dry_run=False)
    assert first["ack"]["duplicate"] is False
    assert writes(svc) == 1
    path = svc.send_journal("fake:main").path
    path.unlink()

    with pytest.raises(SendJournalMissing) as caught:
        await svc.submit("fake:main", order("c2"), dry_run=False)
    assert caught.value.code == CODE
    assert caught.value.details["sent_rows"] == 1
    assert caught.value.details["state"] == "missing"
    assert caught.value.details["guard"] == "send_journal"
    assert writes(svc) == 1
    assert not path.exists()
    row = svc.audit("fake:main").read()[-1]
    assert row["client_order_id"] == "c2"
    assert row["sent"] is False
    assert row["error"]["code"] == CODE

    repeat = await svc.submit("fake:main", order("c1"), dry_run=False)
    assert repeat["ack"]["duplicate"] is True
    assert writes(svc) == 1
    assert not path.exists()

    path.write_bytes(b"")
    with pytest.raises(SendJournalMissing) as emptied:
        await svc.submit("fake:main", order("c3"), dry_run=False)
    assert emptied.value.details["state"] == "empty"
    assert writes(svc) == 1
    assert path.read_bytes() == b""

    hand = {"v": 1, "client_order_id": "c1", "at": "2026-11-24T09:00:00.000Z"}
    path.write_text(json.dumps({**hand, "order_value": "310.0005", "request": None}) + "\n")
    restored = await svc.submit("fake:main", order("c3"), dry_run=False)
    assert restored["ack"]["duplicate"] is False
    assert writes(svc) == 2
    assert list(svc.send_journal("fake:main").read()) == ["c1", "c3"]


@sync
async def test_a_dry_run_or_a_refused_submit_creates_no_journal(tmp_path: Path) -> None:
    svc = await ready(tmp_path, MemoryStore())
    plan = await svc.submit("fake:main", order("c1"))
    assert plan["would_submit"] is True
    assert not svc.send_journal("fake:main").path.exists()
    with pytest.raises(ConnectorError):
        await svc.submit("fake:main", order("c2", qty="0.0001"), dry_run=False)
    assert not svc.send_journal("fake:main").path.exists()
    result = await svc.submit("fake:main", order("c3"), dry_run=False)
    assert result["ack"]["duplicate"] is False
    assert list(svc.send_journal("fake:main").read()) == ["c3"]


@sync
async def test_a_many_decimals_order_is_sent_and_journaled_exactly(tmp_path: Path) -> None:
    svc = await ready(tmp_path, MemoryStore())
    limit = {
        "client_order_id": "dec-1",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "0.017000000",
        "limit_price": "30123.45",
        "tif": "GTC",
    }
    result = await svc.submit("fake:main", limit, dry_run=False)
    assert result["ack"]["duplicate"] is False
    assert result["risk"]["order_value"] == "512.09865000000"
    sent = svc._open["fake:main"]._content["dec-1"]
    assert sent.qty == Decimal("0.017000000")
    assert str(sent.qty) == "0.017000000"
    assert sent.limit_price == Decimal("30123.45")
    line = svc.send_journal("fake:main").read()["dec-1"]
    assert line.order_value == Decimal("512.09865000000")
    assert line.request is not None
    assert line.request["qty"] == "0.017000000"
    assert line.request["limit_price"] == "30123.45"


@sync
async def test_two_services_on_a_lost_journal_both_refuse(tmp_path: Path) -> None:
    store = MemoryStore()
    svc = await ready(tmp_path, store)
    await svc.submit("fake:main", order("c1"), dry_run=False)
    svc.send_journal("fake:main").path.unlink()
    other = make(tmp_path, store)
    await other.auth("fake:main")
    outcomes = await asyncio.gather(
        svc.submit("fake:main", order("a1"), dry_run=False),
        other.submit("fake:main", order("b1"), dry_run=False),
        return_exceptions=True,
    )
    assert [getattr(item, "code", None) for item in outcomes] == [CODE, CODE]
    assert writes(svc) == 1
    assert writes(other) == 0
    assert not svc.send_journal("fake:main").path.exists()


@sync
async def test_two_services_on_a_fresh_account_share_one_journal(tmp_path: Path) -> None:
    store = MemoryStore()
    svc = await ready(tmp_path, store)
    other = make(tmp_path, store)
    await other.auth("fake:main")
    outcomes = await asyncio.gather(
        svc.submit("fake:main", order("a1"), dry_run=False),
        other.submit("fake:main", order("b1"), dry_run=False),
    )
    assert [item["ack"]["duplicate"] for item in outcomes] == [False, False]
    assert sorted(svc.send_journal("fake:main").read()) == ["a1", "b1"]
    assert writes(svc) + writes(other) == 2
