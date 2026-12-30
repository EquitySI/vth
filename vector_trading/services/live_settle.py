"""What became of an order without a known result: the venue is asked, by reading only.

:func:`settle` is for the orders of a live session, which waits for the answers. Its rules are
Spec 33 section 14.9:

- LIV-R11: "not at the venue" needs two answers "no such order", the first at least 90 s after the
  send journal line, the second at least 10 s after the first. An error is not an answer, and it
  drops the one before it.
- LIV-R12: nothing here sends, repeats or cancels an order.
- LIV-R13: an answer that fits two orders settles neither (the connector's ``find_order``).

A venue is asked for the first time 90 s after the send, also for an order that it may have: until
then the order can still be on its way, and a venue without client ids could show another equal one.

:func:`look_up` is for every other order. ``connectors orders`` asks once and never waits (Spec 33
section 5.7, SEND-R10 to SEND-R12): in doubt an order stays "result unknown" and counts as sent.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import OrderStatus
from vector_trading.connectors.send_journal import (
    Reservation,
    acknowledged,
    without_result,
)
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal, of_a_session
from vector_trading.services.live_session_base import (
    CLOCK,
    UNSETTLED,
    Files,
    SessionRefused,
    require_demo_account,
)
from vector_trading.services.paper import _iso

__all__ = ["Settled", "look_up", "looks_up", "settle"]

logger = logging.getLogger(__name__)

#: LIV-R11. Binance takes a request for at most 60 s; DNSE names no limit.
FIRST_ANSWER: Final = timedelta(seconds=90)
SECOND_ANSWER: Final = timedelta(seconds=10)
#: How much longer than planned a wait may get before the clock counts as set back.
CLOCK_SLACK: Final = timedelta(seconds=60)
#: The longest one question may take.
READ_SECONDS: Final = 60.0
#: How long after its send journal line :func:`look_up` still asks for an order, for how many orders
#: in one call, and the longest one question may take.
LAST_LOOK: Final = timedelta(hours=24)
MOST_LOOKS: Final = 5
LOOK_SECONDS: Final = 10.0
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


# -- the look-up of ``connectors orders`` ----------------------------------------------------------


def looks_up(service: ConnectorService, key: str) -> bool:
    """Whether the venue of this account may be asked: it is stored as a proved demo account."""
    ref = AccountRef.parse(key)
    try:
        require_demo_account(service.store.load(ref.connector, ref.account))
    except ConnectorError:
        return False
    return True


async def look_up(
    service: ConnectorService,
    home: Path,
    key: str,
    clock: Callable[[], datetime],
    *,
    read_seconds: float = LOOK_SECONDS,
) -> dict[str, dict[str, Any]]:
    """Ask the venue of ``key`` once for each order that is "result unknown" and may be asked for.

    The result has a ``settled`` line for each order that it settled. The lines are in the session
    journal; while a session holds the runner lock, or when they cannot be written, they are not,
    and their ``at`` is ``None``. Every other answer and every error leaves the order out. Nothing
    is sent, and nothing waits. Raises a ``ConnectorError`` when a journal cannot be read.
    """
    ref = AccountRef.parse(key)

    def due(line: Reservation) -> bool:
        return FIRST_ANSWER <= clock() - datetime.fromisoformat(line.at) <= LAST_LOOK

    def unsettled() -> tuple[list[Reservation], list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """The orders of the send journal without a known result, the newest first; the audit; the
        ``settled`` lines."""
        sends = service.send_journal(key).read()  # before the audit, which gets its row later
        rows, settled = service.audit(key).read(), Journal(home, ref).settled()
        left = [
            line
            for line in reversed(without_result(sends, rows))
            if line.client_order_id in sends and line.client_order_id not in settled
        ]
        return left, rows, settled

    lines = [
        line
        for line in unsettled()[0]
        if line.request is not None and not of_a_session(ref, line.client_order_id) and due(line)
    ]
    asked = lines[:MOST_LOOKS]
    results: dict[str, tuple[str, str | None]] = {}
    replied: set[str] = set()
    for line in asked:
        order_id = line.client_order_id
        if not due(line) or not looks_up(service, key):
            continue
        try:
            state = await _within(read_seconds, service.find_order(key, order_id))
        except UnknownOrderState as error:
            reason = error.details.get("reason")
            if reason is not None:
                replied.add(order_id)
            if reason == "day_over":
                results[order_id] = ("day_over", None)
        except Exception as error:  # whatever is wrong, it says nothing about the order
            logger.warning("order %s of %s: no answer (%s)", order_id, key, type(error).__name__)
        else:
            replied.add(order_id)
            if state is not None:
                results[order_id] = ("at_venue", str(state["venue_order_id"]))
    if not results:
        return {}

    lock = FileLock(Files(home, ref).lock)
    held = lock.try_acquire()
    try:
        # The files are read again: a send may have ended, or begun, while the venue was asked.
        left, rows, settled = unsettled()
        ids = {line.client_order_id for line in asked}
        results = _sure(results, left, ids, replied, rows, settled)
        if held:
            try:
                found = _write(Journal(home, ref, lock), results, results, clock)
                return {line["client_order_id"]: line for line in found}
            except (ConnectorError, OSError) as error:
                logger.warning("%s: an answer was not kept (%s)", key, type(error).__name__)
    finally:
        lock.release()
    return {
        order_id: {"result": result, "venue_order_id": venue_id, "at": None}
        for order_id, (result, venue_id) in results.items()
    }


def _sure(
    results: Mapping[str, tuple[str, str | None]],
    left: Iterable[Reservation],
    asked: set[str],
    replied: set[str],
    rows: Iterable[Mapping[str, Any]],
    settled: Mapping[str, Mapping[str, Any]],
) -> dict[str, tuple[str, str | None]]:
    """The ``results`` without those in doubt (SEND-R12), and without an order whose result is known
    by now. ``left`` are the orders without a known result, the newest first."""
    owners = acknowledged(rows)
    named = {order_id: line["venue_order_id"] for order_id, line in settled.items()}
    named |= {order_id: venue_id for order_id, (_, venue_id) in results.items()}
    for order_id, venue_id in named.items():
        if venue_id is not None:
            owners.setdefault(venue_id, set()).add(order_id)
    lines = {line.client_order_id: line for line in left}
    #: The contents of the orders without a reply: in doubt an order stays "result unknown".
    silent = {_content(lines[order_id]) for order_id in asked - replied if order_id in lines}
    sure = {}
    for order_id, line in lines.items():
        if order_id not in replied:
            silent.add(_content(line))
        elif order_id in results:
            _, venue_id = results[order_id]
            if venue_id is None or (
                owners[venue_id] == {order_id} and _content(line) not in silent
            ):
                sure[order_id] = results[order_id]
    return sure


def _content(line: Reservation) -> tuple[Any, ...]:
    """The symbol, the side, the quantity and the price of an order."""

    def number(raw: Any) -> Any:
        try:
            return None if raw is None else Decimal(str(raw))
        except InvalidOperation:
            return str(raw)

    order = line.request or {}
    return (
        str(order.get("symbol")),
        str(order.get("side")),
        number(order.get("qty")),
        number(order.get("limit_price")),
    )
