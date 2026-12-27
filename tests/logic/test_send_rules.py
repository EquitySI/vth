"""One order is sent at most once, and nothing after a halt (Spec 43 section 3.13), on the real
``ConnectorService.submit``: ``SEND-R1`` to ``SEND-R3``.

Four tests take nearly all the time of the gate's 100,000 cases: the drawn stories of each rule and the
drawn waits of ``SEND-R3``. An xdist worker holds the test it runs and the next one, so two of them in a
row run one after the other while the other workers stand idle: keep short tests between them.
"""

from __future__ import annotations

import asyncio
import math
import os
import selectors
import stat
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, ClassVar, NamedTuple, TypeVar

import httpx
import pytest
from hypothesis import Phase, given, settings

from logic.caps_cases import RUN, SYMBOL, TARGET, Desk, Venue
from logic.every import AT_ONCE, CASES, Drawn, drawn, every
from logic.exec_cases import Case
from logic.send_world import ANSWERS, World, steps
from vector_trading.connectors import account_files
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.bots._lock import FileLock

T = TypeVar("T")


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """What a power cut keeps is a matter of ``send_world``, which counts each ``fsync`` itself."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


def order(name: str, **more: Any) -> dict[str, Any]:
    values = {"client_order_id": name, "symbol": SYMBOL, "side": "BUY", "type": "LIMIT"}
    return values | {"qty": "1", "limit_price": "10"} | more


# -- the drawn stories: two processes, one step at a time --------------------------------------------

STEPS_OF_A_STORY = 160  # about ``AT_ONCE`` orders
#: How often each thing happens. The last ones are bad, and most steps are none of them.
ALWAYS = {"go": 40, "through": 10, "wait": 1, "long wait": 1}
BAD = {"kill": 2, "cut": 2, "fails": 1, "power": 1, "lost": 1, "half": 1, "delete": 1}
KINDS = {
    "SEND-R1": ALWAYS | BAD | {"halt": 1},
    "SEND-R2": ALWAYS | {"halt": 6, "kill": 1},
    "SEND-R3": ALWAYS | {"go": 60, "through": 4, "wait": 3, "long wait": 2, "kill": 1, "cut": 1},
}
Step = tuple[str, int, int]


def story_of(rule: str) -> Callable[[Drawn], list[Step]]:
    kinds = [kind for kind, times in KINDS[rule].items() for _ in range(times)]

    def story(rng: Drawn) -> list[Step]:
        return [
            (rng.choice(kinds), rng.randint(1, 2), rng.randint(0, 15))
            for _ in range(STEPS_OF_A_STORY)
        ]

    return story


def play(world: World, steps: list[Step]) -> None:
    """Play the steps, then let the trouble end: each process sends a new order after it. The story
    ends at the first thing that breaks a rule."""
    newest = 1
    for kind, process, which in steps:
        if world.wrong:
            return
        one, answer = world.of(process), ANSWER_OF.get(which, "acked")
        if kind in ("wait", "long wait"):
            world.wait(10.0 if kind == "wait" else 31.0)
        elif kind == "halt":
            if world.halted:
                world.resume()
            else:
                world.halt()
        elif kind in ("power", "lost", "half"):
            world.power(lost=kind != "power", half=kind == "half")
        elif kind == "delete" and world.away is not None:
            world.restore()
        elif kind == "delete":
            world.finish(process, answer)
            world.finish(3 - process, answer)
            if world.can_delete:
                world.delete()
        elif world.torn and world.idle and which < 8:
            world.repair()
        elif one.at is None:  # half of the ids are new, the others are the last ones again
            newest += which >= 8
            world.ask(process, max(1, newest - which % 4), other=which == 1)
        elif kind == "kill":
            world.kill(process)
        elif kind == "cut" and world.finish(process, answer, before="line"):
            world.kill(process, cut=True)
        elif kind == "fails" and world.finish(process, answer, before=DISK[which % 2]):
            world.go(process, fails=True)
        elif kind == "through":
            world.finish(process, answer)
        elif world.of(process).at is not None:
            world.go(process, answer=answer)
    if world.halted:
        world.resume()
    for process in (*world.workers, *world.workers):
        world.finish(process)  # twice: the first one may wait for the lock of the other
    for process in world.workers:
        if world.wrong:
            return
        if world.away is not None:
            world.restore()
        if world.torn:
            world.repair()
        world.ask(process, newest + process)
        world.finish(process)
        assert world.wrong or world.events[-1]["said"] == "acked", (
            "a new order is not sent, and nothing is wrong"
        )


DISK = ("sync", "folder")
ANSWER_OF = dict(enumerate(ANSWERS, 1))
WORLD: list[World] = []


class NoNetwork(httpx.AsyncBaseTransport):
    """The transport of a venue in memory: nothing asks it for anything."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"a request left: {request.method} {request.url}")


class Stories(World):
    """The world of the drawn stories. A process that comes back opens its venue anew, and the core then
    makes a network client, which reads every root certificate: 3 ms, and two fifths of a story of
    ``SEND-R1``. The venue is in memory and sends no request, so the client gets a transport that
    refuses each one."""

    def service(self, monotonic: Callable[[], float]) -> ConnectorService:
        service = super().service(monotonic)
        service._transport = NoNetwork()
        return service


@pytest.fixture(scope="module", autouse=True)
def _world() -> Iterator[None]:
    world = Stories()
    WORLD.append(world)
    yield
    WORLD.remove(world)
    world.close()


def stories(rule: str) -> Callable[[Callable[[list[Step]], None]], Callable]:
    """``every`` for stories: one is about ``AT_ONCE`` orders, so it is one example and no list. It is
    not made smaller, which takes minutes: it ends at what breaks a rule, and names every event."""

    def decorate(test: Callable[[list[Step]], None]) -> Callable:
        examples = math.ceil(CASES / AT_ONCE)
        run = given(drawn(story_of(rule), 400))(test)
        return settings(
            max_examples=examples, deadline=None, database=None, phases=(Phase.generate,)
        )(run)

    return decorate


def judge(story: list[Step]) -> None:
    world = WORLD[0]
    with steps():
        world.reset()
        try:
            play(world, story)
        finally:
            world.power(lost=False, half=False)
    assert not world.wrong, f"{world.wrong[0]} in {world.events}"


@stories("SEND-R1")
def test_send_r1_no_id_of_the_journal_is_sent_again(story: list[Step]) -> None:
    judge(story)


# -- the disk and the notes ---------------------------------------------------------------------------


class Killed(BaseException):
    """The process is gone in the middle of its ``fsync``."""


def synced(patch: pytest.MonkeyPatch, broken: BaseException | None = None) -> list[str]:
    """What reached the disk, as ``file`` and ``folder``; ``broken`` meets the sync of a folder."""
    seen: list[str] = []

    def sync(descriptor: int) -> None:
        folder = stat.S_ISDIR(os.fstat(descriptor).st_mode)
        if folder and broken is not None:
            raise broken
        seen.append("folder" if folder else "file")

    patch.setattr(os, "fsync", sync)
    return seen


@pytest.mark.skipif(os.name != "posix", reason="a folder is synced on POSIX only")
def test_send_r1_the_name_of_the_journal_is_on_disk_before_each_send() -> None:
    """The process that made the journal may have died before it synced the folder: without that
    a power cut can take the whole file, and the order after it is sent again."""
    desk = Desk()
    try:
        desk.caps(max_order_value=Decimal(100))
        with pytest.MonkeyPatch.context() as patch:
            synced(patch, Killed())
            with pytest.raises(Killed):
                RUN(desk.service.submit(TARGET, order("f-1"), dry_run=False))
        assert desk.writes() == 0
        with pytest.MonkeyPatch.context() as patch:
            seen = synced(patch)
            RUN(desk.service.submit(TARGET, order("f-2"), dry_run=False))
        assert (seen, desk.writes()) == (["file", "folder"], 1)
        with pytest.MonkeyPatch.context() as patch:
            synced(patch, OSError("the disk is full"))
            with pytest.raises(ConnectorError) as refused:
                RUN(desk.service.submit(TARGET, order("f-3"), dry_run=False))
        assert refused.value.code == "CONNECTOR_CONFIG"
        assert refused.value.details["field"] == "send_journal"
        assert desk.writes() == 1
    finally:
        desk.close()


@stories("SEND-R2")
def test_send_r2_after_a_halt_only_the_order_on_its_way_is_sent(story: list[Step]) -> None:
    judge(story)


@pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\r", "\n"])
def test_send_r1_a_note_with_a_line_break_of_any_kind_gets_the_first_answer_again(
    mark: str,
) -> None:
    """The audit is one row a line, and only a newline ends a line."""
    desk = Desk()
    try:
        desk.caps(max_order_value=Decimal(100))
        noted = order("n-1", note=f"a{mark}b")
        first = RUN(desk.service.submit(TARGET, noted, dry_run=False))["ack"]
        again = RUN(desk.service.submit(TARGET, noted, dry_run=False))["ack"]
        assert again == first | {"duplicate": True}
        assert desk.writes() == 1
        assert [row["request"]["note"] for row in desk.service.audit(TARGET).read()] == [
            f"a{mark}b"
        ] * 2
    finally:
        desk.close()


@stories("SEND-R3")
def test_send_r3_one_process_at_a_time_has_the_account(story: list[Step]) -> None:
    judge(story)


# -- SEND-R3: the wait -------------------------------------------------------------------------------


class QuickSelector(selectors.DefaultSelector):
    """Time moves only when the event loop would wait: 45 seconds take no time."""

    now = 0.0

    def select(self, timeout: float | None = None) -> Any:
        assert timeout is not None, "the story waits for ever"
        self.now += timeout
        return super().select(0)


class QuickLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.clock = QuickSelector()
        super().__init__(self.clock)

    def time(self) -> float:
        return self.clock.now


class SlowVenue(Venue):
    """Takes its time over the order ahead and notes when each order reached it."""

    slow: ClassVar[dict[str, float]] = {}
    reached: ClassVar[dict[str, float]] = {}

    async def submit(self, order: Any) -> Any:
        type(self).reached[order.client_order_id] = asyncio.get_running_loop().time()
        await asyncio.sleep(type(self).slow.get(order.client_order_id, 0))
        return await super().submit(order)


class Said(NamedTuple):
    """What became of a call: its answer, and when it began and ended."""

    word: str
    began: float
    ended: float
    details: dict[str, Any]


class Queue:
    """One service on a quick clock, an order ahead, and another process that holds the lock."""

    def __init__(self, limit: float) -> None:
        self.desk = Desk(SlowVenue)
        self.desk.caps(max_order_value=Decimal(100))
        self.loop = QuickLoop()
        self.service = self.desk.service
        self.service._monotonic, self.service._lock_wait = self.loop.time, limit
        self.venue = self.desk.venue
        self.venue.slow, self.venue.reached = {}, {}  # type: ignore[attr-defined]
        self.other = FileLock(account_files.lock_file(self.service.root, "fake", "main"))

    async def call(self, work: Awaitable[Any]) -> Said:
        began, details = self.loop.time(), {}
        try:
            done = await work
            word = "sent" if "ack" in done else "cancelled"
        except ConnectorError as error:
            word, details = error.code, error.details
        return Said(word, began, self.loop.time(), details)

    async def submit(self, name: str, watched: bool = False) -> Said:
        """``watched`` as from a client over HTTP: the service asks whether it has left."""
        gone = (lambda: False) if watched else None
        call = self.service.submit(TARGET, order(name), dry_run=False, abandoned=gone)
        return await self.call(call)

    async def cancel(self, name: str) -> Said:
        return await self.call(self.service.cancel(TARGET, name))

    async def hold(self, seconds: float) -> None:
        """Another process has the account for so long, from now on."""
        if seconds:
            assert self.other.try_acquire()
            await asyncio.sleep(seconds)
            self.other.release()

    def run(self, story: Awaitable[T]) -> T:
        try:
            return self.loop.run_until_complete(story)
        finally:
            self.other.release()

    def close(self) -> None:
        self.desk.close()
        self.loop.close()


@contextmanager
def queue(limit: float = 30.0) -> Iterator[Queue]:
    made = Queue(limit)
    try:
        yield made
    finally:
        made.close()


LIMIT, POLL = 500, 50  # milliseconds; a poll of the lock is as in the code


def wait_case(rng: Drawn) -> Case:
    """An order ahead that starts first and is slow, and another process that has the lock."""
    near = (0, 0, LIMIT - POLL, LIMIT - 1, LIMIT, LIMIT + 1, LIMIT + POLL, 4 * LIMIT)
    return {
        "ahead": rng.choice((None, 0, 1, 120, LIMIT - 120, LIMIT)),
        "slow": rng.choice((*near, rng.randint(0, 2 * LIMIT))),
        "held": rng.choice((*near, rng.randint(0, 2 * LIMIT))),
        "watched": rng.choice((False, True)),
    }


#: One order waits 45 s in the queue of its process: before the fix it was sent after them.
QUEUED = {"ahead": 0, "slow": 90 * LIMIT, "held": 0, "watched": False}
#: Half of the limit in the queue and the other half at the lock, and a little more.
SHARED = {"ahead": 250, "slow": 0, "held": 2 * LIMIT, "watched": True}


WAITS: list[Queue] = []


@pytest.fixture(scope="module", autouse=True)
def _waits() -> Iterator[None]:
    with queue(LIMIT / 1000) as line:
        WAITS.append(line)
        yield
        WAITS.remove(line)


@pytest.mark.parametrize("watched", [False, True])
@pytest.mark.parametrize(("ahead", "word"), [(29.9, "sent"), (30.1, "CONNECTOR_RATE_LIMITED")])
def test_send_r3_an_order_waits_30_seconds_behind_another_one(
    ahead: float, word: str, watched: bool
) -> None:
    with queue() as line:
        line.venue.slow = {"a": ahead}  # type: ignore[attr-defined]

        async def story() -> tuple[Said, Said]:
            first = asyncio.ensure_future(line.submit("a"))
            await asyncio.sleep(0)
            return await line.submit("b", watched), await first

        behind, first = line.run(story())
        assert (first.word, behind.word) == ("sent", word)
        assert line.desk.writes() == 1 + (word == "sent")


@every(drawn(wait_case), QUEUED, SHARED)
def test_send_r3_one_wait_covers_the_queue_of_the_process_and_the_lock(case: Case) -> None:
    line = WAITS[0]
    line.desk.number += 1
    first, second = f"ahead-{line.desk.number}", f"behind-{line.desk.number}"
    line.venue.slow = {first: case["slow"] / 1000}  # type: ignore[attr-defined]
    line.venue.reached.clear()  # type: ignore[attr-defined]
    for path in (line.service.send_journal(TARGET).path, line.service.audit(TARGET).path):
        path.unlink(missing_ok=True)
    before = line.desk.writes()

    async def story() -> tuple[Said | None, Said]:
        other, ahead = asyncio.ensure_future(line.hold(case["held"] / 1000)), None
        await asyncio.sleep(0)
        if case["ahead"] is not None:
            ahead = asyncio.ensure_future(line.submit(first))
            await asyncio.sleep(case["ahead"] / 1000)
        behind = await line.submit(second, case["watched"])
        await other
        return (None if ahead is None else await ahead), behind

    held_until = line.loop.time() + case["held"] / 1000
    ahead, behind = line.run(story())
    text = f"SEND-R3 {case}: {behind}, ahead {ahead}"
    free = max(held_until, 0.0 if ahead is None else ahead.ended)  # both locks from then on
    waited, tick = behind.ended - behind.began, 2.1 * POLL / 1000
    if behind.word == "sent":
        start = line.venue.reached[second]  # type: ignore[attr-defined]
        assert start - behind.began <= LIMIT / 1000 + 1e-6, f"{text}: sent after the limit"
    else:
        assert behind.word == "CONNECTOR_RATE_LIMITED", text
        assert behind.details["retry_after"] == 1, text
        assert second not in line.venue.reached, text  # type: ignore[attr-defined]
        assert LIMIT / 1000 - 1e-6 <= waited <= LIMIT / 1000 + tick, f"{text}: refused in time"
        assert free >= behind.began + LIMIT / 1000 - tick, f"{text}: the account was free"
        rows = [
            row for row in line.service.audit(TARGET).read() if row["client_order_id"] == second
        ]
        assert [(row["sent"], row["error"]["code"]) for row in rows] == [
            (False, "CONNECTOR_RATE_LIMITED")
        ], text
        assert line.run(line.submit(second)).word == "sent", f"{text}: the id is not free"
    sent = 1 + (ahead is not None and ahead.word == "sent")
    assert line.desk.writes() - before == sent, text


def test_send_r3_a_cancel_waits_behind_a_slow_order_as_long_as_it_takes() -> None:
    """An order that stays open is the riskier side, so a cancel keeps its place in the queue."""
    with queue() as line:
        assert line.run(line.submit("open")).word == "sent"
        line.venue.slow = {"slow": 45.0}  # type: ignore[attr-defined]

        async def story() -> Said:
            slow = asyncio.ensure_future(line.submit("slow"))
            await asyncio.sleep(0)
            done = await line.cancel("open")
            assert (await slow).word == "sent"
            return done

        done = line.run(story())
        assert (done.word, round(done.ended - done.began)) == ("cancelled", 45)
