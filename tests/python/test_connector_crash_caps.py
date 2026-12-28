"""An order the venue booked counts in the daily caps when its sender dies before the audit row.

Each sender is its own spawned process with its own DNSE mock behind ``httpx.MockTransport`` and
obviously fake credentials (the venue kit of ``test_connector_one_send``). The process kills
itself with ``SIGKILL`` once the venue has the order: ``during_send`` before the venue answers,
``after_ack`` once the connector has the answer. Either way no audit row is written. The tests
count the order requests in the shared ``venue.log``, never the audit.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import signal
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_connector_one_send import (
    LIMITS,
    ORDER,
    PROCESS_TIMEOUT,
    T0,
    TARGET,
    ready,
    received,
    run_processes,
    service,
    sign_in,
)

from vector_trading.connectors import trail
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.service import OrderAudit

AFTER_BOOKING = ("during_send", "after_ack")
#: One order is 100 x 1 000 000 VND: the notional cap holds one of them and a cheaper one.
NOTIONAL = {
    "max_order_value": "100000000",
    "max_notional_per_day": "190000000",
    "caps_currency": "VND",
}
BEFORE_MIDNIGHT = datetime(2026, 3, 24, 23, 59, 59, 999000, tzinfo=UTC)


def _sender(home: str, book: str, order: dict[str, str], kill_at: str | None, now: str) -> None:
    """Sign in and submit ``order`` at the service time ``now``; dies at ``kill_at``."""
    at = datetime.fromisoformat(now)

    async def run() -> None:
        async with service(Path(home), Path(book), kill_at, clock=lambda: at) as svc:
            await sign_in(svc)
            await svc.submit(TARGET, order, dry_run=False)

    asyncio.run(run())


def crash_after_booking(
    home: Path, book: Path, kill_at: str, order: dict[str, str] = ORDER, at: datetime = T0
) -> None:
    """One sender process that dies by ``SIGKILL`` once the venue holds ``order``."""
    before = len(received(book))
    context = multiprocessing.get_context("spawn")
    process = context.Process(
        target=_sender, args=(str(home), str(book), order, kill_at, at.isoformat())
    )
    process.start()
    process.join(PROCESS_TIMEOUT)
    assert process.exitcode == -signal.SIGKILL
    assert len(received(book)) == before + 1


def submit_at(home: Path, book: Path, order: dict[str, str], at: datetime = T0) -> str:
    """A restarted instance submits once at ``at``: ``sent``, ``duplicate`` or the error code."""

    async def run() -> str:
        async with service(home, book, clock=lambda: at) as svc:
            await sign_in(svc)
            try:
                result = await svc.submit(TARGET, order, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "duplicate" if result["ack"]["duplicate"] else "sent"

    return asyncio.run(run())


def audit_rows(home: Path) -> list[dict[str, Any]]:
    return OrderAudit(trail.orders_path(home / "connectors", "dnse-sandbox", "main")).read()


def order(order_id: str) -> dict[str, str]:
    return {**ORDER, "client_order_id": order_id}


def setup(tmp_path: Path, **limits: Any) -> tuple[Path, Path]:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book, **limits))
    return home, book


@pytest.mark.parametrize("kill_at", AFTER_BOOKING)
def test_a_booked_order_without_an_audit_row_fills_max_orders_per_day(
    tmp_path: Path, kill_at: str
) -> None:
    home, book = setup(tmp_path, **LIMITS)
    crash_after_booking(home, book, kill_at)
    assert not [row for row in audit_rows(home) if row.get("sent")]
    assert submit_at(home, book, order("c2")) == "ORDER_CONSTRAINT"
    assert len(received(book)) == 1


@pytest.mark.parametrize("kill_at", AFTER_BOOKING)
def test_a_booked_order_without_an_audit_row_counts_its_value_in_max_notional_per_day(
    tmp_path: Path, kill_at: str
) -> None:
    home, book = setup(tmp_path, **NOTIONAL)
    crash_after_booking(home, book, kill_at)
    assert submit_at(home, book, order("c2")) == "ORDER_CONSTRAINT"
    cheaper = {**order("c3"), "limit_price": "800000"}
    assert submit_at(home, book, cheaper) == "sent"
    assert [item["limit_price"] for item in received(book)] == ["1000000", "800000"]


@pytest.mark.parametrize("kill_at", AFTER_BOOKING)
def test_retries_of_the_crashed_id_after_restarts_are_never_sent_and_count_once(
    tmp_path: Path, kill_at: str
) -> None:
    home, book = setup(
        tmp_path, max_order_value="100000000", max_orders_per_day=2, caps_currency="VND"
    )
    crash_after_booking(home, book, kill_at)
    for _ in range(3):
        assert submit_at(home, book, ORDER) == "ORDER_UNKNOWN"
    assert len(received(book)) == 1
    assert submit_at(home, book, order("c2")) == "sent"
    assert submit_at(home, book, order("c3")) == "ORDER_CONSTRAINT"
    assert len(received(book)) == 2


def test_processes_started_together_after_a_crash_send_only_what_the_caps_leave(
    tmp_path: Path,
) -> None:
    home, book = setup(
        tmp_path, max_order_value="100000000", max_orders_per_day=3, caps_currency="VND"
    )
    crash_after_booking(home, book, "after_ack")
    outcomes = run_processes(home, book, [order("c2"), order("c3"), order("c4"), ORDER])
    assert sorted(outcomes) == ["ORDER_CONSTRAINT", "ORDER_UNKNOWN", "sent", "sent"]
    assert len(received(book)) == 3


def test_a_crash_just_before_midnight_counts_on_its_own_day_and_is_never_resent(
    tmp_path: Path,
) -> None:
    home, book = setup(tmp_path, **LIMITS)
    crash_after_booking(home, book, "after_ack", at=BEFORE_MIDNIGHT)
    assert submit_at(home, book, order("c2"), BEFORE_MIDNIGHT) == "ORDER_CONSTRAINT"
    next_day = BEFORE_MIDNIGHT + timedelta(milliseconds=2)
    assert submit_at(home, book, ORDER, next_day) == "ORDER_UNKNOWN"
    assert submit_at(home, book, order("c2"), next_day) == "sent"
    assert submit_at(home, book, order("c3"), next_day) == "ORDER_CONSTRAINT"
    assert len(received(book)) == 2


def test_a_journal_cut_off_after_a_crash_fails_closed(tmp_path: Path) -> None:
    home, book = setup(tmp_path, **LIMITS)
    crash_after_booking(home, book, "after_ack")
    journal = next((home / "connectors").glob("*.sends.jsonl"))
    journal.write_bytes(journal.read_bytes()[:-5])
    for order_id in ("c1", "c2"):
        assert submit_at(home, book, order(order_id)) == "CONNECTOR_CONFIG"
    assert len(received(book)) == 1


def test_an_unreadable_journal_after_a_crash_fails_closed(tmp_path: Path) -> None:
    home, book = setup(tmp_path, **LIMITS)
    crash_after_booking(home, book, "after_ack")
    journal = next((home / "connectors").glob("*.sends.jsonl"))
    journal.rename(tmp_path / "kept")
    journal.mkdir()
    for order_id in ("c1", "c2"):
        assert submit_at(home, book, order(order_id)) == "CONNECTOR_CONFIG"
    assert len(received(book)) == 1
