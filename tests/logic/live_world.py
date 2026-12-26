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

Time is a number: it moves when somebody sleeps or asks the venue, never by itself.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import pickle
import shutil
import signal
import sys
import tempfile
import threading
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple, NoReturn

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
from vector_trading.services import data as data_service
from vector_trading.services import (
    follows,
    live,
    live_session,
    live_session_base,
    paper,
)
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import EMPTY, Files, Options, Plan
from vector_trading.services.live_want import Want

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
#: What can happen at a call of each port, besides that it works.
MOMENTS: dict[str, tuple[str, ...]] = {
    "state": DEATHS,  # a write of the state file
    "line": (*DEATHS, "torn"),  # a line of the session journal
    "reserve": DEATHS,  # a line of the send journal
    "audit": DEATHS,  # a row of the order audit
    "account": (*DEATHS, "no answer", "hangs", "no number", "signed out"),
    "find": (*DEATHS, "no answer", "hangs", "signed out"),
    "submit": (*DEATHS, "no answer", "lost", "rejected", "hangs", "lost and hangs", "signed out"),
    "sleep": DEATHS,
}
READS = ("account", "find")


class Died(BaseException):
    """Not an ``Exception``, so no handler of the session survives it: a dead process runs nothing."""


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
    now: float = START
    start: int = 0


class World:
    """One account, its files and its venue, over every start of its session."""

    def __init__(self, story: Story, home: Path, *, killed: bool = False) -> None:
        self.story, self.home, self.killed = story, home, killed
        self.end = story.bars * HOUR + 4500
        self.book = Book()
        self.dead = False
        self.stop: dict[str, Any] | None = None

    # -- time --

    def moment(self, seconds: float) -> datetime:
        return T0 + timedelta(seconds=seconds)

    def clock(self) -> datetime:
        return self.moment(self.book.now)

    def monotonic(self) -> float:
        return self.book.now

    def sleep(self, seconds: float) -> None:
        with self.port("sleep"):
            self.book.now += max(seconds, self.story.step)

    @property
    def cancelled(self) -> bool:
        return self.book.now >= self.end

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

    async def ask(self, name: str, what: str) -> None:
        """What every request meets: a venue that is away, a sign-in that ended, a call that hangs."""
        self.book.now += 1
        if what == "hangs" or what == "lost and hangs":
            self.book.now += 1200  # longer than any call may take
            await asyncio.Event().wait()
        if not self.reached() or what in ("no answer", "lost"):
            raise VenueUnavailable("DNSE could not be reached; retry later.")
        if not self.signed_in() or what == "signed out":
            self.note("refused")
            raise AuthRequired()

    # -- the venue and its service --

    def document(self) -> AccountDocument:
        """The account file: the last sign-in, and when it ends."""
        now, ends, since = self.book.now, None, -HOUR
        for start, until in self.story.out:
            if until <= now:
                since = until
            elif ends is None:
                ends = self.moment(start)
        return AccountDocument(
            connector=REF.connector,
            account=REF.account,
            environment=Environment.SANDBOX,
            created_at=T0,
            updated_at=T0,
            max_order_value=Decimal(1000000),
            caps_currency="VND",
            authenticated_at=self.moment(since),
            session={} if ends is None else {"expires_at": ends.isoformat()},
        )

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

    # -- the session --

    async def run_live(self, settings: Any, *, service: Service, bar: datetime, **rest: Any) -> Any:
        """The decision of one bar: it reads the account, then it sends the orders of the bar."""
        self.note("decide", int((bar - T0).total_seconds()) // HOUR)
        orders: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        await service.account_snapshot(KEY)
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
        self.note("start")
        return live_session.start(
            SimpleNamespace(home=self.home),  # type: ignore[arg-type]
            Options(target=KEY, max_order_value=1000.0, alpha="steady", dataset="feed"),
            self.service,  # type: ignore[arg-type]
            cancel=self,
            clock=self.clock,
            monotonic=self.monotonic,
            sleep=self.sleep,
            comeback=comeback,
        )

    def play(self, starts: int = 12) -> World:
        """Start the session, and again each time its process died."""
        with ports_of(self):
            want = Want(self.home, REF, clock=self.clock)
            want.ask_running(Options(KEY, 1000.0, "steady", "feed"), PLAN, "user")
            for number in range(starts):
                self.book.start = number
                if self.killed:
                    self._fork()
                else:
                    try:
                        self.stop = self.attempt()["stop"]
                    except Died:
                        self.dead = False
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
                self.stop = self.attempt()["stop"]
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
            await world.ask("account", what)
            return {"cash": "NaN" if what == "no number" else "1000000", "positions": []}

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
        return [paper.Batch(self.world.moment(n * HOUR), rows) for n in range(-2, last + 1)]


#: Which class serves an account: the real answer, looked up once and not at every look.
resolved = functools.cache(registry.resolve_account)
url_problem = functools.cache(demo_guard._url_problem)


@contextmanager
def ports_of(world: World) -> Iterator[None]:
    """Put the ports of ``world`` where the session reaches for files, bars and decisions."""
    write, append = live_session_base.write_synced, Journal.append

    def write_synced(path: Path, data: bytes) -> None:
        if not path.name.endswith(".live.json"):
            return write(path, data)
        with world.port("state"):
            write(path, data)
            state = json.loads(data)
            bar, wait = state["bar"], state["wait"]
            number = -1 if bar is None else int(
                (datetime.fromisoformat(bar["at"]) - T0).total_seconds() // HOUR
            )  # fmt: skip
            said = (state["state"], bar and bar["state"], wait and wait["reason"])
            if said != world.book.said or number != world.book.shown:
                world.note("state", number, said=said)
            world.book.said, world.book.shown = said, number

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
        return SimpleNamespace(interval="60m", end=world.moment(world.newest() * HOUR))

    rows = {"running": True, "items": [{"dataset": "feed", "state": "running"}]}
    patches: list[tuple[Any, str, Any]] = [
        (live_session_base, "write_synced", write_synced),
        (Journal, "append", write_line),
        (live, "run_live", world.run_live),
        (live_session, "make_plan", lambda *args: PLAN),
        (live_session, "DatasetFeed", type("Bars", (Feed,), {"world": world})),
        (data_service, "load_panel", panel),
        (follows, "listing", lambda settings: rows),
        (os, "fsync", lambda number: None),
        (registry, "resolve_account", resolved),
        (demo_guard, "_url_problem", url_problem),
    ]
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


# -- the recorded runs -----------------------------------------------------------------------------

STORIES: dict[str, Story] = {
    "calm": Story(),
    "dies_after_claim": Story({("state", 5): "dies after"}),
}


def main(folder: Path) -> None:
    raise NotImplementedError


if __name__ == "__main__":
    main(Path(sys.argv[1]))
