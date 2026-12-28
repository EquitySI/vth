"""An order that ends before its line in the send journal is not sent, and one that ends after it is
(Spec 33 section 5.6), on the real ``ConnectorService``: ``SEND-R4`` to ``SEND-R8``.

The connector is ``Shop``: every call is an HTTP request over the client the core gives it, counted
below ``httpx``, and no test opens a socket. It refuses an order for a reason of its own in
``check_order`` and in ``submit``, as a real one does. Each expected answer is worked out here from the
drawn story, never by the code that is tested.
"""

from __future__ import annotations

import asyncio
import math
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, NamedTuple

import httpx
import pytest
from hypothesis import Phase, given, settings
from python.order_double import LIMIT_BUY, T0, OrderDouble, Recording, order_double, stored_account

from logic.caps_cases import MEMORY, RUN
from logic.every import AT_ONCE, CASES, Drawn, drawn
from vector_trading.connectors import errors
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError, ConstraintViolation
from vector_trading.connectors.models import Constraints, Environment, OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService

SANDBOX = Environment.SANDBOX
SHOP, TARGET = "dnse-sandbox", "dnse-sandbox:main"
VALUE = Decimal(20)  # what an order of these tests is worth: 0.001 at 20000


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a power cut, so a file need not reach the disk."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


# -- what can go wrong --------------------------------------------------------------------------------


class Strange(ConnectorError):
    """A refusal of a class that the core does not know."""

    code = "STRANGE"


class Struck(BaseException):
    """An interruption that is no class of Python."""


#: A new error each time: one that is raised again keeps every frame it passed.
TROUBLES: dict[str, Callable[[], BaseException]] = {
    "ConnectorError": lambda: ConnectorError("no"),
    "ConnectorNotFound": lambda: errors.ConnectorNotFound("shop"),
    "ConnectorEnvironmentUnavailable": lambda: errors.ConnectorEnvironmentUnavailable(
        "shop", "LIVE", served=()
    ),
    "ConnectorConfigError": lambda: errors.ConnectorConfigError("no", field="symbol"),
    "AuthRequired": lambda: errors.AuthRequired(message="sign in"),
    "AuthFailed": lambda: errors.AuthFailed("no"),
    "ChallengeExpired": lambda: errors.ChallengeExpired(),
    "RateLimited": lambda: errors.RateLimited(retry_after=1),
    "OrderRejected": lambda: errors.OrderRejected("no", venue_code="NO"),
    "DuplicateOrder": lambda: errors.DuplicateOrder("no"),
    "ConstraintViolation": lambda: ConstraintViolation("reduce_only is not available here"),
    "AccountHalted": lambda: errors.AccountHalted("no", reason="venue_halt"),
    "VenueUnavailable": lambda: errors.VenueUnavailable("no answer in time"),
    "UnknownOrderState": lambda: errors.UnknownOrderState("nobody knows"),
    "CallerGone": lambda: errors.CallerGone("no", client_order_id="?"),
    "an unknown refusal": lambda: Strange("no"),
    "ValueError": lambda: ValueError("no"),
    "RuntimeError": lambda: RuntimeError("no"),
    "a group": lambda: ExceptionGroup("no", [ValueError("no")]),
    "a time limit": lambda: TimeoutError(),
    "a time limit of httpx": lambda: httpx.ReadTimeout("no"),
    "no connection": lambda: httpx.ConnectError("no"),
    "a cancelled call": lambda: asyncio.CancelledError(),
    "Ctrl-C": lambda: KeyboardInterrupt(),
    "the end of the process": lambda: SystemExit(1),
    "an unknown interruption": lambda: Struck(),
}


def code_of(trouble: str) -> str:
    """The code that the audit must hold for it."""
    error = TROUBLES[trouble]()
    if isinstance(error, ConnectorError):
        return error.code
    return "VENUE_UNAVAILABLE" if isinstance(error, Exception) else "ORDER_UNKNOWN"


def interrupts(trouble: str) -> bool:
    return not isinstance(TROUBLES[trouble](), Exception)


def test_the_troubles_are_every_class_of_the_error_table() -> None:
    classes = [name for name in errors.__all__ if name != "ORDERS_REFUSED"]
    assert set(classes) <= set(TROUBLES)
    assert all(type(TROUBLES[name]()).__name__ == name for name in classes)


# -- the venue and the account ------------------------------------------------------------------------


class Shop(OrderDouble):
    """A venue with rules of its own. ``rules`` names the trouble of an id: it is met wherever the
    connector looks at its rules, in the check and again in ``submit``."""

    #: id -> the trouble that its rules make.
    rules: ClassVar[dict[str, str]]
    #: What meets the next read of the instrument's limits, which the core makes.
    limits: ClassVar[list[str]]
    #: What the check does beside its rules, once.
    during: ClassVar[list[Callable[[Shop], Any]]]
    #: The calls, by name and id.
    calls: ClassVar[list[tuple[str, str]]]

    async def constraints(self, symbol: str) -> Constraints:
        if type(self).limits:
            raise TROUBLES[type(self).limits.pop()]()
        return await super().constraints(symbol)

    async def _rule(self, order_id: str) -> None:
        await self._send("GET", "/rules")
        if (trouble := type(self).rules.get(order_id)) is not None:
            raise TROUBLES[trouble]()

    async def check_order(self, order: OrderRequest) -> None:
        type(self).calls.append(("check_order", order.client_order_id))
        while type(self).during:
            await type(self).during.pop()(self)
        await self._rule(order.client_order_id)

    async def check_cancel(self, client_order_id: str) -> None:
        type(self).calls.append(("check_cancel", client_order_id))
        while type(self).during:
            await type(self).during.pop()(self)
        await self._rule(client_order_id)

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).calls.append(("submit", order.client_order_id))
        await self._rule(order.client_order_id)
        return await super().submit(order)


class Said(NamedTuple):
    """What a command answered: the code of its error (``""``: none), its text, and the answer."""

    code: str
    text: str
    done: dict[str, Any]


class Account:
    """A signed-in account of a new home, and what its venue, its journal and its audit got."""

    def __init__(self, home: Path, *, cls: type[Shop] | None = None, **limits: Any) -> None:
        made: Any = cls if cls is not None else shop()
        self.shop: type[Shop] = made
        self.network: Recording = self.shop.network
        self.store = MemoryStore()
        values = {"max_order_value": Decimal(1000), "live_enabled": False, **limits}
        self.store.save(stored_account(SHOP, SANDBOX, **values))
        self.service = ConnectorService(
            home,
            store=self.store,
            clock=lambda: T0,
            monotonic=lambda: 0.0,
            connectors={SHOP: self.shop},
            demo_transport=self.network,
            order_proof=lambda connector_id, cls: None,
        )
        RUN(self.service.auth(TARGET))
        self.journal = self.service.send_journal(TARGET).path
        self.network.requests.clear()

    def say(self, call: Any) -> Said:
        try:
            return Said("", "", RUN(call))
        except ConnectorError as error:
            return Said(error.code, str(error), {})
        except BaseException as error:
            return Said(type(error).__name__, str(error), {})

    def submit(self, order_id: str, *, dry_run: bool = False, **more: Any) -> Said:
        order = {**LIMIT_BUY, "client_order_id": order_id, **more}
        return self.say(self.service.submit(TARGET, order, dry_run=dry_run))

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.service.audit(TARGET).read()

    @property
    def lines(self) -> bytes:
        return self.journal.read_bytes() if self.journal.exists() else b""


def shop(**attributes: Any) -> Any:
    values = {"in_memory": True, "rules": {}, "limits": [], "during": [], "calls": []}
    host = "sb-openapi.dnse.com.vn"
    made = order_double(SHOP, SANDBOX, host=host, **{**values, **attributes})
    return type("Shop", (Shop,), dict(vars(made)))


@contextmanager
def home() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="vth-before-", dir=MEMORY))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def limit_of(row: dict[str, Any], name: str) -> str | None:
    """What a daily cap said of an order: ``4 of 5 orders today``."""
    return next((c["detail"] for c in row["risk"]["checks"] if c["name"] == name), None)


# -- the drawn stories: one order after another on one account ----------------------------------------

Step = tuple[str, int, str]


def stories(
    kinds: dict[str, int],
) -> Callable[[Callable[[tuple[int, list[Step]]], None]], Callable]:
    """``every`` for stories of ``AT_ONCE`` orders, each one a case, under a drawn cap."""
    often = [kind for kind, times in kinds.items() for _ in range(times)]
    names = list(TROUBLES)

    def story(rng: Drawn) -> tuple[int, list[Step]]:
        cap = rng.randint(2, 14)
        return cap, [
            (rng.choice(often), rng.randint(0, 3), rng.choice(names)) for _ in range(AT_ONCE)
        ]

    def decorate(test: Callable[[tuple[int, list[Step]]], None]) -> Callable:
        run = given(drawn(story, 96))(test)
        return settings(
            max_examples=math.ceil(CASES / AT_ONCE),
            deadline=None,
            database=None,
            phases=(Phase.generate,),
        )(run)

    return decorate


class Book:
    """The test's own account of an account: what counts as sent, and what each cap must say."""

    def __init__(self, account: Account, cap: int) -> None:
        self.account, self.cap = account, cap
        self.sent: list[str] = []  # the ids that count, in their order
        self.acked: set[str] = set()
        self.number = 0

    def new(self) -> str:
        self.number += 1
        return f"o-{self.number}"

    @property
    def full(self) -> bool:
        return len(self.sent) >= self.cap

    def good(self) -> None:
        """A new order without a trouble: it is sent as the next one of the day, or the cap is
        reached and it says so."""
        order_id, writes = self.new(), len(self.account.network.writes)
        said = self.account.submit(order_id)
        row, count = self.account.rows[-1], len(self.sent) + 1
        assert limit_of(row, "max_orders_per_day") == f"{count} of {self.cap} orders today"
        if self.full:
            assert (said.code, row["sent"]) == ("ORDER_CONSTRAINT", False)
            return
        assert limit_of(row, "max_notional_per_day") == f"{count * VALUE:.3f} of 1000000 today"
        assert (said.code, row["sent"]) == ("", True), said
        assert len(self.account.network.writes) == writes + 1
        self.sent.append(order_id)
        self.acked.add(order_id)

    def again(self, order_id: str) -> None:
        """An id that counts as sent is answered from the files: no check, no request."""
        requests, calls = len(self.account.network.requests), len(self.account.shop.calls)
        said, row = self.account.submit(order_id), self.account.rows[-1]
        assert len(self.sent) <= self.cap, "more orders than the cap"
        if order_id in self.acked:
            assert said.done["ack"]["duplicate"] is True, said
        else:
            assert said.code == "ORDER_UNKNOWN", said
        assert row["sent"] is False
        assert len(self.account.network.requests) == requests
        assert len(self.account.shop.calls) == calls, "a repeat runs no check"


def account_of(folder: Path, cap: int) -> Book:
    limits = {"max_orders_per_day": cap, "max_notional_per_day": Decimal(1_000_000)}
    return Book(Account(folder, **limits), cap)


# -- SEND-R4: before the line --------------------------------------------------------------------------


def ends_before(book: Book, place: str, trouble: str) -> None:
    """A new order ends before its line, twice the same way. Nothing of it stays but its rows."""
    account, order_id = book.account, book.new()
    lines, writes = account.lines, len(account.network.writes)
    code, reached = code_of(trouble), place == "limits" or not book.full
    if place == "rules":
        account.shop.rules[order_id] = trouble
    elif place in ("post", "halt"):
        code, trouble = "CONNECTOR_HALTED", ""
    if not reached:  # the cap refuses it before the connector is asked
        code, trouble = "ORDER_CONSTRAINT", ""

    async def posts(venue: Shop) -> None:
        try:
            await venue._send("POST", "/orders")
        except ConnectorError:
            if book.number % 2:  # one connector lets the refusal of the core pass, one hides it
                raise

    async def halts(venue: Shop) -> None:
        account.service.halt(TARGET, "meanwhile")

    first: Said | None = None
    for _ in range(2):
        if place == "limits":
            account.shop.limits.append(trouble)
        if place in ("post", "halt"):
            account.shop.during.append(posts if place == "post" else halts)
        said, row = account.submit(order_id), account.rows[-1]
        text = f"{place}, {trouble}: {said}, {row}"
        account.shop.during.clear()
        if place == "halt" and account.service.halted(TARGET):
            account.service.resume(TARGET)
        assert row["client_order_id"] == order_id, text
        assert row["sent"] is False, text
        assert row["error"]["code"] == code, text
        if trouble and interrupts(trouble):
            assert said.code == type(TROUBLES[trouble]()).__name__, text
            assert "Nothing was sent" in row["error"]["message"], text
        else:
            assert said.code == code, text
        assert len(account.network.writes) == writes, text
        assert account.lines == lines, text
        assert first is None or first == said, "the same command, another refusal"
        first = said
    account.shop.rules.pop(order_id, None)
    if not book.full:  # the id is free: the order goes out once nothing is in its way
        assert account.submit(order_id).code == "", "the id is not free"
        assert limit_of(account.rows[-1], "max_orders_per_day") == (
            f"{len(book.sent) + 1} of {book.cap} orders today"
        )
        assert len(account.network.writes) == writes + 1
        book.sent.append(order_id)
        book.acked.add(order_id)


@stories({"rules": 8, "limits": 2, "post": 1, "halt": 1, "good": 3, "again": 3})
def test_send_r4_before_the_line_nothing_is_sent(story: tuple[int, list[Step]]) -> None:
    cap, steps = story
    with home() as folder:
        book = account_of(folder, cap)
        for kind, which, trouble in steps:
            if kind == "good":
                book.good()
            elif kind == "again":
                if book.sent:
                    book.again(book.sent[-1 - which % len(book.sent)])
            else:
                ends_before(book, kind, trouble)


def test_send_r4_a_refused_order_twice_and_the_next_one_is_the_fourth_of_five() -> None:
    """The case of the rule: a cap of 5 orders, 3 sent today, reduce-only ``r-1`` twice."""
    with home() as folder:
        book = account_of(folder, 5)
        for _ in range(3):
            book.good()
        book.account.shop.rules["r-1"] = "ConstraintViolation"
        for _ in range(2):
            assert book.account.submit("r-1", reduce_only=True).code == "ORDER_CONSTRAINT"
            assert book.account.rows[-1]["sent"] is False
        book.good()
        assert limit_of(book.account.rows[-1], "max_orders_per_day") == "4 of 5 orders today"
