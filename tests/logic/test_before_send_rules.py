"""An order that ends before its line in the send journal is not sent, and one that ends after it is
(Spec 33 section 5.6), on the real ``ConnectorService``: ``SEND-R4`` to ``SEND-R8``.

The connector is ``Shop``: every call is an HTTP request over the client the core gives it, counted
below ``httpx``, and no test opens a socket. It refuses an order for a reason of its own in
``check_order`` and in ``submit``, as a real one does. Each expected answer is worked out here from the
drawn story, never by the code that is tested.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import stat
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, NamedTuple

import httpx
import pytest
from hypothesis import Phase, given, seed, settings
from python.order_double import LIMIT_BUY, T0, OrderDouble, Recording, order_double, stored_account

from logic.caps_cases import MEMORY, RUN
from logic.every import AT_ONCE, CASES, SEED, Drawn, drawn, every, in_parts
from vector_trading.connectors import demo_guard, errors, install_proof, registry
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS
from vector_trading.connectors.errors import AccountHalted, ConnectorError, ConstraintViolation
from vector_trading.connectors.models import (
    Constraints,
    Environment,
    OrderAck,
    OrderRequest,
    OrderStatus,
)
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import AccountRef, ConnectorService

SANDBOX = Environment.SANDBOX
SHOP, TARGET = "dnse-sandbox", "dnse-sandbox:main"
VALUE = Decimal(20)  # what an order of these tests is worth: 0.001 at 20000


#: The class that serves each id: an agent's order asks the registry for it, and for its proof.
SERVED: dict[str, type] = {}


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a power cut, so a file need not reach the disk; and the doubles count as
    the installed packages of their ids."""
    proof = install_proof.problem

    def problem(cls: type, *given: Any) -> str | None:
        return None if cls in SERVED.values() else proof(cls, *given)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        patch.setattr(registry, "resolve_account", lambda name, *_: SERVED[name])
        patch.setattr(install_proof, "problem", problem)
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
    #: id -> what ends its ``submit`` or its ``cancel``, and whether the request had left.
    late: ClassVar[dict[str, tuple[str, bool]]]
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

    def remember_orders(self, orders: Any) -> None:
        type(self).calls.append(("remember_orders", ""))

    async def check_cancel(self, client_order_id: str) -> None:
        type(self).calls.append(("check_cancel", client_order_id))
        while type(self).during:
            await type(self).during.pop()(self)
        await self._rule(client_order_id)
        state = self._orders.get(client_order_id)
        if state is None or state.status is not OrderStatus.NEW:
            raise errors.UnknownOrderState("no such open order", client_order_id=client_order_id)

    async def _ends(self, order_id: str, *, left: bool) -> None:
        trouble, after = type(self).late.get(order_id, ("", False))
        if trouble and after is left:
            raise TROUBLES[trouble]()

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).calls.append(("submit", order.client_order_id))
        await self._rule(order.client_order_id)
        await self._ends(order.client_order_id, left=False)
        ack = await super().submit(order)
        await self._ends(order.client_order_id, left=True)
        return ack

    async def cancel(self, client_order_id: str) -> None:
        type(self).calls.append(("cancel", client_order_id))
        await self._ends(client_order_id, left=False)
        await super().cancel(client_order_id)
        await self._ends(client_order_id, left=True)


class Said(NamedTuple):
    """What a command answered: the code of its error (``""``: none), its text, and the answer."""

    code: str
    text: str
    done: dict[str, Any]


class Account:
    """A signed-in account of a new home, and what its venue, its journal and its audit got."""

    def __init__(
        self,
        home: Path,
        *,
        connector_id: str = SHOP,
        actor: str = "user",
        demo_only: bool = False,
        **limits: Any,
    ) -> None:
        self.target = f"{connector_id}:main"
        self.shop: type[Shop] = shop(connector_id)
        SERVED[connector_id] = self.shop
        self.network: Recording = self.shop.network
        self.store = MemoryStore()
        #: Why the package of the connector is no longer proved; ``None``: it is.
        self.unproved: str | None = None
        values = {"max_order_value": Decimal(1000), "live_enabled": False, **limits}
        self.store.save(stored_account(connector_id, SANDBOX, **values))
        self.service = ConnectorService(
            home,
            store=self.store,
            clock=lambda: T0,
            monotonic=lambda: 0.0,
            connectors={connector_id: self.shop},
            demo_transport=self.network,
            demo_only=demo_only,
            actor=actor,
            order_proof=lambda connector_id, cls: self.unproved,
        )
        RUN(self.service.auth(self.target))
        self.journal = self.service.send_journal(self.target).path
        self.audit = self.service.audit(self.target)
        self.network.requests.clear()

    def say(self, call: Any) -> Said:
        SERVED[self.shop.id] = self.shop
        try:
            return Said("", "", RUN(call))
        except ConnectorError as error:
            return Said(error.code, str(error), {})
        except BaseException as error:
            return Said(type(error).__name__, str(error), {})

    def submit(self, order_id: str, *, dry_run: bool = False, **more: Any) -> Said:
        order = {**LIMIT_BUY, "client_order_id": order_id, **more}
        return self.say(self.service.submit(self.target, order, dry_run=dry_run))

    def cancel(self, order_id: str) -> Said:
        return self.say(self.service.cancel(self.target, order_id))

    def halt(self, on: bool = True) -> None:
        """The halt file, as another process writes it: this one holds the lock of the account."""
        path = self.service.halt_path(AccountRef.parse(self.target))
        path.touch() if on else path.unlink(missing_ok=True)

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.audit.read()

    @property
    def row(self) -> dict[str, Any]:
        """The newest row of the audit, without a read of the others."""
        with self.audit.path.open("rb") as file:
            file.seek(max(0, file.seek(0, os.SEEK_END) - 16_384))
            found: dict[str, Any] = json.loads(file.read().rstrip(b"\n").rpartition(b"\n")[2])
        return found

    @property
    def lines(self) -> bytes:
        return self.journal.read_bytes() if self.journal.exists() else b""


def shop(connector_id: str = SHOP, **attributes: Any) -> Any:
    values = {"in_memory": True, "rules": {}, "limits": [], "during": [], "late": {}, "calls": []}
    host = DEMO_ENDPOINTS.get(connector_id, "shop.example.com")
    made = order_double(connector_id, SANDBOX, host=host, **{**values, **attributes})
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


#: Where the write of the line can end: with no byte of it in the file, or with some or all of them.
FIRST_BYTE = ("open", "write")
LATER_BYTE = ("half", "whole", "sync", "folder")


@contextmanager
def journal_fails(
    account: Account, where: str, error: Callable[[], BaseException] = lambda: OSError("no disk")
) -> Iterator[None]:
    """The write of the next journal line ends there; ``""``: it does not."""
    reserve, os_open, os_write = SendJournal.reserve, os.open, os.write
    writing: list[bool] = []

    def seen(self: SendJournal, *args: Any) -> None:
        writing.append(True)
        try:
            reserve(self, *args)
        finally:
            writing.clear()

    def opened(path: Any, *args: Any) -> int:
        if writing and where == "open" and Path(path) == account.journal:
            raise error()
        return os_open(path, *args)

    def written(descriptor: int, data: Any) -> int:
        if not writing or where not in ("write", "half", "whole"):
            return os_write(descriptor, data)
        if where != "write":
            os_write(descriptor, bytes(data)[: len(data) // 2 if where == "half" else len(data)])
        raise error()

    def synced(descriptor: int) -> None:
        folder = stat.S_ISDIR(os.fstat(descriptor).st_mode)
        if writing and where == ("folder" if folder else "sync"):
            raise error()

    if not where:
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SendJournal, "reserve", seen)
        patch.setattr(os, "open", opened)
        patch.setattr(os, "write", written)
        patch.setattr(os, "fsync", synced)
        yield


# -- the drawn stories: one order after another on one account ----------------------------------------

Step = tuple[str, int, str]


def stories(
    kinds: dict[str, int],
) -> Callable[[Callable[[tuple[int, list[Step]]], None]], Callable]:
    """``every`` for stories of ``AT_ONCE`` orders, each one a case, under a drawn cap. Two workers
    share them, and one story runs between the two parts, as in ``every``."""
    often = [kind for kind, times in kinds.items() for _ in range(times)]
    names = list(TROUBLES)

    def story(rng: Drawn) -> tuple[int, list[Step]]:
        cap = rng.randint(2, 14)
        return cap, [
            (rng.choice(often), rng.randint(0, 3), rng.choice(names)) for _ in range(AT_ONCE)
        ]

    def decorate(test: Callable[[tuple[int, list[Step]]], None]) -> Callable:
        def part(name: str, count: int) -> Callable[[], None]:
            run = given(drawn(story, 96))(test)
            run = settings(
                max_examples=count, deadline=None, database=None, phases=(Phase.generate,)
            )(run)
            return seed(f"{SEED} {test.__name__} {name}")(run)

        half = math.ceil(CASES / AT_ONCE / 2) + 1  # each part begins with the simplest story
        counts = {"part-1-of-2": half, "between": 2, "part-2-of-2": half}
        return in_parts(test, {name: part(name, count) for name, count in counts.items()})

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
        row, count = self.account.row, len(self.sent) + 1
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
        said, row = self.account.submit(order_id), self.account.row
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
    elif place in FIRST_BYTE:
        code, trouble = "CONNECTOR_CONFIG", ""
    if not reached:  # the cap refuses it before the connector is asked
        code, trouble = "ORDER_CONSTRAINT", ""

    async def posts(venue: Shop) -> None:
        try:
            await venue._send("POST", "/orders")
        except ConnectorError:
            if book.number % 2:  # one connector lets the refusal of the core pass, one hides it
                raise

    async def halts(venue: Shop) -> None:
        account.halt()

    first: Said | None = None
    for _ in range(2):
        if place == "limits":
            account.shop.limits.append(trouble)
        if place in ("post", "halt"):
            account.shop.during.append(posts if place == "post" else halts)
        with journal_fails(account, place if place in FIRST_BYTE else ""):
            said, row = account.submit(order_id), account.row
        text = f"{place}, {trouble}: {said}, {row}"
        account.shop.during.clear()
        account.halt(False)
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
        assert limit_of(account.row, "max_orders_per_day") == (
            f"{len(book.sent) + 1} of {book.cap} orders today"
        )
        assert len(account.network.writes) == writes + 1
        book.sent.append(order_id)
        book.acked.add(order_id)


@stories(
    {"rules": 8, "limits": 2, "post": 1, "halt": 1, "open": 1, "write": 1, "good": 3, "again": 3}
)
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
            assert book.account.row["sent"] is False
        book.good()
        assert limit_of(book.account.row, "max_orders_per_day") == "4 of 5 orders today"


# -- SEND-R5: after the line ---------------------------------------------------------------------------


def ends_after(book: Book, place: str, trouble: str) -> None:
    """A new order ends after its line, or nobody can say on which side: it counts, once."""
    account, order_id = book.account, book.new()
    writes, code = len(account.network.writes), code_of(trouble)
    left, where = place == "left", place if place in LATER_BYTE else ""
    if where:
        code = "CONNECTOR_CONFIG"
    else:
        account.shop.late[order_id] = (trouble, left)
    if book.full:
        assert account.submit(order_id).code == "ORDER_CONSTRAINT"
        assert account.row["sent"] is False
        return
    with journal_fails(account, where):
        said, row = account.submit(order_id), account.row
    text = f"{place}, {trouble}: {said}, {row}"
    book.sent.append(order_id)
    assert (row["client_order_id"], row["sent"]) == (order_id, True), text
    assert row["error"]["code"] == code, text
    if not where and interrupts(trouble):
        assert said.code == type(TROUBLES[trouble]()).__name__, text
        assert "its venue state is unknown" in row["error"]["message"], text
    else:
        assert said.code == code, text
    assert len(account.network.writes) == writes + left, text
    account.shop.late.pop(order_id, None)
    for _ in range(2):  # nothing is in its way any more, and it is not sent again
        book.again(order_id)
    assert len(account.network.writes) == writes + left, text


@stories({"not left": 6, "left": 6, "sync": 1, "folder": 1, "good": 3, "again": 3})
def test_send_r5_after_the_line_it_counts_as_sent(story: tuple[int, list[Step]]) -> None:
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
                ends_after(book, kind, trouble)


@pytest.mark.parametrize("left", [False, True], ids=["before-the-request", "after-the-request"])
@pytest.mark.parametrize("trouble", list(TROUBLES))
def test_send_r5_every_error_class_after_the_line_counts_as_sent(trouble: str, left: bool) -> None:
    """Each class once at each place, whatever the drawn stories picked. The case of the rule: a cap
    of 5 orders, 3 sent today, ``submit`` refuses the fourth."""
    with home() as folder:
        book = account_of(folder, 5)
        for _ in range(3):
            book.good()
        ends_after(book, "left" if left else "not left", trouble)
        assert limit_of(book.account.rows[-3], "max_orders_per_day") == "4 of 5 orders today"
        book.good()
        book.good()  # the sixth order is one too many
        assert len(book.sent) == 5


@pytest.mark.parametrize("error", ["the disk", "Ctrl-C", "a cancelled call", "RuntimeError"])
@pytest.mark.parametrize("where", [*FIRST_BYTE, *LATER_BYTE])
def test_send_r5_a_write_of_the_line_that_ends_in_doubt_counts_as_sent(
    where: str, error: str
) -> None:
    """Nothing of the order left here. But once a byte of its line may be in the file, nobody can say
    that the line is not there, so the order counts as sent; without a byte it surely does not."""
    make = (lambda: OSError("no disk")) if error == "the disk" else TROUBLES[error]
    with home() as folder:
        book = account_of(folder, 5)
        account = book.account
        book.good()
        whole = account.lines
        with journal_fails(account, where, make):
            account.submit("doubt")
        row, counts = account.row, where in LATER_BYTE
        assert (row["client_order_id"], row["sent"]) == ("doubt", counts), row
        assert ("counts as sent" in row["error"]["message"]) is (counts and error == "the disk")
        assert len(account.network.writes) == 1
        if where == "half":  # a torn journal sends nothing until a person cuts the partial line off
            assert account.submit("doubt").code == "CONNECTOR_CONFIG"
            account.journal.write_bytes(whole)
        again = account.submit("doubt")
        assert again.code == ("ORDER_UNKNOWN" if counts else ""), again
        assert len(account.network.writes) == 1 + (not counts)
        account.submit("next")
        assert limit_of(account.row, "max_orders_per_day") == "3 of 5 orders today"


# -- SEND-R6: the dry run ------------------------------------------------------------------------------


class State(NamedTuple):
    """An account and an order. The first value of each field is in nobody's way."""

    account: int  # which of ACCOUNTS
    order_id: str  # new, or the id of an earlier send
    other: bool  # another order under that id
    kind: str  # the order: good, or refused for what it is
    halted: str  # no, before, or while the check runs
    limit: str  # what stands in the account document
    files: str  # the journal and the audit
    trouble: str  # what the connector's rules make
    late: str  # the same in ``submit`` alone, where no dry run can see it
    posts: bool  # the check sends more than GET
    session: str  # the order session: live, or over before or after the check
    unproved: bool  # the package changes while the check runs


ACCOUNTS: tuple[dict[str, Any], ...] = (
    {},
    {"demo_only": True},
    {"connector_id": "okx-sandbox", "live_enabled": True},
    {"actor": "bot:b1"},
)
LIMITS: dict[str, dict[str, Any]] = {
    "none": {},
    "no cap": {"max_order_value": None},
    "a low cap": {"max_order_value": Decimal("19.99")},
    "an exact cap": {"max_order_value": Decimal(20)},
    "full": {"max_orders_per_day": 2},
    "one left": {"max_orders_per_day": 3},
    "worth too much": {"max_notional_per_day": Decimal("59.99")},
    "no currency": {"caps_currency": None},
    "another currency": {"caps_currency": "USDC"},
    "not enabled": {"live_enabled": False},
}
FILES = ("whole", "no journal", "an empty journal", "a torn journal", "a damaged audit")
KINDS = {"good": {}, "off the step": {"qty": "0.0011"}, "no price": {"limit_price": None}}


def state(rng: Drawn) -> State:
    def odd(times: int, *others: Any) -> Any:
        """Mostly the first value, so that many orders have one thing in their way or none."""
        return rng.choice(others[1:]) if rng.randint(1, times) == 1 else others[0]

    return State(
        rng.randint(0, len(ACCOUNTS) - 1),
        odd(3, "new", "acked", "unknown"),
        odd(4, False, True),
        odd(12, *KINDS),
        odd(10, "no", "before", "meanwhile"),
        odd(5, *LIMITS),
        odd(8, *FILES),
        odd(4, "", *TROUBLES),
        odd(8, "", *TROUBLES),
        odd(15, False, True),
        odd(12, "live", "over", "over after the check"),
        odd(20, False, True),
    )


class Desk:
    """One account for many states: the files and the document are put back before each run."""

    CASES = 500  # then a new one: the fake venue keeps its orders in memory

    def __init__(self, folder: Path, number: int) -> None:
        self.account = Account(folder, **ACCOUNTS[number])
        assert self.account.submit("acked").code == ""
        self.account.shop.late["unknown"] = ("VenueUnavailable", True)
        assert self.account.submit("unknown").code == "VENUE_UNAVAILABLE"
        self.lines, self.rows = self.account.lines, self.account.audit.path.read_bytes()
        name, _, account = self.account.target.partition(":")
        document = self.account.store.load(name, account)
        assert document is not None
        self.document = document
        self.number = 0

    def set(self, case: State) -> None:
        account, venue = self.account, self.account.shop
        journal, audit = account.journal, account.audit.path
        journal.write_bytes(self.lines + (b'{"v":1' if case.files == "a torn journal" else b""))
        audit.write_bytes(self.rows + (b"{cut\n" if case.files == "a damaged audit" else b""))
        if case.files == "no journal":
            journal.unlink()
        elif case.files == "an empty journal":
            journal.write_bytes(b"")
        account.store.save(replace(self.document, **LIMITS[case.limit]))
        account.halt(case.halted == "before")
        account.unproved = None
        venue.rules.clear()
        venue.late.clear()
        venue.during.clear()
        over = [case.session == "over"]

        def lapsed(venue: Shop) -> None:
            if over[0]:
                raise errors.AuthRequired(message="the order session is over")

        async def meanwhile(venue: Shop) -> None:
            over[0] = over[0] or case.session == "over after the check"
            account.halt(case.halted != "no")
            account.unproved = "its files changed" if case.unproved else None
            if case.posts:
                with suppress(AccountHalted):
                    await venue._send("POST", "/orders")

        venue.require_order_session = lapsed  # type: ignore[attr-defined]
        venue.during.append(meanwhile)

    def ask(self, case: State, *, dry_run: bool) -> tuple[Said, list[str], int]:
        """The answer, the calls the connector got, and how many requests that write left."""
        self.set(case)
        account, venue = self.account, self.account.shop
        order_id = f"new-{self.number}" if case.order_id == "new" else case.order_id
        if case.trouble:
            venue.rules[order_id] = case.trouble
        if case.late:
            venue.late[order_id] = (case.late, False)
        more = dict(KINDS[case.kind])
        if case.other:
            more["limit_price"] = "19999" if "limit_price" not in more else None
        venue.calls.clear()
        writes = len(account.network.writes)
        said = account.submit(order_id, dry_run=dry_run, **more)
        calls = [name for name, _ in venue.calls]
        return said, calls, len(account.network.writes) - writes


DESKS: dict[int, Desk] = {}


FOLDERS: list[Path] = []


@pytest.fixture(scope="module", autouse=True)
def _desks() -> Iterator[None]:
    with home() as folder:
        FOLDERS.append(folder)
        yield
        DESKS.clear()
        FOLDERS.clear()


def desk_of(number: int) -> Desk:
    """The desk of an account, ready for one more case."""
    desk = DESKS.get(number)
    if desk is None or desk.number == Desk.CASES:
        folder = Path(tempfile.mkdtemp(prefix=f"{number}-", dir=FOLDERS[0]))
        desk = DESKS[number] = Desk(folder, number)
    desk.number += 1
    return desk


PLAIN = State(0, "new", False, "good", "no", "none", "whole", "", "", False, "live", False)
#: ``c-1`` was sent, a dry run with another size: ``--live`` answers ``ORDER_DUPLICATE``.
ANOTHER = PLAIN._replace(order_id="acked", other=True)


@every(
    drawn(state, 96),
    PLAIN,
    ANOTHER,
    *(PLAIN._replace(account=number) for number in range(len(ACCOUNTS))),
    *(PLAIN._replace(files=files) for files in FILES),
    PLAIN._replace(order_id="acked"),
    PLAIN._replace(order_id="unknown"),
    PLAIN._replace(trouble="ConstraintViolation"),
    PLAIN._replace(halted="meanwhile"),
    PLAIN._replace(session="over after the check"),
    PLAIN._replace(unproved=True),
    parts=2,
)
def test_send_r6_the_dry_run_tells_what_live_does(case: State) -> None:
    """A dry run and a real run from the same state. The dry run says yes exactly when the real one
    hands the order to the connector; what the connector then makes of it is SEND-R5."""
    desk = desk_of(case.account)
    dry, dry_calls, dry_writes = desk.ask(case, dry_run=True)
    lines, row = desk.account.lines, desk.account.row
    assert (row["dry_run"], row["sent"], dry_writes) == (True, False, 0), case
    assert "submit" not in dry_calls, case
    live, live_calls, live_writes = desk.ask(case, dry_run=False)
    says, does = dry.done.get("would_submit") is True, "submit" in live_calls
    text = f"{case}: the dry run says {dry}, --live {live}"
    assert says is does, text
    assert live_writes == (does and not case.late), text
    if case.order_id != "new":
        assert not says and "check_order" not in dry_calls + live_calls, text
        failed = [c for c in row["risk"]["checks"] if not c["ok"]]
        if [c["name"] for c in failed] == ["order_id"]:  # the answer that --live gives
            if live.code:
                assert failed[0]["detail"].startswith(live.code), text
                assert "ack" not in dry.done, text
            else:
                assert dry.done["ack"] == live.done["ack"], text
                assert dry.done["ack"]["duplicate"] is True, text
    if not does:
        desk.set(case)
        assert desk.account.lines == lines, f"{text}: the journal changed"


# -- SEND-R7: a cancel ---------------------------------------------------------------------------------


class Cancel(NamedTuple):
    """An order in a state, and what meets the cancel of it."""

    order: str  # open, filled, cancelled, or never sent
    trouble: str
    place: str  # where the trouble is met: the rules, or ``cancel`` before or after its request
    during: str  # nothing, a request that writes, or the package changes while the check runs


def cancel(rng: Drawn) -> Cancel:
    return Cancel(
        rng.choice(("open", "open", "open", "filled", "cancelled", "never sent")),
        rng.choice(("", *TROUBLES)),
        rng.choice(("rules", "not left", "left")),
        rng.choice(("", "", "", "", "post", "unproved")),
    )


def test_send_r7_the_cancel_of_a_filled_order_is_unknown_and_not_sent() -> None:
    """The case of the rule. It also stands between the parts of two long tests (``every``)."""
    with home() as folder:
        account = Account(folder)
        assert account.submit("c-1").code == ""
        venue: Any = account.service._open[account.target]
        venue.transport.fill_one(["c-1"])
        writes = len(account.network.writes)
        assert account.cancel("c-1").code == "ORDER_UNKNOWN"
        assert (account.row["action"], account.row["sent"]) == ("cancel", False)
        assert len(account.network.writes) == writes


@every(drawn(cancel), Cancel("filled", "", "rules", ""), Cancel("open", "", "rules", ""), parts=2)
def test_send_r7_a_refused_cancel_is_not_sent(case: Cancel) -> None:
    desk = desk_of(0)
    desk.set(PLAIN)
    account, order_id = desk.account, f"cancel-{desk.number}"
    venue: Any = account.service._open[account.target]
    account.shop.during.clear()
    if case.order != "never sent":
        assert account.submit(order_id).code == ""
        if case.order == "filled":
            venue.transport.fill_one([order_id])
        elif case.order == "cancelled":
            assert account.cancel(order_id).code == ""

    async def meanwhile(venue: Shop) -> None:
        if case.during == "unproved":
            account.unproved = "its files changed"
        else:
            with suppress(AccountHalted):
                await venue._send("DELETE", "/orders")

    if case.during:
        account.shop.during.append(meanwhile)
    if case.trouble and case.place == "rules":
        account.shop.rules[order_id] = case.trouble
    elif case.trouble:
        account.shop.late[order_id] = (case.trouble, case.place == "left")
    account.shop.calls.clear()
    writes = len(account.network.writes)
    said, row = account.cancel(order_id), account.row
    done = len(account.network.writes) - writes
    text = f"{case}: {said}, {row}, {done} requests"

    if case.trouble and case.place == "rules":
        refused = code_of(case.trouble)
        if case.during == "post" and not interrupts(case.trouble):
            refused = "CONNECTOR_HALTED"  # the check sent something, whatever it says after it
    elif case.during == "post":
        refused = "CONNECTOR_HALTED"
    elif case.order != "open":
        refused = "ORDER_UNKNOWN"
    else:
        refused = "CONNECTOR_HALTED" if case.during == "unproved" else ""
    assert (row["action"], row["client_order_id"]) == ("cancel", order_id), text
    names = [name for name, _ in account.shop.calls]
    assert names[:2] == ["remember_orders", "check_cancel"], text
    assert row["sent"] is (refused == ""), text
    if refused:
        assert (row["error"]["code"], done, "cancel" in names) == (refused, 0, False), text
        if case.trouble and case.place == "rules" and interrupts(case.trouble):
            assert "was interrupted before anything left" in row["error"]["message"], text
        return
    code = code_of(case.trouble) if case.trouble else ""
    assert (row.get("error") or {}).get("code", "") == code, text
    assert done == (case.trouble == "" or case.place == "left"), text


# -- SEND-R8: a check only reads -----------------------------------------------------------------------

METHODS = ("GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE", "MERGE")
HOST = "sb-openapi.dnse.com.vn"


def clients(network: Recording) -> dict[str, httpx.AsyncClient]:
    """Both transports, and every order right."""
    url = f"https://{HOST}"
    never, may = (demo_guard.ClientRule((HOST,), writes=writes) for writes in (False, True))
    return {
        "never": demo_guard.account_client("a-reader", never, url, network),
        "demo": demo_guard.account_client(SHOP, may, url, network),
        "after enable": demo_guard.account_client("okx-sandbox", may, url, network),
        "demo-only mode": demo_guard.demo_client(SHOP, network),
    }


@pytest.mark.parametrize("right", ["never", "demo", "after enable", "demo-only mode"])
@pytest.mark.parametrize("method", METHODS)
def test_send_r8_a_check_only_reads(method: str, right: str) -> None:
    network = Recording()

    async def send(client: httpx.AsyncClient) -> bool:
        try:
            await client.request(method, "/orders")
        except AccountHalted:
            return False
        return True

    async def run() -> None:
        client = clients(network)[right]
        with demo_guard.only_reads(SHOP, client) as refused:
            assert await send(client) is (method == "GET")
            assert len(refused) == (method != "GET")
        assert len(network.requests) == (method == "GET")
        network.requests.clear()
        after = await send(client)  # the check is over: the right decides again
        assert after is (method == "GET" or right != "never")
        assert len(network.requests) == after

    RUN(run())


@pytest.mark.parametrize("hidden", [False, True], ids=["raised", "hidden"])
@pytest.mark.parametrize("call", ["submit", "cancel"])
@pytest.mark.parametrize("number", range(len(ACCOUNTS)))
@pytest.mark.parametrize("method", METHODS)
def test_send_r8_a_check_that_sends_is_refused(
    method: str, number: int, call: str, hidden: bool
) -> None:
    """Three ``GET`` and one order request after the line; a check that sends more: none."""
    with home() as folder:
        account = Account(folder, **ACCOUNTS[number])
        if call == "cancel":
            assert account.submit("c-1").code == ""
        account.network.requests.clear()

        async def asks(venue: Shop) -> None:
            await venue._send("GET", "/one")
            await venue._send("GET", "/two")
            try:
                await venue._send(method, "/three")
            except AccountHalted:
                if not hidden:
                    raise

        account.shop.during.append(asks)
        said = account.submit("c-1") if call == "submit" else account.cancel("c-1")
        row = account.row
        if method == "GET":
            sent = "POST" if call == "submit" else "DELETE"
            assert (said.code, row["sent"]) == ("", True), said
            assert [name for name, _ in account.network.writes] == [sent]
            assert account.network.requests[-1][0] == sent
        else:
            assert (said.code, row["sent"]) == ("CONNECTOR_HALTED", False), said
            assert account.network.writes == []
            assert ("c-1" in account.service.send_journal(account.target).read()) is (
                call == "cancel"
            )


def test_send_r8_a_task_that_a_check_left_behind_sends_nothing_either() -> None:
    """The check returns, the last look refuses the order, and then the task runs."""
    with home() as folder:
        account, tasks = Account(folder), []

        async def later(venue: Shop) -> None:
            await asyncio.sleep(0)
            await venue._send("POST", "/orders")

        async def leaves(venue: Shop) -> None:
            tasks.append(asyncio.ensure_future(later(venue)))
            account.halt()

        account.shop.during.append(leaves)
        account.shop._rule = lambda self, order_id: asyncio.sleep(0, None)  # type: ignore
        assert account.submit("c-1").code == "CONNECTOR_HALTED"
        with pytest.raises(AccountHalted):
            RUN(tasks[0])
        assert account.network.writes == [] and account.row["sent"] is False


def test_send_r8_without_a_client_of_the_core_no_check_runs() -> None:
    with home() as folder:
        account = Account(folder)
        account.service._clients[account.target] = httpx.AsyncClient(transport=account.network)
        account.shop.calls.clear()
        assert account.submit("c-1").code == "CONNECTOR_HALTED"
        assert account.shop.calls == [] and account.network.writes == []
