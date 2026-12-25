"""A rejected order id resent larger never escapes the daily caps (CAP-04, Spec 33 section 5.6).

The venue is the in-memory fake. ``Recording`` counts every order the service hands to the
connector, so the tests count venue sends, never audit rows. An older home (from before the send
journal) is built with ``OrderAudit.write``, the writer the older release used.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import threading
from collections.abc import Callable, Coroutine, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import (
    ConnectorError,
    OrderRejected,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment, OrderAck, OrderRequest, OrderStatus
from vector_trading.connectors.service import AccountRef, ConnectorService

TARGET = "fake:main"
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
SMALL = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.02",
    "limit_price": "1000",
}
LARGE = {**SMALL, "qty": "0.93"}


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Recording(FakeConnector):
    """The fake with its book in memory; ``sent`` lists every id handed to ``submit``.

    The venue rejects the ids in ``reject``: by raising ``ORDER_REJECTED``, or with a
    ``REJECTED`` acknowledgement when ``reject_by_ack`` is set.
    """

    reject_by_ack = False
    on_submit: ClassVar[Callable[[], None] | None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)
        self.sent: list[str] = []
        self.reject: set[str] = set()

    async def submit(self, order: OrderRequest) -> OrderAck:
        self.sent.append(order.client_order_id)
        if self.on_submit is not None:
            type(self).on_submit()  # type: ignore[misc]
        if order.client_order_id in self.reject:
            if self.reject_by_ack:
                return OrderAck(order.client_order_id, None, OrderStatus.REJECTED, self.now())
            raise OrderRejected("the fake venue rejected the order.")
        return await super().submit(order)


class AckRejecting(Recording):
    reject_by_ack = True


def reject(svc: ConnectorService, *order_ids: str) -> None:
    venue: Any = svc._open[TARGET]
    venue.reject.update(order_ids)


def make_service(
    home: Path,
    clock: Clock,
    venue: type[Recording] = Recording,
    store: MemoryStore | None = None,
) -> ConnectorService:
    return ConnectorService(
        home,
        store=store or MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": venue},
        order_proof=lambda connector_id, cls: None,
    )


async def ready(svc: ConnectorService, **limits: Any) -> None:
    svc.add_account(TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT", **limits)
    await svc.auth(TARGET)


def sent(svc: ConnectorService) -> list[str]:
    venue: Any = svc._open[TARGET]
    return list(venue.sent)


def sync(func: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))

    return wrapper


def old_send(
    svc: ConnectorService,
    at: datetime,
    order: Mapping[str, str],
    order_value: str | None,
    *,
    rejected: bool,
) -> None:
    """One ``submit`` row with ``sent: true`` as a release from before the journal wrote it."""
    request = OrderRequest(
        **{**order, "qty": Decimal(order["qty"]), "limit_price": Decimal(order["limit_price"])}
    )
    risk: dict[str, Any] = {"ok": True, "cap": "1000", "currency": "USDT", "checks": []}
    if order_value is not None:
        risk["order_value"] = order_value
    error = OrderRejected("the fake venue rejected the order.") if rejected else None
    result = (
        None
        if rejected
        else {
            "client_order_id": request.client_order_id,
            "venue_order_id": "v1",
            "status": "NEW",
            "submitted_at": at.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "warnings": [],
            "duplicate": False,
        }
    )
    svc.audit(TARGET).write(
        at=at,
        action="submit",
        account=TARGET,
        environment=Environment.SANDBOX,
        dry_run=False,
        client_order_id=request.client_order_id,
        request=request,
        risk=risk,
        sent=True,
        result=result,
        error=error,
        latency_ms=1,
    )


async def refused(svc: ConnectorService, order: Mapping[str, str]) -> ConnectorError:
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(TARGET, dict(order), dry_run=False)
    return caught.value


# -- the reported case: a home with an older release's rows -----------------------------------


@sync
async def test_an_older_resend_counts_toward_max_notional_per_day(tmp_path: Path) -> None:
    """The older release sent ``c1`` at 20.00 (rejected), then again at 930.00.

    Both sends reached the venue today, so today's notional is 950.00 and a new id of 20.00 is
    over the cap of 960 only when the resend is counted.
    """
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0, SMALL, "20.00", rejected=True)
    old_send(svc, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    await ready(svc, max_order_value="1000", max_notional_per_day="960")
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.code == "ORDER_CONSTRAINT"
    assert error.details["problems"][0]["field"] == "max_notional_per_day"
    assert sent(svc) == []


@sync
async def test_an_older_resend_counts_toward_max_orders_per_day(tmp_path: Path) -> None:
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0, SMALL, "20.00", rejected=True)
    old_send(svc, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    await ready(svc, max_order_value="1000", max_orders_per_day=2)
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_orders_per_day"
    assert sent(svc) == []


@sync
async def test_an_older_resend_counts_on_its_own_day(tmp_path: Path) -> None:
    """Rejected yesterday, resent today: the resend is today's, whatever the first row says."""
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0 - timedelta(days=1), SMALL, "20.00", rejected=True)
    old_send(svc, T0, LARGE, "930.00", rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    await ready(svc, max_order_value="1000", max_notional_per_day="960", max_orders_per_day=1)
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_orders_per_day"
    assert sent(svc) == []


@sync
async def test_an_older_resend_without_a_value_blocks_the_notional_cap(tmp_path: Path) -> None:
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0, SMALL, "20.00", rejected=True)
    old_send(svc, T0 + timedelta(minutes=1), LARGE, None, rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    await ready(svc, max_order_value="1000", max_notional_per_day="10000")
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_notional_per_day"
    assert sent(svc) == []


@sync
async def test_an_older_rejected_id_is_never_resent(tmp_path: Path) -> None:
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0, SMALL, "20.00", rejected=True)
    await ready(svc, max_order_value="1000", max_notional_per_day="100")
    for order in (LARGE, SMALL):
        error = await refused(svc, order)
        assert error.code in {"ORDER_DUPLICATE", "ORDER_UNKNOWN"}
    assert sent(svc) == []


# -- a home with the send journal ----------------------------------------------------------------

CHANGES: dict[str, dict[str, str]] = {
    "larger": {"qty": "0.93"},
    "smaller": {"qty": "0.011"},
    "symbol": {"symbol": "ETHUSDT"},
    "side": {"side": "SELL"},
    "type": {"type": "MARKET", "limit_price": ""},
    "price": {"limit_price": "1001"},
}


def changed(name: str) -> dict[str, str]:
    order = {**SMALL, **CHANGES[name]}
    return {key: value for key, value in order.items() if value != ""}


@pytest.mark.parametrize("venue", [Recording, AckRejecting], ids=["exception", "ack"])
@pytest.mark.parametrize("change", sorted(CHANGES))
@sync
async def test_a_rejected_id_resent_with_another_order_is_never_sent(
    tmp_path: Path, venue: type[Recording], change: str
) -> None:
    svc = make_service(tmp_path, Clock(T0), venue)
    await ready(svc, max_order_value="1000", max_notional_per_day="100", max_orders_per_day=5)
    reject(svc, "c1")
    if venue is Recording:
        assert (await refused(svc, SMALL)).code == "ORDER_REJECTED"
    else:
        first = await svc.submit(TARGET, SMALL, dry_run=False)
        assert first["ack"]["status"] == "REJECTED"
    error = await refused(svc, changed(change))
    assert error.code == "ORDER_DUPLICATE"
    assert sent(svc) == ["c1"]


@sync
async def test_a_rejected_id_resent_unchanged_is_never_sent(tmp_path: Path) -> None:
    svc = make_service(tmp_path, Clock(T0), AckRejecting)
    await ready(svc, max_order_value="1000", max_notional_per_day="100")
    reject(svc, "c1", "c2")
    await svc.submit(TARGET, SMALL, dry_run=False)
    again = await svc.submit(TARGET, SMALL, dry_run=False)
    assert again["ack"]["status"] == "REJECTED"
    assert again["ack"]["duplicate"] is True
    venue: Any = svc._open[TARGET]
    venue.reject_by_ack = False
    assert (await refused(svc, {**SMALL, "client_order_id": "c2"})).code == "ORDER_REJECTED"
    assert (await refused(svc, {**SMALL, "client_order_id": "c2"})).code == "ORDER_UNKNOWN"
    assert sent(svc) == ["c1", "c2"]


@sync
async def test_rejections_in_a_row_count_toward_both_daily_caps(tmp_path: Path) -> None:
    svc = make_service(tmp_path, Clock(T0))
    await ready(svc, max_order_value="1000", max_notional_per_day="50", max_orders_per_day=5)
    reject(svc, "c1", "c2")
    for order_id in ("c1", "c2"):
        error = await refused(svc, {**SMALL, "client_order_id": order_id})
        assert error.code == "ORDER_REJECTED"
    error = await refused(svc, {**SMALL, "client_order_id": "c3"})
    assert error.details["problems"][0]["field"] == "max_notional_per_day"
    assert sent(svc) == ["c1", "c2"]


@sync
async def test_a_rejected_id_is_not_resent_after_a_restart(tmp_path: Path) -> None:
    clock = Clock(T0)
    store = MemoryStore()
    svc = make_service(tmp_path, clock, store=store)
    await ready(svc, max_order_value="1000", max_notional_per_day="100")
    reject(svc, "c1")
    await refused(svc, SMALL)
    await svc.aclose()
    again = make_service(tmp_path, clock, store=store)
    await again.auth(TARGET)
    assert (await refused(again, LARGE)).code == "ORDER_DUPLICATE"
    assert sent(again) == []


# -- older rows and the journal together: never counted below main, never twice -----------------


def hand_line(svc: ConnectorService, order_id: str, at: datetime, order_value: str) -> None:
    """A journal line written by hand during a recovery (section 5.6): ``request`` is null."""
    entry = {
        "v": 1,
        "client_order_id": order_id,
        "at": at.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "order_value": order_value,
        "request": None,
    }
    path = svc.send_journal(TARGET).path
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as handle:
        handle.write((json.dumps(entry, separators=(",", ":")) + "\n").encode())


@sync
async def test_an_older_id_that_enters_the_journal_keeps_its_sends(tmp_path: Path) -> None:
    """Two older sends of ``c1``, then ``c1`` written into the journal by hand: three sends."""
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0, SMALL, "20.00", rejected=True)
    old_send(svc, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    hand_line(svc, "c1", T0 + timedelta(minutes=5), "20.00")
    clock.now = T0 + timedelta(minutes=6)
    await ready(svc, max_order_value="1000", max_notional_per_day="980")
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_notional_per_day"
    assert sent(svc) == []
    orders = make_service(tmp_path / "orders", Clock(T0 + timedelta(minutes=6)))
    old_send(orders, T0, SMALL, "20.00", rejected=True)
    old_send(orders, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    hand_line(orders, "c1", T0 + timedelta(minutes=5), "20.00")
    await ready(orders, max_order_value="1000", max_orders_per_day=3)
    error = await refused(orders, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_orders_per_day"
    assert sent(orders) == []


@sync
async def test_this_releases_own_sends_count_once(tmp_path: Path) -> None:
    """Each send has a journal line and a ``sent: true`` row; a repeat adds a ``sent: false``."""
    svc = make_service(tmp_path, Clock(T0))
    await ready(svc, max_order_value="1000", max_notional_per_day="40", max_orders_per_day=2)
    await svc.submit(TARGET, SMALL, dry_run=False)
    again = await svc.submit(TARGET, SMALL, dry_run=False)
    assert again["ack"]["duplicate"] is True
    await svc.submit(TARGET, {**SMALL, "client_order_id": "c2"}, dry_run=False)
    error = await refused(svc, {**SMALL, "client_order_id": "c3"})
    assert error.details["problems"][0]["field"] == "max_orders_per_day"
    assert sent(svc) == ["c1", "c2"]


class MidnightRecording(Recording):
    pass


@sync
async def test_a_send_that_crosses_midnight_counts_on_its_reservation_day_only(
    tmp_path: Path,
) -> None:
    """Reserved at 23:59:59.999, its audit row lands the next day: one send, on the first day."""
    day_end = datetime(2026, 11, 24, 23, 59, 59, 999000, tzinfo=UTC)
    clock = Clock(day_end)

    def tick() -> None:
        clock.now = day_end + timedelta(milliseconds=2)

    MidnightRecording.on_submit = tick
    try:
        svc = make_service(tmp_path, clock, MidnightRecording)
        await ready(svc, max_order_value="1000", max_orders_per_day=1)
        await svc.submit(TARGET, SMALL, dry_run=False)
    finally:
        MidnightRecording.on_submit = None
    rows = [row for row in svc.audit(TARGET).read() if row.get("sent")]
    assert rows[0]["at"].startswith("2026-11-25")
    next_day = await svc.submit(TARGET, {**SMALL, "client_order_id": "c2"}, dry_run=False)
    assert next_day["ack"]["status"] == "NEW"
    clock.now = day_end
    error = await refused(svc, {**SMALL, "client_order_id": "c3"})
    assert error.details["problems"][0]["field"] == "max_orders_per_day"
    assert sent(svc) == ["c1", "c2"]


@sync
async def test_an_older_release_resending_after_this_one_is_counted(tmp_path: Path) -> None:
    """Both releases on one home: the older one does not read the journal and resends ``c1``."""
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    await ready(svc, max_order_value="1000", max_notional_per_day="960")
    await svc.submit(TARGET, SMALL, dry_run=False)
    old_send(svc, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_notional_per_day"
    assert (await refused(svc, LARGE)).code == "ORDER_DUPLICATE"
    assert sent(svc) == ["c1"]


@sync
async def test_a_dry_run_shows_the_older_resends_in_the_cap(tmp_path: Path) -> None:
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    old_send(svc, T0, SMALL, "20.00", rejected=True)
    old_send(svc, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    await ready(svc, max_order_value="1000", max_notional_per_day="960")
    result = await svc.submit(TARGET, {**SMALL, "client_order_id": "c2"})
    checks = {item["name"]: item for item in result["risk"]["checks"]}
    assert checks["max_notional_per_day"]["ok"] is False
    assert checks["max_notional_per_day"]["detail"] == "970.00 of 960 today"
    assert result["would_submit"] is False


def test_two_threads_share_the_last_slot_after_older_resends(tmp_path: Path) -> None:
    """Two services on one home, in two threads: the account lock lets one take the last slot."""
    clock = Clock(T0)
    seed = make_service(tmp_path, clock)
    reserved_line(seed, {**SMALL, "client_order_id": "c0"}, T0 - timedelta(days=1))
    old_send(seed, T0, SMALL, "20.00", rejected=True)
    old_send(seed, T0 + timedelta(minutes=1), LARGE, "930.00", rejected=False)
    clock.now = T0 + timedelta(minutes=2)
    store = MemoryStore()
    first = make_service(tmp_path, clock, store=store)
    first.add_account(
        TARGET,
        environment="sandbox",
        fields=CREDS,
        caps_currency="USDT",
        max_order_value="1000",
        max_orders_per_day=3,
    )
    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def run(order_id: str) -> None:
        async def go() -> None:
            svc = make_service(tmp_path, clock, store=store)
            await svc.auth(TARGET)
            barrier.wait()
            try:
                await svc.submit(TARGET, {**SMALL, "client_order_id": order_id}, dry_run=False)
            except ConnectorError as error:
                outcomes.append(error.details["problems"][0]["field"])
            else:
                outcomes.append("sent")

        asyncio.run(go())

    threads = [threading.Thread(target=run, args=(name,)) for name in ("c2", "c3")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["max_orders_per_day", "sent"]


def reserved_line(svc: ConnectorService, order: Mapping[str, str], at: datetime) -> None:
    """The journal line this release writes before a send, as a crash right after it leaves it."""
    request = OrderRequest(
        **{**order, "qty": Decimal(order["qty"]), "limit_price": Decimal(order["limit_price"])}
    )
    value = request.qty * (request.limit_price or Decimal("0"))
    svc.send_journal(TARGET).reserve(
        request.client_order_id, at, value.quantize(Decimal("0.01")), request.to_dict()
    )


@pytest.mark.parametrize(
    "resend",
    [LARGE, {**SMALL, "qty": "0.04", "limit_price": "500"}],
    ids=["larger", "same-value-other-order"],
)
@sync
async def test_a_resend_after_a_line_without_its_own_row_is_counted(
    tmp_path: Path, resend: Mapping[str, str]
) -> None:
    """This release reserved ``c1`` at 20.00 and died before its audit row; an older release on
    the same home then sent ``c1`` again. That row is not the line's own send, so it counts."""
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    reserved_line(svc, SMALL, T0)
    value = "930.00" if resend is LARGE else "20.00"
    old_send(svc, T0 + timedelta(minutes=5), resend, value, rejected=False)
    clock.now = T0 + timedelta(minutes=6)
    await ready(svc, max_order_value="1000", max_orders_per_day=2, max_notional_per_day="960")
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.code == "ORDER_CONSTRAINT"
    assert sent(svc) == []


@sync
async def test_an_older_row_after_a_hand_written_line_is_counted(tmp_path: Path) -> None:
    """A hand-written line has no request, so no row can be its own send: each row counts."""
    clock = Clock(T0)
    svc = make_service(tmp_path, clock)
    hand_line(svc, "c1", T0, "20.00")
    old_send(svc, T0 + timedelta(minutes=5), SMALL, "20.00", rejected=False)
    clock.now = T0 + timedelta(minutes=6)
    await ready(svc, max_order_value="1000", max_orders_per_day=2)
    error = await refused(svc, {**SMALL, "client_order_id": "c2"})
    assert error.details["problems"][0]["field"] == "max_orders_per_day"
    assert sent(svc) == []


class Failing(Recording):
    """The venue answers ``c1`` with ``failure``: a rejection, a timeout, an unknown state."""

    failure: ClassVar[BaseException | None] = None

    async def submit(self, order: OrderRequest) -> OrderAck:
        if self.failure is not None:
            self.sent.append(order.client_order_id)
            raise self.failure
        return await super().submit(order)


FAILURES: dict[str, BaseException | None] = {
    "ack": None,
    "rejected": OrderRejected("the fake venue rejected the order."),
    "timeout": VenueUnavailable("the fake venue timed out."),
    "unknown": UnknownOrderState("no answer from the fake venue.", client_order_id="c1"),
    "cancelled": asyncio.CancelledError(),
}


@pytest.mark.parametrize("outcome", sorted(FAILURES))
@sync
async def test_this_releases_own_row_matches_its_line_on_every_outcome(
    tmp_path: Path, outcome: str
) -> None:
    """Each send leaves a journal line and one ``sent: true`` row; they count as one send."""
    venue = type("Outcome", (Failing,), {"failure": FAILURES[outcome]})
    svc = make_service(tmp_path, Clock(T0), venue)
    await ready(svc, max_order_value="1000", max_orders_per_day=5)
    with contextlib.suppress(ConnectorError, asyncio.CancelledError):
        await svc.submit(TARGET, SMALL, dry_run=False)
    rows = [row for row in svc.audit(TARGET).read() if row.get("sent")]
    assert len(rows) == 1
    sends = svc._holdings(AccountRef.parse(TARGET)).sends
    assert [(item.client_order_id, item.order_value) for item in sends] == [
        ("c1", Decimal("20.00"))
    ]
