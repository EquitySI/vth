"""Runs the real live session (Spec 33 sections 14.8 and 14.9) in a world where any step can go wrong,
for the rules LIV-R10, LIV-R14, LIV-R15 and LIV-R19. The tests and the recorder share it.

The session talks to the connector service, the dataset, the clock and its files through ports. Each
port call looks up its number in a plan, such as ``{("submit", 3): "dies after"}``: the venue takes the
third order and the process dies before it hears the answer. Without an entry the call just works. The
product code is not changed for this: the runner, its waiting, the settling, the session journal, the
state file, the standing request and the lock are the real ones, on real files.

The service is scripted. Unlike the real one it hands an id to the venue as often as it is told to, so
a second send of the runner is seen here and is not caught by a layer below it.

A process dies in two ways. ``World`` raises ``Died`` out of the port, and no port does anything for a
dead process: fast enough for 100,000 stories. ``World(killed=True)`` runs every start in a process of
its own, which kills itself with SIGKILL at that moment: the recorded runs are made like this.
``python3 -m logic.live_world <dir>`` records them, one event of ``proofs/tla/LiveSessionRun.tla``
per line.

Time is a number: it moves when somebody sleeps or asks the venue, never by itself. A call moves it
too, on a thread of its own. The session looks at the clock only when that call has ended or hangs, so
a busy computer that holds up the thread never makes a deadline pass (:meth:`World.call`).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import os
import pickle
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple, NoReturn

from python.venue_double import serve_all

from vector_trading.connectors import demo_guard, registry
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorError,
    OrderRejected,
    VenueUnavailable,
)
from vector_trading.connectors.models import Environment
from vector_trading.connectors.send_journal import Reservation
from vector_trading.connectors.service import AccountRef
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import (
    downloads,
    follows,
    live,
    live_choice,
    live_session,
    live_session_base,
    live_wait,
    paper,
)
from vector_trading.services.jobs import TERMINAL, Job, JobManager
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import EMPTY, Files, Options, Plan
from vector_trading.services.live_wait import Call
from vector_trading.services.live_want import Want
from vector_trading.services.strategies import db as strategy_db

KEY = "dnse-sandbox:main"  # its sign-in ends, and a person must renew it
REF = AccountRef.parse(KEY)
T0 = datetime(2026, 1, 5, 9, tzinfo=UTC)  # the bar 0 closes; the session starts half an hour later
HOUR = 3600
START = 1800
DELAY = 60  # a bar is in the dataset this long after its close
PLAN = Plan(dataset="feed", evidence="100 decided bars", alpha="steady")

# In memory where the system has a folder for that, so that a busy disk does not hold up the stories.
# What a crash keeps is what was written: no story cuts the power.
SHM = Path("/dev/shm")  # noqa: S108 - mkdtemp makes a private folder in it
MEMORY = SHM if os.access(SHM, os.W_OK) else None

DEATHS = ("dies before", "dies after")
#: The answer comes when the session has given the call up: a refusal of the sign-in, or any other one.
LATES = ("refused late", "answers late")
#: What can happen at a call of each port, besides that it works.
MOMENTS: dict[str, tuple[str, ...]] = {
    "state": DEATHS,  # a write of the state file
    "line": (*DEATHS, "torn"),  # a line of the session journal
    "reserve": DEATHS,  # a line of the send journal
    "audit": DEATHS,  # a row of the order audit
    "account": (*DEATHS, "no answer", "hangs", "no number", "signed out", *LATES),
    "find": (*DEATHS, "no answer", "hangs", "signed out", *LATES),
    "submit": (*DEATHS, "no answer", "lost", "rejected", "hangs", "lost and hangs", "signed out"),
    "sleep": DEATHS,
}
READS = ("account", "find")
#: How often a session may ask whether it should stop before time moves: far more than any story needs.
#: A session that goes round without a pause is stopped then, and :meth:`World.play` fails.
SPINS = 20_000
#: How long the session waits, in seconds of real time, for a call that is not meant to hang. After it
#: the session goes by its clock, as it does for a call that hangs.
PATIENCE = 60.0
#: An answer that comes late comes this many seconds after the session gave its call up.
LATE = 6
#: While the venue holds an answer, the clock moves by this many seconds between two looks of the session:
#: each deadline is a multiple of it, so a question that is asked at once is given up exactly in time.
TICK = 20


class Died(BaseException):
    """Not an ``Exception``, so no handler of the session survives it: a dead process runs nothing."""


class Slot(NamedTuple):
    """An assignment of the account: what it runs from the close of the bar ``since`` on. With
    ``stored`` it is in the store only from that call of a port on, as ``("account", 3)``."""

    since: int
    ref: str = "core@1"
    mode: str | None = None
    symbols: tuple[str, ...] | None = None
    stored: tuple[str, int] | None = None


class Story(NamedTuple):
    """What goes wrong. The times are seconds since the bar 0; ``away`` and ``out`` hold when the
    venue does not answer and when the account has no live sign-in, each ``(from, to)``."""

    plan: Mapping[tuple[str, int], str] = {}
    orders: int = 2  # orders of each bar
    bars: int = 4  # the last bar that closes
    away: tuple[tuple[int, int], ...] = ()
    out: tuple[tuple[int, int], ...] = ()
    step: int = 600  # the shortest sleep: a busy PC wakes late
    down: int = 120  # how long a dead process stays away
    feed: bool = True  # whether ``vth data follow --list`` shows the feed at work
    slots: tuple[Slot, ...] = ()  # what the account runs; without one the session runs an alpha


class Event(NamedTuple):
    """One effect, when it happened. ``bar`` and ``number`` name an order."""

    what: str
    at: float
    bar: int = -1
    number: int = -1
    start: int = 0
    said: Any = None


@dataclass
class Book:
    """What the world saw and what is on disk beside the files of the session."""

    events: list[Event] = field(default_factory=list)
    sends: dict[str, Reservation] = field(default_factory=dict)
    audit: list[dict[str, Any]] = field(default_factory=list)
    venue: dict[str, int] = field(default_factory=dict)  # the orders that reached it, how often
    calls: Counter[str] = field(default_factory=Counter)
    said: tuple[Any, ...] = ()  # what the state file says, and of which bar
    shown: int = -1
    skipped: int = 0  # the number of skipped bars in the state file
    now: float = START
    start: int = 0


def moment(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


@dataclass
class Held:
    """A question that the venue answers only after the session gave its call up."""

    loop: asyncio.AbstractEventLoop
    answer: asyncio.Event
    refuses: bool  # it refuses the sign-in
    since: float  # when the question was asked
    at: float  # when the answer comes: it moves with the clock for as long as the session waits


@functools.cache
def document(since: int, ends: int) -> AccountDocument:
    """The account signed in at ``since``; the sign-in ends at ``ends``, unless that is below 0."""
    return AccountDocument(
        connector=REF.connector,
        account=REF.account,
        environment=Environment.SANDBOX,
        created_at=T0,
        updated_at=T0,
        max_order_value=Decimal(1000000),
        caps_currency="VND",
        authenticated_at=moment(since),
        session={} if ends < 0 else {"expires_at": moment(ends).isoformat()},
    )


class World:
    """One account, its files and its venue, over every start of its session."""

    def __init__(self, story: Story, home: Path, *, killed: bool = False) -> None:
        self.story, self.home, self.killed = story, home, killed
        self.settings: Any = SimpleNamespace(home=home, db_path=home / "vt.db")
        self.end = story.bars * HOUR + 4500
        self.book = Book()
        self.dead = False
        self.stop: dict[str, Any] | None = None
        self.refused: str | None = None  # why a comeback did not start
        self._asked = (0.0, 0)  # how often the session asked for a stop at that time
        self.spins = False
        self.hangs = threading.Event()  # the last call of the session hangs, as the story says
        self.last: Call | None = None
        self.held: Held | None = None  # the answer that comes after the deadline of that call

    # -- time --

    def clock(self) -> datetime:
        return moment(self.book.now)

    def monotonic(self) -> float:
        return self.book.now

    def sleep(self, seconds: float) -> None:
        with self.port("sleep"):
            until = self.book.now + max(seconds, self.story.step)
            if self.held is not None and self.held.at <= until:
                self.book.now = self.held.at
                if self.held.refuses:
                    self.note("refused", said=self.held.since)
                self.release()
            self.book.now = until

    @property
    def cancelled(self) -> bool:
        at, count = self._asked
        self._asked = (self.book.now, count + 1 if at == self.book.now else 1)
        self.spins = self.spins or self._asked[1] >= SPINS
        return self.spins or self.book.now >= self.end

    def newest(self, now: float | None = None) -> int:
        """The newest bar of the dataset at that time."""
        return min(self.story.bars, int(((self.book.now if now is None else now) - DELAY) // HOUR))

    def signed_in(self, now: float | None = None) -> bool:
        moment = self.book.now if now is None else now
        return not any(since <= moment < until for since, until in self.story.out)

    def reached(self) -> bool:
        return not any(since <= self.book.now < until for since, until in self.story.away)

    # -- the ports --

    def note(self, what: str, bar: int = -1, number: int = -1, said: Any = None) -> None:
        self.book.events.append(Event(what, self.book.now, bar, number, self.book.start, said))

    def die(self) -> NoReturn:
        if not self.dead:
            self.note("crash")
        if self.killed:
            (self.home / "book").write_bytes(pickle.dumps(self.book))
            os.kill(os.getpid(), signal.SIGKILL)
        self.dead = True
        raise Died

    @contextmanager
    def port(self, name: str) -> Iterator[str]:
        """One call of a port: what the plan has for it. A dead process gets nothing done."""
        if self.dead:
            raise Died
        self.book.calls[name] += 1
        what = self.story.plan.get((name, self.book.calls[name]), "works")
        if what != "works":
            self.note("trouble", said=f"{name}: {what}")
        if what == "dies before":
            self.die()
        try:
            yield what
        except Exception:
            if what == "dies after":  # the answer was an error, and nobody hears that either
                self.die()
            raise
        if what == "dies after":
            self.die()

    def call(self, work: Any, name: str) -> Call:
        """A call of the session. On a calm computer it ends within the 50 ms that the session waits
        before it looks at the clock. Here the wait goes on until the call has ended, however busy the
        computer is, unless the story means it to hang."""
        self.release()  # the session asks anew: an answer to an earlier call finds nobody
        self.hangs = hangs = threading.Event()
        self.last = call = Call(work, name)
        ended = call.done.wait

        def wait(timeout: float | None = None) -> bool:
            if self.held is not None:
                waited = self.book.now - self.held.since
                self.book.now += TICK - waited % TICK
                self.held.at = self.book.now + LATE
                return ended(0)
            until = time.monotonic() + PATIENCE
            found = ended(timeout)
            while not found and not hangs.is_set() and time.monotonic() < until:
                found = ended(0.05)
            return found

        call.done.wait = wait  # type: ignore[method-assign]
        return call

    def release(self) -> None:
        """The venue answers the question that it held, and the call hears it if it still listens."""
        held, self.held = self.held, None
        if held is not None and self.last is not None:
            with contextlib.suppress(RuntimeError):  # its loop is closed: the call was cut off
                held.loop.call_soon_threadsafe(held.answer.set)
            assert self.last.done.wait(PATIENCE), "a call goes on after its answer"

    async def ask(self, name: str, what: str) -> None:
        """What every request meets: a venue that is away, a sign-in that ended, a call that hangs."""
        self.book.now += 1
        if what == "hangs" or what == "lost and hangs":
            self.book.now += 1200  # longer than any call may take
            self.hangs.set()
            await asyncio.Event().wait()
        if what in LATES:
            answer, refuses = asyncio.Event(), what == "refused late"
            now = self.book.now
            self.held = Held(asyncio.get_running_loop(), answer, refuses, now - 1, now + LATE)
            self.hangs.set()
            await answer.wait()
            if refuses:
                raise AuthRequired()
        if not self.reached() or what in ("no answer", "lost"):
            raise VenueUnavailable("DNSE could not be reached; retry later.")
        if not self.signed_in() or what == "signed out":
            self.note("refused")
            raise AuthRequired()

    # -- the venue and its service --

    def document(self) -> AccountDocument:
        """The account file: the last sign-in, and when it ends."""
        now, ends, since = self.book.now, -1, -HOUR
        for start, until in self.story.out:
            if until <= now:
                since = until
            elif ends < 0:
                ends = start
        return document(since, ends)

    def service(self, abandoned: Any) -> Service:
        return Service(self, abandoned)

    def write_row(self, order_id: str, ack: str | None, code: str | None) -> None:
        with self.port("audit"):
            bar, number = named(order_id)
            self.book.audit.append(
                {
                    "action": "submit",
                    "client_order_id": order_id,
                    "sent": True,
                    "result": ack and {"status": ack, "submitted_at": self.clock().isoformat()},
                    "error": code and {"code": code},
                }
            )
            self.note("answer", bar, number, code or "acked")

    # -- what the account runs --

    def slot(self, seconds: float) -> Slot | None:
        """The assignment in force at that time."""
        return next(
            (row for row in reversed(self.story.slots) if row.since * HOUR <= seconds), None
        )

    def in_force(self, settings: Any, key: str, at: datetime) -> dict[str, Any] | None:
        """The row of the store: the session looks before each bar and before each order."""
        seconds, calls = (at - T0).total_seconds(), self.book.calls
        row = next(
            (row for row in reversed(self.story.slots) if row.since * HOUR <= seconds
             and (row.stored is None or calls.get(row.stored[0], 0) >= row.stored[1])), None,
        )  # fmt: skip
        if row is None:
            return None
        name, _, version = row.ref.partition("@")
        return {"strategy": name, "version": int(version), "run_mode": row.mode,
                "symbols": row.symbols}  # fmt: skip

    def plan(self) -> Plan:
        """The plan of a start now, by the evidence of the paper stage or of a slot on paper."""
        row = self.slot(self.book.now)
        return PLAN if row is None else Plan("feed", "100 decided bars", strategy=row.ref)

    def options(self) -> Options:
        named = {} if self.story.slots else {"alpha": "steady", "dataset": "feed"}
        return Options(target=KEY, max_order_value=1000.0, **named)

    # -- the session --

    async def run_live(
        self, settings: Any, *, service: Service, bar: datetime, dry_run: bool = False, **rest: Any
    ) -> Any:
        """The decision of one bar: it reads the account, then it sends the orders of the bar. It
        does not look at the assignment as the real one does: only the session keeps back what it
        must not send."""
        number = int((bar - T0).total_seconds()) // HOUR
        self.note("decide", number, said=dry_run)
        orders: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        await service.account_snapshot(KEY)
        if dry_run:
            orders = [{"dry_run": True} for _ in range(self.story.orders)]
            return {"bar": live._iso(bar), "account": KEY, "dry_run": True, "run_mode": "paper",
                    "orders": orders, "errors": errors}  # fmt: skip
        for number in range(1, self.story.orders + 1):
            order_id = live.client_order_id(REF, bar, "HPG", number)
            try:
                orders.append(await service.submit(KEY, order_id))
            except ConnectorError as error:
                errors.append({**error.to_dict(), "client_order_id": order_id})
                break
        return {
            "bar": live._iso(bar),
            "account": KEY,
            "dry_run": False,
            "orders": orders,
            "errors": errors,
        }

    def attempt(self) -> dict[str, Any]:
        """One start of the session, until it ends or its process dies."""
        comeback = self.book.start > 0
        self.held = None  # the process that asked is gone
        self.note("start")
        return live_session.start(
            self.settings,
            self.options(),
            self.service,  # type: ignore[arg-type]
            cancel=self,
            clock=self.clock,
            monotonic=self.monotonic,
            sleep=self.sleep,
            comeback=comeback,
            emit=self.emit,
        )

    def emit(self, name: str, payload: Mapping[str, Any]) -> None:
        """What the log of the process gets: here only the line of the bars that nobody saw."""
        if self.dead:
            raise Died
        if name == "unseen":
            self.note("unseen", said=payload["unseen"])

    def play(self, starts: int = 12) -> World:
        """Start the session, and again each time its process died."""
        with ports_of(self):
            want = Want(self.home, REF, clock=self.clock)
            make = live_session.make_plan
            asked = live_choice.plan_of(self.settings, KEY, self.options(), self.clock(), make)
            want.ask_running(self.options(), asked, "user")
            for number in range(starts):
                self.book.start = number
                if self.killed:
                    self._fork()
                else:
                    try:
                        self.attempt()
                        self.stop = {}  # it ended; the state on disk says how
                    except Died:
                        self.dead = False
                    except ConfigError as error:  # the process ends the request with these words
                        self.refused, self.stop = str(error), {}
                assert not self.spins, f"the session goes round, no time passes: {self.story}"
                if self.stop is not None:
                    self.stop = (Files(self.home, REF).read() or EMPTY)["stop"]
                    return self
                self.book.now += self.story.down
        raise AssertionError(f"the process died {starts} times")

    def _fork(self) -> None:
        """One start in a process of its own; what it did is in the file ``book``."""
        kept = self.home / "book"
        kept.unlink(missing_ok=True)
        child = os.fork()
        if child == 0:
            code = 1
            try:
                self.attempt()
                kept.write_bytes(pickle.dumps(self.book))
                code = 0
            finally:
                os._exit(code)
        _, status = os.waitpid(child, 0)
        self.book = pickle.loads(kept.read_bytes())  # noqa: S301 - this process wrote it
        if os.WIFSIGNALED(status):
            assert os.WTERMSIG(status) == signal.SIGKILL
            return
        assert status == 0, "the session raised"
        self.stop = {}

    # -- what is on disk --

    def journal(self) -> Journal:
        return Journal(self.home, REF)


class Service:
    """The connector service as a session uses it."""

    demo_only = True

    def __init__(self, world: World, abandoned: Any) -> None:
        self._world, self._abandoned = world, abandoned
        self.store = SimpleNamespace(load=lambda connector, account: world.document())

    async def __aenter__(self) -> Service:
        return self

    async def __aexit__(self, *error: object) -> None:
        return None

    def halted(self, key: str) -> bool:
        return False

    def send_journal(self, key: str) -> Any:
        return SimpleNamespace(read=lambda: dict(self._world.book.sends))

    def audit(self, key: str) -> Any:
        return SimpleNamespace(read=lambda: list(self._world.book.audit))

    async def account_snapshot(self, key: str) -> dict[str, Any]:
        world = self._world
        with world.port("account") as what:
            inside = threading.current_thread().name == "live-bar"
            world.note("read", said="decision" if inside else "before")
            # A decision that is cut off is no read of the waiting session: its answer only hangs.
            late = inside and what in LATES
            await world.ask("account", "hangs" if late else what)
            if what != "no number":
                world.note("shown")
            return {"cash": "NaN" if what == "no number" else "1000000", "positions": []}

    async def open_orders(self, key: str) -> list[dict[str, Any]]:
        """An order of these stories is filled at once, so none rests."""
        return []

    async def find_order(self, key: str, order_id: str) -> dict[str, Any] | None:
        world = self._world
        with world.port("find") as what:
            world.note("find", *named(order_id))
            await world.ask("find", what)
            if order_id not in world.book.venue:
                return None
            return {"status": "FILLED", "venue_order_id": order_id[-12:], "symbol": "HPG"}

    async def submit(self, key: str, order_id: str) -> dict[str, Any]:
        world, (bar, number) = self._world, named(order_id)
        self._look()
        with world.port("reserve"):
            at = world.clock().strftime("%Y-%m-%dT%H:%M:%S.000Z")
            world.book.sends[order_id] = Reservation(order_id, at, None, {"symbol": "HPG"})
            world.note("reserve", bar, number)
        self._look()  # the gate at the transport
        try:
            with world.port("submit") as what:
                reaches = what not in ("lost", "lost and hangs", "rejected")
                reaches = reaches and world.reached() and world.signed_in()
                world.note("submit", bar, number, said=reaches)
                if reaches and what != "signed out":
                    world.book.venue[order_id] = world.book.venue.get(order_id, 0) + 1
                await world.ask("submit", what)
                if what == "rejected":
                    raise OrderRejected("DNSE rejected the order.")
        except ConnectorError as error:
            world.write_row(order_id, None, error.code)
            raise
        world.write_row(order_id, "FILLED", None)
        return {"client_order_id": order_id, "status": "FILLED"}

    def _look(self) -> None:
        if self._abandoned():
            error = VenueUnavailable("the caller left")
            error.code = "CANCELLED"  # type: ignore[misc]
            raise error


def named(order_id: str) -> tuple[int, int]:
    """The bar and the number of an order id."""
    epoch, _, number = order_id.removeprefix(f"{REF.connector}-{REF.account}-").split("-")
    return (int(epoch) - int(T0.timestamp())) // HOUR, int(number)


class Feed(paper.DatasetFeed):
    """The feed of the session over the bars of the world."""

    world: World

    def _batches(self) -> list[paper.Batch]:
        last = self.world.newest()
        rows = [("HPG", 1.0, 1.0, 1.0, 1.0, 1.0)]
        return [paper.Batch(moment(n * HOUR), rows) for n in range(-2, last + 1)]


#: Which class serves an account: the real answer, looked up once and not at every look.
resolved = functools.cache(registry.resolve_account)
#: Who served the classes that ``resolved`` holds: another file on this worker serves its own.
served: list[Any] = [None]
url_problem = functools.cache(demo_guard._url_problem)


LOOPS: list[asyncio.AbstractEventLoop] = []


def run_again(main: Any) -> Any:
    """``asyncio.run`` on a loop that an earlier call has left: making and closing one is an eighth of
    the time of a story. A call that hangs keeps its loop, and the next one takes another."""
    loop = LOOPS.pop() if LOOPS else asyncio.new_event_loop()
    try:
        return loop.run_until_complete(main)
    finally:
        LOOPS.append(loop)


@contextmanager
def ports_of(world: World) -> Iterator[None]:
    """Put the ports of ``world`` where the session reaches for files, bars and decisions."""
    write, append = live_session_base.write_synced, Journal.append

    def write_synced(path: Path, data: bytes) -> None:
        if not path.name.endswith(".live.json"):
            return write(path, data)
        with world.port("state"):
            path.write_bytes(data)  # a story dies before or after a write, never within one
            state = json.loads(data)
            bar, wait = state["bar"], state["wait"]
            number = -1 if bar is None else int(
                (datetime.fromisoformat(bar["at"]) - T0).total_seconds() // HOUR
            )  # fmt: skip
            said = (state["state"], bar and bar["state"], wait and wait["reason"])
            if said != world.book.said or number != world.book.shown:
                world.note("state", number, said=said)
            world.book.said, world.book.shown = said, number
            if (skipped := state["counts"]["skipped"]) != world.book.skipped:
                world.note("skipped", said=skipped)
                world.book.skipped = skipped

    def write_line(self: Journal, event: Mapping[str, Any]) -> dict[str, Any]:
        with world.port("line") as what:
            if what == "torn":
                with self.path.open("ab") as file:
                    file.write(b'{"at":"2026-01-05T10:00')
                world.note("torn")
                world.die()
            line = append(self, event)
            if line["event"] == "settled":
                world.note("settled", *named(line["client_order_id"]), said=line["result"])
            return line

    def panel(settings: Any, dataset: str) -> Any:
        return SimpleNamespace(interval="60m", end=moment(world.newest() * HOUR))

    state = "running" if world.story.feed else "stopped"
    rows = {"running": True, "items": [{"dataset": "feed", "state": state}]}
    patches: list[tuple[Any, str, Any]] = [
        (live_session_base, "write_synced", write_synced),
        (Journal, "append", write_line),
        (live, "run_live", world.run_live),
        (live_session, "make_plan", lambda *args: world.plan()),
        (live_choice, "_paper_plan", lambda *args: world.plan()),
        (strategy_db, "in_force", world.in_force),
        (live_session, "DatasetFeed", type("Bars", (Feed,), {"world": world})),
        (data_service, "load_panel", panel),
        (follows, "listing", lambda settings: rows),
        (os, "fsync", lambda number: None),
        (asyncio, "run", asyncio.run if world.killed else run_again),
        (live_wait, "Call", world.call),
        (live_session, "Call", world.call),
        (registry, "resolve_account", resolved),
        (demo_guard, "_url_problem", url_problem),
    ]
    if served[0] is not registry._entry_points:
        served[0] = registry._entry_points
        resolved.cache_clear()
    before = [getattr(owner, name) for owner, name, _ in patches]
    for owner, name, value in patches:
        setattr(owner, name, value)
    try:
        yield
    finally:
        for (owner, name, _), value in zip(patches, before, strict=True):
            setattr(owner, name, value)


@contextmanager
def played(story: Story, *, killed: bool = False) -> Iterator[World]:
    """The world of ``story`` after its last start; its files are gone afterwards."""
    home = Path(tempfile.mkdtemp(prefix="vth-live-world-", dir=MEMORY))
    try:
        yield World(story, home, killed=killed).play()
    finally:
        shutil.rmtree(home, ignore_errors=True)


# -- the feed of a dataset, as ``vth serve`` keeps it ----------------------------------------------


class Feeds:
    """One ``vth serve`` that keeps the followed datasets current, on the clock of the test.

    The supervisor, the job of ``start_feed`` and the loop of ``run_live`` are the real ones. The source
    is scripted: ``reached(at)`` says whether it answers a question that is asked at that time, a question
    without an answer fails after ``fails`` seconds, and an answer calls ``write(at)``, which puts the
    bars that closed by then into the dataset. The job has its own thread, which runs only while the
    test stands still in :meth:`tick`, up to its next wait.
    """

    def __init__(
        self,
        settings: Any,
        clock: Callable[[], datetime],
        reached: Callable[[datetime], bool],
        write: Callable[[datetime], None] = lambda at: None,
        *,
        fails: float = 6.6,
        pushed: bool = False,
    ) -> None:
        from vector_trading.server.routes import sources  # it brings the web framework

        self.clock, self.reached, self.write, self.fails = clock, reached, write, fails
        self.pushed = pushed
        #: Every question to the source, by the time of its end: whether it was answered.
        self.asked: list[tuple[datetime, bool]] = []
        #: Every job of the feed, by the time it began.
        self.jobs: list[tuple[datetime, Job]] = []
        self.at = self.due = clock()
        self.over = False
        self._go, self._still = threading.Semaphore(0), threading.Semaphore(0)
        self._context = SimpleNamespace(
            settings=settings, jobs=JobManager(), make_http=lambda *parts: None,
            live={}, live_lock=threading.Lock(),
        )  # fmt: skip
        self._start_feed = sources.start_feed
        self.supervisor = follows.FollowSupervisor(
            settings, self._start, clock=lambda: clock().timestamp(), now=clock
        )

    # -- the job, on its thread --

    def wait(self, seconds: float) -> None:
        """The job waits that long: the test goes on meanwhile."""
        if not self.over:
            self.due = self.at + timedelta(seconds=seconds)
            self._still.release()
            self._go.acquire()

    def question(self, *parts: Any, **named: Any) -> None:
        """One download of the newest bars."""
        answered = self.reached(self.at)
        if not answered:
            self.wait(self.fails)
        self.asked.append((self.at, answered))
        if not answered:
            raise DataError("the source could not be reached.")
        self.write(self.at)

    def stream(self, market: Any, symbols: Any, interval: str, cancel: Any) -> Iterator[Any]:
        """A push that says nothing, as at night, until its network is gone."""
        while self.reached(self.at):
            cancel.check()
            self.wait(1.0)
            yield []
        raise DataError("the link broke.")

    # -- the server, on the thread of the test --

    def _start(self, dataset: str) -> Job:
        self.at = self.clock()
        job: Job = self._start_feed(self._context, dataset)
        self.jobs.append((self.at, job))
        self._stand(job)
        return job

    def _stand(self, job: Job) -> None:
        """Until the job waits or is over."""
        while not self._still.acquire(timeout=0.001):
            if job.state in TERMINAL:
                return

    def tick(self) -> None:
        """The job goes on up to now, then the supervisor looks once. A server that ended does not."""
        if self.over:
            return
        if self.jobs and (job := self.jobs[-1][1]).state not in TERMINAL:
            while job.state not in TERMINAL and self.due <= self.clock():
                self.at = self.due
                self._go.release()
                self._stand(job)
        self.supervisor.tick()

    def stop(self) -> None:
        """The server ends, and so does its job."""
        self.over = True
        self.supervisor.stop()
        self._go.release()
        self._context.jobs.shutdown()

    @contextmanager
    def serving(self) -> Iterator[Feeds]:
        """Put the scripted source where the job reaches for one."""
        recipe = {"source": "scripted", "market": "spot", "symbols": ["BTCUSDT"], "interval": "1m"}
        source = SimpleNamespace(streams=True, market=lambda name: None, stream=self.stream)
        empty = downloads.pl.DataFrame({"symbol": [], "datetime": []})
        run = functools.partial(downloads.run_live, sleep=self.wait)
        patches: list[tuple[str, Any]] = [
            ("check_live", lambda *parts: recipe if self.pushed else {**recipe, "legs": [recipe]}),
            ("get_source", lambda *parts: source),
            ("refresh_body", lambda *parts: {}),
            ("run_download", self.question),
            ("quotes", lambda *parts: []),
            ("_poll_seconds", lambda *parts: 15.0),
            ("_keys", lambda *parts: empty),
            ("time", SimpleNamespace(monotonic=lambda: self.at.timestamp())),
            ("run_live", run),
        ]
        before = [getattr(downloads, name) for name, _ in patches]
        for name, value in patches:
            setattr(downloads, name, value)
        try:
            yield self
        finally:
            self.stop()
            for (name, _), value in zip(patches, before, strict=True):
                setattr(downloads, name, value)


# -- the recorded runs -----------------------------------------------------------------------------

AWAY = ((HOUR, HOUR + 1500),)
STORIES: dict[str, Story] = {
    "calm": Story(bars=2),
    "one_order": Story(orders=1, bars=3),
    "venue_away": Story(bars=2, away=AWAY),
    "venue_away_too_long": Story(bars=2, away=((HOUR, 2 * HOUR + 60),)),
    "sign_in_ends": Story(bars=3, out=((HOUR + 1800, 2 * HOUR + 900),)),
    "sign_in_refused": Story({("submit", 1): "signed out"}, bars=3, out=((2 * HOUR, 3 * HOUR),)),
    "no_answer_but_there": Story({("submit", 1): "no answer"}, bars=2),
    "no_answer_and_lost": Story({("submit", 2): "lost"}, bars=2),
    "no_answer_and_unread": Story({("submit", 1): "lost", ("find", 1): "no answer"}, bars=2),
    "order_refused": Story({("submit", 1): "rejected"}, bars=2),
    "submit_hangs": Story({("submit", 2): "hangs"}, bars=2),
    "decision_cannot_read": Story({("account", 2): "no answer"}, bars=2),
    "no_number": Story({("account", 1): "no number"}, bars=2),
    # the ids 1 to 3 once each, 4 and 5 never
    "dies_after_order_3_of_5": Story({("submit", 3): "dies after"}, orders=5, bars=2),
    "dies_three_times": Story(
        {
            ("reserve", 2): "dies after",
            ("find", 1): "dies after",
            ("line", 4): "torn",
        },
        bars=3,
    ),
    "a_bar_closes_while_it_is_dead": Story({("submit", 1): "dies after"}, bars=3, down=HOUR),
    # a calm session dies after each request and each write of a bar
    **{
        f"dies_after_{port}_{number}": Story({(port, number): "dies after"}, bars=2)
        for port, count in (("account", 2), ("reserve", 2), ("submit", 2), ("audit", 2))
        for number in range(1, count + 1)
    },
    **{f"dies_after_state_{n}": Story({("state", n): "dies after"}, bars=2) for n in range(1, 11)},
    **{
        f"dies_settling_{port}_{n}": Story(
            {("submit", 1): "no answer", (port, n): "dies after"}, bars=2
        )
        for port, n in (("line", 2), ("find", 1), ("line", 3))
    },
}


def told(world: World) -> list[dict[str, Any]]:
    """The events of a world in the words of ``proofs/tla/LiveSessionRun.tla``."""
    story, events = world.story, world.book.events
    lines: list[dict[str, Any]] = [{"event": "world", "bars": story.bars, "orders": story.orders}]
    newest, shown, over = 0, (-1, None), True
    for event, after in zip(events, [*events[1:], None], strict=True):
        while newest < world.newest(event.at):
            newest += 1
            lines.append({"event": "bar", "bar": newest})
        order = {"bar": event.bar, "number": event.number}
        if event.what in ("start", "crash"):
            lines.append({"event": event.what})
            over = event.what == "crash"
        elif event.what in ("reserve", "submit", "find", "settled"):
            lines.append({"event": event.what, **order})
        elif event.what == "answer":
            said = {"acked": "acked", "ORDER_REJECTED": "rejected"}.get(event.said, "error")
            lines.append({"event": "answer", **order, "said": said})
        elif event.what == "read":
            good = after is not None and after.what == "shown"
            name = "read_again" if event.said == "decision" else "read"
            lines.append({"event": name, "good": good})
        elif event.what == "state":
            session, state, _ = event.said
            if state is not None and (event.bar, state) != shown:
                shown = (event.bar, state)
                lines.append({"event": "state", "bar": event.bar, "state": state})
            if session == "stopped" and not over:
                lines.append({"event": "stop"})
                over = True
    return lines


def record(name: str, killed: bool = True) -> list[dict[str, Any]]:
    """One recorded run; its processes really die."""
    with played(STORIES[name], killed=killed) as world:
        return told(world)


def main(folder: Path) -> None:
    for name in STORIES:
        lines = "".join(json.dumps(line) + "\n" for line in record(name))
        (folder / f"{name}.ndjson").write_text(lines, encoding="utf-8")


if __name__ == "__main__":
    serve_all()
    main(Path(sys.argv[1]))
