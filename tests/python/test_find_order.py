"""``find_order`` and ``live_settle.settle`` (Spec 33 sections 5.3 and 14.9): what became of an order
without a known result, by reading only.

The rules LIV-R11, LIV-R12 and LIV-R13 have their own tests in ``tests/logic``. These are the cases
around them: what each venue answers, what a person or the runner sees, and what is on disk. The
connectors are the real ones over the mocks of their venues; no test contacts a venue.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from logic.test_live_settle_rules import Venue, a_row, book, seconds

from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS
from vector_trading.connectors.errors import (
    ConnectorConfigError,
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
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.connectors.venues.binance.base import BinanceBase
from vector_trading.connectors.venues.binance.demo import BinanceDemo
from vector_trading.connectors.venues.dnse import testing as dnse
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal, unanswered
from vector_trading.services.live_session_base import UNSETTLED, SessionRefused
from vector_trading.services.live_settle import settle

BOTH = ("binance-demo", "dnse-sandbox")
VENUES = ("binance-demo", "binance-sandbox", "dnse-sandbox")


async def opened(home: Path, connector: str) -> Venue:
    venue = Venue(home, connector)
    await venue.sign_in()
    return venue


async def sent(home: Path, connector: str, goes: str = "lost") -> Venue:
    """A venue that was handed the order ``bar-1`` a minute and a half ago."""
    venue = await opened(home, connector)
    await venue.submit("bar-1", goes)
    venue.advance(90)
    venue.requests.clear()
    return venue


async def find(venue: Venue, order_id: str = "bar-1", **service: Any) -> Any:
    """``find_order`` in a new process; its answer, or its error."""
    async with venue.service(**service) as connectors:
        try:
            return await connectors.find_order(venue.key, order_id)
        except ConnectorError as error:
            return error


def on_venue(venue: Venue) -> dict[str, Any]:
    """The one order the venue holds, to be changed in place."""
    (row,) = venue.mock._orders.values()
    return row


def files(home: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(home)): path.read_bytes()
        for path in sorted(home.rglob("*"))
        if path.is_file()
    }


# -- the service: which order, on which account ------------------------------------------------------


@pytest.mark.parametrize("connector", VENUES)
def test_an_order_whose_answer_was_lost_is_found_with_its_venue_id(
    tmp_path: Path, connector: str
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        state = await find(venue)
        assert state["client_order_id"] == "bar-1"
        row = on_venue(venue)
        assert state["venue_order_id"] == str(row["orderId" if venue.binance else "id"])
        assert venue.writes() == []

    asyncio.run(run())


@pytest.mark.parametrize("connector", VENUES)
def test_an_order_that_never_arrived_is_none(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector, "dropped")
        assert await find(venue) is None
        assert venue.writes() == []

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_a_halted_account_is_read_and_nothing_is_written(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        async with venue.service() as service:
            service.halt(venue.key, "test")
            audit = service.audit(venue.key).read()
            journal = files(tmp_path)
            assert (await service.find_order(venue.key, "bar-1"))["client_order_id"] == "bar-1"
            assert service.halted(venue.key)
            assert service.audit(venue.key).read() == audit
        # Neither the audit, nor the send journal, nor another file of the account.
        assert files(tmp_path) == journal
        answer = await venue.settle("bar-1")
        assert [line["result"] for line in answer.lines] == ["at_venue"]

    asyncio.run(run())


@pytest.mark.parametrize("demo_only", [True, False])
@pytest.mark.parametrize("connector", VENUES)
def test_the_question_goes_to_the_demo_host_only(
    tmp_path: Path, connector: str, demo_only: bool
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        assert isinstance(await find(venue, demo_only=demo_only), dict)
        assert {host for _, host, _ in venue.requests} == {DEMO_ENDPOINTS[connector]}

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_demo_only_mode_refuses_the_question_for_another_account(
    tmp_path: Path, connector: str
) -> None:
    """The checks are those of every other read: the same refusal as ``open_orders``."""

    async def run() -> None:
        venue = await sent(tmp_path, connector)

        class Elsewhere(BinanceDemo if venue.binance else DnseSandbox):  # type: ignore[misc]
            base_urls: ClassVar = {Environment.SANDBOX: "https://example.com"}

        async def both_refused(**given: Any) -> None:
            refused = await find(venue, **given)
            async with venue.service(**given) as service:
                with pytest.raises(ConnectorError) as other:
                    await service.open_orders(venue.key)
            assert (refused.code, str(refused)) == (other.value.code, str(other.value))
            assert venue.requests == []

        await both_refused(connectors={connector: Elsewhere})
        document = venue.store.load(connector, "main")
        assert document is not None
        venue.store.save(replace(document, environment=Environment.LIVE))
        await both_refused()

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_a_connector_without_the_read_says_so(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)

        class Without(BinanceDemo if venue.binance else DnseSandbox):  # type: ignore[misc]
            find_order = None

        old = {"connectors": {connector: Without}}
        error = await find(venue, **old)
        assert isinstance(error, ConnectorConfigError)
        assert (error.code, error.field) == ("CONNECTOR_CONFIG", "find_order")
        assert venue.requests == []
        with venue.journal() as journal:
            async with venue.service(**old) as service:
                given = (service, venue.key, ["bar-1"], journal, venue.clock)
                with pytest.raises(SessionRefused) as refused:
                    await settle(*given, sleep=venue.sleep)
            assert journal.read() == []
        assert refused.value.code == UNSETTLED
        assert refused.value.details["orders"] == {"bar-1": "find_order"}
        assert venue.requests == []

    asyncio.run(run())


@pytest.mark.parametrize("order_id", ["never-sent", "BAR-1", "bar-1 ", " bar-1", "bar", ""])
@pytest.mark.parametrize("connector", BOTH)
def test_an_id_that_was_not_handed_over_is_not_asked_for(
    tmp_path: Path, connector: str, order_id: str
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        error = await find(venue, order_id)
        assert isinstance(error, UnknownOrderState)
        assert error.details["reason"] == "not_in_journal"
        refused = await venue.settle(order_id)
        assert refused.code == UNSETTLED
        assert refused.details["orders"] == {order_id: "not_in_journal"}
        assert venue.requests == []

    asyncio.run(run())


@pytest.mark.parametrize("change", ["none", "broken", "infinite", "no price", "another"])
def test_a_send_journal_line_without_its_order_is_not_asked_for(
    tmp_path: Path, change: str
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        async with venue.service() as service:
            journal = service.send_journal(venue.key)
            line = journal.read()["bar-1"]
            request = {
                "none": None,
                "broken": {**line.request, "qty": "NaN"},  # type: ignore[dict-item]
                "infinite": {**line.request, "limit_price": "Infinity"},  # type: ignore[dict-item]
                "no price": {**line.request, "limit_price": "words"},  # type: ignore[dict-item]
                "another": {**line.request, "client_order_id": "bar-2"},  # type: ignore[dict-item]
            }[change]
            changed = type(line)(line.client_order_id, line.at, line.order_value, request)
            service.send_journal = lambda key: type(
                "J", (), {"read": lambda _: {"bar-1": changed}}
            )()  # type: ignore[method-assign,assignment]
            with pytest.raises(UnknownOrderState) as error:
                await service.find_order(venue.key, "bar-1")
        assert error.value.details["reason"] == "no_content"
        assert venue.requests == []

    asyncio.run(run())


def test_a_submit_under_way_is_waited_for_and_never_overtaken(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        (path,) = [path for path in tmp_path.rglob("*.lock") if "main" in path.name][:1]
        other = FileLock(path)
        assert other.try_acquire()
        try:
            busy = await find(venue, lock_wait=0.1)
        finally:
            other.release()
        assert isinstance(busy, RateLimited)
        assert venue.requests == []
        assert isinstance(await find(venue, lock_wait=0.1), dict)

    asyncio.run(run())


def test_the_account_is_free_while_the_venue_is_asked(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        locks: list[bool] = []

        def look(request: httpx.Request) -> httpx.Response:
            for path in tmp_path.rglob("*.lock"):
                lock = FileLock(path)
                locks.append(lock.try_acquire())
                lock.release()
            return venue.mock.handler(request)

        venue.answers = [look]
        assert isinstance(await find(venue), dict)
        assert locks and all(locks)

    asyncio.run(run())


@pytest.mark.parametrize("wrong", ["a dict", "another id", "no venue id"])
def test_an_answer_of_a_connector_that_names_no_order_is_refused(
    tmp_path: Path, wrong: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        real = BinanceBase.find_order

        async def find_order(self: BinanceBase, order: OrderRequest, sent_at: datetime) -> Any:
            state = await real(self, order, sent_at)
            assert state is not None
            if wrong == "a dict":
                return state.to_dict()
            if wrong == "another id":
                return replace(state, client_order_id="bar-2")
            return replace(state, venue_order_id="")

        monkeypatch.setattr(BinanceBase, "find_order", find_order)
        error = await find(venue)
        assert (error.code, error.field) == ("CONNECTOR_CONFIG", "find_order")
        assert (await venue.settle("bar-1")).code == UNSETTLED

    asyncio.run(run())


# -- Binance: what an answer says --------------------------------------------------------------------


def refusal(status: int, code: int) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, json={"code": code, "msg": "words"})


@pytest.mark.parametrize(
    ("status", "code", "answer"),
    [
        (400, -2013, None),
        (400, -2011, None),
        (400, -2026, "archived"),
        (400, -1100, ConnectorError),
        (400, -1121, ConnectorError),
        (401, -2015, ConnectorError),
        (418, -1003, RateLimited),
        (429, -1003, RateLimited),
        (500, -1000, VenueUnavailable),
        (503, -1008, VenueUnavailable),
        (504, -1007, VenueUnavailable),
        (404, 0, ConnectorError),
        (400, 2013, ConnectorError),
    ],
)
def test_only_the_words_no_such_order_are_none(
    tmp_path: Path, status: int, code: int, answer: Any
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        venue.answers = [refusal(status, code)]
        got = await find(venue)
        if answer is None:
            assert got is None
        elif isinstance(answer, str):
            assert got.details["reason"] == answer
            venue.answers = [refusal(status, code)]
            assert (await venue.settle("bar-1")).details["orders"] == {"bar-1": answer}
        else:
            assert isinstance(got, answer)

    asyncio.run(run())


@pytest.mark.parametrize(
    "change",
    [
        {"side": "SELL"},
        {"symbol": None},
        {"origQty": "0.002"},
        {"price": "60000.01"},
        {"type": "MARKET"},
        {"timeInForce": "IOC"},
    ],
    ids=lambda change: next(iter(change)),
)
def test_an_id_with_another_order_is_not_ours(tmp_path: Path, change: dict[str, Any]) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        other = {**on_venue(venue), **change}
        venue.answers = [lambda request: httpx.Response(200, json=other)] * 2
        error = await find(venue)
        assert isinstance(error, UnknownOrderState)
        assert error.details["reason"] == "other_order"
        refused = await venue.settle("bar-1")
        assert refused.code == UNSETTLED
        assert refused.details["orders"] == {"bar-1": "other_order"}

    asyncio.run(run())


@pytest.mark.parametrize(
    "change",
    [
        {"clientOrderId": "bar-2"},
        {"clientOrderId": "BAR-1"},
        {"clientOrderId": " bar-1"},
        {"clientOrderId": None},
        {"orderId": None},
        {"orderId": "12"},
        {"orderId": True},
        {"origQty": "NaN"},
        {"origQty": "Infinity"},
        {"origQty": "words"},
        {"origQty": None},
        {"executedQty": "NaN"},
        {"executedQty": "Infinity"},
        {"executedQty": "-0.001"},
        {"executedQty": "0.0011"},
        {"cummulativeQuoteQty": "NaN", "executedQty": "0.001"},
        {"price": "NaN"},
        {"side": "words"},
        {"updateTime": "words", "time": "words"},
    ],
    ids=str,
)
def test_a_damaged_answer_of_binance_settles_nothing(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")

        def changed(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={**on_venue(venue), **change})

        venue.answers = [changed, changed]
        assert await find(venue) is not None
        venue.answers = [changed, changed]
        answer = await venue.settle("bar-1")
        with venue.journal() as journal:
            assert journal.read() == []
        assert answer.errors["bar-1"].code == "VENUE_UNAVAILABLE"
        assert venue.writes() == []

    asyncio.run(run())


@pytest.mark.parametrize("body", ["null", "[]", '"words"', "7", "{}", "", "{", "[{}]", "NaN"])
@pytest.mark.parametrize("connector", BOTH)
def test_a_body_that_is_no_order_settles_nothing(tmp_path: Path, connector: str, body: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        venue.answers = [lambda request: httpx.Response(200, text=body)]
        answer = await venue.settle("bar-1")
        assert answer.lines == () and answer.account is None
        assert isinstance(answer.errors["bar-1"], ConnectorError)

    asyncio.run(run())


@pytest.mark.parametrize(
    "status", ["NEW", "PARTIALLY_FILLED", "FILLED", "CANCELED", "REJECTED", "EXPIRED", "NEW_WORD"]
)
def test_an_order_in_any_state_is_at_the_venue_and_an_open_one_is_listed(
    tmp_path: Path, status: str
) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        on_venue(venue)["status"] = status
        answer = await venue.settle("bar-1")
        assert [line["result"] for line in answer.lines] == ["at_venue"]
        assert answer.lines[0]["venue_order_id"] == str(on_venue(venue)["orderId"])
        still = status in ("NEW", "PARTIALLY_FILLED", "NEW_WORD")
        assert [state["client_order_id"] for state in answer.open] == ["bar-1"] * still
        if still:
            assert answer.open[0]["status"] == (status if status != "NEW_WORD" else "UNKNOWN")
        assert answer.errors == {}

    asyncio.run(run())


@pytest.mark.parametrize("length", [36, 37, 38])
@pytest.mark.parametrize("connector", ["binance-demo", "binance-sandbox"])
def test_a_long_id_is_asked_for_as_it_was_sent_and_keeps_its_name(
    tmp_path: Path, connector: str, length: int
) -> None:
    """Binance takes 36 characters and the ids of ``vth live run`` have 38: the question carries the
    shortened id, the answer the core's. Every service here is a new process with a connector that
    has sent nothing."""
    order_id = f"{connector}-main-".ljust(length, "7")
    assert len(order_id) == length

    async def run() -> None:
        venue = await opened(tmp_path, connector)
        await venue.submit(order_id, "lost")
        venue.advance(90)
        posted = on_venue(venue)["clientOrderId"]
        assert len(posted) <= 36 and (posted == order_id) is (length == 36)
        asked: list[str] = []

        def look(request: httpx.Request) -> httpx.Response:
            assert request.method == "GET"
            asked.append(request.url.params["origClientOrderId"])
            return venue.mock.handler(request)

        venue.answers = [look]
        state = await find(venue, order_id)
        assert state["client_order_id"] == order_id
        venue.answers = [look]
        answer = await venue.settle(order_id)
        assert [(line["client_order_id"], line["result"]) for line in answer.lines] == [
            (order_id, "at_venue")
        ]
        assert [state["client_order_id"] for state in answer.open] == [order_id]
        assert asked == [posted, posted]

    asyncio.run(run())


# -- DNSE: the order book of the day ------------------------------------------------------------------

VIETNAM = timezone(timedelta(hours=7))
TEN = datetime(2026, 3, 24, 10, tzinfo=VIETNAM)
ASKED_AT = TEN + seconds(90)


def an_order(order_id: str = "mine") -> OrderRequest:
    return OrderRequest(
        client_order_id=order_id,
        symbol="ACB",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("100"),
        limit_price=Decimal("25000"),
    )


class Dnse:
    """The real DNSE connector over a book that the test writes."""

    def __init__(self, now: datetime = ASKED_AT, behind: float = 0.0) -> None:
        self.now, self.behind = now.astimezone(UTC), behind
        #: The body of each page; one after the last is an error of the test.
        self.pages: list[Any] = [book()]
        self.asked: list[int] = []
        self.takes = 0.0
        self.signed_in = True

    def clock(self) -> datetime:
        return self.now

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path != "/accounts":
            self.now += seconds(self.takes)
        stamp = (self.now - seconds(self.behind)).astimezone(UTC)
        headers = {"Date": format_datetime(stamp, usegmt=True)}
        if request.url.path == "/accounts":
            body = dnse.fixture("accounts")["response"]["body"]
            return httpx.Response(200, json=body, headers=headers)
        page = int(request.url.params["pageIndex"])
        self.asked.append(page)
        return httpx.Response(200, json=self.pages[page], headers=headers)

    async def _find(self, sent_at: datetime, known: dict[str, str]) -> Any:
        keys = {"api_key": dnse.API_KEY, "api_secret": dnse.API_SECRET}
        config = ConnectorConfig("dnse-sandbox", "main", Environment.SANDBOX, fields=keys)
        async with httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(self.handle)
        ) as client:
            connector = DnseSandbox(config, http=client, clock=self.clock)
            await connector.connect()
            kept = {"token": dnse.TOKEN, "key": connector._key_mark(), "otp_type": "email_otp"}
            if self.signed_in:
                assert connector.restore_session(kept, self.now + timedelta(hours=1))
            connector.remember_orders(
                {order_id: (venue_id, an_order(order_id)) for venue_id, order_id in known.items()}
            )
            try:
                return await connector.find_order(an_order(), sent_at)
            except ConnectorError as error:
                return error

    def find(self, sent_at: datetime = TEN, known: dict[str, str] | None = None) -> Any:
        return asyncio.run(self._find(sent_at, known or {}))


def created(moment: datetime) -> dict[str, str]:
    return {"createdDate": moment.isoformat(), "modifiedDate": moment.isoformat()}


MIDNIGHT = datetime(2026, 3, 25, 0, 0, 0, tzinfo=VIETNAM)


@pytest.mark.parametrize(
    ("sent_at", "asked_at", "over"),
    [
        (MIDNIGHT - seconds(1), MIDNIGHT + seconds(1), True),
        (MIDNIGHT - seconds(1), MIDNIGHT, True),
        (MIDNIGHT - seconds(100), MIDNIGHT - seconds(1), False),
        (MIDNIGHT, MIDNIGHT + seconds(90), False),
        (MIDNIGHT + seconds(1), MIDNIGHT + seconds(91), False),
        # 07:00 in Vietnam is midnight in UTC: another UTC day, the same day at DNSE.
        (
            MIDNIGHT + timedelta(hours=6, minutes=59),
            MIDNIGHT + timedelta(hours=7, minutes=1),
            False,
        ),
        # The same UTC day, another day at DNSE.
        (MIDNIGHT - timedelta(hours=1), MIDNIGHT + timedelta(hours=1), True),
        (MIDNIGHT - timedelta(days=30), MIDNIGHT, True),
    ],
)
@pytest.mark.parametrize("zone", [UTC, VIETNAM], ids=["UTC", "UTC+7"])
def test_the_day_of_an_order_is_the_day_at_dnse(
    sent_at: datetime, asked_at: datetime, over: bool, zone: Any
) -> None:
    venue = Dnse(asked_at)
    venue.pages = [book(a_row(1, **created(sent_at + seconds(0.5))))]
    answer = venue.find(sent_at.astimezone(zone))
    if over:
        assert isinstance(answer, UnknownOrderState) and answer.details["reason"] == "day_over"
        assert venue.asked == []
    else:
        assert answer.venue_order_id == "1"


def test_a_book_that_comes_after_midnight_does_not_say_that_the_order_is_absent() -> None:
    venue = Dnse(MIDNIGHT - seconds(1))
    venue.takes = 2.0
    answer = venue.find(MIDNIGHT - seconds(100))
    assert venue.asked == [0]
    assert answer.details["reason"] == "day_over"


def test_a_send_of_tomorrow_is_a_wrong_clock() -> None:
    answer = Dnse(MIDNIGHT - seconds(1)).find(MIDNIGHT + seconds(1))
    assert (answer.code, answer.field) == ("CONNECTOR_CONFIG", "clock")


def test_an_order_of_the_day_before_is_settled_as_over(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, "dnse-sandbox")
        venue.advance((MIDNIGHT - venue.clock()).total_seconds() - 1)
        await venue.sign_in_again()
        await venue.submit("bar-1", "lost")
        venue.requests.clear()
        answer = await venue.settle("bar-1")
        assert [(line["result"], line["venue_order_id"]) for line in answer.lines] == [
            ("day_over", None)
        ]
        assert answer.open == () and answer.account is not None
        assert venue.writes() == []

    asyncio.run(run())


@pytest.mark.parametrize(
    "change",
    [
        {"id": None},
        {"id": ""},
        {"id": "1 "},
        {"id": " 1"},
        {"id": "1/2"},
        {"id": True},
        {"id": 1.5},
        {"id": "x" * 65},
        {"symbol": None},
        {"symbol": "acb"},
        {"symbol": "ACB "},
        {"side": "words"},
        {"quantity": "NaN"},
        {"quantity": None},
        {"quantity": "Infinity"},
        {"price": "NaN"},
        {"price": "-Infinity"},
        {"fillQuantity": "NaN"},
        {"fillQuantity": 101},
        {"fillQuantity": -1},
        {"createdDate": "words"},
        {"createdDate": None},
        {"createdDate": 7},
    ],
    ids=str,
)
def test_a_damaged_order_in_the_book_settles_nothing(change: dict[str, Any]) -> None:
    """It could be the order that is looked for, so the answer is an error, never ``None``."""
    venue = Dnse()
    venue.pages = [book(a_row(1, **change))]
    answer = venue.find()
    assert isinstance(answer, VenueUnavailable), answer
    venue.pages = [book(a_row(1, **change), a_row(2))]
    assert isinstance(venue.find(), VenueUnavailable)


A_PAGE = [a_row(number, symbol="HPG") for number in range(1, 101)]


@pytest.mark.parametrize(
    "pages",
    [
        [None],
        [[]],
        [{}],
        [{"orders": None}],
        [{"orders": {}}],
        [{"orders": [None], "totalPages": 1}],
        [{"orders": ["words"], "totalPages": 1}],
        [{**book(), "totalPages": "1"}],
        [{**book(), "totalPages": True}],
        [{**book(), "totalPages": -1}],
        [{**book(), "totalPages": 101}],
        [{**book(), "totalPages": 10**30}],
        [{**book(), "totalRecords": 1}],
        [{**book(), "totalPages": 2}, book()],
        [{**book(*A_PAGE), "totalPages": 2, "totalRecords": 101}, {**book(), "totalPages": 2}],
        [{"orders": A_PAGE}],
    ],
    ids=range(16),
)
def test_a_book_that_is_not_whole_settles_nothing(pages: list[Any]) -> None:
    venue = Dnse()
    venue.pages = pages
    assert isinstance(venue.find(), VenueUnavailable)


def test_an_order_on_a_later_page_is_found() -> None:
    venue = Dnse()
    both = {"totalPages": 2, "totalRecords": 101}
    venue.pages = [{**book(*A_PAGE), **both}, {**book(a_row(101)), **both}]
    assert venue.find().venue_order_id == "101"
    assert venue.asked == [0, 1]


def test_an_order_listed_twice_is_a_book_that_changed() -> None:
    venue = Dnse()
    venue.pages = [book(a_row(1), a_row(1))]
    assert isinstance(venue.find(), VenueUnavailable)
    both = {"totalPages": 2, "totalRecords": 101}
    venue.pages = [{**book(*A_PAGE), **both}, {**book(A_PAGE[-1]), **both}]
    assert isinstance(venue.find(), VenueUnavailable)


@pytest.mark.parametrize(
    ("behind", "stamped", "found"),
    [
        (0, 0, True),
        (0, -1, False),
        (30, -29, True),  # DNSE's clock is 30 s behind: it stamps a new order 30 s too early
        (30, -45, False),
        (-30, 31, True),
        (-30, 5, True),  # DNSE's clock seems ahead: never a reason to miss an order
        (-30, -1, False),
        (299, -290, True),
    ],
)
def test_the_age_of_an_order_allows_for_the_clock_of_dnse(
    behind: float, stamped: float, found: bool
) -> None:
    venue = Dnse(behind=behind)
    venue.pages = [book(a_row(1, **created(TEN + seconds(stamped))))]
    assert (venue.find() is not None) is found


def test_a_slow_answer_does_not_hide_that_the_clock_of_dnse_is_behind() -> None:
    """The time of the read is in the measured difference: 30 s behind and 20 s late looks like 10."""
    venue = Dnse(behind=30)
    venue.takes = 20.0
    venue.pages = [book(a_row(1, **created(TEN - seconds(29))))]
    assert venue.find().venue_order_id == "1"


@pytest.mark.parametrize("behind", [301, -301, 86400])
def test_clocks_that_are_far_apart_settle_nothing(behind: float) -> None:
    venue = Dnse(behind=behind)
    venue.pages = [book(a_row(1))]
    answer = venue.find()
    assert (answer.code, answer.field) == ("CONNECTOR_CONFIG", "clock")


def test_the_order_this_home_knows_by_its_id_is_the_order() -> None:
    venue = Dnse()
    venue.pages = [book(a_row(1), a_row(2), a_row(3))]
    assert venue.find(known={"2": "mine"}).venue_order_id == "2"
    assert venue.find(known={"1": "a", "2": "b"}).venue_order_id == "3"
    assert venue.find(known={"1": "a"}).details["reason"] == "ambiguous"
    assert venue.find(known={"1": "a", "2": "b", "3": "c"}) is None


def test_an_order_with_an_answer_is_never_taken_for_an_equal_one_without(tmp_path: Path) -> None:
    """The service tells the connector of each new process which orders of the book are known."""

    async def run() -> None:
        venue = await opened(tmp_path, "dnse-sandbox")
        await venue.submit("bar-1", "taken")
        await venue.submit("bar-2", "dropped")
        venue.advance(90)
        assert await find(venue, "bar-2") is None
        assert (await find(venue, "bar-1"))["venue_order_id"] == str(on_venue(venue)["id"])
        await venue.submit("bar-3", "lost")
        venue.advance(90)
        assert (await find(venue, "bar-3"))["venue_order_id"] == str(max(venue.mock._orders))

    asyncio.run(run())


def test_the_connector_of_dnse_asks_only_in_a_trading_session() -> None:
    venue = Dnse()
    venue.signed_in = False
    assert venue.find().code == "CONNECTOR_AUTH_REQUIRED"
    assert venue.asked == []


def test_dnse_is_not_asked_without_a_trading_session(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "dnse-sandbox")
        venue.advance(9 * 3600)  # the token of DNSE lives eight hours; the day at DNSE goes on
        error = await find(venue)
        assert error.code == "CONNECTOR_AUTH_REQUIRED"
        answer = await venue.settle("bar-1")
        assert answer.errors["bar-1"].code == "CONNECTOR_AUTH_REQUIRED"
        assert answer.lines == ()

    asyncio.run(run())


# -- settle: the two stories of the issue, and what happens between two calls ------------------------


@pytest.mark.parametrize("connector", VENUES)
def test_the_venue_took_the_order_and_the_answer_was_lost(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, connector)
        await venue.submit("bar-1", "lost")
        answer = await venue.settle("bar-1")
        (line,) = answer.lines
        row = on_venue(venue)
        assert (line["event"], line["client_order_id"], line["result"]) == (
            "settled",
            "bar-1",
            "at_venue",
        )
        assert line["venue_order_id"] == str(row["orderId" if venue.binance else "id"])
        assert [state["venue_order_id"] for state in answer.open] == [line["venue_order_id"]]
        assert len(venue.writes()) == 1  # the one send of the order, none by settling
        assert venue.slept == pytest.approx(90, abs=1)
        assert answer.account["cash"] is not None

    asyncio.run(run())


@pytest.mark.parametrize("connector", VENUES)
def test_the_order_never_arrived(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, connector)
        await venue.submit("bar-1", "dropped")
        venue.requests.clear()
        answer = await venue.settle("bar-1")
        (line,) = answer.lines
        assert (line["result"], line["venue_order_id"]) == ("not_at_venue", None)
        assert answer.open == () and answer.errors == {}
        reads = [path for method, _, path in venue.requests if path.endswith(("/order", "/orders"))]
        assert len(reads) == 2
        assert venue.writes() == [] and venue.mock.writes == 0
        assert venue.slept == pytest.approx(100, abs=1)

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_a_second_call_asks_nothing_and_writes_nothing(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        first = await venue.settle("bar-1")
        before = files(tmp_path)
        venue.requests.clear()
        venue.answers = [refusal(400, -2013)]
        again = await venue.settle("bar-1", "bar-1")
        assert again.lines == first.lines
        assert files(tmp_path) == before
        assert len(venue.answers) == 1  # no question was asked about the order
        assert venue.writes() == []

    asyncio.run(run())


def test_no_orders_is_the_account_only(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, "binance-demo")
        answer = await venue.settle()
        assert (answer.lines, answer.open, answer.errors) == ((), (), {})
        assert answer.account is not None and venue.slept == 0

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_the_same_question_after_each_change(tmp_path: Path, connector: str) -> None:
    """None, an error, None, found, filled: each answer is the one of that moment, and only two
    "no such order" of one call, or the order, settle it."""

    async def run() -> None:
        venue = await opened(tmp_path, connector)
        await venue.submit("bar-1", "lost")
        venue.advance(90)
        rows = dict(venue.mock._orders)
        venue.mock._orders.clear()
        assert await find(venue) is None
        venue.answers = [None, refusal(503, -1008)]
        answer = await venue.settle("bar-1")
        assert (answer.lines, set(answer.errors)) == ((), {"bar-1"})
        assert answer.account is None
        # A second "no such order" of a new call is its first: it needs one more.
        venue.answers = [None, refusal(503, -1008)]
        assert (await venue.settle("bar-1")).lines == ()
        venue.mock._orders.update(rows)
        assert (await find(venue))["status"] in ("NEW", "PENDING")
        answer = await venue.settle("bar-1")
        assert [line["result"] for line in answer.lines] == ["at_venue"]
        venue.mock._orders.clear()  # whatever the venue says later, the line stays
        answer = await venue.settle("bar-1")
        assert [line["result"] for line in answer.lines] == ["at_venue"]
        with venue.journal() as journal:
            assert len(journal.read()) == 1

    asyncio.run(run())


def test_an_order_found_by_the_second_question_is_at_the_venue(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        venue.answers = [refusal(400, -2013), None]
        answer = await venue.settle("bar-1")
        assert [line["result"] for line in answer.lines] == ["at_venue"]
        assert len(answer.open) == 1

    asyncio.run(run())


def test_two_orders_with_one_order_of_the_venue_settle_neither(tmp_path: Path) -> None:
    """DNSE got one of two equal orders and both answers were lost: which one is not known."""

    async def run() -> None:
        venue = await opened(tmp_path, "dnse-sandbox")
        await venue.submit("bar-1", "lost")
        await venue.submit("bar-2", "dropped")
        refused = await venue.settle("bar-1", "bar-2")
        assert refused.code == UNSETTLED
        assert refused.details["orders"] == {"bar-1": "ambiguous", "bar-2": "ambiguous"}
        with venue.journal() as journal:
            assert journal.read() == []

    asyncio.run(run())


def test_an_order_of_the_venue_that_is_settled_answers_for_no_other(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, "dnse-sandbox")
        await venue.submit("bar-1", "dropped")
        await venue.submit("bar-2", "lost")
        assert [line["result"] for line in (await venue.settle("bar-2")).lines] == ["at_venue"]
        refused = await venue.settle("bar-1")
        assert refused.details["orders"] == {"bar-1": "ambiguous"}
        with venue.journal() as journal:
            assert list(journal.settled()) == ["bar-2"]

    asyncio.run(run())


def test_what_is_known_is_written_before_the_refusal(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, "binance-demo")
        await venue.submit("bar-1", "lost")
        await venue.submit("bar-2", "lost", qty="0.002")
        venue.mock._orders[max(venue.mock._orders)]["side"] = "SELL"
        refused = await venue.settle("bar-1", "bar-2")
        assert refused.code == UNSETTLED
        assert refused.details["orders"] == {"bar-2": "other_order"}
        assert "bar-2" in str(refused) and "vth connectors orders binance-demo:main" in str(refused)
        with venue.journal() as journal:
            assert list(journal.settled()) == ["bar-1"]

    asyncio.run(run())


def test_a_read_of_one_order_that_fails_does_not_hold_the_others(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await opened(tmp_path, "binance-demo")
        for order_id in ("bar-1", "bar-2", "bar-3"):
            await venue.submit(order_id, "dropped" if order_id == "bar-3" else "lost")
        venue.answers = [refusal(503, -1008)]
        answer = await venue.settle("bar-1", "bar-2", "bar-3")
        assert {line["client_order_id"]: line["result"] for line in answer.lines} == {
            "bar-2": "at_venue",
            "bar-3": "not_at_venue",
        }
        assert set(answer.errors) == {"bar-1"} and answer.account is None
        answer = await venue.settle("bar-1", "bar-2", "bar-3")
        assert len(answer.lines) == 3 and answer.account is not None

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_the_account_is_read_after_the_last_question(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        await venue.settle("bar-1")
        paths = [path for _, _, path in venue.requests]
        lookup = max(n for n, path in enumerate(paths) if path.endswith(("/order", "/orders")))
        account = "/account" if venue.binance else "/balances"
        assert [path for path in paths[lookup:] if path.endswith(account)]

    asyncio.run(run())


def test_a_failed_read_of_the_account_keeps_what_was_settled(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        with venue.journal() as journal:
            async with venue.service() as service:
                real = service.account_snapshot

                async def away(target: str) -> Any:
                    raise VenueUnavailable("away")

                service.account_snapshot = away  # type: ignore[method-assign]
                given = (service, venue.key, ["bar-1"], journal, venue.clock)
                with pytest.raises(VenueUnavailable):
                    await settle(*given, sleep=venue.sleep)
                assert list(journal.settled()) == ["bar-1"]
                service.account_snapshot = real  # type: ignore[method-assign]
                assert (await settle(*given, sleep=venue.sleep)).account is not None
                assert len(journal.read()) == 1

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_a_venue_that_never_answers_ends_as_not_settled(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)

        class Hangs(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                await asyncio.Event().wait()
                raise AssertionError

        with venue.journal() as journal:
            async with venue.service(demo_transport=Hangs()) as service:
                given = (service, venue.key, ["bar-1"], journal, venue.clock)
                answer = await asyncio.wait_for(
                    settle(*given, sleep=venue.sleep, read_seconds=0.2), timeout=20
                )
        assert answer.errors["bar-1"].code == "VENUE_UNAVAILABLE"
        assert answer.lines == () and answer.account is None

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_a_huge_answer_ends_as_not_settled(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        huge = b'{"orders": [' + b'{"id": 1},' * 500_000 + b"{}]}"
        venue.answers = [lambda request: httpx.Response(200, content=huge)]
        answer = await asyncio.wait_for(venue.settle("bar-1"), timeout=30)
        assert answer.errors["bar-1"].code == "VENUE_UNAVAILABLE"
        assert len(str(answer.errors["bar-1"])) < 500
        assert answer.lines == ()

    asyncio.run(run())


def test_a_live_account_is_refused_before_anything_is_read(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        document = venue.store.load("binance-demo", "main")
        assert document is not None
        venue.store.save(replace(document, environment=Environment.LIVE))
        # Without the demo-only mode: settling proves the account itself.
        with venue.journal() as journal:
            async with venue.service(demo_only=False) as service:
                given = (service, venue.key, ["bar-1"], journal, venue.clock)
                with pytest.raises(SessionRefused) as refused:
                    await settle(*given, sleep=venue.sleep)
        assert refused.value.code == "LIVE_SESSION_DEMO_ONLY"
        assert venue.requests == [] and venue.slept == 0

    asyncio.run(run())


def test_the_journal_of_another_account_is_a_mistake_of_the_caller(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        other = Journal(tmp_path, AccountRef.parse("binance-demo:other"))
        async with venue.service() as service:
            with pytest.raises(ValueError, match="binance-demo:other"):
                await settle(service, venue.key, ["bar-1"], other, venue.clock)
        assert venue.requests == []

    asyncio.run(run())


def test_the_line_belongs_to_the_session_of_the_journal(tmp_path: Path) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, "binance-demo")
        await venue.submit("bar-2", "lost", qty="0.002")
        with venue.journal() as journal:
            assert (await _settle_in(venue, journal, "bar-1")).lines[0]["session"] == "none"
            journal.append({"at": "2026-03-24T03:00:00Z", "session": "s-7", "event": "started"})
            assert (await _settle_in(venue, journal, "bar-2")).lines[0]["session"] == "s-7"

    asyncio.run(run())


async def _settle_in(venue: Venue, journal: Journal, *ids: str) -> Any:
    async with venue.service() as service:
        return await settle(service, venue.key, ids, journal, venue.clock, sleep=venue.sleep)


@pytest.mark.parametrize("connector", BOTH)
def test_the_runners_orders_without_an_answer_are_settled(tmp_path: Path, connector: str) -> None:
    """The ids come from ``live_journal.unanswered``, and settling leaves it empty."""

    async def run() -> None:
        venue = await opened(tmp_path, connector)
        lost, answered = f"{connector}-main-1-a", f"{connector}-main-2-a"
        await venue.submit(lost, "lost")
        size = "200" if connector == "dnse-sandbox" else "0.002"
        await venue.submit(answered, "taken", qty=size)

        def open_ids(service: ConnectorService, journal: Journal) -> list[str]:
            sends = service.send_journal(venue.key).read()
            return unanswered(sends, service.audit(venue.key).read(), journal)

        with venue.journal() as journal:
            async with venue.service() as service:
                ids = open_ids(service, journal)
                assert ids == [lost]
                answer = await settle(
                    service, venue.key, ids, journal, venue.clock, sleep=venue.sleep
                )
                assert [line["result"] for line in answer.lines] == ["at_venue"]
                assert open_ids(service, journal) == []

    asyncio.run(run())


@pytest.mark.parametrize("connector", BOTH)
def test_no_error_shows_a_key_or_the_account_number(tmp_path: Path, connector: str) -> None:
    async def run() -> None:
        venue = await sent(tmp_path, connector)
        document = venue.store.load(connector, "main")
        assert document is not None
        secret = [*document.fields.values(), dnse.ACCOUNT_NO, dnse.TOKEN, dnse.OTP_CODE]
        words = " ".join(secret)
        for status in (200, 400, 401, 403, 404, 500):
            venue.answers = [
                lambda request, status=status: httpx.Response(
                    status, json={"code": -1, "msg": words, "message": words, "orders": words}
                )
            ]
            answer = await venue.settle("bar-1")
            text = repr({k: (str(e), e.details) for k, e in answer.errors.items()})
            assert answer.lines == ()
            assert not [value for value in secret if value in text]

    asyncio.run(run())
