"""How the orders of a run are handed over, and those of a live session on a venue without MARKET
orders (Spec 33 sections 10.1 and 14.9).

- CAP-R6: :func:`hand_over` cuts a MARKET order that only the cap of the run refuses, and hands it
  over once more under the same id. The first try ended before the send journal line, so nothing of
  it reached the venue (SEND-R4). There is no third try.
- LIV-R21: :func:`at_the_close` makes an intent a LIMIT day order at the close of the decision bar,
  a BUY rounded up to the tick and a SELL down, and refuses one whose value is above the limit.
- LIV-R22: :func:`clear` lets a bar be decided only when every earlier order of the runner is final.
  An open one is cancelled once. In doubt no cancel is sent and the bar is skipped.
- LIV-R23: :func:`style_of` gives this price only to a session whose connector declares no MARKET
  orders. ``live run`` never asks for it, and no option or setting turns it on.

The runs of an execution profile send through a :class:`Gate` (Spec 44 section 15): each send is
asked again before it is written down, and each order is taken back at most once. At the end of a
session ``live stop`` waits for a cancel that is on its way, and no other one goes out after its
answer (:func:`answer`, LIV-R18).
"""

from __future__ import annotations

import asyncio
import contextvars
import dataclasses
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple

from vector_trading.connectors import account_files, registry
from vector_trading.connectors.caller_limits import (
    REFUSED_BY,
    RUN_CAP,
    SMALLEST_ORDER,
    CallerLimits,
)
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    UnknownOrderState,
)
from vector_trading.connectors.models import (
    Constraints,
    OrderRequest,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.send_journal import NOT_PLACED, acknowledged, stored_ack
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.connectors.valuation import exactly, order_value
from vector_trading.services import live_cut
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.live_journal import of_a_session
from vector_trading.services.live_session_base import Files
from vector_trading.services.live_settle import READ_SECONDS
from vector_trading.services.live_wait import Call, meaning
from vector_trading.services.paper import _iso

if TYPE_CHECKING:
    from vector_trading.services.live_session import _Runner
    from vector_trading.services.paper import SignalBar

__all__ = [
    "FINAL",
    "STILL_OPEN",
    "Gate",
    "Handed",
    "OrderStyle",
    "answer",
    "answered",
    "at_the_close",
    "bad_rows",
    "cancel_lock",
    "clear",
    "clear_resting",
    "close_price",
    "hand_over",
    "instruments_of",
    "limit_price",
    "numbers_of",
    "resting",
    "style_of",
]

OrderStyle = Literal["market", "limit_at_close"]
#: Why a bar is skipped while an earlier order of the runner is not final.
STILL_OPEN: Final = "an earlier order is still open"

Problem = dict[str, Any]
#: The states in which an order can trade no more.
FINAL: Final = frozenset(
    {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED, OrderStatus.EXPIRED}
)
_DAY: Final = timedelta(hours=24)
#: What the stop file says once ``live stop`` answered while its runner still took orders back.
_ANSWERED: Final = b"answered\n"
#: How long ``live stop``, or a cancel at the end of a session, waits for the other.
_CANCEL_WAIT: Final = 30.0
#: Set while a cancel of a :class:`Gate` goes out: its last look is the one of a cancel.
_CANCELLING: Final[contextvars.ContextVar[bool]] = contextvars.ContextVar(
    "live_cancelling", default=False
)


def style_of(document: AccountDocument) -> OrderStyle:
    """How a session prices the orders of this account: by what its connector declares."""
    cls = registry.resolve_account(document.connector, document.environment)
    return "market" if OrderType.MARKET in cls.capabilities.order_types else "limit_at_close"


# -- the price (LIV-R21) ---------------------------------------------------------------------------


def close_price(close: float) -> Decimal:
    """The close of a bar as the number it stands for. A dataset holds it as a float, and a price
    that was scaled can be off in its last digits: twelve digits are the price, the rest is not."""
    return Decimal(f"{close:.12g}")


def limit_price(side: Side, close: Decimal, tick: Decimal) -> Decimal:
    """``close`` on the tick: a BUY rounded up, a SELL down. ``ArithmeticError``: it has none."""
    with exactly():
        whole = close // tick
        if side is Side.BUY and whole * tick < close:
            whole += 1
        return whole * tick


def at_the_close(
    request: OrderRequest, close: Decimal, limits: Constraints, most: Decimal
) -> tuple[OrderRequest, list[Problem]]:
    """``request`` as a LIMIT day order at ``close``, and what forbids it: the rules of the
    instrument, or a value at its limit above ``most``. An order with a problem is not sent."""
    try:
        price = limit_price(request.side, close, limits.tick_size)
        order = dataclasses.replace(
            request, type=OrderType.LIMIT, limit_price=price, tif=TimeInForce.DAY
        )
        problems = [problem for broken in limits.ok(order) for problem in broken.problems]
        value = order_value(order.qty, price)
    except ArithmeticError:
        said = f"the close {close} of '{request.symbol}' gives no exact price on its tick."
        return request, [{"field": "limit_price", "message": said}]
    if value > most:
        said = f"the order is worth {value} at its limit {price}, above --max-order-value {most}."
        problems.append({"field": "max_order_value", "message": said})
    return order, problems


# -- the hand-over (CAP-R5, CAP-R6) ----------------------------------------------------------------


class Handed(NamedTuple):
    """What became of an order: the service's ``outcome``, or why it is refused and not sent."""

    request: OrderRequest
    outcome: dict[str, Any] | None
    problems: list[Problem]
    #: The quantity that was asked for and the price it was too dear at, when it was cut.
    reduced: dict[str, Any] | None = None


async def hand_over(
    service: ConnectorService,
    key: str,
    request: OrderRequest,
    close: Decimal,
    rules: Constraints,
    limits: CallerLimits,
    dry_run: bool,
) -> Handed:
    """Submit one order of a run. The service compares it with ``limits`` at the trusted price.

    A MARKET order that only the cap of the run refuses goes out once more with the quantity that
    fits. The order is refused, and the run goes on, when the cap refuses that one too, when it is
    below the smallest order of the venue, and when a LIMIT order is above the cap (LIV-R21).
    Every other error is raised.
    """

    async def submit(
        order: OrderRequest, *ends: str
    ) -> tuple[dict[str, Any], list[Problem] | None]:
        """The answer, and why ``order`` is refused when one of the guards ``ends`` refused it. The
        guard names itself: an error of the venue or after the journal line names none."""
        try:
            outcome = await service.submit(
                key, order, dry_run=dry_run, reference_price=close, limits=limits
            )
        except ConnectorError as error:
            if error.details.get(REFUSED_BY) not in ends:
                raise
            return {}, list(error.details["problems"])
        refused = outcome.get(REFUSED_BY) in ends
        return outcome, list(outcome["problems"]) if refused else None

    outcome, problems = await submit(request, RUN_CAP)
    if problems is None:
        return Handed(request, outcome, [])
    most = limits.max_order_value
    if request.type is not OrderType.MARKET or most is None:
        return Handed(request, None, problems)
    price = Decimal(str(problems[0]["price"]))
    order, small = live_cut.reduced(request, most, price, rules)
    if small:
        return Handed(order, None, [*problems, *small])
    outcome, again = await submit(order, RUN_CAP, SMALLEST_ORDER)
    if again is not None:
        return Handed(order, None, [*problems, *again])
    cut = {"code": live_cut.ORDER_REDUCED, "asked_qty": str(request.qty)}
    return Handed(order, outcome, [], cut | {"trusted_price": str(price)})


async def instruments_of(
    service: ConnectorService, key: str, symbols: Iterable[str]
) -> list[dict[str, Any]]:
    """The instrument of each symbol, asked for once and by its name: the venue may have no list.
    A symbol that the connector does not know is left out, as in a list."""
    found = []
    for symbol in dict.fromkeys(symbols):
        try:
            found.append(await service.instrument(key, symbol))
        except ConnectorConfigError as error:
            if error.details.get("field") != "symbol":
                raise
    return found


# -- the resting orders (LIV-R22) ------------------------------------------------------------------


class Resting(NamedTuple):
    """The runner's orders that the venue lists as open, or ``doubt``: it cannot be told."""

    ours: list[str]
    doubt: bool


def resting(
    listed: Iterable[Mapping[str, Any]],
    sent: Mapping[str, datetime],
    numbers: Mapping[str, Iterable[str]],
    extra: Iterable[str],
    now: datetime,
) -> Resting:
    """What of ``sent`` (order id -> when it left) is open in ``listed``. ``numbers`` and ``extra``
    are what :func:`numbers_of` knows of the orders. In doubt it says so."""
    ours: list[str] = []
    doubt = False
    recent = {order_id for order_id, at in sent.items() if now - at <= _DAY}
    unclear = not recent.isdisjoint(extra)
    for state in listed:
        if state["status"] in FINAL:
            continue
        order_id = state["client_order_id"]
        if order_id in sent:
            ours.append(order_id)
        elif number := state["venue_order_id"]:
            doubt = doubt or unclear or not recent.isdisjoint(numbers.get(str(number), ()))
        else:
            doubt = doubt or bool(recent)
    return Resting(ours, doubt)


def clear(runner: _Runner) -> bool:
    """Whether a new bar may be decided: every earlier order of the runner is final. One that is
    open is cancelled, once in the life of the session, and then the venue is asked again."""
    if not (sent := _sent(runner)):
        return True
    found = _look(runner, sent)
    if found.doubt:
        return False
    if not found.ours:
        return True
    done = set(runner.state["cancels"])
    left = [order_id for order_id in found.ours if order_id not in done]
    if not left or not all(_cancel(runner, order_id) for order_id in left):
        return False
    return _look(runner, sent) == Resting([], False)


def clear_resting(runner: _Runner) -> bool:
    """:func:`clear` for a session without an execution profile. Only its price at the close rests
    an order under a new bar, so one that sends at the market asks the venue nothing here."""
    return runner.style != "limit_at_close" or clear(runner)


def _sent(runner: _Runner) -> dict[str, datetime]:
    """The orders that a session or ``live run`` handed over, and when."""
    lines = runner.desk.send_journal(runner.ref.key).read()
    return {
        key: datetime.fromisoformat(line.at)
        for key, line in lines.items()
        if of_a_session(runner.ref, key)
    }


def numbers_of(
    desk: ConnectorService, key: str, settled: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, set[str]], set[str]]:
    """What is known of the orders beside their names, for :func:`resting`. ``settled`` are the
    words of the session journal."""
    rows = desk.audit(key).read()
    numbers = {name: set(ids) for name, ids in acknowledged(rows).items()}
    for order_id, line in settled.items():
        if line["venue_order_id"]:
            numbers.setdefault(line["venue_order_id"], set()).add(order_id)
    ids = {
        str(row.get("client_order_id"))
        for row in rows
        if stored_ack((row,), str(row.get("client_order_id")))
    }
    return numbers, ids.difference(*numbers.values())


def _look(runner: _Runner, sent: Mapping[str, datetime]) -> Resting:
    """What rests at the venue now. Only this read is repeated, as every other one (LIV-R15)."""
    key = runner.ref.key

    async def work(call: Call) -> list[dict[str, Any]]:
        async with runner.connect(lambda: True) as service:
            return await service.open_orders(key)

    while True:
        document = runner.ready(account=False)
        kind, value = runner._read(work, READ_SECONDS)
        if kind == "report":
            break
        runner._failed_read([value], document, [])
    runner.pauses.good()
    now = runner.clock()
    known = numbers_of(runner.desk, key, runner.journal.settled())
    found = resting(value, sent, *known, now)
    # A mark is of use while its order can still be shown as open.
    marks = runner.state["cancels"]
    kept = [i for i in marks if i in found.ours or (i in sent and now - sent[i] <= _DAY)]
    if kept != marks:
        runner.state["cancels"] = kept
        runner.files.write(runner.state)
    return found


def _cancel(runner: _Runner, order_id: str) -> bool:
    """Send the one cancel of ``order_id``; whether it got a clear answer.

    The mark is on disk before anything leaves, so no crash makes a second one. It is taken back
    only when the audit says that this cancel did not leave.
    """
    key = runner.ref.key
    document = runner.look()

    def rows(service: ConnectorService) -> list[Mapping[str, Any]]:
        return [
            row
            for row in service.audit(key).read()
            if row.get("action") == "cancel" and row.get("client_order_id") == order_id
        ]

    async def work(call: Call) -> tuple[ConnectorError | None, bool]:
        async with runner.connect(lambda: runner._before_send(None, call.left)) as service:
            runner._proved(service)
            before = len(rows(service))
            try:
                await service.cancel(key, order_id)
            except ConnectorError as error:
                new = rows(service)[before:]
                return error, bool(new) and not any(row.get("sent") for row in new)
            return None, False

    runner.state["cancels"] = [*runner.state["cancels"], order_id]
    runner.files.write(runner.state)
    kind, value = runner._read(work, READ_SECONDS)
    error, unsent = value if kind == "report" else (value, False)
    if error is None:
        return True
    if not isinstance(error, ConnectorError):
        raise runner._unclassified(error) from error
    if unsent:
        runner.state["cancels"] = [i for i in runner.state["cancels"] if i != order_id]
        runner.files.write(runner.state)
    what = meaning(error.code, False)
    if what.kind == "end":
        raise runner._classified(error.code, error.details, str(error), False) from error
    if what.reason == "SIGN_IN":
        runner.refuse(document)
    # The venue refused it, or it did not leave because the order is not open: the next look tells.
    return error.code in NOT_PLACED or (unsent and error.code == "ORDER_UNKNOWN")


def bad_rows(signal: SignalBar) -> list[dict[str, Any]]:
    """A row of ``rejected`` for each symbol that has bars with a bad price: a person sees which
    bars the decision left out. It is no order, so it has no id and no quantity."""
    rows: list[dict[str, Any]] = []
    for symbol, bars in sorted(signal.bad.items()):
        problems = [
            {
                "field": name,
                "message": (
                    f"'{symbol}' has the {name} {price} at the decision bar: the symbol counts as "
                    "without a bar and is not traded."
                ),
            }
            for when, prices in bars
            if when == signal.bar_end
            for name, price in prices.items()
        ]
        earlier = [when for when, _ in bars if when < signal.bar_end]
        if earlier:
            text = (
                f"{len(earlier)} earlier bar(s) of '{symbol}' have a bad price, the newest at "
                f"{_iso(earlier[-1])}: the alpha did not see them."
            )
            problems.append({"field": "bars", "message": text})
        rows.append(
            {
                "client_order_id": "",
                "symbol": symbol,
                "delta_qty": 0.0,
                "reason": "BAD_PRICE",
                "reference_price": None,
                "problems": problems,
            }
        )
    return rows


# -- the runs of an execution profile --------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Gate:
    """The connector service of the runs of a profile: ``service`` is the one of the step that runs
    now, and everything but a send and a cancel is asked of it.

    ``send_refused`` and ``cancel_refused`` answer ``True`` or raise when a write must not leave.
    ``mark`` notes the one cancel of an order before it leaves, ``False`` when one went out before,
    and ``unmark`` takes the note back when this one did not leave (LIV-R22). ``lock`` is the file
    that a cancel holds while it may go out after a stop, else ``None``.
    """

    service: Callable[[], ConnectorService]
    send_refused: Callable[[], bool]
    cancel_refused: Callable[[], bool]
    mark: Callable[[str], bool]
    unmark: Callable[[str], None]
    lock: Callable[[], Path | None]

    def __getattr__(self, name: str) -> Any:
        return getattr(self.service(), name)

    def refused(self) -> bool:
        """The last look of the transport, right before a write leaves."""
        return self.cancel_refused() if _CANCELLING.get() else self.send_refused()

    async def submit(
        self,
        target: str,
        order: OrderRequest,
        *,
        dry_run: bool = True,
        abandoned: Callable[[], bool] | None = None,
        limits: CallerLimits | None = None,
    ) -> dict[str, Any]:
        def gone() -> bool:
            return (abandoned is not None and abandoned()) or self.send_refused()

        return await self.service().submit(
            target, order, dry_run=dry_run, abandoned=gone, limits=limits
        )

    async def cancel(
        self, target: str, client_order_id: str, *, abandoned: Callable[[], bool] | None = None
    ) -> dict[str, Any]:
        def gone() -> bool:
            return (abandoned is not None and abandoned()) or self.cancel_refused()

        held = None if (path := self.lock()) is None else FileLock(path)
        until = time.monotonic() + _CANCEL_WAIT
        while held is not None and not held.try_acquire():
            if time.monotonic() >= until:
                raise UnknownOrderState("no cancel went out: live stop answers now.")
            await asyncio.sleep(0.05)
        try:
            if not self.mark(client_order_id):
                said = f"a cancel of '{client_order_id}' went out before, and no second one does."
                raise UnknownOrderState(said, client_order_id=client_order_id)
            token = _CANCELLING.set(True)
            try:
                return await self.service().cancel(target, client_order_id, abandoned=gone)
            except BaseException:
                if _unsent(self.service(), target, client_order_id):
                    self.unmark(client_order_id)
                raise
            finally:
                _CANCELLING.reset(token)
        finally:
            if held is not None:
                held.release()


def _unsent(service: ConnectorService, target: str, client_order_id: str) -> bool:
    """Whether the order audit says that the last cancel of this order did not leave."""
    try:
        rows = service.audit(target).read()
    except (ConnectorError, OSError):
        return False
    for row in reversed(rows):
        if row.get("action") == "cancel" and row.get("client_order_id") == client_order_id:
            return row.get("sent") is False
    return False


def cancel_lock(home: Path, ref: AccountRef) -> Path:
    """The file that a cancel after a stop holds, and ``live stop`` before it answers."""
    root = Path(home) / "connectors"
    return account_files.lock_file(root, ref.connector, ref.account, ".live.cancel.lock")


def answered(files: Files) -> bool:
    """Whether ``live stop`` has answered: no cancel goes out after that (LIV-R18). What cannot be
    read counts as an answer."""
    try:
        return files.stop.read_bytes() == _ANSWERED
    except FileNotFoundError:
        return False
    except OSError:
        return True


def answer(home: Path, ref: AccountRef) -> None:
    """``live stop`` answers while the runner holds its lock: a cancel that is on its way is waited
    for, and no other one goes out after that."""
    files, lock = Files(home, ref), FileLock(cancel_lock(home, ref))
    until = time.monotonic() + _CANCEL_WAIT
    while not lock.try_acquire() and time.monotonic() < until:
        time.sleep(0.05)
    try:
        if files.locked():
            atomic_write(files.stop, _ANSWERED)
    finally:
        lock.release()
