"""The send time of each order, as the core gives it to a connector that asks (Spec 33 section 5.3):
``SNT-R1`` and ``SNT-R2``, on the real ``ConnectorService`` with its real files.

The connector is a stand-in in memory: it acknowledges each order at the moment and under the number that
the case draws, and it keeps what it is told, call by call. Nothing is sent. Each expected answer is
worked out here from the drawn case, never by the code that is tested.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, NamedTuple

import pytest
from python.order_double import LIMIT_BUY, stored_account

from logic.caps_cases import MEMORY, RUN, NoNetwork
from logic.every import Drawn, drawn, every
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError, OrderRejected, VenueUnavailable
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    Environment,
    FillsPage,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
)
from vector_trading.connectors.service import ConnectorService

TARGET = "fake:main"
TEN = datetime(2026, 12, 28, 10, tzinfo=UTC)
#: One call that a connector got: its name and what it was told.
Call = tuple[str, dict[str, Any]]


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a power cut, so a file need not reach the disk."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda descriptor: None)
        yield


class Desk(FakeConnector):
    """A venue that keeps no client id. ``told`` is what the core told it, in every process."""

    told: ClassVar[list[Call]]
    #: The answer to the next order: its acknowledgement, or an error.
    answer: ClassVar[OrderAck | ConnectorError]

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        type(self).told.append(("orders", dict(orders)))

    async def submit(self, order: OrderRequest) -> OrderAck:
        answer = type(self).answer
        if isinstance(answer, ConnectorError):
            raise answer
        return answer

    async def cancel(self, client_order_id: str) -> None:
        return None

    async def open_orders(self) -> list[OrderState]:
        return []

    async def fills_since(self, cursor: str | None) -> FillsPage:
        return FillsPage((), cursor)


class TimedDesk(Desk):
    """The same venue, and it asks for the send times."""

    def remember_send_times(self, times: Mapping[str, datetime]) -> None:
        assert all(at.utcoffset() == timedelta(0) for at in times.values())
        type(self).told.append(("times", dict(times)))


class Home:
    """One signed-in account in a home of its own. Each ``process`` shares only its files."""

    def __init__(self, folder: Path, base: type[Desk] = TimedDesk) -> None:
        self.folder, self.now = folder, TEN
        self.desk = type("CaseDesk", (base,), {"told": []})
        self.store = MemoryStore()
        self.store.save(stored_account("fake", Environment.SANDBOX))

    def process(self) -> ConnectorService:
        service = ConnectorService(
            self.folder,
            store=self.store,
            clock=lambda: self.now,
            monotonic=lambda: 0.0,
            connectors={"fake": self.desk},
            demo_transport=NoNetwork(),
            order_proof=lambda connector_id, cls: None,
        )
        RUN(service.auth(TARGET))
        return service

    def told_by(self, service: ConnectorService, call: str) -> list[Call]:
        """What one read or one cancel tells the connector."""
        self.desk.told.clear()
        if call == "cancel":
            RUN(service.cancel(TARGET, "c-1"))
        else:
            RUN(service.fills(TARGET) if call == "fills" else service.open_orders(TARGET))
        return list(self.desk.told)


def as_sent(order: Mapping[str, Any]) -> OrderRequest:
    exact = {name: Decimal(order[name]) for name in ("qty", "limit_price")}
    return OrderRequest(**{**order, **exact})


@contextmanager
def home(base: type[Desk] = TimedDesk) -> Iterator[Home]:
    path = Path(tempfile.mkdtemp(prefix="vth-times-", dir=MEMORY))
    try:
        yield Home(path, base)
    finally:
        shutil.rmtree(path, ignore_errors=True)


# -- SNT-R1: orders that are really submitted ---------------------------------------------------------


class Step(NamedTuple):
    """One submit, and the call that comes after it."""

    kind: str  # what becomes of the order
    wait: int  # seconds since the step before
    answered: int  # milliseconds from the send to the acknowledgement
    number: int  # the venue's number of the order; one may come again
    later: int  # seconds from the acknowledgement to the call
    call: str
    new_process: bool


SENT = ("acked", "acked", "acked", "acked", "dry", "refused", "lost", "rejected", "again")
SECONDS = (0, 1, 59, 300, 86_399, 86_400, 200_000)


def a_story(draw: Drawn) -> tuple[Step, ...]:
    return tuple(
        Step(
            draw.choice(SENT),
            draw.choice(SECONDS),
            draw.choice((0, 1, 999, 1000, 90_000)),
            draw.randint(1, 4),
            draw.choice(SECONDS),
            draw.choice(("orders", "fills", "cancel")),
            bool(draw.randint(0, 1)),
        )
        for _ in range(draw.randint(1, 5))
    )


@every(
    drawn(a_story),
    # `c-1` is acknowledged at 10:00:00 and a new process reads at 10:05:00.
    (Step("acked", 0, 0, 1, 300, "orders", True),),
    (Step("acked", 0, 0, 1, 300, "cancel", True),),
    (Step("acked", 0, 0, 1, 300, "fills", False),),
    # A sandbox starts its numbers again: the number belongs to the last order, each keeps its time.
    (
        Step("acked", 0, 0, 1, 0, "orders", False),
        Step("acked", 86_400, 1000, 1, 300, "orders", True),
    ),
)
def test_snt_r1_the_send_time_of_each_order(story: tuple[Step, ...]) -> None:
    with home() as here:
        sender = here.process()
        times: dict[str, datetime] = {}
        owner: dict[str, tuple[str, OrderRequest]] = {}  # the venue's number -> its last order
        first: dict[str, Any] | None = None
        for place, step in enumerate(story, start=1):
            order = {**LIMIT_BUY, "client_order_id": f"c-{place}"}
            if step.kind == "again" and first is not None:
                order = first
            elif step.kind == "refused":
                order["qty"] = "999"  # above the cap of the account
            here.now += timedelta(seconds=step.wait)
            at = here.now + timedelta(milliseconds=step.answered)
            here.desk.answer = {
                "lost": VenueUnavailable("no answer in time"),
                "rejected": OrderRejected("no", venue_code="NO"),
            }.get(
                step.kind,
                OrderAck(order["client_order_id"], str(step.number), OrderStatus.NEW, at),
            )
            with suppress(ConnectorError):
                RUN(sender.submit(TARGET, order, dry_run=step.kind == "dry"))
            if step.kind == "acked" or (step.kind == "again" and first is None):
                sent = as_sent(order)
                times[sent.client_order_id] = at.replace(microsecond=0)  # the audit has seconds
                owner[str(step.number)] = (sent.client_order_id, sent)
                first = first or order
            here.now = at + timedelta(seconds=step.later)

            reader = here.process() if step.new_process else sender
            orders = {name: (number, sent) for number, (name, sent) in owner.items()}
            assert here.told_by(reader, step.call) == [("times", times), ("orders", orders)]
