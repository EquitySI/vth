"""The rules of an account's event stream (Spec 33 section 14.12): ``EVT-R1`` an event books nothing
and loses nothing, ``EVT-R2`` how many reads events cause, ``EVT-R3`` where a socket may open,
``EVT-R4`` when the next connection is tried, ``EVT-R5`` how long a quiet connection stays,
``EVT-R6`` what ``vth connectors watch`` tells. A failure starts with the rule.

The real service, watch and fill journal run with the fake connector, a venue in memory and a clock
the test moves. What a rule expects is worked out here from the drawn case. No test opens a socket.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import math
import os
import tempfile
import time
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

from python.stream_double import CREDS, KEY, Desk, VenueSocket, settle

from logic.every import Drawn, drawn, every
from vector_trading.connectors import stream
from vector_trading.connectors.errors import ConnectorConfigError, RateLimited
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment


@contextlib.contextmanager
def _home() -> Iterator[str]:
    """A home for the service; without ``VT_HOME`` the fake venue keeps its orders in memory. No
    rule here is about a crash, so nothing waits for the disk."""
    with (
        tempfile.TemporaryDirectory() as home,
        mock.patch.dict("os.environ"),
        mock.patch("os.fsync"),
    ):
        os.environ.pop("VT_HOME", None)
        yield home


def _run(body: Coroutine[Any, Any, None]) -> None:
    asyncio.run(body)


#: Seconds that a failing case may be made smaller; a case takes milliseconds, a list of them more.
SMALLER = 10.0


def _soon(test: Callable[[Any], None]) -> Callable[[Any], None]:
    """Once a case failed and ``SMALLER`` is over, only cases that failed are played again: the test
    fails then with the smallest one found so far. Until a case fails, every one is played."""
    failed: dict[str, float] = {}

    @functools.wraps(test)
    def run(case: Any) -> None:
        over = failed and time.monotonic() - min(failed.values()) > SMALLER
        if over and repr(case) not in failed:
            return
        try:
            test(case)
        except BaseException:
            failed.setdefault(repr(case), time.monotonic())
            raise

    return run


# ------------------------------------------------------------- EVT-R1: nothing booked, nothing lost

ORDERS = ("a", "b", "c")


class Step(NamedTuple):
    """``fill`` an order at the venue, ``order``/``account``/``quote`` event, ``drop``, ``wait``."""

    what: str
    order: str = "a"
    seconds: float = 0.0


def _story(draw: Drawn) -> tuple[Step, ...]:
    kinds = ("fill", "order", "order", "order", "account", "quote", "drop", "wait", "wait")
    return tuple(
        Step(draw.choice(kinds), draw.choice(ORDERS), draw.randint(1, 30) / 10)
        for _ in range(draw.randint(1, 14))
    )


async def _r1(story: tuple[Step, ...], home: str) -> None:
    async with Desk(Path(home)) as desk:
        for name in ORDERS:
            await desk.order(name, "300")
        await desk.live()
        filled: list[str] = []
        due: list[str] = []
        for step in story:
            if step.what == "fill" and step.order not in filled:
                desk.fill(step.order)
                filled.append(step.order)
            elif step.what == "order":  # a running total, whatever the venue has filled
                desk.socket.say(type="order", id=step.order, filled=str(step.seconds * 100))
                due = list(filled)
            elif step.what == "account":
                desk.socket.say(type="account")
            elif step.what == "quote":
                touch = {"bid": "1", "ask": "2", "bid_size": "300", "ask_size": "300"}
                desk.socket.say(type="quote", symbol="BTCUSDT", **touch)
            elif step.what == "drop":
                desk.socket.drop()
                due = list(filled)
                await desk.clock.advance(61)
            elif step.what == "wait":
                await desk.clock.advance(step.seconds)
            booked = [order for _, order, _ in desk.journal()]
            assert booked == filled[: len(booked)], f"EVT-R1: {booked} booked, {filled} filled"
        await desk.clock.advance(3)
        rows = desk.journal()
        names = [order for _, order, _ in rows]
        assert names == filled[: len(names)], f"EVT-R1: {names} booked, {filled} filled"
        assert len(names) >= len(due), f"EVT-R1: {names} booked after an event, {due} filled"
        assert all(qty in ("300", "3E+2") for _, _, qty in rows), f"EVT-R1: {rows}"
        still = {row["client_order_id"] for row in await desk.service.open_orders(KEY)}
        assert still == set(ORDERS) - set(filled), "EVT-R1: an event changed an order"


@every(
    drawn(_story),
    (
        Step("order", "a", 1),
        Step("wait", "a", 2),
        Step("order", "a", 2),
        Step("wait", "a", 2),
        Step("fill", "a"),
        Step("order", "a", 3),
    ),
    (Step("fill", "b"), Step("drop"), Step("fill", "a"), Step("order", "a", 3)),
    # Three fills wait for one read: more than one page of the venue.
    (Step("fill", "c"), Step("fill", "a"), Step("fill", "b"), Step("order", "a", 3)),
)
@_soon
def test_evt_r1_an_event_books_no_fill_and_the_read_books_each_once(
    story: tuple[Step, ...],
) -> None:
    with _home() as home:
        _run(_r1(story, home))


# --------------------------------------------------------------------- EVT-R2: how many reads


class Burst(NamedTuple):
    """The times of the events in milliseconds, no two of them with the same last two digits, and
    how long each read takes."""

    events: tuple[int, ...]
    read: int


def _burst(draw: Drawn) -> Burst:
    count = draw.randint(1, 8)
    times = tuple(sorted(draw.randint(0, 60) * 100 + index + 1 for index in range(count)))
    return Burst(times, draw.choice((0, 300, 1000, 2500)))


def _reads(burst: Burst) -> list[int]:
    """When the reads start: a second after the first event that no read has seen, or after the
    read during which it came."""
    starts: list[int] = []
    left, free = list(burst.events), 0
    while left:
        start = max(left[0], free) + 1000
        starts.append(start)
        left = [at for at in left if at > start]
        free = start + burst.read
    return starts


async def _r2(burst: Burst, home: str) -> None:
    async with Desk(Path(home)) as desk:
        await desk.live()
        begin = desk.clock.seconds
        starts: list[int] = []
        read = desk.connector.open_orders

        async def slow() -> Any:
            starts.append(round((desk.clock.seconds - begin) * 1000))
            await desk.clock.sleep(burst.read / 1000)
            return await read()

        desk.connector.open_orders = slow
        for at in burst.events:
            await desk.clock.advance(begin + at / 1000 - desk.clock.seconds)
            desk.socket.say(type="order", id="x", filled="1")
        await desk.clock.advance(60)
        assert starts == _reads(burst), f"EVT-R2: reads at {starts}, expected {_reads(burst)}"


@every(drawn(_burst), Burst((1, 102, 203, 304, 405), 0), Burst((1, 1502), 1000))
@_soon
def test_evt_r2_the_events_of_a_second_are_one_read_and_none_is_missed(burst: Burst) -> None:
    with _home() as home:
        _run(_r2(burst, home))


# --------------------------------------------------------------------- EVT-R3: where a socket opens

HOSTS = (
    "stream.example.test",
    "other.example.test",
    "example.test",
    "stream.example.test.other.test",
)


class Address(NamedTuple):
    scheme: str
    user: str
    host: str
    port: str
    #: The hosts of the class, and of its package's manifest (``None``: no package).
    named: tuple[str, ...]
    manifest: tuple[str, ...] | None


def _address(draw: Drawn) -> Address:
    def some() -> tuple[str, ...]:
        return tuple(host for host in HOSTS[:2] if draw.randint(0, 3))

    return Address(
        draw.choice(("wss", "wss", "wss", "wss", "ws", "https")),
        draw.choice(("", "", "", "", "me@", "me:word@")),
        draw.choice((HOSTS[0], HOSTS[0], HOSTS[0], *HOSTS)),
        draw.choice(("", "", "", ":443", ":8443", ":80")),
        some(),
        some() if draw.randint(0, 1) else None,
    )


async def _r3(case: Address, home: str) -> None:
    allowed = (
        case.scheme == "wss"
        and not case.user
        and case.port in ("", ":443")
        and case.host in case.named
        and (case.manifest is None or case.host in case.manifest)
    )
    url = f"{case.scheme}://{case.user}{case.host}{case.port}/v1"
    names = {Environment.SANDBOX: case.named}
    async with Desk(Path(home)) as desk:
        desk.connector.stream_url = lambda: url
        with (
            mock.patch.object(FakeConnector, "stream_hosts", names),
            mock.patch.object(stream, "_manifest_hosts", return_value=case.manifest),
        ):
            task = desk.watch()
            await desk.clock.advance(3)
        dialled = [address for _, address in desk.venue.dials]
        assert dialled == ([url] if allowed else []), f"EVT-R3: {url} dialled {len(dialled)} times"
        if not allowed:
            assert isinstance(task.exception(), ConnectorConfigError), "EVT-R3: no refusal"


GOOD = Address("wss", "", HOSTS[0], "", HOSTS[:1], HOSTS[:1])


@every(
    drawn(_address),
    GOOD,
    GOOD._replace(scheme="ws"),
    GOOD._replace(port=":8443"),
    GOOD._replace(host=HOSTS[3]),
    GOOD._replace(manifest=HOSTS[1:2]),
)
@_soon
def test_evt_r3_a_socket_opens_only_to_a_host_the_class_and_its_manifest_name(
    case: Address,
) -> None:
    with _home() as home:
        _run(_r3(case, home))


# --------------------------------------------------------------------- EVT-R4: the next connection


class Link(NamedTuple):
    """How a connection goes: ``down``, ``live`` for ``seconds`` and then dropped, or ``refused``
    at the sign-in, after which the person signs in ``seconds`` later."""

    how: str
    seconds: float = 0.0


def _links(draw: Drawn) -> tuple[Link, ...]:
    def one() -> Link:
        how = draw.choice(("down", "down", "down", "live", "live", "refused"))
        if how == "live":
            return Link(how, draw.choice((0.5, 2, 59, 59.5, 60, 61, 200)))
        return Link(how, draw.choice((1, 7, 33, 4000)) if how == "refused" else 0.0)

    return tuple(one() for _ in range(draw.randint(1, 9)))


def _dials(links: tuple[Link, ...]) -> list[float]:
    """When each connection is tried: the one after ``links`` too."""
    now, pause, times = 0.0, 1.0, [0.0]
    for link in links:
        now += link.seconds if link.how == "live" else 0.0
        if link.how == "refused":
            now += 5 * math.ceil(link.seconds / 5)
            pause = 1.0
        else:
            if link.how == "live" and link.seconds >= 60:
                pause = 1.0
            now += pause
            pause = min(pause * 2, 60.0)
        times.append(now)
    return times


async def _r4(links: tuple[Link, ...], home: str) -> None:
    async with Desk(Path(home)) as desk:
        waiting: list[asyncio.Task[None]] = []
        left = list(links)

        async def open_one(url: str) -> VenueSocket:
            link = left.pop(0) if left else Link("live", 1e9)
            desk.venue.down = link.how == "down"
            desk.venue.answer = "refused" if link.how == "refused" else "welcome"
            one = await type(desk.venue).open(desk.venue, url)

            async def later() -> None:
                await desk.clock.sleep(link.seconds)
                if link.how == "live":
                    one.drop()
                else:
                    await desk.service.auth(KEY, CREDS)

            waiting.append(asyncio.ensure_future(later()))
            return one

        desk.venue.open = open_one  # type: ignore[method-assign]
        desk.watch()
        expected = _dials(links)
        await desk.clock.advance(expected[-1] + 0.25)
        times = [at for at, _ in desk.venue.dials]
        assert times == expected, f"EVT-R4: tried at {times}, expected {expected}"
        for task in waiting:
            task.cancel()
        await settle()


@every(
    drawn(_links),
    (Link("down"),) * 9,
    (Link("refused", 4000),),
    (Link("down"), Link("down"), Link("live", 60), Link("down")),
    (Link("down"), Link("down"), Link("live", 59), Link("down")),
    parts=5,
)
@_soon
def test_evt_r4_a_lost_connection_waits_and_a_refused_sign_in_waits_for_the_person(
    links: tuple[Link, ...],
) -> None:
    with _home() as home:
        _run(_r4(links, home))


# --------------------------------------------------------------------- EVT-R5: a quiet connection


class Quiet(NamedTuple):
    """A signed-in connection: the pauses before each message, the seconds until each ping is
    answered (``None``: never; those of later pings are short), and how long the test looks."""

    gaps: tuple[int, ...]
    pongs: tuple[float | None, ...]
    seconds: int = 1000


def _quiet(draw: Drawn) -> Quiet:
    gaps = (1, 20, 150, 280, 299, 301, 310, 319, 322, 335, 700, 3600)
    pongs = (0.05, 0.05, 4.5, 19, 19.9, 20.1, 21, 45, None)
    return Quiet(
        tuple(draw.choice(gaps) for _ in range(draw.randint(0, 6))),
        tuple(draw.choice(pongs) for _ in range(draw.randint(0, 6))),
    )


def _messages(case: Quiet) -> list[float]:
    """When the messages come: no two times of a case meet, so none of them hides another."""
    now, times = 0, []
    for index, gap in enumerate(case.gaps):
        now += gap
        times.append(now + (index + 1) / 1000)
    return times


def _pings(case: Quiet) -> tuple[list[float], float | None]:
    """When a ping leaves, and when the connection is lost (``None``: it stays)."""
    pongs, pings, heard = list(case.pongs), [], 0.0
    messages = _messages(case)
    end = (messages[-1] if messages else 0) + case.seconds
    while True:
        while messages and messages[0] < heard + 300:
            heard = max(heard, messages.pop(0))
        if heard + 300 > end:
            return pings, None
        pings.append(heard + 300)
        after = pongs.pop(0) if pongs else 0.05
        if after is None or after > 20:
            return pings, pings[-1] + 20
        heard = pings[-1] + after


async def _r5(case: Quiet, home: str) -> None:
    pings, lost = _pings(case)
    messages = _messages(case)
    async with Desk(Path(home)) as desk:
        desk.venue.pongs = list(case.pongs)
        desk.watch()
        await settle()
        assert desk.states == ["connecting", "live"]
        socket = desk.socket
        end = (messages[-1] if messages else 0) + case.seconds
        for at in [at for at in messages if lost is None or at < lost]:
            await desk.clock.advance(at - desk.clock.seconds)
            socket.say(type="subscribed")
        await desk.clock.advance((end if lost is None else lost - 0.01) - desk.clock.seconds)
        times = [round(at, 3) for at, _ in socket.pings]
        dials = len(desk.venue.dials)
        assert dials == 1, f"EVT-R5: {dials} connections, expected 1 until {lost or end:.2f} s"
        assert times == [round(at, 3) for at in pings], f"EVT-R5: pings {times}, expected {pings}"
        assert desk.states[-1] == "live" and not socket.closed, "EVT-R5: the connection was closed"
        assert all(data == b"" for _, data in socket.pings), "EVT-R5: a ping with a content"
        if lost is not None:
            await desk.clock.advance(0.02)
            assert socket.closed, "EVT-R5: no pong for 20 seconds, and the connection stays"
            assert desk.states[-1] == "waiting", f"EVT-R5: {desk.states[-1]} without a pong"


@every(
    drawn(_quiet),
    Quiet((), (), 3600),
    Quiet((), (19,)),
    Quiet((), (21,)),
    Quiet((310,), (19,)),
    Quiet((310,), (None,)),
)
@_soon
def test_evt_r5_a_quiet_connection_stays(case: Quiet) -> None:
    with _home() as home:
        _run(_r5(case, home))


# --------------------------------------------------------------------- EVT-R6: what an event tells

#: What the venue says of an order; none of it is in an event of the command.
FIGURES = {"id": "id-771133", "symbol": "BTCUSDT", "qty": "771133.5", "price": "0.771133"}


class Word(NamedTuple):
    """An event of the venue, the seconds after it, and how the next read of its part goes: it
    takes ``read`` seconds, after ``fails`` tries that the venue turned down."""

    what: str
    seconds: float = 3.0
    read: float = 0.0
    fails: int = 0


def _words(draw: Drawn) -> tuple[Word, ...]:
    kinds = ("order", "order", "order", "account", "account", "fill", "quote", "rules", "drop")
    return tuple(
        Word(
            draw.choice(kinds),
            draw.randint(0, 50) / 10,
            draw.choice((0.0, 0.0, 0.3, 2.5)),
            draw.choice((0, 0, 0, 1)),
        )
        for _ in range(draw.randint(1, 10))
    )


def _says_no_figure(update: stream.WatchUpdate, name: str, fields: dict[str, Any]) -> None:
    text = f"{name} {json.dumps(fields)}"
    assert not any(word in text for word in FIGURES.values()), f"EVT-R6: {text}"
    if name == "changed":
        assert set(fields) == {"parts"} and fields["parts"], f"EVT-R6: {text}"
        assert set(fields["parts"]) <= {"orders", "account"}, f"EVT-R6: {text}"
        return
    pause = {"retry_in": update.retry_in} if update.state is stream.WatchState.WAITING else {}
    assert name == "state" and fields == {"state": update.state.value, **pause}, f"EVT-R6: {text}"


async def _r6(words: tuple[Word, ...], home: str) -> None:
    async with Desk(Path(home)) as desk:
        #: What was read to its end and what was told, in the order in which it happened.
        log: list[tuple[str, str]] = []
        busy: list[str] = []
        #: The update, its event, and what was still being read. The watch only logs an error of
        #: ``on_change``, so an event is judged after the story.
        told: list[tuple[stream.WatchUpdate, str, dict[str, Any], tuple[str, ...]]] = []
        now = Word("")

        def read(part: str, call: Callable[..., Any]) -> Callable[..., Any]:
            async def one(*args: Any) -> Any:
                nonlocal now
                busy.append(part)
                try:
                    await desk.clock.sleep(now.read)
                    if now.fails:
                        now = now._replace(fails=now.fails - 1)
                        raise RateLimited("slow down", retry_after=1)
                    document = await call(*args)
                finally:
                    busy.remove(part)
                if part == "account" or (part == "fills" and not document["fills"]):
                    log.append(("read", "orders" if part == "fills" else part))
                return document

            return one

        def tell(update: stream.WatchUpdate) -> None:
            event = stream.watch_event(update)
            if event is None:
                return
            told.append((update, *event, tuple(busy)))
            if event[0] == "changed":
                log.extend(("told", part) for part in event[1].get("parts", ()))

        service: Any = desk.service
        for part, name in (("orders", "open_orders"), ("fills", "fills")):
            setattr(service, name, read(part, getattr(service, name)))
        service.account_snapshot = read("account", service.account_snapshot)
        desk.on_change = tell
        for name in ORDERS:
            await desk.order(name, "300")
        desk.watch()
        await desk.clock.advance(5)
        left = list(ORDERS)
        for word in words:
            now = word
            if word.what == "fill" and left:
                desk.fill(left.pop())
            if word.what in ("fill", "order"):
                desk.socket.say(type="order", filled=FIGURES["qty"], **FIGURES)
            elif word.what == "account":
                desk.socket.say(type="account", cash=FIGURES["qty"])
            elif word.what == "quote":
                touch = {"bid": "0.771133", "ask": "771133.5", "bid_size": "1", "ask_size": "1"}
                desk.socket.say(type="quote", symbol=FIGURES["symbol"], **touch)
            elif word.what == "rules":
                limits = {"floor": "0.771133", "ceiling": "771133.5", "halted": False}
                desk.socket.say(type="rules", symbol=FIGURES["symbol"], **limits)
            elif desk.states[-1:] != ["waiting"]:
                desk.socket.drop()
            await desk.clock.advance(word.seconds)
        now = Word("")
        await desk.clock.advance(200)
        for update, name, fields, still in told:
            _says_no_figure(update, name, fields)
            assert not (name == "changed" and still), f"EVT-R6: {fields} while {still} was read"
        reads = [part for kind, part in log if kind == "read"]
        assert reads[:2] == ["orders", "account"], f"EVT-R6: {log} after the sign-in"
        expected = [(kind, part) for part in reads for kind in ("read", "told")]
        assert log == expected, f"EVT-R6: {log}, expected {expected}"
        asked = {"fill": "orders", "order": "orders", "account": "account"}
        last = {asked[word.what] for word in words[-1:] if word.what in asked}
        assert last <= set(reads[2:]), f"EVT-R6: no event for {last} in {log}"


@every(
    drawn(_words),
    (Word("order"),),
    (Word("account"),),
    (Word("fill", read=2.5), Word("quote"), Word("rules")),
    (Word("order", fails=1), Word("drop"), Word("account")),
)
@_soon
def test_evt_r6_an_event_names_a_part_only(words: tuple[Word, ...]) -> None:
    with _home() as home:
        _run(_r6(words, home))
