"""The send time of each order, as the core gives it to a connector that asks (Spec 33 section 5.3):
``SNT-R1`` and ``SNT-R2``, on the real ``ConnectorService`` with its real files.

The connector is a stand-in in memory: it acknowledges each order at the moment and under the number that
the case draws, and it keeps what it is told, call by call. Nothing is sent. Each expected answer is
worked out here from the drawn case, never by the code that is tested.
"""

from __future__ import annotations

import functools
import json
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


# -- SNT-R2: the rows of an audit as any release or a hand may have left them --------------------------

#: What ``submitted_at`` of a row holds, and the time that it gives; ``...`` is a row without the key.
EIGHT = datetime(2026, 12, 28, 8, tzinfo=UTC)
STAMPS: tuple[tuple[Any, datetime | None], ...] = (
    ("2026-12-28T08:00:00Z", EIGHT),
    ("2026-12-28T08:00:00+00:00", EIGHT),
    ("2026-12-28T15:00:00+07:00", EIGHT),
    ("2026-12-28T08:00:00.250Z", EIGHT + timedelta(milliseconds=250)),
    ("2026-12-27T23:59:59Z", datetime(2026, 12, 27, 23, 59, 59, tzinfo=UTC)),
    (..., None),
    (None, None),
    ("", None),
    ("yesterday", None),
    ("2026-12-28", None),
    ("2026-12-28T08:00:00", None),
    ("2026-12-28T25:00:00Z", None),
    ("0001-01-01T00:00:00+14:00", None),
    ("9999-12-31T23:59:59-14:00", None),
    (1_798_444_800, None),
    (True, None),
    ({"at": "2026-12-28T08:00:00Z"}, None),
    (["2026-12-28T08:00:00Z"], None),
)
#: What a row is, and what of it differs from the row of an acknowledged order.
ROWS: dict[str, dict[str, Any]] = {
    "acked": {},
    "a dry run": {"dry_run": True, "sent": False},
    "refused": {"sent": False},
    "of another environment": {"environment": "LIVE"},
    "a cancel": {"action": "cancel"},
    "without an answer": {"result": None},
}


class Row(NamedTuple):
    kind: str
    stamp: int  # a place in ``STAMPS``
    number: int


def an_audit(draw: Drawn) -> tuple[Row, ...]:
    kinds = ("acked",) * 6 + tuple(ROWS)
    return tuple(
        Row(draw.choice(kinds), draw.randint(0, len(STAMPS) - 1), draw.randint(1, 9))
        for _ in range(draw.randint(1, 6))
    )


@functools.cache
def a_real_row() -> str:
    """The audit row that the service writes for an acknowledged order."""
    with home() as here:
        here.desk.answer = OrderAck("c-1", "1", OrderStatus.NEW, TEN)
        service = here.process()
        RUN(service.submit(TARGET, {**LIMIT_BUY, "client_order_id": "c-1"}, dry_run=False))
        return service.audit(TARGET).path.read_text(encoding="utf-8")


def line_of(place: int, row: Row) -> str:
    made = json.loads(a_real_row())
    made["client_order_id"] = made["request"]["client_order_id"] = f"c-{place}"
    stamp = STAMPS[row.stamp][0]
    made["result"] |= {"client_order_id": f"c-{place}", "venue_order_id": str(row.number)}
    made["result"] |= {} if stamp is ... else {"submitted_at": stamp}
    if stamp is ...:
        del made["result"]["submitted_at"]
    return json.dumps({**made, **ROWS[row.kind]}) + "\n"


@every(
    drawn(an_audit),
    # Three orders, one without a time: three orders and two times.
    (Row("acked", 0, 1), Row("acked", 5, 2), Row("acked", 4, 3)),
    # Each row that gives no time, beside one that does.
    tuple(Row(kind, 0, place) for place, kind in enumerate(ROWS, start=1)),
    # Every stamp.
    *(
        tuple(Row("acked", stamp, stamp - start + 1) for stamp in range(start, start + 6))
        for start in range(0, len(STAMPS), 6)
    ),
)
def test_snt_r2_a_missing_time_is_left_out(rows: tuple[Row, ...]) -> None:
    given = list(enumerate(rows, start=1))
    order = {
        f"c-{place}": as_sent({**LIMIT_BUY, "client_order_id": f"c-{place}"}) for place, _ in given
    }
    acked = [(f"c-{place}", row) for place, row in given if row.kind == "acked"]
    owner = {str(row.number): name for name, row in acked}
    orders = {name: (number, order[name]) for number, name in owner.items()}
    times = {name: at for name, row in acked if (at := STAMPS[row.stamp][1]) is not None}
    named = {
        name: (str(row.number) if row.kind != "without an answer" else "", order[name])
        for name, row in ((f"c-{place}", row) for place, row in given)
        if row.kind in ("acked", "of another environment", "without an answer")
    }

    with home() as here:
        path = here.process().audit(TARGET).path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(line_of(place, row) for place, row in given), encoding="utf-8")
        before = path.read_bytes()

        def told(base: type[Desk], **attributes: Any) -> list[Call]:
            here.desk = type("CaseDesk", (base,), {"told": [], **attributes})
            return here.told_by(here.process(), "orders")

        assert told(TimedDesk) == [("times", times), ("orders", orders)]
        assert told(Desk) == [("orders", orders)]
        for base in (Desk, TimedDesk):  # one that names by the client id never gets a time
            assert told(base, names_by_client_id=True) == [("orders", named)]
        assert path.read_bytes() == before
