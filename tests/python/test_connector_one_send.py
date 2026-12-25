"""One ``client_order_id`` reaches the venue at most once, across processes, restarts and kills.

The venue is the repository's DNSE mock behind ``httpx.MockTransport``, one per process, with
obviously fake credentials. DNSE takes no client order id, so the mock cannot refuse a repeat:
only the service can. Every order request the mock receives is one line of ``venue.log`` in a
shared folder, and the tests count those lines, never the audit.
"""

from __future__ import annotations

import asyncio
import functools
import json
import multiprocessing
import os
import signal
import stat
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import AuthRequired, ConnectorError, ConstraintViolation
from vector_trading.connectors.fake import (
    FakeConnector,
    FakeNoIdEchoConnector,
    FakeOtpConnector,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Constraints,
    OrderAck,
    OrderRequest,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import (
    API_KEY,
    API_SECRET,
    OTP_CODE,
    DnseMock,
    MockClock,
)
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.execution import (
    ExecutionRuntime,
    FakeClock,
    ParentOrder,
    Snapshot,
    Window,
)

T0 = MockClock()()
TARGET = "dnse-sandbox:main"
ORDER = {
    "client_order_id": "c1",
    "symbol": "ACB",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "100",
    "limit_price": "1000000",
    "tif": "DAY",
}
LIMITS = {"max_order_value": "100000000", "max_orders_per_day": 1, "caps_currency": "VND"}
PROCESS_TIMEOUT = 60.0
KILL_POINTS = ("before_send", "during_send", "after_ack")


class _Following(MockClock):
    """The mock venue's clock: the service's own, so a clock move is seen on both sides."""

    def __init__(self, source: Callable[[], datetime]) -> None:
        self._source = source

    def __call__(self) -> datetime:
        return self._source()


class LoggedDnse(DnseSandbox):
    """``DnseSandbox`` over its own ``DnseMock``; each order request is a ``venue.log`` line.

    ``kill_at`` makes the process kill itself with ``SIGKILL``: ``before_send`` when the
    service hands the order over, ``during_send`` once the venue has the request and before it
    answers, ``after_ack`` once the connector has the acknowledgement.
    """

    book: ClassVar[Path]
    kill_at: ClassVar[str | None] = None

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        mock = DnseMock(_Following(clock or MockClock()))

        def handler(request: httpx.Request) -> httpx.Response:
            parts = [part for part in request.url.path.split("/") if part]
            if request.method == "POST":
                with (self.book / "posts.log").open("a", encoding="utf-8") as handle:
                    handle.write(request.url.path + "\n")
            if request.method == "POST" and parts[-1:] == ["orders"]:
                with (self.book / "venue.log").open("a", encoding="utf-8") as handle:
                    handle.write(request.content.decode("utf-8") + "\n")
                if self.kill_at == "during_send":
                    os.kill(os.getpid(), signal.SIGKILL)
            return mock.handler(request)

        client = httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(handler)
        )
        super().__init__(config, http=client, clock=clock)

    async def submit(self, order: OrderRequest) -> OrderAck:
        if self.kill_at == "before_send":
            os.kill(os.getpid(), signal.SIGKILL)
        ack = await super().submit(order)
        if self.kill_at == "after_ack":
            os.kill(os.getpid(), signal.SIGKILL)
        return ack


def venue_class(book: Path, kill_at: str | None = None) -> type[LoggedDnse]:
    book.mkdir(parents=True, exist_ok=True)
    return type("BookedDnse", (LoggedDnse,), {"book": book, "kill_at": kill_at})


def service(
    home: Path,
    book: Path,
    kill_at: str | None = None,
    clock: Callable[[], datetime] = lambda: T0,
) -> ConnectorService:
    """One signed-in instance as one CLI command or one server builds it, on one home."""
    return ConnectorService(
        home,
        clock=clock,
        connectors={"dnse-sandbox": venue_class(book, kill_at)},
        order_proof=lambda connector_id, cls: None,
        lock_wait=20.0,
    )


def received(book: Path) -> list[dict[str, Any]]:
    """Every order request the venue received, from every process."""
    path = book / "venue.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def sign_in(svc: ConnectorService, target: str = TARGET) -> None:
    """The credentials step, then the OTP; another process may have signed in already."""
    first = await svc.auth(target)
    if first["authenticated"]:
        return
    done = await svc.auth(target, {"otp_type": "email_otp", "passcode": OTP_CODE})
    assert done["authenticated"], done


async def ready(home: Path, book: Path, **limits: Any) -> None:
    async with service(home, book) as svc:
        svc.add_account(
            TARGET,
            environment="sandbox",
            fields={"api_key": API_KEY, "api_secret": API_SECRET},
            **(limits or LIMITS),
        )


async def submit_once(
    home: Path, book: Path, order: dict[str, str], kill_at: str | None = None
) -> str:
    """Sign in and submit once; ``sent``, ``duplicate`` or the refusal's code."""
    async with service(home, book, kill_at) as svc:
        await sign_in(svc)
        try:
            result = await svc.submit(TARGET, order, dry_run=False)
        except ConnectorError as error:
            return error.code
    return "duplicate" if result["ack"]["duplicate"] else "sent"


def _instance(
    home: str,
    book: str,
    order: dict[str, str],
    kill_at: str | None,
    start: Barrier | None,
    results: Queue[str] | None,
) -> None:
    async def run() -> str:
        async with service(Path(home), Path(book), kill_at) as svc:
            # The pending auth step lives in the shared account document: sign in one by one.
            turn = FileLock(Path(book) / "sign-in.lock")
            while not turn.try_acquire():
                await asyncio.sleep(0.01)
            try:
                await sign_in(svc)
            finally:
                turn.release()
            if start is not None:
                start.wait(PROCESS_TIMEOUT)
            try:
                result = await svc.submit(TARGET, order, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "duplicate" if result["ack"]["duplicate"] else "sent"

    outcome = asyncio.run(run())
    if results is not None:
        results.put(outcome)


def run_processes(
    home: Path, book: Path, orders: list[dict[str, str]], *, together: bool = True
) -> list[str]:
    """One spawned process per order, released at once (``together``) or one after another."""
    context = multiprocessing.get_context("spawn")
    results: Queue[str] = context.Queue()
    start = context.Barrier(len(orders)) if together else None
    outcomes: list[str] = []
    processes = [
        context.Process(target=_instance, args=(str(home), str(book), order, None, start, results))
        for order in orders
    ]
    if together:
        for process in processes:
            process.start()
        outcomes = [results.get(timeout=PROCESS_TIMEOUT) for _ in processes]
    for process in processes:
        if not together:
            process.start()
            outcomes.append(results.get(timeout=PROCESS_TIMEOUT))
        process.join(PROCESS_TIMEOUT)
        assert process.exitcode == 0
    return outcomes


def killed_instance(home: Path, book: Path, order: dict[str, str], kill_at: str) -> None:
    """One process that submits ``order`` and dies by ``SIGKILL`` at ``kill_at``."""
    context = multiprocessing.get_context("spawn")
    process = context.Process(
        target=_instance, args=(str(home), str(book), order, kill_at, None, None)
    )
    process.start()
    process.join(PROCESS_TIMEOUT)
    assert process.exitcode == -signal.SIGKILL


def test_one_id_from_three_signed_in_processes_reaches_the_venue_once(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book))
    outcomes = run_processes(home, book, [ORDER, ORDER, ORDER])
    assert len(received(book)) == 1, outcomes
    assert sorted(outcomes) == ["duplicate", "duplicate", "sent"]


def test_one_id_after_a_restart_is_not_sent_again(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book))
    outcomes = run_processes(home, book, [ORDER, ORDER], together=False)
    assert outcomes == ["sent", "duplicate"]
    assert len(received(book)) == 1


def test_three_processes_book_no_more_than_max_orders_per_day(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    limits = {"max_order_value": "100000000", "max_orders_per_day": 2, "caps_currency": "VND"}
    asyncio.run(ready(home, book, **limits))
    orders = [ORDER, ORDER, {**ORDER, "client_order_id": "c2"}, {**ORDER, "client_order_id": "c3"}]
    outcomes = run_processes(home, book, orders)
    assert len(received(book)) == 2, outcomes
    assert outcomes.count("sent") == 2, outcomes


def test_the_same_id_with_another_order_is_refused_and_not_sent(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book))
    outcomes = run_processes(
        home, book, [ORDER, {**ORDER, "limit_price": "900000"}], together=False
    )
    assert outcomes == ["sent", "ORDER_DUPLICATE"]
    assert [item["price"] for item in received(book)] == [1000000]


@pytest.mark.parametrize("kill_at", KILL_POINTS)
def test_a_killed_sender_leaves_its_id_unsendable_and_counted(tmp_path: Path, kill_at: str) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(ready(home, book))
    killed_instance(home, book, ORDER, kill_at)
    venue_before = len(received(book))
    assert venue_before == (0 if kill_at == "before_send" else 1)
    assert asyncio.run(submit_once(home, book, ORDER)) == "ORDER_UNKNOWN"
    assert asyncio.run(submit_once(home, book, {**ORDER, "client_order_id": "c2"})) == (
        "ORDER_CONSTRAINT"
    )
    assert len(received(book)) == venue_before


# -- in one process, over the in-memory fake venue ------------------------------------------------

FAKE = "fake:main"
FAKE_CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
FAKE_T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
BUY = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.01",
    "limit_price": "30000",
}


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class MemoryFake(FakeConnector):
    """The fake with its order book in memory, whatever the environment says."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)


class NoQuoteFake(MemoryFake):
    capabilities = replace(FakeConnector.capabilities, supports_quote=False)


def fake_service(home: Path, clock: Clock | None = None, **kwargs: Any) -> ConnectorService:
    return ConnectorService(
        home,
        store=kwargs.pop("store", None) or MemoryStore(),
        clock=clock or Clock(FAKE_T0),
        monotonic=lambda: 0.0,
        connectors={"fake": kwargs.pop("venue", MemoryFake), "fake-otp": FakeOtpConnector},
        order_proof=lambda connector_id, cls: None,
        **kwargs,
    )


async def fake_ready(svc: ConnectorService, *, auth: bool = True, **limits: Any) -> None:
    svc.add_account(FAKE, environment="sandbox", fields=FAKE_CREDS, caps_currency="USDT", **limits)
    if auth:
        await svc.auth(FAKE)


def writes(svc: ConnectorService) -> int:
    venue: Any = svc._open[FAKE]
    return int(venue.transport.writes)


def journal_ids(svc: ConnectorService, target: str = FAKE) -> list[str]:
    path = svc.send_journal(target).path
    if not path.exists():
        return []
    return [json.loads(line)["client_order_id"] for line in path.read_bytes().splitlines()]


def sync(func: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))

    return wrapper


@sync
async def test_a_dry_run_reserves_nothing(tmp_path: Path) -> None:
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000", max_orders_per_day=1)
    result = await svc.submit(FAKE, BUY)
    assert result["would_submit"] is True
    assert journal_ids(svc) == []
    assert (await svc.submit(FAKE, BUY, dry_run=False))["ack"]["duplicate"] is False
    assert writes(svc) == 1


@sync
async def test_refusals_before_the_send_leave_the_id_free(tmp_path: Path) -> None:
    """Halt, each cap, a missing sign-in, a valuation refusal and a lock timeout reserve nothing."""
    svc = fake_service(tmp_path, lock_wait=0.0)
    await fake_ready(svc, auth=False, max_order_value="1000", max_notional_per_day="500")

    async def refused(order: Mapping[str, Any], code: str) -> None:
        with pytest.raises(ConnectorError) as caught:
            await svc.submit(FAKE, order, dry_run=False)
        assert caught.value.code == code
        assert order["client_order_id"] not in journal_ids(svc)

    await refused(BUY, "CONNECTOR_AUTH_REQUIRED")
    await svc.auth(FAKE)
    svc.halt(FAKE)
    await refused(BUY, "CONNECTOR_HALTED")
    svc.resume(FAKE)
    await refused({**BUY, "qty": "1"}, "ORDER_CONSTRAINT")
    holder = FileLock(tmp_path / "connectors" / "locks" / "fake-main.lock")
    assert holder.try_acquire()
    try:
        await refused(BUY, "CONNECTOR_RATE_LIMITED")
    finally:
        holder.release()
    assert writes(svc) == 0
    first = await svc.submit(FAKE, BUY, dry_run=False)
    assert first["ack"]["duplicate"] is False
    await refused({**BUY, "client_order_id": "c9"}, "ORDER_CONSTRAINT")
    assert journal_ids(svc) == ["c1"]


@sync
async def test_the_daily_order_cap_refusal_leaves_the_id_free(tmp_path: Path) -> None:
    clock = Clock(FAKE_T0)
    svc = fake_service(tmp_path, clock)
    await fake_ready(svc, max_order_value="1000", max_orders_per_day=1)
    await svc.submit(FAKE, BUY, dry_run=False)
    second = {**BUY, "client_order_id": "c2"}
    with pytest.raises(ConstraintViolation):
        await svc.submit(FAKE, second, dry_run=False)
    assert journal_ids(svc) == ["c1"]
    clock.now = FAKE_T0 + timedelta(days=1)
    assert (await svc.submit(FAKE, second, dry_run=False))["ack"]["duplicate"] is False
    assert writes(svc) == 2


@sync
async def test_a_valuation_refusal_leaves_the_id_free(tmp_path: Path) -> None:
    svc = fake_service(tmp_path, venue=NoQuoteFake)
    await fake_ready(svc, max_order_value="1000")
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, {**BUY, "type": "MARKET", "limit_price": None}, dry_run=False)
    assert caught.value.details["field"] == "valuation"
    assert journal_ids(svc) == []
    await svc.submit(FAKE, BUY, dry_run=False)
    assert writes(svc) == 1


@sync
async def test_a_pending_challenge_leaves_the_id_free(tmp_path: Path) -> None:
    svc = fake_service(tmp_path)
    target = "fake-otp:main"
    svc.add_account(
        target,
        environment="sandbox",
        fields=FAKE_CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    step = await svc.auth(target)
    assert step["step"]["id"] == "otp"
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(target, BUY, dry_run=False)
    assert caught.value.code == "CONNECTOR_AUTH_REQUIRED"
    assert journal_ids(svc, target) == []
    await svc.auth(target, {"otp": "123456"})
    assert (await svc.submit(target, BUY, dry_run=False))["ack"]["duplicate"] is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("symbol", "ETHUSDT"),
        ("side", "SELL"),
        ("type", "MARKET"),
        ("qty", "0.02"),
        ("limit_price", "30000.01"),
        ("tif", "IOC"),
        ("note", "another intent"),
    ],
)
@sync
async def test_the_same_id_with_any_other_field_is_refused(
    tmp_path: Path, field: str, value: str
) -> None:
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="100000")
    await svc.submit(FAKE, BUY, dry_run=False)
    other = {**BUY, field: value}
    if field == "type":
        other["limit_price"] = None
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, other, dry_run=False)
    assert caught.value.code == "ORDER_DUPLICATE"
    assert "Reconcile at the venue first" in str(caught.value)
    assert writes(svc) == 1


@sync
async def test_the_same_order_written_another_way_is_a_duplicate(tmp_path: Path) -> None:
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000")
    first = await svc.submit(FAKE, BUY, dry_run=False)
    again = await svc.submit(
        FAKE, {**BUY, "qty": "0.010", "limit_price": "30000.00"}, dry_run=False
    )
    assert again["ack"] == {**first["ack"], "duplicate": True}
    assert writes(svc) == 1
    row = svc.audit(FAKE).read()[-1]
    assert (row["sent"], row["result"]["duplicate"]) == (False, True)


@sync
async def test_a_repeat_on_a_venue_that_echoes_no_id_is_a_duplicate(tmp_path: Path) -> None:
    svc = ConnectorService(
        tmp_path,
        store=MemoryStore(),
        clock=Clock(FAKE_T0),
        monotonic=lambda: 0.0,
        connectors={"fake-shared": type("NoEcho", (FakeNoIdEchoConnector,), {"id": "fake-shared"})},
        order_proof=lambda connector_id, cls: None,
    )
    target = "fake-shared:main"
    svc.add_account(
        target,
        environment="sandbox",
        fields=FAKE_CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    await svc.auth(target)
    first = await svc.submit(target, BUY, dry_run=False)
    assert first["ack"]["venue_order_id"] is None
    again = await svc.submit(target, BUY, dry_run=False)
    assert again["ack"] == {**first["ack"], "duplicate": True}
    venue: Any = svc._open[target]
    assert venue.transport.writes == 1


def _corrupt(path: Path, kind: str) -> None:
    good = path.read_bytes()
    if kind == "torn":
        path.write_bytes(good + b'{"v":1,"client_order_id":"c7","at":"2026-11-24T09:')
    elif kind == "garbage":
        path.write_bytes(b"not json\n" + good)
    elif kind == "version":
        path.write_bytes(good.replace(b'"v":1', b'"v":2'))
    elif kind == "keys":
        path.write_bytes(good.replace(b'"v":1', b'"v":1,"extra":true'))


@pytest.mark.parametrize("kind", ["torn", "garbage", "version", "keys"])
@sync
async def test_an_unusable_journal_fails_closed(tmp_path: Path, kind: str) -> None:
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000")
    await svc.submit(FAKE, BUY, dry_run=False)
    path = svc.send_journal(FAKE).path
    _corrupt(path, kind)
    before = path.read_bytes()
    for order_id in ("c1", "c2"):
        with pytest.raises(ConnectorError) as caught:
            await svc.submit(FAKE, {**BUY, "client_order_id": order_id}, dry_run=False)
        assert caught.value.code == "CONNECTOR_CONFIG"
        assert caught.value.details["field"] == "send_journal"
        assert "Do not delete or empty the journal" in str(caught.value)
    dry = await svc.submit(FAKE, {**BUY, "client_order_id": "c2"})
    assert dry["would_submit"] is False
    assert [item["name"] for item in dry["risk"]["checks"] if not item["ok"]] == ["send_journal"]
    assert path.read_bytes() == before
    assert writes(svc) == 1


@sync
async def test_a_journal_that_cannot_be_read_or_written_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000")
    await svc.submit(FAKE, BUY, dry_run=False)
    path = svc.send_journal(FAKE).path
    saved = path.read_bytes()

    def failing_fsync(descriptor: int) -> None:
        raise OSError("disk error")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", failing_fsync)
        with pytest.raises(ConnectorError) as unwritable:
            await svc.submit(FAKE, {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert "cannot be written (OSError)" in str(unwritable.value)
    path.rename(tmp_path / "kept")
    path.mkdir()
    with pytest.raises(ConnectorError) as unreadable:
        await svc.submit(FAKE, {**BUY, "client_order_id": "c3"}, dry_run=False)
    assert "cannot be read" in str(unreadable.value)
    for caught in (unwritable, unreadable):
        assert caught.value.code == "CONNECTOR_CONFIG"
        assert caught.value.details["field"] == "send_journal"
    assert writes(svc) == 1
    assert (tmp_path / "kept").read_bytes().startswith(saved)


@sync
async def test_the_journal_works_without_unix_only_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows has no ``os.pread``: each order is still sent once and a torn line still refuses."""
    for name in ("pread", "pwrite"):
        monkeypatch.delattr(os, name, raising=False)
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000")
    first = await svc.submit(FAKE, BUY, dry_run=False)
    second = await svc.submit(FAKE, {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert first["ack"]["duplicate"] is False
    assert second["ack"]["duplicate"] is False
    again = await svc.submit(FAKE, BUY, dry_run=False)
    assert again["ack"]["duplicate"] is True
    assert journal_ids(svc) == ["c1", "c2"]
    assert writes(svc) == 2
    path = svc.send_journal(FAKE).path
    path.write_bytes(path.read_bytes() + b'{"v":1,"client_order_id":"c3"')
    before = path.read_bytes()
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, {**BUY, "client_order_id": "c3"}, dry_run=False)
    assert caught.value.details["field"] == "send_journal"
    assert "partial line" in str(caught.value)
    assert path.read_bytes() == before
    assert writes(svc) == 2


def _edit_line(path: Path, field: str, value: Any) -> None:
    row = json.loads(path.read_bytes())
    row[field] = value
    path.write_text(json.dumps(row) + "\n")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("at", "today"),
        ("at", "24-03-2026T11:00:00Z"),
        ("at", "2026-11-24T09:00:00Z"),
        ("at", "2026-11-24 09:00:00.000Z"),
        ("at", "2026-02-30T09:00:00.000Z"),
        ("at", "2026-11-24T25:00:00.000Z"),
        ("at", "2026-11-24T09:00:00.000Z "),
        ("order_value", "-100000000"),
        ("order_value", "-0.01"),
        ("v", True),
        ("v", 1.0),
    ],
)
@sync
async def test_a_hand_edited_line_the_caps_cannot_trust_fails_closed(
    tmp_path: Path, field: str, value: Any
) -> None:
    """An ``at`` not written as the service writes it, or a negative value, would free a cap."""
    svc = fake_service(tmp_path)
    limits: dict[str, Any] = {"max_notional_per_day": "400"}
    if field == "at":
        limits = {"max_orders_per_day": 1}
    await fake_ready(svc, max_order_value="1000", **limits)
    await svc.submit(FAKE, BUY, dry_run=False)
    path = svc.send_journal(FAKE).path
    _edit_line(path, field, value)
    before = path.read_bytes()
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert caught.value.details["field"] == "send_journal"
    assert "Do not delete or empty the journal" in str(caught.value)
    assert path.read_bytes() == before
    assert writes(svc) == 1


@sync
async def test_written_lines_and_valid_repairs_still_read(tmp_path: Path) -> None:
    """The service's own lines, a repair with a zero or null value and an older day all read."""
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000", max_orders_per_day=2)
    await svc.submit(FAKE, BUY, dry_run=False)
    path = svc.send_journal(FAKE).path
    row = json.loads(path.read_bytes())
    assert row["at"] == "2026-11-24T09:00:00.000Z"
    old = {**row, "client_order_id": "c0", "at": "2024-02-29T23:59:59.999Z", "order_value": "0"}
    repaired = {**row, "client_order_id": "c9", "order_value": None, "request": None}
    with path.open("a") as handle:
        handle.write(json.dumps(old) + "\n" + json.dumps(repaired) + "\n")
    held = svc.send_journal(FAKE).read()
    assert list(held) == ["c1", "c0", "c9"]
    assert held["c0"].order_value == Decimal("0")
    with pytest.raises(ConstraintViolation):
        await svc.submit(FAKE, {**BUY, "client_order_id": "c2"}, dry_run=False)
    assert writes(svc) == 1


@sync
async def test_a_hand_repaired_line_holds_its_id_and_blocks_the_notional_cap(
    tmp_path: Path,
) -> None:
    """Spec 33 section 5.6: a repaired line with ``request: null`` holds the id, value unknown."""
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000", max_notional_per_day="5000")
    path = svc.send_journal(FAKE).path
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"v": 1, "client_order_id": "c1", "at": "2026-11-24T08:00:00.000Z"}
    path.write_text(json.dumps({**line, "order_value": None, "request": None}) + "\n")
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, BUY, dry_run=False)
    assert caught.value.code == "ORDER_CONSTRAINT"
    svc.add_account(
        "fake:two",
        environment="sandbox",
        fields=FAKE_CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    two = svc.send_journal("fake:two").path
    two.write_text(json.dumps({**line, "order_value": None, "request": None}) + "\n")
    await svc.auth("fake:two")
    with pytest.raises(ConnectorError) as unknown:
        await svc.submit("fake:two", BUY, dry_run=False)
    assert unknown.value.code == "ORDER_UNKNOWN"


@sync
async def test_an_older_home_keeps_its_sent_ids_and_caps(tmp_path: Path) -> None:
    """A home from before the journal: its audit rows with ``sent: true`` still hold."""
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000", max_orders_per_day=1)
    await svc.submit(FAKE, BUY, dry_run=False)
    svc.send_journal(FAKE).path.unlink()  # the home as an older release left it
    again = await svc.submit(FAKE, BUY, dry_run=False)
    assert again["ack"]["duplicate"] is True
    with pytest.raises(ConstraintViolation):
        await svc.submit(FAKE, {**BUY, "client_order_id": "c2"}, dry_run=False)
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, {**BUY, "qty": "0.02"}, dry_run=False)
    assert caught.value.code == "ORDER_DUPLICATE"
    assert writes(svc) == 1
    assert journal_ids(svc) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
@sync
async def test_the_journal_is_private_and_holds_no_secret(tmp_path: Path) -> None:
    svc = fake_service(tmp_path)
    await fake_ready(svc, max_order_value="1000")
    await svc.submit(FAKE, BUY, dry_run=False)
    path = svc.send_journal(FAKE).path
    assert path.name == "fake-main.sends.jsonl"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    text = path.read_text(encoding="utf-8")
    assert FAKE_CREDS["api_secret"] not in text and FAKE_CREDS["api_key"] not in text
    (row,) = [json.loads(line) for line in text.splitlines()]
    assert row == {
        "v": 1,
        "client_order_id": "c1",
        "at": "2026-11-24T09:00:00.000Z",
        "order_value": "300.00",
        "request": {**BUY, "tif": "DAY", "reduce_only": False, "note": ""},
    }


# -- DNSE in one long-lived process ---------------------------------------------------------------


def posts(book: Path) -> list[str]:
    path = book / "posts.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


@sync
async def test_an_expired_dnse_token_reserves_no_id_and_the_id_sends_after_the_otp_step(
    tmp_path: Path,
) -> None:
    """A normal DNSE flow: the 8-hour trading token expires inside a long-lived process.

    The guard checks the token before the reservation: the refusal asks for the otp step, the
    id is neither reserved nor counted and nothing leaves. After the otp step the same id is
    sent once and counts once.
    """
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book)
    clock = Clock(T0)
    async with service(home, book, clock=clock) as svc:
        await sign_in(svc)
        signed_in = posts(book)
        clock.now = T0 + timedelta(hours=8, seconds=1)
        with pytest.raises(ConnectorError) as caught:
            await svc.submit(TARGET, ORDER, dry_run=False)
        assert caught.value.code == "CONNECTOR_AUTH_REQUIRED"
        assert caught.value.details["step"]["id"] == "otp"
        assert posts(book) == signed_in  # no order POST, no OTP email request
        assert journal_ids(svc, TARGET) == []
        # The refusal set the otp step pending: the otp step alone mints a new token.
        await svc.auth(TARGET, {"otp_type": "email_otp", "passcode": OTP_CODE})
        result = await svc.submit(TARGET, ORDER, dry_run=False)
        assert result["ack"]["duplicate"] is False
        with pytest.raises(ConstraintViolation):
            await svc.submit(TARGET, {**ORDER, "client_order_id": "c2"}, dry_run=False)
        assert journal_ids(svc, TARGET) == ["c1"]
    assert len(received(book)) == 1


@sync
async def test_two_account_names_on_one_venue_account_are_held_apart(tmp_path: Path) -> None:
    """Not covered: the journal and the caps belong to one ``<connector>:<account>`` name.

    Two names with the same credentials reach the same venue account; each holds its own ids
    and caps, so one id is booked once per name. Spec 33 section 5.6 lists this gap.
    """
    home, book = tmp_path / "home", tmp_path / "venue"
    await ready(home, book)
    async with service(home, book) as svc:
        svc.add_account(
            "dnse-sandbox:alt",
            environment="sandbox",
            fields={"api_key": API_KEY, "api_secret": API_SECRET},
            **LIMITS,
        )
        await sign_in(svc)
        await sign_in(svc, "dnse-sandbox:alt")
        await svc.submit(TARGET, ORDER, dry_run=False)
        await svc.submit("dnse-sandbox:alt", ORDER, dry_run=False)
    assert len(received(book)) == 2


# -- the execution runtime with a stored answer ---------------------------------------------------

EXEC_T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
EXEC_CONSTRAINTS = Constraints(
    symbol="BTCUSDT",
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    max_qty=Decimal("1000"),
    min_notional=Decimal("10"),
)


class FillingSource:
    """Fixed constraints and reference; before each slice the venue fills every open order."""

    def __init__(self, svc: ConnectorService) -> None:
        self.svc = svc

    async def constraints(self, target: str, symbol: str) -> Constraints:
        return EXEC_CONSTRAINTS

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Any, ...]:
        return ()

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        venue: Any = self.svc._open.get(FAKE)
        if venue is not None:
            for state in await venue.open_orders():
                venue.transport.fill_one([state.client_order_id])
        return Snapshot(
            at=at,
            constraints=EXEC_CONSTRAINTS,
            quote=None,
            history=(),
            reference_price=Decimal("31000"),
        )


def exec_parent(**changes: Any) -> ParentOrder:
    values: dict[str, Any] = {
        "parent_id": "exec-1",
        "account": FAKE,
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "qty": Decimal("0.3"),
        "limit_price": Decimal("30000"),
        "window": Window(EXEC_T0, EXEC_T0 + timedelta(minutes=30), timedelta(minutes=5)),
        "algo": "twap",
        "options": {},
    }
    values.update(changes)
    return ParentOrder(**values)


async def exec_run(engine: ExecutionRuntime, parent: ParentOrder) -> dict[str, Any]:
    try:
        return await engine.run(parent, dry_run=False)
    except ConnectorError as error:
        return dict(error.details)


@sync
async def test_an_exec_rerun_on_stored_new_answers_places_no_extra_order(tmp_path: Path) -> None:
    """Each child was acknowledged NEW and filled at the venue later; a rerun repeats the ids."""
    clock = FakeClock(EXEC_T0)
    svc = fake_service(tmp_path, clock)
    await fake_ready(svc, max_order_value="100000")
    engine = ExecutionRuntime(svc, FillingSource(svc), clock, clock.sleep_until, tmp_path)
    first = await exec_run(engine, exec_parent())
    sent = writes(svc)
    venue: Any = svc._open[FAKE]
    booked = len(venue._acks)
    stored = {
        row["client_order_id"]: row["result"]["status"]
        for row in svc.audit(FAKE).read()
        if row["sent"] and row.get("result")
    }
    assert set(stored.values()) == {"NEW"}, stored
    clock.set(EXEC_T0)
    second = await exec_run(engine, exec_parent())
    assert writes(svc) == sent
    assert len(venue._acks) == booked
    assert all(item["duplicate"] for item in second["slices"] if item["client_order_id"])
    assert second["totals"]["duplicate"] == first["totals"]["sent"]


class TokenExpiredFake(MemoryFake):
    """Refuses its first order before any write, as DNSE does with an expired trading token."""

    refused = False

    async def submit(self, order: OrderRequest) -> OrderAck:
        if not TokenExpiredFake.refused:
            TokenExpiredFake.refused = True
            raise AuthRequired(self.next_step())
        return await super().submit(order)


@sync
async def test_an_exec_run_stopped_by_an_expired_token_never_sends_that_child(
    tmp_path: Path,
) -> None:
    """The run stops at the refused child; a rerun of that parent stops on the same id."""
    TokenExpiredFake.refused = False
    clock = FakeClock(EXEC_T0)
    svc = fake_service(tmp_path, clock, venue=TokenExpiredFake)
    await fake_ready(svc, max_order_value="100000")
    engine = ExecutionRuntime(svc, FillingSource(svc), clock, clock.sleep_until, tmp_path)
    first = await exec_run(engine, exec_parent(limit_price=None))
    assert first["state"] == "STOPPED"
    assert first["errors"][0]["code"] == "CONNECTOR_AUTH_REQUIRED"
    assert len(journal_ids(svc)) == 1
    clock.set(EXEC_T0)
    second = await exec_run(engine, exec_parent(limit_price=None))
    assert second["state"] == "STOPPED"
    assert second["errors"][0]["code"] == "ORDER_UNKNOWN"
    assert writes(svc) == 0


# -- one order, several processes: the names DNSE does not keep


class _SharedVenue:
    """One DNSE stand-in that several services of one home reach, each with its own memory."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.mock = DnseMock(as_seen=True)

    def process(self) -> ConnectorService:
        mock = self.mock

        class OnShared(DnseSandbox):
            def __init__(self, config: Any, http: Any = None, clock: Any = None) -> None:
                client = httpx.AsyncClient(
                    base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(mock.handler)
                )
                super().__init__(config, http=client, clock=clock)

        return ConnectorService(
            self.home,
            clock=mock.clock,
            connectors={"dnse-sandbox": OnShared},
            order_proof=lambda connector_id, cls: None,
            lock_wait=5.0,
        )

    async def ready(self) -> None:
        async with self.process() as svc:
            svc.add_account(
                TARGET,
                fields={"api_key": API_KEY, "api_secret": API_SECRET},
                max_order_value="100000000",
                caps_currency="VND",
            )
            await sign_in(svc)

    def cancels(self) -> int:
        return sum(row.method == "DELETE" for row in self.mock.requests)


def test_an_order_is_cancelled_and_named_by_another_process(tmp_path: Path) -> None:
    venue = _SharedVenue(tmp_path)

    async def scenario() -> None:
        await venue.ready()
        async with venue.process() as first:
            await first.submit(TARGET, ORDER, dry_run=False)
            await first.submit(TARGET, {**ORDER, "client_order_id": "c2"}, dry_run=False)
        async with venue.process() as second:
            named = [row["client_order_id"] for row in await second.open_orders(TARGET)]
            assert named == ["c1", "c2"]
            assert (await second.cancel(TARGET, "c1"))["canceled"] is True
        async with venue.process() as third:
            assert [row["client_order_id"] for row in await third.open_orders(TARGET)] == ["c2"]
            with pytest.raises(ConnectorError, match="not cancelable"):
                await third.cancel(TARGET, "c1")
            with pytest.raises(ConnectorError, match="no DNSE order id here"):
                await third.cancel(TARGET, "never-sent")

    asyncio.run(scenario())
    assert venue.cancels() == 1


def test_a_reused_dnse_order_id_never_cancels_the_other_order(tmp_path: Path) -> None:
    """DNSE may reset sandbox data: the same order id can come back for another order."""
    venue = _SharedVenue(tmp_path)

    async def scenario() -> None:
        await venue.ready()
        async with venue.process() as svc:
            await svc.submit(TARGET, ORDER, dry_run=False)
        venue.mock._orders["1001"].update(quantity=700)  # somebody else's order by now
        async with venue.process() as svc:
            assert (await svc.open_orders(TARGET))[0]["client_order_id"] == "dnse-1001"
            with pytest.raises(ConnectorError, match="is not the order 'c1'"):
                await svc.cancel(TARGET, "c1")
        venue.mock._orders.clear()
        venue.mock._next_order = 1001
        async with venue.process() as svc:
            await svc.submit(TARGET, {**ORDER, "client_order_id": "c2"}, dry_run=False)
        async with venue.process() as svc:
            with pytest.raises(ConnectorError, match="no DNSE order id here"):
                await svc.cancel(TARGET, "c1")
            assert (await svc.open_orders(TARGET))[0]["client_order_id"] == "c2"

    asyncio.run(scenario())
    assert venue.cancels() == 0


def _sign_in_process(home: str, start: Barrier, results: Queue[str]) -> None:
    async def run() -> str:
        async with service(Path(home), Path(home) / "venue") as svc:
            start.wait(PROCESS_TIMEOUT)
            for _ in range(5):
                try:
                    await svc.auth(TARGET, {"api_key": API_KEY, "api_secret": API_SECRET})
                    done = await svc.auth(TARGET, {"otp_type": "email_otp", "passcode": OTP_CODE})
                except ConnectorError:
                    continue  # the other process moved the plan on between the two steps
                if done["authenticated"]:
                    return "signed in"
        return "not signed in"

    results.put(asyncio.run(run()))


def test_two_processes_that_store_the_token_at_once_leave_one_usable_session(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    asyncio.run(ready(home, home / "venue"))
    context = multiprocessing.get_context("spawn")
    results: Queue[str] = context.Queue()
    start = context.Barrier(2)
    processes = [
        context.Process(target=_sign_in_process, args=(str(home), start, results)) for _ in range(2)
    ]
    for process in processes:
        process.start()
    outcomes = [results.get(timeout=PROCESS_TIMEOUT) for _ in processes]
    for process in processes:
        process.join(PROCESS_TIMEOUT)
        assert process.exitcode == 0
    assert "signed in" in outcomes

    async def after() -> None:
        async with service(home, home / "venue") as svc:
            (view,) = svc.accounts()  # one whole document, never half of each
            await sign_in(svc)
            assert view["key"] == TARGET
            assert await svc.open_orders(TARGET) == []

    asyncio.run(after())


@sync
async def test_an_agents_refused_order_leaves_the_id_free_for_a_person(tmp_path: Path) -> None:
    """The last checks of an agent's order come before the send journal: the package of the
    account's connector is replaced after the first checks, while the order's rules are read."""
    home, book = tmp_path / "home", tmp_path / "book"
    await ready(home, book)
    async with service(home, book) as person:
        await sign_in(person)
        replaced: list[bool] = []

        async def constraints(self: Any, symbol: str) -> Any:
            replaced.append(True)
            return await DnseSandbox.constraints(self, symbol)

        kinds = {"dnse-sandbox": type("Later", (venue_class(book),), {"constraints": constraints})}
        async with ConnectorService(
            home,
            clock=lambda: T0,
            connectors=kinds,
            order_proof=lambda connector_id, cls: "its files changed" if replaced else None,
            actor="bot:analyst",
        ) as agent:
            with pytest.raises(ConnectorError) as refused:
                await agent.submit(TARGET, ORDER, dry_run=False)
        assert replaced and refused.value.details["guard"] == "order_right"
        assert received(book) == []
        assert list(person.send_journal(TARGET).read()) == []
        sent = await person.submit(TARGET, ORDER, dry_run=False)
    assert sent["ack"]["duplicate"] is False
    assert len(received(book)) == 1
