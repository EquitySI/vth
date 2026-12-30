"""What the connector service says when a connector call ends with an unexpected exception, and
that every unknown-outcome message takes its reconcile step from one constant (Spec 33 section
5.6). The venue is the in-memory fake connector; nothing leaves the process."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import vector_trading
from vector_trading.connectors.base import check_constraints
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import (
    ConnectorError,
    ConstraintViolation,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Instrument, OrderAck, OrderRequest, OrderType, Side
from vector_trading.connectors.reconcile_text import RECONCILE_WITH
from vector_trading.connectors.service import ConnectorService

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-5678"}
BUY = {"client_order_id": "c1", "symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "qty": "0.01"}
DOCTOR = "Run 'vth connectors doctor' if it keeps failing."
RETRY = "Retry later; run 'vth connectors doctor' if it keeps failing."


class BrokenVenue(FakeConnector):
    """Every order write and the account read raise a library exception, not a ConnectorError."""

    submits = 0
    cancels = 0

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).submits += 1
        raise RuntimeError("socket closed mid-write")

    async def cancel(self, client_order_id: str) -> None:
        type(self).cancels += 1
        raise RuntimeError("socket closed mid-write")

    async def account(self) -> Any:
        raise RuntimeError("socket closed mid-read")


def service(home: Path, venue: type[FakeConnector] = BrokenVenue) -> ConnectorService:
    BrokenVenue.submits = 0
    BrokenVenue.cancels = 0
    return ConnectorService(
        home,
        store=MemoryStore(),
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={"fake": venue},
        order_proof=lambda connector_id, cls: None,
    )


def run(home: Path, call: Callable[[ConnectorService], Awaitable[Any]], **kw: Any) -> Any:
    """Add and sign in ``fake:main`` on a fresh service, then run ``call`` on one event loop."""

    async def body() -> Any:
        svc = service(home, **kw)
        svc.add_account(
            "fake:main",
            environment="sandbox",
            fields=CREDS,
            max_order_value="1000",
            caps_currency="USDT",
        )
        await svc.auth("fake:main")
        return await call(svc)

    return asyncio.run(body())


def raised(home: Path, call: Callable[[ConnectorService], Awaitable[Any]]) -> ConnectorError:
    async def catch(svc: ConnectorService) -> ConnectorError:
        with pytest.raises(ConnectorError) as caught:
            await call(svc)
        return caught.value

    error: ConnectorError = run(home, catch)
    return error


def test_the_reconcile_step_names_both_reads_and_a_new_id() -> None:
    assert RECONCILE_WITH == "with open_orders and fills_since before using a new id."


def test_a_submit_ending_with_an_unexpected_exception_says_to_reconcile(tmp_path: Path) -> None:
    error = raised(tmp_path, lambda svc: svc.submit("fake:main", BUY, dry_run=False))
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.exit_code == 5
    assert error.details == {"cause": "RuntimeError"}
    assert "retry_after" not in error.details
    assert error.__cause__ is None
    assert str(error) == (
        "the venue call failed (RuntimeError); the outcome is unknown. Reconcile at the venue "
        f"with open_orders and fills_since before using a new id. {DOCTOR}"
    )
    assert "socket closed" not in str(error)
    assert BrokenVenue.submits == 1


def test_a_cancel_ending_with_an_unexpected_exception_says_retry_later(tmp_path: Path) -> None:
    error = raised(tmp_path, lambda svc: svc.cancel("fake:main", "c1"))
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.details == {"cause": "RuntimeError"}
    assert str(error) == f"the venue call failed (RuntimeError). {RETRY}"
    assert BrokenVenue.cancels == 1


def test_a_read_ending_with_an_unexpected_exception_says_retry_later(tmp_path: Path) -> None:
    error = raised(tmp_path, lambda svc: svc.account_snapshot("fake:main"))
    assert type(error) is VenueUnavailable
    assert error.code == "VENUE_UNAVAILABLE"
    assert error.details == {"cause": "RuntimeError"}
    assert str(error) == f"the venue call failed (RuntimeError). {RETRY}"


def test_a_submit_the_venue_accepts_returns_its_ack(tmp_path: Path) -> None:
    result = run(
        tmp_path, lambda svc: svc.submit("fake:main", BUY, dry_run=False), venue=FakeConnector
    )
    assert result["ack"]["client_order_id"] == "c1"
    assert result["ack"]["duplicate"] is False
    assert result["ack"]["status"] == "FILLED"


def test_a_refusal_of_the_constraints_has_one_full_stop_after_its_problems() -> None:
    instrument = Instrument(
        symbol="BTCUSDT", base="BTC", quote="USDT", kind="spot", market="spot",
        tick_size=Decimal("0.01"), step_size=Decimal("0.001"), min_qty=Decimal("0.001"),
        max_qty=Decimal(100), min_notional=Decimal(10),
    )  # fmt: skip
    begins = "order c1 for BTCUSDT is rejected locally: "
    ends = " Fix the request or fetch the instrument constraints again."
    one = "qty 0.0105 is not a multiple of step_size 0.001"
    two = "limit_price 20000.005 is not a multiple of tick_size 0.01"
    order = OrderRequest("c1", "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("0.0105"))
    limit = replace(order, type=OrderType.LIMIT, limit_price=Decimal("20000.005"))
    for request, problems in ((order, one), (limit, f"{one}; {two}")):
        with pytest.raises(ConstraintViolation) as caught:
            check_constraints(instrument, request)
        assert str(caught.value) == f"{begins}{problems}.{ends}"
    # The problems themselves keep their own sentences.
    assert caught.value.problems[-1] == {"field": "limit_price", "message": f"{two}."}


def test_the_reconcile_step_is_written_once_in_the_package() -> None:
    root = Path(vector_trading.__file__).parent
    holders = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if "fills_since before using a new id" in path.read_text("utf-8")
    )
    assert holders == ["connectors/reconcile_text.py"]
    assert "RECONCILE_WITH" in (root / "connectors/service.py").read_text("utf-8")
