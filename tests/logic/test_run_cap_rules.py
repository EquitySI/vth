"""The cap of a run at the order's own price (Spec 43 section 3.12): ``CAP-R5`` and ``CAP-R6``.

The real ``run_live`` and the real ``live_orders.hand_over`` give orders to the real connector service,
over the core's fake venue in memory. The rules are judged by the orders that reach the venue, never by
the report alone, and each expected answer is worked out here in whole numbers, never by the code that is
tested.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, NamedTuple

import pytest

from logic import caps_cases, saved
from logic.caps_cases import DAY, RUN, SYMBOL, TARGET, Desk, Venue, exact
from logic.every import Drawn, drawn, every
from logic.exec_cases import Case, often
from logic.test_caps_rules import alone, touch_word, trusted
from vector_trading.connectors.caller_limits import CallerLimits
from vector_trading.connectors.errors import (
    ConnectorError,
    ConstraintViolation,
    OrderRejected,
    UnknownOrderState,
)
from vector_trading.connectors.models import (
    Constraints,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderType,
    Quote,
    Side,
)
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import AccountRef, OrderAudit
from vector_trading.services import live, live_orders
from vector_trading.services.paper import SignalBar

ETH = "ETHUSDT"
SYMBOLS = (SYMBOL, ETH)  # those the fake knows a price of
ONE = Decimal(1)
CENT = Decimal("0.01")
STEP = Decimal("0.00001")

#: The settings of a home without a store: nobody picked an execution profile for an account.
NO_STORE = SimpleNamespace(db_path=Path(__file__).with_name("no-store.db"))


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """A process dies here, the disk never does: a file need not reach it."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


# -- one order: every price, cap and step ------------------------------------------------------------

ANSWER: Callable[[Case], dict[str, Any]]


@pytest.fixture(scope="module", autouse=True)
def _one_desk() -> Iterator[None]:
    global ANSWER
    with caps_cases.answers() as ANSWER:
        yield


def first_try(case: Case) -> dict[str, Any] | None:
    """What the rules ask for when nothing is cut; ``None``: a MARKET order above the run's cap."""
    if (word := touch_word(case)) is not None:
        return {"outcome": word}
    value = case["qty"] * trusted(case)
    if value >= 10**60:
        return {"outcome": "inexact"}
    if value <= min(case["own"], case["max_order"]):
        return {"outcome": "sent whole", "qty": case["qty"], "value": value}
    if case["max_order"] < case["own"]:
        return {"outcome": "max_order_value"}
    return {"outcome": "rejected"} if case["type"] == "LIMIT" else None


def example(bid: int, **more: Any) -> Case:
    """The numbers of the rules: SELL 0.001, step 0.00001, close 10,000.00, run cap 10, account cap 100."""
    touch = [True, bid, bid + 1, 0]
    case: Case = {"kind": "run_cap", "q": 5, "p": 2, "side": "SELL", "type": "MARKET", "qty": 100}
    case |= {"limit": None, "reference": 1_000_000, "touch": touch, "now": 0, "next": touch}
    case |= {"own": 10**8, "max_order": 10**9, "step": 1, "live": False, "gap": False}
    return alone(case) | more


EXAMPLES = (example(999_000), example(1_001_000), example(1_001_000, own=10**9, max_order=10**8))


@every(drawn(caps_cases.draw_run, 160), *EXAMPLES, parts=2)
def test_cap_r5_an_order_of_a_run_is_within_the_smaller_cap(case: Case) -> None:
    case = alone(case)
    got, expected = ANSWER(case), first_try(case)
    if expected is not None:
        assert got == expected, f"CAP-R5 {case} expected {expected}, got {got}"
        return
    most = min(case["own"], case["max_order"])
    assert got["outcome"] != "sent whole", f"CAP-R5 {case} got {got}"
    assert got.get("value", 0) <= most, f"CAP-R5 {case} got {got}"


@every(drawn(caps_cases.draw_run, 160), *EXAMPLES, parts=2)
def test_cap_r6_a_market_order_is_cut_to_the_largest_whole_number_of_steps(case: Case) -> None:
    """The quantity is cut at the price of the first try, and valued at the price of the second."""
    case = alone(case) | {"type": "MARKET", "limit": None, "max_order": 10**59}
    if first_try(case) is not None:
        return
    got, step = ANSWER(case), case["step"]
    steps = case["own"] // trusted(case) // step
    qty = steps * step
    assert qty * trusted(case) <= case["own"] < (qty + step) * trusted(case)
    second = case | {"qty": qty, "touch": case["next"]}
    if steps == 0:
        expected: dict[str, Any] | None = {"outcome": "rejected"}
    else:
        expected = first_try(second) or {"outcome": "rejected"}
        if expected["outcome"] == "sent whole":
            expected["outcome"] = "sent cut"
    assert got == expected, f"CAP-R6 {case} expected {expected}, got {got}"


# -- one order: every place where a try can end ------------------------------------------------------


class Died(BaseException):
    """The process is gone: nothing after this moment runs, not even the audit row."""


#: What meets a try after its touch was read and before its line in the send journal.
BEFORE = ("", "halted", "cap below the run", "cap above the run", "price up", "price down")
#: What becomes of a try that passes the guard, and how often the venue was handed the order.
FATES = {
    "answered": 1,
    "refused": 1,
    "refused as above the cap of the run": 1,
    "refused as the smallest order": 1,
    "a constraint of the connector": 1,
    "timed out": 1,
    "unknown": 1,
    "dies after the venue": 1,
    "dies before the venue": 0,
    "dies before the line": 0,
    "no line": 0,
}


def lies(guard: str) -> dict[str, Any]:
    """The words of a guard of the service, from somebody who is none."""
    problem = {"field": "max_order_value", "of": "run", "price": "1.00", "message": "too much"}
    return {"refused_by": guard, "guard": "order_value", "problems": [problem]}


class StoryVenue(Venue):
    """Shows the touch of each try, lets something happen beside it, and ends what it is handed."""

    story: ClassVar[Any] = None
    least: ClassVar[Decimal] = Decimal(0)

    @classmethod
    def instrument_of(cls, symbol: str) -> Instrument:
        zero, (step, tick) = Decimal(0), cls.unit
        return Instrument(symbol, "BTC", "USDT", "spot", "spot", tick, step, zero, zero, cls.least)

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        return type(self).story.look()  # type: ignore[no-any-return]

    async def submit(self, order: OrderRequest) -> OrderAck:
        fate = type(self).story.fate
        if fate == "dies before the venue":
            raise Died
        type(self).story.handed.append(order)
        if fate == "refused":
            raise OrderRejected("the venue refused the order")
        if fate == "refused as above the cap of the run":
            raise OrderRejected("above the cap", details=lies("run_cap"))
        if fate == "refused as the smallest order":
            raise OrderRejected("too small", details=lies("smallest_order"))
        if fate == "a constraint of the connector":
            said = ConstraintViolation("above the cap", problems=lies("run_cap")["problems"])
            said.details.update(lies("run_cap"))
            raise said
        if fate == "timed out":
            raise TimeoutError
        if fate == "unknown":
            raise UnknownOrderState("no answer", client_order_id=order.client_order_id)
        if fate == "dies after the venue":
            raise Died
        return await super().submit(order)


class Tries(Desk):
    """An account whose every order is a story of at most two tries. The code may ask for more."""

    def __init__(self) -> None:
        super().__init__(StoryVenue)
        self.venue.story = self  # type: ignore[attr-defined]
        self.venue.unit = exact(1, 5), CENT
        self.handed: list[OrderRequest] = []
        self.shown: list[Case] = []
        self.price, self.fate, self.tries, self.dead = 1, "answered", 0, False
        self.halt = self.service.halt_path(AccountRef.parse(TARGET))

    def look(self) -> Quote:
        """The touch of this try; what happens right after it is what the last look must find."""
        now, up = self.shown[min(self.tries, len(self.shown)) - 1], 0
        if now["before"] == "halted":
            self.halt.touch()  # another process: its trail row waits for this order
        if now["before"].startswith("cap"):
            self.caps(max_order_value=exact(now["cap"], 7))
        if now["before"].startswith("price"):
            up = 1 if now["before"] == "price up" else -1
        bid, self.price = exact(self.price, 2), self.price + up * 50
        return Quote(SYMBOL, bid, bid + CENT, ONE, ONE, self.now)

    def play(self, story: Case, *, dry_run: bool) -> dict[str, Any]:
        """Hand the order of ``story`` over: how it ended, how many tries, and what was handed."""
        self.number += 1
        self.handed, self.tries, self.dead = [], 0, False
        self.fate, self.shown = story["fate"], story["tries"]
        self.caps(max_order_value=exact(story["account"], 7))
        self.venue.least = exact(story["least"], 7)  # type: ignore[attr-defined]
        self.service.send_journal(TARGET).path.unlink(missing_ok=True)
        self.service.audit(TARGET).path.unlink(missing_ok=True)
        real = self.service.submit

        async def submit(*args: Any, **words: Any) -> Any:
            self.price = self.shown[min(self.tries, len(self.shown) - 1)]["bid"]
            self.tries += 1
            return await real(*args, **words)

        self.service.submit = submit  # type: ignore[method-assign]
        limit = exact(story["tries"][0]["bid"], 2) if story["type"] == "LIMIT" else None
        qty = exact(story["qty"], 5)
        kind, name = OrderType(story["type"]), f"try-{self.number}"
        order = OrderRequest(name, SYMBOL, Side.SELL, kind, qty, limit)
        rules = Constraints.from_instrument(self.venue.instrument_of(SYMBOL))
        limits = CallerLimits(exact(story["own"], 7))
        said: dict[str, Any] = {}
        try:
            done = RUN(
                live_orders.hand_over(self.service, TARGET, order, CENT, rules, limits, dry_run)
            )
            said = {"end": "rejected"}
            if done.outcome is not None:
                sent = done.outcome["would_submit"]
                said = {"end": "sent" if sent else "stopped"}
                if sent:
                    worth = Decimal(done.outcome["risk"]["order_value"])
                    said |= {"qty": int(done.request.qty.scaleb(5)), "value": int(worth.scaleb(7))}
        except Died:
            self.dead = True
            said = {"end": "stopped"}
        except (ConnectorError, OSError):
            said = {"end": "stopped"}
        finally:
            del self.service.submit  # type: ignore[method-assign]
            self.halt.unlink(missing_ok=True)
            if self.dead:
                self.restart()
            self.fate, self.dead = "answered", False  # the patches of ``_tries`` serve every desk
        return said | {"tries": self.tries, "handed": len(self.handed)}


def asked(story: Case, *, dry_run: bool) -> dict[str, Any]:
    """The end that the rules ask for. A value is in units of 0.0000001: a step at a cent."""
    qty, own, account = story["qty"], story["own"], story["account"]
    limit = story["tries"][0]["bid"] if story["type"] == "LIMIT" else 0
    for number, now in enumerate(story["tries"], 1):
        price = max(now["bid"], limit)
        value = qty * price
        end = {"end": "stopped", "tries": number, "handed": 0}
        if value < story["least"]:
            return end | {"end": "stopped" if number == 1 else "rejected"}
        latest = now["cap"] if now["before"].startswith("cap") else account
        # the check uses the cap that was stored at the start, the last look the one stored now
        if now["before"] == "halted" or any(cap < own and value > cap for cap in (account, latest)):
            return end
        account = latest
        if value > own:
            if number == 2 or story["type"] == "LIMIT":
                return end | {"end": "rejected"}
            qty = own // price
            if qty == 0 or qty * price < story["least"]:
                return end | {"end": "rejected"}
            continue
        if not dry_run:
            end["handed"] = FATES[story["fate"]]
            if story["fate"] != "answered":
                return end
        return end | {"end": "sent", "qty": qty, "value": value}
    raise AssertionError(f"a third try: {story}")


def story_of(rng: Drawn) -> Case:
    """An order that is mostly above the cap of the run, and what meets each of its two tries."""
    bid, qty = rng.randint(1, 5_000), rng.randint(1, rng.choice((3, 500)))
    value = bid * qty
    own = max(1, rng.choice((value, value - 1, value // 2, value // 2, bid * rng.randint(1, 9))))
    tries = []
    for number in range(2):
        price = bid
        if number == 1:
            price = max(1, bid + rng.choice((0, 0, 0, 1, -1, 40, -40)))
        before = rng.choice(BEFORE) if often(rng, 40) else ""
        cap = max(1, own - rng.randint(1, 3)) if before == "cap below the run" else own + 5
        tries.append({"bid": price, "before": before, "cap": cap})
    return {
        "type": rng.choice(("MARKET", "MARKET", "MARKET", "LIMIT")),
        "qty": qty,
        "own": own,
        "account": max(1, rng.choice((own, own + 1, 10**9, 10**9, 10**9, own - 1))),
        "least": rng.choice((0, 0, 0, own, own - own % bid, own // 2, 1)),
        "tries": tries,
        "fate": rng.choice(("answered", *FATES)),
    }


TRIES: list[Tries] = []


@pytest.fixture(scope="module", autouse=True)
def _tries() -> Iterator[None]:
    """One account for all stories. A dead process writes no line and no audit row."""
    reserve, write = SendJournal.reserve, OrderAudit.write
    desk = Tries()

    def reserve_or_not(self: SendJournal, *args: Any) -> None:
        if desk.fate == "dies before the line":
            desk.dead = True
            raise Died
        if desk.fate == "no line":
            raise OSError("no room on the disk")
        reserve(self, *args)

    def write_alive(self: OrderAudit, **row: Any) -> None:
        if not desk.dead:
            write(self, **row)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SendJournal, "reserve", reserve_or_not)
        patch.setattr(OrderAudit, "write", write_alive)
        TRIES.append(desk)
        yield
    TRIES.remove(desk)
    desk.close()


def tell(**wanted: Any) -> Case:
    """0.001 at 10,010.00 with the cap 10: it is cut, answered, and nothing else happens."""
    one = {"bid": 1_001_000, "before": "", "cap": 0}
    tries = [one | wanted.pop("first", {}), one | wanted.pop("second", {})]
    story = {"type": "MARKET", "qty": 100, "own": 10**8, "account": 10**9, "least": 0}
    return story | {"tries": tries, "fate": "answered"} | wanted


@every(
    drawn(story_of, 96),
    *(tell(fate=fate) for fate in FATES),
    *(tell(fate=fate, own=10**9) for fate in FATES),
    *(tell(second={"before": before, "cap": 99_000_000}) for before in BEFORE),
    *(tell(first={"before": before, "cap": 99_000_000}) for before in BEFORE),
    parts=4,
)
def test_cap_r6_only_a_try_that_ended_before_the_line_is_followed_by_one_more(story: Case) -> None:
    """Whatever ends a try, the order is handed to the venue at most once and never tried a third time;
    and a dry run says what the real one does."""
    desk = TRIES[0]
    for dry_run in (True, False):
        want, got = asked(story, dry_run=dry_run), desk.play(story, dry_run=dry_run)
        said = f"CAP-R6 {story}, dry run {dry_run}"
        assert got["tries"] <= 2, f"{said}: {got}"
        assert got["handed"] <= 1, f"{said}: {got}"
        assert got == want, f"{said}: expected {want}, got {got}"


def recheck(rng: Drawn) -> Case:
    """An order inside both caps when it is checked. Then the account gets another cap, at the order's
    value or beside it, and the price of the venue moves."""
    bid, qty = rng.randint(1, 5_000), rng.randint(1, 500)
    value = bid * qty
    own, account = (value + rng.choice((0, 0, 1, value)) for _ in range(2))
    cap = max(1, value + rng.choice((0, 0, 1, -1, -1, value, -(value // 2))))
    now = {"bid": bid, "before": "cap above the run", "cap": cap}
    kind = rng.choice(("MARKET", "LIMIT"))
    story = {"type": kind, "qty": qty, "own": own, "account": account, "least": 0}
    return story | {"tries": [now, now], "fate": "answered"}


def checked(cap: int) -> Case:
    """0.001 at 9,990.00 is worth 9.99, and the account gets the cap ``cap`` before the send."""
    now = {"bid": 999_000, "before": "cap above the run", "cap": cap}
    story = {"type": "MARKET", "qty": 100, "own": 10**8, "account": 10**9, "least": 0}
    return story | {"tries": [now, now], "fate": "answered"}


@every(drawn(recheck, 64), checked(99_900_000), checked(99_899_999), parts=2)
def test_cap_r5_the_caps_are_read_again_right_before_the_send(story: Case) -> None:
    """The cap that the account has now decides, over the value that the first check used."""
    value, cap = story["qty"] * story["tries"][0]["bid"], story["tries"][0]["cap"]
    got = TRIES[0].play(story, dry_run=False)
    want: dict[str, Any] = {"end": "stopped", "tries": 1, "handed": 0}
    if value <= cap:
        want = {"end": "sent", "qty": story["qty"], "value": value, "tries": 1, "handed": 1}
    assert got == want, f"CAP-R5 {story}: expected {want}, got {got}"


@every(drawn(story_of, 96))
def test_a_price_that_moves_after_the_check_changes_nothing(story: Case) -> None:
    """The touch is read once in a try: the order goes out at the value it was checked with."""
    calm = [now | {"before": ""} for now in story["tries"]]
    ways = ("price up", "price down") if story["qty"] % 2 else ("price down", "price up")
    moved = [now | {"before": way} for now, way in zip(calm, ways, strict=True)]
    got = TRIES[0].play(story | {"tries": moved}, dry_run=False)
    assert got == TRIES[0].play(story | {"tries": calm}, dry_run=False), f"{ways}: {story}"


@pytest.mark.parametrize("fate", FATES)
def test_the_fate_of_an_order_ends_with_it(desk: RunDesk, fate: str) -> None:
    """Also for an account of its own, as the tests of a bar have it."""
    TRIES[0].play(tell(fate=fate, own=10**9), dry_run=False)
    desk.caps(max_order_value=Decimal(100))
    report = desk.run(Intent("SELL", "0.001", "10000.00", ("9990.00",)), cap="10")
    assert (len(desk.handed), len(report["orders"]), report["errors"]) == (1, 1, [])
    rows = desk.service.audit(TARGET).read()
    assert [row["sent"] for row in rows] == [True]


# -- the orders of one bar ---------------------------------------------------------------------------


class Intent(NamedTuple):
    """One order that a bar asks for, and the prices the venue shows for it, read after read: the
    last one stays."""

    side: str
    qty: str
    close: str
    bids: tuple[str, ...]
    symbol: str = SYMBOL


class RunVenue(Venue):
    """The fake venue with a price for each symbol. It keeps every order it is handed."""

    bids: ClassVar[dict[str, list[Decimal]]] = {}
    handed: ClassVar[list[OrderRequest]] = []

    async def instruments(self) -> list[Instrument]:
        return [self._instrument(symbol) for symbol in SYMBOLS]

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        left = type(self).bids[symbol]
        bid = left.pop(0) if len(left) > 1 else left[0]
        return Quote(symbol, bid, bid + CENT, ONE, ONE, self.now())

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).handed.append(order)
        return await super().submit(order)


class RunDesk(Desk):
    """An account of a real service, and runs of one bar on it."""

    def __init__(self, venue: type[RunVenue] = RunVenue) -> None:
        super().__init__(venue)
        self.venue.unit = STEP, CENT

    @property
    def handed(self) -> list[OrderRequest]:
        """The orders that reached the venue in the last run."""
        return list(self.venue.handed)  # type: ignore[attr-defined]

    def run(
        self, *intents: Intent, cap: str, dry_run: bool = False, style: str = "market"
    ) -> dict[str, Any]:
        """The report of ``run_live`` on a bar that asks for ``intents``."""
        self.number += 1
        bar = DAY + timedelta(hours=self.number)
        self.now = bar + timedelta(minutes=2)
        self.venue.handed = []  # type: ignore[attr-defined]
        self.venue.bids = {  # type: ignore[attr-defined]
            intent.symbol: [Decimal(bid) for bid in intent.bids] for intent in intents
        }
        asked: list[Mapping[str, Any]] = [
            {
                "symbol": intent.symbol,
                "delta_qty": float(intent.qty) * (1 if intent.side == "BUY" else -1),
                "reason": "REBALANCE",
            }
            for intent in intents
        ]
        closes = {intent.symbol: float(intent.close) for intent in intents}
        signal = SignalBar(bar, "steady", "spot", [], asked, [], closes, "60m", bar)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(live, "signal_bar", lambda *args, **kwargs: signal)
            return RUN(
                live.run_live(
                    NO_STORE,  # type: ignore[arg-type]
                    service=self.service,
                    target=TARGET,
                    alpha="steady",
                    dataset="feed",
                    max_order_value=float(cap),
                    dry_run=dry_run,
                    clock=lambda: self.now,
                    order_style=style,  # type: ignore[arg-type]
                )
            )


@pytest.fixture(scope="module", autouse=True)
def no_version() -> Iterator[None]:
    """The account runs an alpha: no strategy database is opened."""

    async def plan(*args: Any, **kwargs: Any) -> Any:
        return live._Plan()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(live, "_plan", plan)
        yield


@pytest.fixture
def desk() -> Iterator[RunDesk]:
    made = RunDesk()
    yield made
    made.close()


def test_cap_r5_no_order_above_the_cap_of_the_run_reaches_the_venue(desk: RunDesk) -> None:
    """CAP-R5: run cap 10, account cap 100, SELL MARKET 0.001 with a close of 10,000.00. With the bid at
    9,990.00 it is worth 10.00 and goes out. With the bid at 10,010.00 it is worth 10.01."""
    desk.caps(max_order_value=Decimal(100))
    sale = Intent("SELL", "0.001", "10000.00", ("9990.00",))
    desk.run(sale, cap="10")
    assert [order.qty for order in desk.handed] == [Decimal("0.001")], "CAP-R5: bid 9,990.00"
    desk.run(sale._replace(bids=("10010.00",)), cap="10")
    worth = [order.qty * Decimal("10010.00") for order in desk.handed]
    assert all(value <= 10 for value in worth), f"CAP-R5: bid 10,010.00, cap 10, sent worth {worth}"
    row = desk.run(sale._replace(bids=("9990.00",)), cap="10", dry_run=True)["orders"][0]
    assert (row["trusted_price"], row["order_value"], row["reduced"]) == (
        "10000.0",
        "10.0000",
        None,
    )


def bar_of(rng: Drawn) -> Case:
    """One or two orders of one bar, a cap near the value of one of them, and the account's."""
    intents = []
    for symbol in SYMBOLS[: rng.choice((1, 2, 2))]:
        bid = rng.randint(1, 2_000_000)
        later = max(1, bid + rng.choice((0, 0, 0, 1, -1, 5_000, -5_000)))
        close = max(1, bid + rng.choice((0, 1, -1, 2_000)))
        side, qty = rng.choice(("BUY", "SELL")), rng.randint(1, rng.choice((9, 90_000)))
        intents.append([side, qty, close, [bid, later], symbol])
    side, qty, close, bids, _ = rng.choice(intents)
    value = qty * max(close, bids[0] + (side == "BUY"))
    own = max(1, rng.choice((value, value - 1, value // 2, value // 3, 10**8)))
    account = max(1, rng.choice((own, 10**15, 10**15, 10**15, own - 1)))
    return {"intents": intents, "own": own, "account": account}


def rows_of(bar: Case) -> tuple[list[tuple[str, int, int, int]], list[str], bool]:
    """What the rules ask for, in the order of the bar: symbol, quantity, value and trusted price of
    each order, the symbols of the refused ones, and whether a cap of the account stopped the run."""
    orders, refused, own = [], [], bar["own"]
    for side, qty, close, bids, symbol in bar["intents"]:
        price, later = (max(close, bid + (side == "BUY")) for bid in bids)
        if qty * price > min(own, bar["account"]):
            if bar["account"] < own:
                return orders, refused, True
            qty, price = own // price, later
            if qty == 0 or qty * price > own:
                refused.append(symbol)
                continue
        orders.append((symbol, qty, qty * price, price))
    return orders, refused, False


BARS: list[RunDesk] = []


@pytest.fixture(scope="module", autouse=True)
def _bars() -> Iterator[None]:
    BARS.append(RunDesk())
    yield
    BARS.pop().close()


def play_bar(bar: Case) -> None:
    desk = BARS[0]
    if desk.number >= Desk.ORDERS:  # the fake keeps its book in memory
        desk.close()
        desk = BARS[0] = RunDesk()
    desk.caps(max_order_value=exact(bar["account"], 7))
    intents = [
        Intent(
            side, str(exact(qty, 5)), str(exact(close, 2)), tuple(str(exact(b, 2)) for b in bids), s
        )
        for side, qty, close, bids, s in bar["intents"]
    ]
    for file in (desk.service.send_journal(TARGET), desk.service.audit(TARGET)):
        file.path.unlink(missing_ok=True)  # else each case reads the rows of all before it
    orders, refused, stopped = rows_of(bar)
    for dry_run in (True, False):
        report = desk.run(*intents, cap=str(exact(bar["own"], 7)), dry_run=dry_run)
        said = f"CAP-R6 {bar}, dry run {dry_run}"
        sent = [(order.symbol, int(order.qty.scaleb(5))) for order in desk.handed]
        assert sent == ([] if dry_run else [row[:2] for row in orders]), f"{said}: handed {sent}"
        rows = [row for row in report["orders"] if row.get("would_submit", True)]
        told = [
            (
                row["symbol"],
                int(Decimal(row["qty"]).scaleb(5)),
                int(Decimal(row["order_value"]).scaleb(7)),
                int(Decimal(row["trusted_price"]).scaleb(2)),
            )
            for row in rows
        ]
        whole = {symbol: qty for _, qty, _, _, symbol in bar["intents"]}
        if dry_run and stopped:  # a dry run goes on after an error, to show the rest of the bar
            assert told[: len(orders)] == orders, f"{said}: told {told}"
            assert len(rows) < len(report["orders"]), said
            continue
        assert told == orders, f"{said}: expected {orders}, told {told}"
        assert [row["symbol"] for row in report["rejected"]] == refused, said
        assert {row["status"] for row in report["rejected"]} <= {"rejected"}, said
        assert len(report["errors"]) == (stopped and not dry_run), f"{said}: {report['errors']}"
        for row in rows:
            cut = None if row["reduced"] is None else row["reduced"]["asked_qty"]
            asked_qty = exact(whole[row["symbol"]], 5)
            assert (Decimal(cut) if cut else None) == (
                None if Decimal(row["qty"]) == asked_qty else asked_qty
            ), f"{said}: {row['reduced']}"


#: The first order cannot be cut to a whole step and is refused; the second one is sent.
TWO = {
    "intents": [
        ["BUY", 1, 1_000_000, [2_000_000, 2_000_000], SYMBOL],
        ["SELL", 1, 1_000_000, [900_000, 900_000], ETH],
    ],
    "own": 1_000_000,
    "account": 10**9,
}


@every(drawn(bar_of, 96), TWO, parts=2)
def test_cap_r6_the_other_orders_of_the_bar_go_on(bar: Case) -> None:
    play_bar(bar)


@pytest.mark.parametrize("dry_run", [True, False])
def test_cap_r6_the_accepted_cases(desk: RunDesk, dry_run: bool) -> None:
    """CAP-R6: cap 10, SELL 0.001, step 0.00001, trusted price 10,010.00: 0.00099 worth 9.9099 is sent,
    and so is the second symbol of the bar."""
    sale = Intent("SELL", "0.001", "10000.00", ("10010.00",))
    desk.caps(max_order_value=Decimal(100))
    report = desk.run(sale, sale._replace(symbol=ETH, qty="0.0005"), cap="10", dry_run=dry_run)
    first, second = report["orders"]
    assert (first["qty"], Decimal(first["order_value"])) == ("0.00099", Decimal("9.9099"))
    assert first["reduced"] == {
        "code": "ORDER_REDUCED",
        "asked_qty": "0.001",
        "trusted_price": "10010.00",
    }
    assert (second["symbol"], second["qty"], second["reduced"]) == (ETH, "0.0005", None)
    assert (report["rejected"], report["errors"]) == ([], [])
    handed = [(order.symbol, str(order.qty)) for order in desk.handed]
    assert handed == ([] if dry_run else [(SYMBOL, "0.00099"), (ETH, "0.0005")])


def test_saved_run_cap_answers() -> None:
    """The real code answers as the proved model of ``proofs/lean/Caps`` did, without Lean."""
    for case, expected in saved.answers("run_cap"):
        got = ANSWER(case)
        assert got == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"
