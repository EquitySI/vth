"""What became of an order without a known result: the venue is asked, by reading only.

The rules are Spec 33 section 14.9:

- LIV-R11: "not at the venue" needs two answers "no such order", the first at least 90 s after the
  send journal line, the second at least 10 s after the first. An error is not an answer, and it
  drops the one before it.
- LIV-R12: nothing here sends, repeats or cancels an order.
- LIV-R13: an answer that fits two orders settles neither (the connector's ``find_order``).

A venue is asked for the first time 90 s after the send, also for an order that it may have: until
then the order can still be on its way, and a venue without client ids could show another equal one.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import OrderStatus
from vector_trading.connectors.send_journal import Reservation
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import (
    CLOCK,
    UNSETTLED,
    SessionRefused,
    require_demo_account,
)
from vector_trading.services.paper import _iso

__all__ = ["Settled", "settle"]

#: LIV-R11. Binance takes a request for at most 60 s; DNSE names no limit.
FIRST_ANSWER: Final = timedelta(seconds=90)
SECOND_ANSWER: Final = timedelta(seconds=10)
#: How much longer than planned a wait may get before the clock counts as set back.
CLOCK_SLACK: Final = timedelta(seconds=60)
#: The longest one question may take.
READ_SECONDS: Final = 60.0
_OPEN: Final = frozenset(
    str(status)
    for status in (
        OrderStatus.PENDING,
        OrderStatus.NEW,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.UNKNOWN,
    )
)


@dataclass(frozen=True)
class Settled:
    """What one call of :func:`settle` found out.

    ``lines`` are the ``settled`` lines of the session journal, ``open`` the orders found that can
    still trade, as the venue shows them. ``errors`` says for each order that is not settled why
    not: wait and ask again. ``account`` is the account as the venue shows it afterwards; ``None``
    while ``errors`` holds something.
    """

    lines: tuple[dict[str, Any], ...]
    open: tuple[dict[str, Any], ...]
    errors: Mapping[str, ConnectorError]
    account: dict[str, Any] | None


async def settle(
    service: ConnectorService,
    key: str,
    ids: Iterable[str],
    journal: Journal,
    clock: Callable[[], datetime],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    read_seconds: float = READ_SECONDS,
) -> Settled:
    """Settle each order of ``ids`` (``live_journal.unanswered``) with the venue of ``key``.

    It waits as long as LIV-R11 asks, at most about 100 s and the reads. The first "no such order"
    is kept in this call only: a call that ends before the second one starts over. ``journal`` is
    the one of the runner that holds the lock. An id with a ``settled`` line is not asked for again.

    Raises ``LIVE_SESSION_UNSETTLED`` when the venue cannot settle an order: two equal orders, an id
    with another order, a connector without the read. What was settled beside it is written first.
    A failed read of the account is raised as it is; the next call reads it again.
    """
    ref = AccountRef.parse(key)
    if journal.ref != ref:
        raise ValueError(f"the journal of {journal.ref.key} cannot settle orders of {ref.key}")
    require_demo_account(service.store.load(ref.connector, ref.account))
    sends = service.send_journal(key).read()
    wanted = tuple(dict.fromkeys(ids))
    known = journal.settled()
    asked = _Asked(service, ref.key, clock, sleep, read_seconds)

    absent: dict[str, datetime] = {}
    for order_id in wanted:
        if order_id in known:
            continue
        send = sends.get(order_id)
        if send is None:
            asked.unclear[order_id] = "not_in_journal"
            continue
        at = await asked.is_absent(order_id, datetime.fromisoformat(send.at) + FIRST_ANSWER)
        if at is not None:
            absent[order_id] = at
    if absent:
        # The sleep itself is part of the rule: a clock that jumps ahead does not replace it.
        await sleep(SECOND_ANSWER.total_seconds())
    for order_id, at in absent.items():
        if await asked.is_absent(order_id, at + SECOND_ANSWER) is not None:
            asked.results[order_id] = ("not_at_venue", None)

    asked.refuse_shared(sends, known)
    lines = _write(journal, wanted, asked.results, clock)
    if asked.unclear:
        raise SessionRefused(
            UNSETTLED,
            f"the venue of '{ref.key}' cannot say what became of "
            f"{', '.join(f'{order_id} ({why})' for order_id, why in asked.unclear.items())}. "
            f"Nothing was sent. Check 'vth connectors orders {ref.key}' and the venue's own order "
            "list.",
            account=ref.key,
            orders=dict(asked.unclear),
        )
    account = None
    if not asked.errors:
        account = await _within(read_seconds, service.account_snapshot(key))
    still_open = tuple(state for state in asked.found.values() if state["status"] in _OPEN)
    return Settled(lines, still_open, asked.errors, account)


class _Asked:
    """The answers of one call of :func:`settle`."""

    def __init__(
        self,
        service: ConnectorService,
        key: str,
        clock: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]],
        read_seconds: float,
    ) -> None:
        self._service, self._key, self._clock = service, key, clock
        self._sleep, self._read_seconds = sleep, read_seconds
        self.found: dict[str, dict[str, Any]] = {}
        #: Order id -> (``result``, ``venue_order_id``) of its journal line.
        self.results: dict[str, tuple[str, str | None]] = {}
        self.unclear: dict[str, str] = {}
        self.errors: dict[str, ConnectorError] = {}

    async def is_absent(self, order_id: str, not_before: datetime) -> datetime | None:
        """Ask once, not before that time. The time of a "no such order", else ``None``; any other
        outcome is kept here."""
        asked_at = await self._wait_until(not_before)
        if asked_at is None:
            self.errors[order_id] = SessionRefused(
                CLOCK, "the clock of this PC went back. Check it, then start again."
            )
            return None
        try:
            state = await _within(self._read_seconds, self._service.find_order(self._key, order_id))
        except ConnectorError as error:
            reason = error.details.get("reason")
            if isinstance(error, UnknownOrderState) and reason == "day_over":
                self.results[order_id] = ("day_over", None)
            elif isinstance(error, UnknownOrderState):
                self.unclear[order_id] = str(reason or "unknown")
            elif isinstance(error, ConnectorConfigError) and error.field == "find_order":
                self.unclear[order_id] = "find_order"
            else:
                self.errors[order_id] = error
            return None
        if state is None:
            return max(asked_at, self._clock())
        self.found[order_id] = state
        self.results[order_id] = ("at_venue", str(state["venue_order_id"]))
        return None

    async def _wait_until(self, moment: datetime) -> datetime | None:
        """The first reading of the clock from ``moment`` on; ``None`` when the clock was set back
        so far that the wait would not end."""
        longest: timedelta | None = None
        slept = timedelta(0)
        while (now := self._clock()) < moment:
            left = max(moment - now, timedelta(milliseconds=50))
            if longest is None:
                longest = min(left, FIRST_ANSWER) + CLOCK_SLACK
            if slept + left > longest:
                return None
            await self._sleep(left.total_seconds())
            slept += left
        return now

    def refuse_shared(
        self, sends: Mapping[str, Reservation], known: Mapping[str, Mapping[str, Any]]
    ) -> None:
        """An order of the venue is the answer for one order id only: which of two is not known."""
        owners: dict[tuple[str, str], list[str]] = {}
        settled = {order_id: line["venue_order_id"] for order_id, line in known.items()}
        settled |= {order_id: venue_id for order_id, (_, venue_id) in self.results.items()}
        for order_id, venue_id in settled.items():
            send = sends.get(order_id)
            if venue_id is not None and send is not None and send.request is not None:
                owners.setdefault((str(send.request.get("symbol")), venue_id), []).append(order_id)
        for shared in owners.values():
            for order_id in shared if len(shared) > 1 else ():
                if self.results.pop(order_id, None) is not None:
                    self.unclear[order_id] = "ambiguous"


async def _within(seconds: float, call: Awaitable[Any]) -> Any:
    try:
        async with asyncio.timeout(seconds):
            return await call
    except TimeoutError:
        raise VenueUnavailable(
            f"the venue gave no answer within {seconds:g} s. Retry later."
        ) from None


def _write(
    journal: Journal,
    wanted: Iterable[str],
    results: Mapping[str, tuple[str, str | None]],
    clock: Callable[[], datetime],
) -> tuple[dict[str, Any], ...]:
    """One ``settled`` line for each result, and the lines that the other ids have already."""
    lines = journal.read()
    session = lines[-1]["session"] if lines else "none"
    settled = journal.settled()
    written = []
    for order_id in wanted:
        if order_id in settled:
            written.append(settled[order_id])
        elif order_id in results:
            result, venue_id = results[order_id]
            event = {"at": _iso(clock()), "session": session, "event": "settled"}
            line = {"client_order_id": order_id, "result": result, "venue_order_id": venue_id}
            written.append(journal.append({**event, **line}))
    return tuple(written)
