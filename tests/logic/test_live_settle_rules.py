"""The rules of FINAL-5702 on the real code: an order without a known result is settled by reading.

``LIV-R11``: "not at the venue" needs two late answers "no such order". ``LIV-R12``: settling sends
``GET`` requests only. ``LIV-R13``: a venue without client ids is asked by content, and an answer that
fits two orders is none (Spec 33 section 14.9).

LIV-R11 draws the answers, the length of each read and the jumps of the clock, and works out from what
the venue was asked, and when, whether the order may be called absent. LIV-R12 runs the real connector
classes under the real service and the demo guard's client: a transport between them and the
repository's venue mocks records every request. No test opens a socket.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors import registry
from vector_trading.connectors.credentials import AccountDocument, MemoryStore
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS
from vector_trading.connectors.errors import (
    ConnectorError,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.send_journal import Reservation
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.connectors.venues.binance import testing as binance
from vector_trading.connectors.venues.dnse import testing as dnse
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal, _check
from vector_trading.services.live_session_base import CLOCK, UNSETTLED, Files, SessionRefused
from vector_trading.services.live_settle import settle

SENT = datetime(2026, 1, 5, 10, tzinfo=UTC)
LATE, GAP = timedelta(seconds=90), timedelta(seconds=10)


def seconds(number: float) -> timedelta:
    return timedelta(seconds=number)


# -- LIV-R11 ----------------------------------------------------------------------------------------

KEY = "binance-demo:main"
REF = AccountRef.parse(KEY)
ACCOUNT = AccountDocument(
    connector=REF.connector,
    account=REF.account,
    environment=Environment.SANDBOX,
    created_at=SENT,
    updated_at=SENT,
)
STATE = {"status": "FILLED", "symbol": "BTCUSDT"}


class Step(NamedTuple):
    """One question: what the venue says, how long it takes, how far the clock jumps meanwhile."""

    answer: str
    takes: float = 0.0
    jump: float = 0.0


class Story(NamedTuple):
    """``ages``: how old each order is when the first call begins. ``steps`` are used up in turn; a
    question after the last of them gets "no such order" at once."""

    ages: tuple[float, ...]
    steps: tuple[Step, ...]
    calls: int = 1


class Question(NamedTuple):
    call: int
    order_id: str
    answer: str
    clock: datetime
    clock_after: datetime
    real: float
    real_after: float


class InMemory(Journal):
    """The session journal without its file; its lines are checked as the real one checks them."""

    def __init__(self) -> None:
        self.ref = REF
        self.lines: list[dict[str, Any]] = []

    def read(self) -> list[dict[str, Any]]:
        return list(self.lines)

    def append(self, event: Mapping[str, Any]) -> dict[str, Any]:
        line = {**event, "v": 1, "seq": len(self.lines) + 1}
        _check(line)
        self.lines.append(line)
        return line


class Scripted:
    """The connector service as ``settle`` uses it, and a time that only sleeps and reads move."""

    def __init__(self, story: Story) -> None:
        self.real, self.jumped, self.call = 0.0, 0.0, 0
        self.steps = iter(story.steps)
        self.questions: list[Question] = []
        self.accounts = 0
        self.store = MemoryStore()
        self.store.save(ACCOUNT)
        self.start = SENT + seconds(max(story.ages))
        self.sends = {
            f"o-{number}": Reservation(
                f"o-{number}",
                (self.start - seconds(age)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                None,
                {"symbol": "BTCUSDT"},
            )
            for number, age in enumerate(story.ages)
        }

    def clock(self) -> datetime:
        return self.start + seconds(self.real + self.jumped)

    async def sleep(self, length: float) -> None:
        self.real += length

    def send_journal(self, key: str) -> Any:
        assert key == KEY
        return self

    def read(self) -> dict[str, Reservation]:
        return dict(self.sends)

    async def account_snapshot(self, key: str) -> dict[str, Any]:
        self.accounts += 1
        return {"cash": "1", "positions": []}

    async def find_order(self, key: str, order_id: str) -> dict[str, Any] | None:
        step = next(self.steps, Step("none"))
        clock, real = self.clock(), self.real
        self.real += step.takes
        self.jumped += step.jump
        self.questions.append(
            Question(self.call, order_id, step.answer, clock, self.clock(), real, self.real)
        )
        if step.answer == "found":
            return {**STATE, "venue_order_id": order_id}
        if step.answer == "error":
            raise VenueUnavailable("away")
        if step.answer == "limited":
            raise RateLimited(retry_after=5)
        if step.answer in ("ambiguous", "day_over"):
            error = UnknownOrderState("words")
            error.details["reason"] = step.answer
            raise error
        return None


#: Every coroutine of a drawn case runs on this one loop: a loop of its own costs more than the case.
LOOP = asyncio.new_event_loop()


#: Read once: ``settle`` proves the account in each call, 100,000 times in the gate, and reads the
#: installed connectors for it. The proof itself is the real one, on the real class.
CONNECTORS = registry.discover()


def tell(story: Story) -> tuple[Scripted, InMemory, list[Any]]:
    """Call ``settle`` with every order, as often as the story says; its outcomes in turn."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(registry, "discover", lambda: CONNECTORS)
        return _tell(story)


def _tell(story: Story) -> tuple[Scripted, InMemory, list[Any]]:
    venue, journal = Scripted(story), InMemory()
    outcomes: list[Any] = []
    for venue.call in range(story.calls):
        try:
            outcomes.append(
                LOOP.run_until_complete(
                    settle(venue, KEY, venue.sends, journal, venue.clock, sleep=venue.sleep)  # type: ignore[arg-type]
                )
            )
        except SessionRefused as refusal:
            outcomes.append(refusal)
    return venue, journal, outcomes


def a_story(draw: Drawn) -> Story:
    ages = tuple(
        float(draw.choice((0, 1, 20, 79, 80, 89, 90, 91, 100, 3600)))
        for _ in range(draw.randint(1, 3))
    )
    answers = ("none", "none", "none", "none", "error", "limited", "found", "ambiguous", "day_over")
    steps = tuple(
        Step(
            draw.choice(answers),
            float(draw.choice((0, 0, 0, 1, 9, 10, 30, 59))),
            float(draw.choice((0, 0, 0, 0, -1, -9, -10, -60, -3600, 1, 9, 10, 90, 3600))),
        )
        for _ in range(draw.randint(0, 10))
    )
    return Story(ages, steps, draw.randint(1, 3))


NONE, ERROR = Step("none"), Step("error")


@every(
    drawn(a_story),
    Story((90.0,), (NONE, NONE)),
    Story((0.0,), (NONE, NONE)),
    Story((20.0,), (NONE, NONE)),
    Story((90.0,), (NONE, ERROR), calls=2),
    Story((90.0,), (NONE, ERROR, NONE, ERROR, NONE, NONE), calls=3),
    Story((90.0,), (Step("none", 0, 3600), NONE)),
    Story((90.0,), (Step("none", 0, -5), NONE)),
    Story((90.0,), (Step("none", 0, -3600), NONE), calls=2),
    Story((90.0, 90.0), (NONE, NONE, ERROR, NONE), calls=2),
    Story((90.0,), (NONE, Step("found"))),
)
def test_liv_r11_absence_needs_two_late_answers(story: Story) -> None:
    venue, journal, outcomes = tell(story)
    lines = {line["client_order_id"]: line for line in journal.lines}
    assert len(lines) == len(journal.lines)  # no order is settled twice
    for order_id, send in venue.sends.items():
        sent = datetime.fromisoformat(send.at)
        mine = [q for q in venue.questions if q.order_id == order_id]
        assert all(q.clock >= sent + LATE for q in mine)
        settled_in: int | None = None
        for call in range(story.calls):
            asked = [q for q in mine if q.call == call]
            if settled_in is not None:
                assert asked == []
                continue
            answers = [q.answer for q in asked]
            assert len(answers) <= 2 and set(answers[:-1]) <= {"none"}
            result = lines[order_id]["result"] if order_id in lines else None
            if answers and answers[-1] in ("found", "day_over"):
                settled_in = call
                assert result == {"found": "at_venue", "day_over": "day_over"}[answers[-1]]
            elif answers == ["none", "none"]:
                settled_in = call
                first, second = asked
                assert result == "not_at_venue"
                assert second.clock >= max(first.clock, first.clock_after) + GAP
                assert second.real >= first.real_after + 10
        # One answer, an error or a clock that went back settles nothing.
        assert (order_id in lines) is (settled_in is not None)
    for call, outcome in enumerate(outcomes):
        answers = [q.answer for q in venue.questions if q.call == call]
        if "ambiguous" in answers:
            assert outcome.code == UNSETTLED
        else:
            unsettled = set(venue.sends) - {line["client_order_id"] for line in outcome.lines}
            assert set(outcome.errors) == unsettled
            assert (outcome.account is None) is bool(unsettled)
            # A steady clock and a venue that answers leave nothing open.
            if all(s.jump >= 0 and s.answer not in ("error", "limited") for s in story.steps):
                assert unsettled == set()
    # Never without an end: what a call may wait for each order, and the reads.
    waited = venue.real - sum(q.real_after - q.real for q in venue.questions)
    assert waited <= story.calls * len(story.ages) * 2 * 160 + story.calls * 10


# -- LIV-R12 ----------------------------------------------------------------------------------------

ORDERS: dict[str, dict[str, str]] = {
    "binance-demo": {"symbol": "BTCUSDT", "qty": "0.001", "limit_price": "60000", "tif": "GTC"},
    "binance-sandbox": {"symbol": "BTCUSDT", "qty": "0.001", "limit_price": "60000", "tif": "GTC"},
    "dnse-sandbox": {"symbol": "ACB", "qty": "100", "limit_price": "1000000", "tif": "DAY"},
}
LOOKUP = {"binance": "/api/v3/order", "dnse": f"/accounts/{dnse.ACCOUNT_NO}/orders"}
Answer = Callable[[httpx.Request], httpx.Response]


def _raise(error: type[httpx.HTTPError]) -> Answer:
    def answer(request: httpx.Request) -> httpx.Response:
        raise error("no")

    return answer


#: What a venue may say to the question about the order instead of the truth.
FAULTS: dict[str, Answer] = {
    "timeout": _raise(httpx.ReadTimeout),
    "unreachable": _raise(httpx.ConnectError),
    "unavailable": lambda request: httpx.Response(503, json={"code": -1008, "msg": "busy"}),
    "limited": lambda request: httpx.Response(429, json={"code": -1003, "msg": "slow"}),
    "refused": lambda request: httpx.Response(401, json={"code": -2015, "msg": "key"}),
    "late": lambda request: httpx.Response(400, json={"code": -1021, "msg": "time"}),
    "moved": lambda request: httpx.Response(307, headers={"location": "https://example.com/"}),
    "garbled": lambda request: httpx.Response(200, text='{"orders": [{"id": 10'),
    "empty": lambda request: httpx.Response(200),
    "other": lambda request: httpx.Response(200, json={"orders": None, "orderId": "x"}),
}


class Venue:
    """A demo account on its venue mock, with every request recorded on the way."""

    def __init__(self, home: Path, connector: str = "binance-demo") -> None:
        self.connector, self.key = connector, f"{connector}:main"
        self.binance = connector.startswith("binance")
        self.mock: Any = binance.BinanceMock() if self.binance else dnse.DnseMock()
        self.clock: Callable[[], datetime] = (
            self.mock.client_clock if self.binance else self.mock.clock
        )
        self.home = home
        self.store = MemoryStore()
        self.requests: list[tuple[str, str, str]] = []
        #: The answers of the next questions about an order; ``None`` lets the mock answer.
        self.answers: list[Answer | None] = []
        #: What happens to an order request: ``taken``, ``lost`` (taken, no answer) or ``dropped``.
        self.order_goes = "taken"
        self.slept = 0.0

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.host, request.url.path))
        path = request.url.path
        if request.method == "GET" and path == LOOKUP["binance" if self.binance else "dnse"]:
            answer = self.answers.pop(0) if self.answers else None
            if answer is not None:
                return answer(request)
        if request.method == "POST" and path.endswith(("/order", "/orders")):
            if self.order_goes == "dropped":
                raise httpx.ConnectTimeout("no")
            answered = self.mock.handler(request)
            assert answered.status_code == 200, answered.text  # a refused order is not a lost one
            if self.order_goes == "lost":
                raise httpx.ReadTimeout("no")
            return answered
        return self.mock.handler(request)

    def writes(self) -> list[str]:
        return [method for method, _, _ in self.requests if method != "GET"]

    def advance(self, length: float) -> None:
        if self.binance:
            self.mock.server_ms += round(length * 1000)
        else:
            self.mock.clock.advance(seconds(length))

    async def sleep(self, length: float) -> None:
        self.slept += length
        self.advance(length)

    def service(self, **changes: Any) -> ConnectorService:
        """A process of its own: only the home, the stored account and the venue are shared."""
        given: dict[str, Any] = {
            "store": self.store,
            "clock": self.clock,
            "demo_only": True,
            "demo_transport": httpx.MockTransport(self.handle),
        }
        return ConnectorService(self.home, **(given | changes))

    async def sign_in(self) -> None:
        async with self.service() as service:
            keys = binance.API_KEY, binance.API_SECRET
            if not self.binance:
                keys = dnse.API_KEY, dnse.API_SECRET
            service.add_account(
                self.key,
                fields=dict(zip(("api_key", "api_secret"), keys, strict=True)),
                max_order_value="1000000000000",
                caps_currency="USDT" if self.binance else "VND",
            )
        await self.sign_in_again()

    async def sign_in_again(self) -> None:
        async with self.service() as service:
            await service.auth(self.key)
            if not self.binance:
                await service.auth(self.key, {"otp_type": "email_otp", "passcode": dnse.OTP_CODE})

    def order(self, order_id: str, **changes: str) -> dict[str, str]:
        given = {"client_order_id": order_id, "side": "BUY", "type": "LIMIT"}
        return {**given, **ORDERS[self.connector], **changes}

    async def submit(self, order_id: str, goes: str = "taken", **changes: str) -> None:
        self.order_goes = goes
        self.requests.clear()
        self.answers = []  # one that no question took would answer a read of the submit
        async with self.service() as service:
            try:
                await service.submit(self.key, self.order(order_id, **changes), dry_run=False)
            except ConnectorError as error:
                if goes == "taken" or not self.writes():
                    # Refused before the request: another story than the one that is told.
                    raise AssertionError(str(error)) from error
        self.order_goes = "taken"

    @contextmanager
    def journal(self) -> Iterator[Journal]:
        ref = AccountRef.parse(self.key)
        lock = FileLock(Files(self.home, ref).lock)
        assert lock.try_acquire()
        try:
            yield Journal(self.home, ref, lock)
        finally:
            lock.release()

    async def settle(self, *ids: str, **changes: Any) -> Any:
        """``settle`` in a new process; its answer, or its refusal."""
        with self.journal() as journal:
            async with self.service() as service:
                try:
                    return await settle(
                        service, self.key, ids, journal, self.clock, sleep=self.sleep, **changes
                    )
                except SessionRefused as refusal:
                    return refusal


ANSWERS = tuple(itertools.product((None, *FAULTS), (None, "unavailable", "empty")))


@pytest.mark.parametrize("goes", ["lost", "dropped"])
@pytest.mark.parametrize("connector", ORDERS)
def test_liv_r12_settling_only_reads(tmp_path: Path, connector: str, goes: str) -> None:
    """Every answer to the first question and three to the second, for an order that is at the venue
    and one that is not; then a venue that answers."""
    there = "at_venue" if goes == "lost" else "not_at_venue"

    async def run() -> None:
        venue = Venue(tmp_path, connector)
        await venue.sign_in()
        for number, answers in enumerate(ANSWERS, start=1):
            order_id = f"bar-{number}"
            # A quantity of its own: DNSE tells the orders of these stories apart by it.
            size = str(number * Decimal(ORDERS[connector]["qty"]))
            await venue.submit(order_id, goes, qty=size)
            venue.advance(1)
            venue.requests.clear()
            venue.answers = [None if name is None else FAULTS[name] for name in answers]
            for _ in range(3):
                answer = await venue.settle(order_id)
                assert not isinstance(answer, SessionRefused), (answers, str(answer))
                if answer.lines:
                    break
                assert set(answer.errors) == {order_id}, answers
            assert [line["result"] for line in answer.lines] == [there]
            assert answer.account["positions"] is not None
            await venue.settle(order_id)  # settled already: nothing is asked again
            assert venue.requests
            assert venue.writes() == [], answers
            assert {host for _, host, _ in venue.requests} == {DEMO_ENDPOINTS[connector]}

    asyncio.run(run())


# -- LIV-R13 ----------------------------------------------------------------------------------------

ASKED = OrderRequest(
    client_order_id="mine",
    symbol="ACB",
    side=Side.BUY,
    type=OrderType.LIMIT,
    qty=Decimal("100"),
    limit_price=Decimal("25000"),
)
#: The venue's day of the send, 10:00 in Vietnam.
NOON = datetime(2026, 3, 24, 3, tzinfo=UTC)


def a_row(number: int, **changes: Any) -> dict[str, Any]:
    """The order that was sent, as DNSE lists it, taken 1 s after the send."""
    row = dict(dnse.fixture("order")["detail"])
    at = (NOON + seconds(1)).isoformat().replace("+00:00", "Z")
    row.update(id=number, price=25000, createdDate=at, modifiedDate=at)
    return row | changes


def book(*rows: dict[str, Any]) -> dict[str, Any]:
    return {"orders": list(rows), "totalPages": 1, "totalRecords": len(rows)}


BEFORE = (NOON - seconds(1)).isoformat()
#: What the book holds, which of its orders this home knows, and the answer: DNSE's id of the order,
#: ``None`` for "no such order", or the reason of ``ORDER_UNKNOWN``.
TABLE: dict[str, tuple[tuple[dict[str, Any], ...], tuple[str, ...], str | None]] = {
    "one": ((a_row(1),), (), "1"),
    "none": ((), (), None),
    "two": ((a_row(1), a_row(2)), (), "ambiguous"),
    "three": ((a_row(1), a_row(2), a_row(3)), (), "ambiguous"),
    "two, one filled": ((a_row(1), a_row(2, orderStatus="Filled")), (), "ambiguous"),
    "one that is over": ((a_row(1, orderStatus="Canceled"),), (), "1"),
    "one that DNSE refused": ((a_row(1, orderStatus="Rejected"),), (), "1"),
    "another symbol": ((a_row(1, symbol="HPG"),), (), None),
    "another side": ((a_row(1, side="NS"),), (), None),
    "another quantity": ((a_row(1, quantity=200),), (), None),
    "another price": ((a_row(1, price=25001),), (), None),
    "a market order": ((a_row(1, orderType="MTL"),), (), None),
    # Not the word that was sent, but no proof of another order either.
    "a type that is not known": ((a_row(1, orderType="NEW_WORD"),), (), "1"),
    "older than the send": ((a_row(1, createdDate=BEFORE),), (), None),
    "at the moment of the send": ((a_row(1, createdDate=NOON.isoformat()),), (), "1"),
    "older, and the order": ((a_row(1, createdDate=BEFORE), a_row(2)), (), "2"),
    "one that this home knows": ((a_row(1),), ("1",), None),
    "a known one, and the order": ((a_row(1), a_row(2)), ("1",), "2"),
    "a known one, and two": ((a_row(1), a_row(2), a_row(3)), ("1",), "ambiguous"),
    # The rule takes it: nothing at DNSE tells an equal order of another program from ours.
    "one of another program": ((a_row(7, loanPackageId=1),), (), "7"),
}


async def ask(answer: Callable[[], Any], known: tuple[str, ...] = ()) -> str | None:
    """The answer of the real connector for ``ASKED``, sent at ``NOON`` and asked 90 s later."""
    clock = dnse.MockClock()
    clock.advance(NOON + LATE - clock())

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path == "/accounts":
            return httpx.Response(200, json=dnse.fixture("accounts")["response"]["body"])
        return httpx.Response(200, json=answer())

    keys = {"api_key": dnse.API_KEY, "api_secret": dnse.API_SECRET}
    config = ConnectorConfig("dnse-sandbox", "main", Environment.SANDBOX, fields=keys)
    async with httpx.AsyncClient(
        base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(handle)
    ) as client:
        connector = DnseSandbox(config, http=client, clock=clock)
        await connector.connect()
        kept = {"token": dnse.TOKEN, "key": connector._key_mark(), "otp_type": "email_otp"}
        assert connector.restore_session(kept, clock() + timedelta(hours=1))
        connector.remember_orders({f"known-{venue_id}": (venue_id, ASKED) for venue_id in known})
        try:
            state = await connector.find_order(ASKED, NOON)
        except UnknownOrderState as unclear:
            return str(unclear.details["reason"])
        if state is not None:
            assert state.client_order_id == "mine"
        return None if state is None else state.venue_order_id


@pytest.mark.parametrize("name", TABLE)
def test_liv_r13_one_match_or_no_answer(name: str) -> None:
    rows, known, expected = TABLE[name]
    for order in itertools.permutations(rows):
        assert asyncio.run(ask(lambda order=order: book(*order), known)) == expected


def test_the_clock_code_is_the_one_of_the_session() -> None:
    """A clock that went back so far that the wait would not end: said, not waited for."""
    _, journal, (outcome,) = tell(Story((90.0,), (Step("none", 0, -3600),)))
    assert [error.code for error in outcome.errors.values()] == [CLOCK]
    assert journal.lines == []
