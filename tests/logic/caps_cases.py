"""The limits of a live account: shared cases for the model and the real code, one JSON object per line.

    python3 -m logic.caps_cases <count> <seed>        draws the cases     (in the folder tests)
    python3 -m logic.caps_cases run <count> <seed>    draws those of a run with its own cap
    python3 -m logic.caps_cases tight <count> <seed>  draws those of a run by an execution profile
    python3 -m logic.caps_cases                       answers them with the real code

One case is one real ``ConnectorService.submit`` over the core's fake venue: the order, the touch the
venue shows, the clock, the caps of the account and the lines of its send journal. A quantity is a
whole number of 10^-q, a price of 10^-p, a value and a cap of 10^-(q+p), a time of milliseconds since
the start of ``DAY``, so the model needs whole numbers only.

A case of the kind ``run_cap`` is one real ``live_orders.hand_over`` on the same account: it has the cap
of the run (``own``), the ``step`` of the instrument and the touch that the venue shows ``next``, at a
second try.

A case of the kind ``tight`` is one real submit with both limits of an execution profile, each of them or
none: its cap (``own``) and the oldest touch it allows (``age``, in milliseconds).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import shutil
import sys
import tempfile
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Context, Decimal
from pathlib import Path
from typing import Any, ClassVar, NamedTuple, TypeVar

import httpx

import vector_trading
from logic.exec_cases import Case, Draws, often
from vector_trading.connectors.caller_limits import REFUSED_BY, RUN_CAP, CallerLimits
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    Constraints,
    Environment,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderType,
    Quote,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.services import live_orders

T = TypeVar("T")
Answer = dict[str, Any]

# An installed core of another checkout would answer for the wrong code.
HERE = Path(__file__).resolve().parents[2]
if Path(vector_trading.__file__).resolve().parents[1] != HERE:
    raise RuntimeError(f"vector_trading is {vector_trading.__file__}, not the one in {HERE}")

TARGET, LIVE_TARGET = "fake:main", "fake:real"
SYMBOL = "BTCUSDT"
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-placeholder-0000"}
DAY = datetime(2026, 11, 24, tzinfo=UTC)
DAY_MS = 86_400_000
WIDE = Context(prec=400)
# In memory where the system has a folder for that: no case here is about a crash of the disk.
SHM = Path("/dev/shm")  # noqa: S108 - mkdtemp makes a private folder in it
MEMORY = SHM if os.access(SHM, os.W_OK) else None


# -- the cases -------------------------------------------------------------------------------------


def _price(rng: Draws) -> int:
    return rng.randint(1, rng.choice((9, 500, 31_000_00, 10**12, 10**24)))


def _near(rng: Draws, value: int) -> int:
    """Mostly ``value`` or one unit beside it: that is where a limit can be wrong."""
    step = rng.choice((0, 0, 0, 1, 1, -1, -1, rng.randint(0, abs(value) + 1), -(abs(value) // 2)))
    return value + step


def _touch(rng: Draws, near: int, now: int) -> list[Any] | None:
    if often(rng, 4):
        return None
    bid = max(1, near + rng.choice((0, 0, 1, -1, 5, -5)))
    ask = bid + rng.choice((1, 1, 2, 10, near))
    if often(rng, 8):
        bid, ask = rng.choice(((ask, bid), (ask, ask), (0, ask), (-1, ask), (-2, -1)))
    age = rng.choice((0, 0, 0, 1, 4_999, 5_000, 5_000, rng.randint(0, 5_000)))
    if often(rng, 10):
        age = rng.choice((5_001, 5_001, 6_000, 60_000, DAY_MS))
    return [not often(rng, 4), bid, ask, now - rng.choice((1, -1)) * age]


def _sends(rng: Draws, now: int, value: int) -> list[list[Any]]:
    """Up to five earlier lines, some of the day before or after the clock's, some without a value."""
    start = now // DAY_MS * DAY_MS
    sends = []
    for _ in range(rng.choice((0, 1, 1, 2, 3, 5))):
        at = rng.choice((now, start, start + DAY_MS - 1, rng.randint(start, now)))
        if often(rng, 25):
            at = rng.choice((start - 1, start - 1, start + DAY_MS, start - DAY_MS))
        worth = rng.choice((value, value, 1, 0, rng.randint(0, 2 * value + 1)))
        sends.append([at, None if often(rng, 5) else worth])
    return sends


def trusted(case: Case) -> int:
    """What the order is worth per unit, for a cap near it. The rules are judged elsewhere."""
    touch = case["touch"] or [True, 1, 1, 0]
    if case["type"] == "LIMIT":
        prices = [case["limit"], touch[1] if case["side"] == "SELL" else None]
    else:
        prices = [touch[2] if case["side"] == "BUY" else touch[1], case["reference"]]
    return max(price for price in (*prices, 0) if price is not None)


def draw(rng: Draws, step: int = 1) -> Case:
    """One order on one account, most often with a limit exactly at it or one unit beside it. The
    quantity is a whole number of ``step``."""
    side, kind = rng.choice(("BUY", "SELL")), rng.choice(("LIMIT", "MARKET"))
    near, now = _price(rng), rng.choice((0, 1, DAY_MS - 1, rng.randint(0, DAY_MS - 1)))
    limit = reference = None
    if kind == "LIMIT":
        limit = max(1, near + rng.choice((0, 0, 1, -1, 7, -7)))
        if often(rng, 3):
            limit = rng.choice((None, 0, -1))
    elif often(rng, 60):
        reference = max(1, near + rng.choice((0, 0, 1, -1, 7, -7, near)))
        if often(rng, 5):
            reference = rng.randint(1, 10**44)
    case: Case = {
        "kind": "caps",
        "q": rng.choice((0, 1, 3, 8, 12)),
        "p": rng.choice((0, 2, 6, 12)),
        "side": side,
        "type": kind,
        "qty": rng.randint(1, rng.choice((3, 1_000, 10**12, 10**24))) * step,
        "limit": limit,
        "reference": reference,
        "touch": _touch(rng, near, now),
        "now": now,
    }
    if often(rng, 2):
        case["qty"] = rng.choice((0, -1))
    value = case["qty"] * trusted(case)
    sends = _sends(rng, now, abs(value))
    today = [worth for at, worth in sends if at // DAY_MS == now // DAY_MS]
    again = bool(sends) and often(rng, 12)
    count = len(today) + rng.choice((0, 1, 1, 1, 2))
    total = sum(worth or 0 for worth in today) + (0 if again else value)
    most = rng.choice((abs(value), abs(value), 2 * abs(value) + 1, 10**59))
    caps = {
        "max_order": max(1, _near(rng, most) if often(rng, 60) else most),
        "max_count": max(1, count) if often(rng, 60) else None,
        "max_day": max(1, _near(rng, total)) if often(rng, 60) else None,
    }
    if often(rng, 2):
        caps["max_order"] = 10**60 + rng.randint(-1, 1) + max(0, value)
    if often(rng, 3) and sends:
        rng.choice(sends)[1] = 10**60 - rng.choice((1, 1 + max(0, value), max(0, value)))
    live, gap = often(rng, 40), often(rng, 12)
    return case | caps | {"sends": sends, "again": again, "live": live, "gap": gap}


def draw_run(rng: Draws) -> Case:
    """One order of a run whose own cap is at its value, at a whole number of steps, or beside one."""
    step = rng.choice((1, 1, 2, 5, 10, 1_000, 25_000))
    case = draw(rng, step)
    if case["qty"] <= 0:
        case["qty"] = step
    if case["type"] == "LIMIT" and (case["limit"] is None or case["limit"] <= 0):
        case["limit"] = 1
    price = max(1, trusted(case))
    value = case["qty"] * price
    steps = rng.randint(0, case["qty"] // step)
    fits = rng.choice((value, steps * step * price, steps * step * price, step * price))
    own = max(1, fits + rng.choice((0, 0, 0, 1, -1, rng.randint(0, step * price))))
    account = rng.choice((own, own + 1, 2 * own, max(own, value), max(own, value) + 1, 10**59))
    if often(rng, 12):
        account = max(1, rng.choice((own - 1, own // 2)))
    later = case["touch"]
    if often(rng, 50):
        near = 1 if later is None else max(1, later[1] + rng.choice((0, 1, -1, later[1] // 50)))
        later = _touch(rng, near, case["now"])
    return case | {"kind": "run_cap", "max_order": account, "own": own, "step": step, "next": later}


def draw_tight(rng: Draws) -> Case:
    """One order with the two limits of a profile, each at the order, beside it, or not there."""
    case, own, age = draw(rng), None, None
    if often(rng, 75):
        value = abs(case["qty"] * trusted(case))
        own = max(1, _near(rng, rng.choice((value, value, case["max_order"], 2 * value + 1))))
    if often(rng, 75):
        age = rng.choice((1, 1_000, 1_000, 4_999, 5_000, 5_001, 60_000))
        if case["touch"] is not None and often(rng, 60):
            gone = age + rng.choice((0, 0, 1, 1, -1))
            case["touch"][3] = case["now"] - rng.choice((1, -1)) * gone
    return case | {"kind": "tight", "own": own, "age": age}


# -- the real code ---------------------------------------------------------------------------------


def exact(units: int, places: int) -> Decimal:
    """``units`` of 10^-places with every digit, whatever the context rounds to."""
    return Decimal(f"{units}E-{places}")


def moment(at: int) -> datetime:
    return DAY + timedelta(milliseconds=at)


class Gap(NamedTuple):
    """What a venue without market data says (Spec 33 section 5.8)."""

    reason: str = "the sandbox has no market data"
    band_known: bool = False


class Venue(FakeConnector):
    """The core's fake venue in memory. A test sets its touch, its instrument and what it does."""

    touch: ClassVar[Quote | None] = None
    gap: ClassVar[Gap | None] = None
    asked: ClassVar[int] = 0  # how often a live account was asked for its gap
    unit: ClassVar[tuple[Decimal, Decimal]] = (Decimal("0.001"), Decimal("0.01"))
    currency: ClassVar[str] = "USDT"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)

    @classmethod
    def instrument_of(cls, symbol: str) -> Instrument:
        """Any whole number of units is an order here, so a cap decides and not the instrument."""
        step, tick = cls.unit
        zero = Decimal(0)
        quoted = cls.currency
        return Instrument(symbol, "BTC", quoted, "spot", "spot", tick, step, zero, zero, zero)

    def _instrument(self, symbol: str) -> Instrument:
        return self.instrument_of(symbol)

    async def constraints(self, symbol: str) -> Constraints:
        return Constraints.from_instrument(self._instrument(symbol))

    async def instrument(self, symbol: str) -> Instrument:
        return self._instrument(symbol)

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        return type(self).touch

    async def market_gap(self, symbol: str) -> Gap | None:
        """It says so on ``LIVE`` too, as no connector may: the service must not believe it."""
        type(self).asked += self.environment is Environment.LIVE
        return type(self).gap


class NoNetwork(httpx.AsyncBaseTransport):
    """The transport of a venue in memory, which sends nothing. Without it the core makes a network
    client for each account it opens, and that reads every root certificate: 3 ms."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"a request left: {request.method} {request.url}")


def runner() -> Any:
    """Runs coroutines on one event loop; a new loop for each case takes longer than the case."""
    loop = asyncio.new_event_loop()

    def run(coroutine: Coroutine[Any, Any, T]) -> T:
        return loop.run_until_complete(coroutine)

    return run


RUN = runner()


class Desk:
    """A sandbox and a live account of a real service, signed in, for many cases in a row."""

    ORDERS = 500  # then a new home: the fake keeps its book in memory

    def __init__(self, venue: type[Venue] = Venue) -> None:
        self.now = DAY
        self.number = 0
        self.home = Path(tempfile.mkdtemp(prefix="vth-caps-", dir=MEMORY))
        self.store = MemoryStore()
        self.venue = type("CaseVenue", (venue,), {})
        self.service = self._service()
        caps = {"caps_currency": "USDT", "max_order_value": "1"}
        for target, environment in ((TARGET, "sandbox"), (LIVE_TARGET, "live")):
            self.service.add_account(target, environment=environment, fields=CREDS, **caps)
        self.service.enable_live(LIVE_TARGET, **caps)
        self._sign_in()

    def _service(self) -> ConnectorService:
        return ConnectorService(
            self.home,
            store=self.store,
            clock=lambda: self.now,
            monotonic=lambda: 0.0,
            connectors={"fake": self.venue},
            demo_transport=NoNetwork(),
            order_proof=lambda connector_id, cls: None,
        )

    def _sign_in(self) -> None:
        for target in (TARGET, LIVE_TARGET):
            RUN(self.service.auth(target))

    def restart(self) -> None:
        """The next process of the same home: nothing in memory is kept."""
        self.service = self._service()
        self._sign_in()

    def writes(self, target: str = TARGET) -> int:
        """How many orders the venue got from the account."""
        return int(self.service._open[target].transport.writes)  # type: ignore[attr-defined]

    def caps(self, target: str = TARGET, **caps: Any) -> None:
        """Store the caps of the account: a decimal of any length, a count, or none."""
        document = self.service.store.load(*target.split(":"))
        assert document is not None
        self.service._save(document, **caps)

    def close(self) -> None:
        RUN(self.service.aclose())
        shutil.rmtree(self.home, ignore_errors=True)


def refusal(error: ConnectorError) -> str:
    """The word of the model for a refusal: the guard that raised it, and why."""
    guard = error.details.get("guard")
    if error.code == "ORDER_UNKNOWN":
        return "held"
    if guard == "valuation":
        reason = error.details["reason"]
        return "inexact" if reason == "inexact" else f"touch {reason}"
    if guard == "max_notional_per_day":
        said = error.details["problems"][0]["message"]
        return "no value" if said.endswith("has no recorded value") else guard
    return {"order_value": "max_order_value"}.get(str(guard), str(guard))


def order_of(case: Case, order_id: str) -> dict[str, Any]:
    order = {
        "client_order_id": order_id,
        "symbol": SYMBOL,
        "side": case["side"],
        "type": case["type"],
        "qty": str(exact(case["qty"], case["q"])),
    }
    if case["limit"] is not None:
        order["limit_price"] = str(exact(case["limit"], case["p"]))
    if case["reference"] is not None:
        order["reference_price"] = str(exact(case["reference"], case["p"]))
    return order


def quote_of(case: Case, name: str = "touch") -> Quote | None:
    if case[name] is None:
        return None
    named, bid, ask, at = case[name]
    one = Decimal(1)
    prices = exact(bid, case["p"]), exact(ask, case["p"])
    return Quote(SYMBOL if named else "ETHUSDT", *prices, one, one, moment(at))


def lines_of(case: Case, order_id: str) -> str:
    """The journal as earlier submits left it. Its first line holds the id of a repeat."""
    lines = []
    for number, (at, value) in enumerate(case["sends"]):
        sent_id = order_id if case["again"] and number == 0 else f"sent-{number}"
        stamp = f"{moment(at):%Y-%m-%dT%H:%M:%S}.{at % 1000:03d}Z"
        worth = None if value is None else str(exact(value, case["q"] + case["p"]))
        line = {"v": 1, "client_order_id": sent_id, "at": stamp, "order_value": worth}
        lines.append(json.dumps(line | {"request": None}) + "\n")
    return "".join(lines)


class NextVenue(Venue):
    """The venue of a run: it shows ``shown``, read after read, and keeps what it is handed."""

    shown: ClassVar[list[Quote | None]] = []
    handed: ClassVar[list[OrderRequest]] = []

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        return type(self).shown.pop(0) if type(self).shown else type(self).touch

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).handed.append(order)
        return await super().submit(order)


def prepare(desk: Desk, case: Case) -> tuple[str, str, Path]:
    """The account as the case has it: its name, the id of the order and the journal."""
    places, target = case["q"] + case["p"], LIVE_TARGET if case["live"] else TARGET
    journal, audit = desk.service.send_journal(target).path, desk.service.audit(target).path
    desk.number += 1  # the fake venue remembers an id it was given
    order_id = f"caps-{desk.number}"
    desk.now, desk.venue.touch = moment(case["now"]), quote_of(case)
    desk.venue.unit = exact(case.get("step", 1), case["q"]), exact(1, case["p"])
    desk.venue.gap = Gap() if case["gap"] else None
    desk.caps(
        target,
        max_order_value=exact(case["max_order"], places),
        max_orders_per_day=case["max_count"],
        max_notional_per_day=None if case["max_day"] is None else exact(case["max_day"], places),
    )
    audit.unlink(missing_ok=True)
    journal.unlink(missing_ok=True)
    if case["sends"]:
        journal.write_text(lines_of(case, order_id), encoding="utf-8")
    return target, order_id, journal


def submit(desk: Desk, case: Case) -> Answer:
    """The answer of the real submit to one case, and what reached the venue."""
    target, order_id, journal = prepare(desk, case)
    places, before = case["q"] + case["p"], desk.writes(target)
    more: dict[str, Any] = {}
    if case["kind"] == "tight":
        own, age = case["own"], case["age"]
        more["limits"] = CallerLimits(
            None if own is None else exact(own, places),
            None if age is None else timedelta(milliseconds=age),
        )
    try:
        RUN(desk.service.submit(target, order_of(case, order_id), dry_run=False, **more))
    except ConnectorError as error:
        outcome = refusal(error)
        if error.details.get(REFUSED_BY) == RUN_CAP:
            outcome = "above the cap of the caller"
        return {"outcome": outcome if desk.writes(target) == before else f"{outcome}, and sent"}
    if desk.writes(target) != before + 1:
        return {"outcome": f"{desk.writes(target) - before} sends"}
    line = json.loads(journal.read_text("utf-8").splitlines()[-1])
    value = Decimal(line["order_value"]).scaleb(places, WIDE)
    return {"outcome": "sent", "value": int(value)}


def run_cap(desk: Desk, case: Case) -> Answer:
    """The answer of the real hand-over to one case, judged by what the venue was handed."""
    target, order_id, journal = prepare(desk, case)
    limit = None if case["limit"] is None else exact(case["limit"], case["p"])
    side, kind, qty = Side(case["side"]), OrderType(case["type"]), exact(case["qty"], case["q"])
    order = OrderRequest(order_id, SYMBOL, side, kind, qty, limit)
    close: Any = None if case["reference"] is None else exact(case["reference"], case["p"])
    rules = Constraints.from_instrument(desk.venue.instrument_of(SYMBOL))
    limits = CallerLimits(exact(case["own"], case["q"] + case["p"]))
    desk.venue.touch = quote_of(case, "next")
    desk.venue.shown, desk.venue.handed = [quote_of(case)], []
    try:
        done = RUN(live_orders.hand_over(desk.service, target, order, close, rules, limits, False))
    except ConnectorError as error:
        left = len(desk.venue.handed)
        return {"outcome": refusal(error) if left == 0 else f"{refusal(error)}, and {left} sent"}
    if done.outcome is None and not desk.venue.handed:
        return {"outcome": "rejected"}
    if len(desk.venue.handed) != 1:
        return {"outcome": f"{len(desk.venue.handed)} sent"}
    line = json.loads(journal.read_text("utf-8").splitlines()[-1])
    value = Decimal(line["order_value"]).scaleb(case["q"] + case["p"], WIDE)
    qty = int(desk.venue.handed[0].qty.scaleb(case["q"], WIDE))
    whole = qty == case["qty"]
    return {"outcome": "sent whole" if whole else "sent cut", "qty": qty, "value": int(value)}


@contextmanager
def answers() -> Iterator[Any]:
    """Answers case after case; the files need not reach the disk, which takes half the time."""
    desk, fsync = Desk(NextVenue), os.fsync
    count = 0
    os.fsync = lambda number: None

    def answer(case: Case) -> Answer:
        nonlocal desk, count
        count += 1
        if count % Desk.ORDERS == 0:
            desk.close()
            desk = Desk(NextVenue)
        if case["kind"] == "run_cap":
            return run_cap(desk, case)
        return submit(desk, case)

    try:
        yield answer
    finally:
        os.fsync = fsync
        desk.close()


def main(words: list[str]) -> None:
    logging.disable(logging.WARNING)
    if words:
        other = {"run": draw_run, "tight": draw_tight}.get(words[0])
        one, words = (draw, words) if other is None else (other, words[1:])
        rng = random.Random(int(words[1]))  # noqa: S311 - cases, not secrets
        for _ in range(int(words[0])):
            sys.stdout.write(json.dumps(one(rng), separators=(",", ":")) + "\n")
        return
    with answers() as answer:
        for line in sys.stdin:
            sys.stdout.write(json.dumps(answer(json.loads(line)), separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
