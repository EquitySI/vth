"""A damaged order audit line never lets an id be sent twice (Spec 33 section 5.6, CAP-06).

A home from before the send journal holds its sent ids only in the audit (rows with
``sent: true``). When such a line is damaged, the service cannot tell which id it held, so a
real submit of an id the journal does not hold is refused and nothing is sent.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import multiprocessing
import os
import queue
import threading
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.audit_scan import scan_audit
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig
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
LIMITS = {"max_order_value": "100000000", "max_orders_per_day": 5, "caps_currency": "VND"}


class _Following(MockClock):
    def __init__(self, source: Callable[[], datetime]) -> None:
        self._source = source

    def __call__(self) -> datetime:
        return self._source()


class LoggedDnse(DnseSandbox):
    """``DnseSandbox`` over its own ``DnseMock``; each order request is a ``venue.log`` line."""

    book: ClassVar[Path]

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        mock = DnseMock(_Following(clock or MockClock()))

        def handler(request: httpx.Request) -> httpx.Response:
            parts = [part for part in request.url.path.split("/") if part]
            if request.method == "POST" and parts[-1:] == ["orders"]:
                with (self.book / "venue.log").open("a", encoding="utf-8") as handle:
                    handle.write(request.content.decode("utf-8") + "\n")
            return mock.handler(request)

        client = httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(handler)
        )
        super().__init__(config, http=client, clock=clock)


def service(home: Path, book: Path) -> ConnectorService:
    book.mkdir(parents=True, exist_ok=True)
    venue = type("BookedDnse", (LoggedDnse,), {"book": book})
    return ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"dnse-sandbox": venue},
        order_proof=lambda connector_id, cls: None,
        lock_wait=20.0,
    )


def received(book: Path) -> list[dict[str, Any]]:
    path = book / "venue.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def sign_in(svc: ConnectorService) -> None:
    first = await svc.auth(TARGET)
    if first["authenticated"]:  # the stored token of an earlier sign-in is still live
        return
    done = await svc.auth(TARGET, {"otp_type": "email_otp", "passcode": OTP_CODE})
    assert done["authenticated"], done


async def older_home(home: Path, book: Path) -> Path:
    """A home whose one sent order (``c1``) is held only by its audit row, as before #307."""
    async with service(home, book) as svc:
        svc.add_account(
            TARGET,
            environment="sandbox",
            fields={"api_key": API_KEY, "api_secret": API_SECRET},
            **LIMITS,
        )
        await sign_in(svc)
        await svc.submit(TARGET, ORDER, dry_run=False)
        svc.send_journal(TARGET).path.unlink()  # the home as an older release left it
        return svc.audit(TARGET).path


async def submit(home: Path, book: Path, order: dict[str, str]) -> str:
    async with service(home, book) as svc:
        await sign_in(svc)
        try:
            result = await svc.submit(TARGET, order, dry_run=False)
        except ConnectorError as error:
            return error.code
    return "duplicate" if result["ack"]["duplicate"] else "sent"


def test_a_cut_sent_line_on_dnse_refuses_its_repeat(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    audit = asyncio.run(older_home(home, book))
    line = audit.read_bytes()
    assert b'"sent":true' in line
    audit.write_bytes(line[: line.index(b'"sent":true') + 4])  # a write cut off mid-row
    assert asyncio.run(submit(home, book, ORDER)) == "CONNECTOR_CONFIG"
    assert len(received(book)) == 1


def test_an_intact_sent_line_on_dnse_is_still_not_sent_twice(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    asyncio.run(older_home(home, book))
    assert asyncio.run(submit(home, book, ORDER)) == "duplicate"
    assert len(received(book)) == 1


def test_a_refused_id_is_sent_once_a_person_checked_the_line(tmp_path: Path) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    audit = asyncio.run(older_home(home, book))
    line = audit.read_bytes()
    audit.write_bytes(line[: line.index(b'"sent":true')] + b"\n")
    assert asyncio.run(submit(home, book, {**ORDER, "client_order_id": "c2"})) == (
        "CONNECTOR_CONFIG"
    )
    check(audit, 1)
    assert asyncio.run(submit(home, book, {**ORDER, "client_order_id": "c2"})) == "sent"
    assert asyncio.run(submit(home, book, ORDER)) == "ORDER_UNKNOWN"  # c1 is readable in it
    assert len(received(book)) == 2


# -- concurrent senders: threads and processes on one home ----------------------------------------


def _instance(home: str, book: str, order: dict[str, str], start: Any, results: Any) -> None:
    async def run() -> str:
        async with service(Path(home), Path(book)) as svc:
            turn = FileLock(Path(book) / "sign-in.lock")
            while not turn.try_acquire():
                await asyncio.sleep(0.01)
            try:
                await sign_in(svc)
            finally:
                turn.release()
            start.wait(60.0)
            try:
                result = await svc.submit(TARGET, order, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "duplicate" if result["ack"]["duplicate"] else "sent"

    results.put(asyncio.run(run()))


def run_processes(home: Path, book: Path, orders: list[dict[str, str]]) -> list[str]:
    context = multiprocessing.get_context("spawn")
    results: Queue[str] = context.Queue()
    start: Barrier = context.Barrier(len(orders))
    processes = [
        context.Process(target=_instance, args=(str(home), str(book), order, start, results))
        for order in orders
    ]
    for process in processes:
        process.start()
    outcomes = [results.get(timeout=60.0) for _ in processes]
    for process in processes:
        process.join(60.0)
        assert process.exitcode == 0
    return sorted(outcomes)


def run_threads(home: Path, book: Path, orders: list[dict[str, str]]) -> list[str]:
    results: queue.Queue[str] = queue.Queue()
    start = threading.Barrier(len(orders))
    threads = [
        threading.Thread(target=_instance, args=(str(home), str(book), order, start, results))
        for order in orders
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60.0)
    return sorted(results.get_nowait() for _ in threads)


@pytest.mark.parametrize("runner", [run_threads, run_processes], ids=["threads", "processes"])
def test_concurrent_senders_on_a_damaged_audit_send_nothing_then_one(
    tmp_path: Path, runner: Callable[[Path, Path, list[dict[str, str]]], list[str]]
) -> None:
    home, book = tmp_path / "home", tmp_path / "venue"
    audit = asyncio.run(older_home(home, book))
    line = audit.read_bytes()
    audit.write_bytes(line[:40] + b"\n")
    c2 = {**ORDER, "client_order_id": "c2"}
    assert runner(home, book, [ORDER, ORDER, c2, c2]) == ["CONNECTOR_CONFIG"] * 4
    assert len(received(book)) == 1
    check(audit, 1)
    assert runner(home, book, [c2, c2, c2]) == ["duplicate", "duplicate", "sent"]
    assert len(received(book)) == 2


# -- in one process, over the in-memory fake venue ------------------------------------------------

FAKE = "fake:main"
FAKE_CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
BUY = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.01",
    "limit_price": "30000",
}
C2 = {**BUY, "client_order_id": "c2"}


class MemoryFake(FakeConnector):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)


def sync(func: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))

    return wrapper


async def fake_home(home: Path, *, legacy: bool = True) -> ConnectorService:
    """A signed-in fake account that sent ``c1``; ``legacy`` drops the journal (pre-#307)."""
    svc = ConnectorService(
        home,
        store=MemoryStore(),
        clock=lambda: datetime(2026, 11, 24, 9, 0, tzinfo=UTC),
        monotonic=lambda: 0.0,
        connectors={"fake": MemoryFake},
        order_proof=lambda connector_id, cls: None,
    )
    svc.add_account(
        FAKE, environment="sandbox", fields=FAKE_CREDS, max_order_value="1000", caps_currency="USDT"
    )
    await svc.auth(FAKE)
    await svc.submit(FAKE, BUY, dry_run=False)
    if legacy:
        svc.send_journal(FAKE).path.unlink()
    return svc


def writes(svc: ConnectorService) -> int:
    venue: Any = svc._open[FAKE]
    return int(venue.transport.writes)


async def outcome(svc: ConnectorService, order: dict[str, str]) -> str:
    try:
        result = await svc.submit(FAKE, order, dry_run=False)
    except ConnectorError as error:
        if error.code == "CONNECTOR_CONFIG":
            return f"CONNECTOR_CONFIG:{error.details['field']}"
        return error.code
    return "duplicate" if result["ack"]["duplicate"] else "sent"


REFUSED = "CONNECTOR_CONFIG:order_audit"


def check(audit: Path, number: int, sha256: str | None = None, **extra: Any) -> Path:
    """Append the person's check of damaged line ``number`` (its current hash by default)."""
    if sha256 is None:
        raw = audit.read_bytes().split(b"\n")[number - 1]
        sha256 = hashlib.sha256(raw).hexdigest()
    path = audit.with_name(audit.name.replace(".orders.jsonl", ".audit-checked.jsonl"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"v": 1, "line": number, "sha256": sha256, **extra}) + "\n")
    return path


@sync
async def test_a_cut_at_every_byte_never_sends_either_id(tmp_path: Path) -> None:
    """Every cut of the sent row, alone, with a newline, or with the next row glued to it."""
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    row = audit.read_bytes()[:-1]
    glued = row.replace(b'"c1"', b'"c9"') + b"\n"
    for cut in range(1, len(row)):
        for tail in (b"", b"\n", glued):
            audit.write_bytes(row[:cut] + tail)
            for order in (BUY, C2):
                assert await outcome(svc, order) == REFUSED, (cut, tail[:1], order)
    assert writes(svc) == 1
    assert not svc.send_journal(FAKE).path.exists()


@sync
async def test_an_intact_row_is_a_duplicate_and_another_id_is_sent(tmp_path: Path) -> None:
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    audit.write_bytes(b"\n" + audit.read_bytes().replace(b"\n", b"\r\n") + b"\n\n")
    assert await outcome(svc, BUY) == "duplicate"
    assert await outcome(svc, C2) == "CONNECTOR_SEND_JOURNAL_MISSING"
    hand = '{"v":1,"client_order_id":"c1","at":"2026-11-24T09:00:00.000Z","order_value":null,'
    svc.send_journal(FAKE).path.write_text(hand + '"request":null}\n')
    assert await outcome(svc, C2) == "sent"
    assert writes(svc) == 2


DAMAGE = {
    "invalid_utf8": lambda row: row.replace(b'"c1"', b'"c\xff"'),
    "nul_bytes": lambda row: b"\0" * len(row),
    "array": lambda row: b"[" + row + b"]",
    "number": lambda row: b"1",
    "null": lambda row: b"null",
    "string": lambda row: json.dumps(row.decode()).encode(),
    "sent_missing": lambda row: row.replace(b'"sent":true,', b""),
    "sent_string": lambda row: row.replace(b'"sent":true', b'"sent":"true"'),
    "sent_number": lambda row: row.replace(b'"sent":true', b'"sent":1'),
    "sent_null": lambda row: row.replace(b'"sent":true', b'"sent":null'),
    "sent_cut": lambda row: row.replace(b'"sent":true', b'"sent":tr'),
    "sent_flipped": lambda row: row.replace(b'"sent":true', b'"sent":trve'),
    "dry_run_string": lambda row: row.replace(b'"dry_run":false', b'"dry_run":"no"'),
    "id_number": lambda row: row.replace(b'"client_order_id":"c1"', b'"client_order_id":1'),
    "id_cut": lambda row: row.replace(b'"client_order_id":"c1"', b'"client_order_id":"c'),
    "action_other": lambda row: row.replace(b'"action":"submit"', b'"action":"sub"'),
    "action_list": lambda row: row.replace(b'"action":"submit"', b'"action":["submit"]'),
    "at_missing": lambda row: row.replace(b'"at":', b'"t":', 1),
    "duplicate_key": lambda row: row[:-1] + b',"sent":false}',
    "nan": lambda row: row.replace(b'"latency_ms":0', b'"latency_ms":NaN'),
    "huge": lambda row: row[:-1] + b',"pad":"' + b"x" * 8_000_000,
    "deep": lambda row: b"[" * 100_000,
}


@pytest.mark.parametrize("kind", sorted(DAMAGE))
@sync
async def test_a_damaged_row_refuses_every_id_the_journal_lacks(tmp_path: Path, kind: str) -> None:
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    row = audit.read_bytes()[:-1]
    audit.write_bytes(DAMAGE[kind](row) + b"\n")
    before = audit.read_bytes()
    for order in (BUY, C2, BUY):
        assert await outcome(svc, order) == REFUSED
    assert writes(svc) == 1
    assert audit.read_bytes().startswith(before)  # rows were appended, none rewritten
    dry = await svc.submit(FAKE, C2)
    assert dry["would_submit"] is False
    assert [item["name"] for item in dry["risk"]["checks"] if not item["ok"]] == ["order_audit"]


@sync
async def test_the_refusal_says_why_and_what_to_check(tmp_path: Path) -> None:
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    row = audit.read_bytes()
    audit.write_bytes(row + b"garbage\n")
    digest = hashlib.sha256(b"garbage").hexdigest()
    with pytest.raises(ConnectorError) as caught:
        await svc.submit(FAKE, C2, dry_run=False)
    error = caught.value
    message = str(error)
    assert error.details["field"] == "order_audit"
    assert error.details["guard"] == "order_audit"
    assert error.details["damaged"] == [{"line": 2, "sha256": digest}]
    assert f"line 2 sha256 {digest}" in message
    assert "This call sent nothing" in message
    assert "open_orders and fills_since" in message
    assert "fake-main.audit-checked.jsonl" in message
    assert "Do not edit, empty or delete the audit" in message
    assert "Nothing was sent." not in message  # it claims only what this call did


@sync
async def test_a_cut_last_line_keeps_its_hash_when_a_row_is_joined_to_it(tmp_path: Path) -> None:
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    audit.write_bytes(audit.read_bytes()[:-30])
    with pytest.raises(ConnectorError) as first:
        await svc.submit(FAKE, C2, dry_run=False)
    assert b"\n" not in audit.read_bytes()[:-1]  # the refusal's row is joined to the cut row
    with pytest.raises(ConnectorError) as second:
        await svc.submit(FAKE, C2, dry_run=False)
    assert first.value.details["damaged"] == second.value.details["damaged"]
    (item,) = first.value.details["damaged"]
    check(audit, 1, item["sha256"])
    assert await outcome(svc, C2) == "sent"  # the joined refusal row held nothing
    assert await outcome(svc, BUY) == "ORDER_UNKNOWN"  # c1 is still readable in the cut row
    assert writes(svc) == 2


@sync
async def test_ids_the_journal_holds_behave_as_before(tmp_path: Path) -> None:
    """A home with the journal: a repeat is answered as before; only a new id is refused."""
    svc = await fake_home(tmp_path, legacy=False)
    audit = svc.audit(FAKE).path
    audit.write_bytes(audit.read_bytes() + b'{"at":"2026-11-24T09:00')
    assert await outcome(svc, BUY) == "duplicate"
    assert await outcome(svc, {**BUY, "qty": "0.02"}) == "ORDER_DUPLICATE"
    assert await outcome(svc, C2) == REFUSED
    dry = await svc.submit(FAKE, BUY)
    assert dry["would_submit"] is True
    assert writes(svc) == 1


@sync
async def test_a_crash_mid_audit_row_leaves_the_journaled_id_unknown(tmp_path: Path) -> None:
    """Journal written, venue answered, audit row cut: as before, the id is ORDER_UNKNOWN."""
    svc = await fake_home(tmp_path, legacy=False)
    audit = svc.audit(FAKE).path
    audit.write_bytes(audit.read_bytes()[:-50])
    assert await outcome(svc, BUY) == "ORDER_UNKNOWN"
    assert await outcome(svc, C2) == REFUSED
    assert writes(svc) == 1


@sync
async def test_cancel_and_reads_ignore_a_damaged_audit(tmp_path: Path) -> None:
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    audit.write_bytes(audit.read_bytes() + b"garbage\n")
    assert len(svc.audit(FAKE).read()) == 1  # the listing reader still skips it
    assert [order["client_order_id"] for order in await svc.open_orders(FAKE)] == ["c1"]
    assert (await svc.cancel(FAKE, "c1"))["canceled"] is True
    assert await svc.open_orders(FAKE) == []


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="POSIX file modes, no root")
@sync
async def test_an_unreadable_audit_refuses_every_send(tmp_path: Path) -> None:
    svc = await fake_home(tmp_path, legacy=False)
    audit = svc.audit(FAKE).path
    try:
        for order in (BUY, C2):
            audit.chmod(0o200)  # write-only: the refusal's row lands, and the writer sets 0600
            with pytest.raises(ConnectorError) as caught:
                await svc.submit(FAKE, order, dry_run=False)
            assert caught.value.details["field"] == "order_audit"
            assert "This call sent nothing" in str(caught.value)
    finally:
        audit.chmod(0o600)
    assert writes(svc) == 1


@sync
async def test_a_read_error_or_a_folder_in_place_of_the_audit_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = await fake_home(tmp_path)
    audit = svc.audit(FAKE).path
    real = Path.read_bytes

    def failing(path: Path) -> bytes:
        if path == audit:
            raise OSError(5, "Input/output error")
        return real(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", failing)
        assert await outcome(svc, C2) == REFUSED
    audit.rename(audit.with_suffix(".kept"))
    audit.mkdir()
    with pytest.raises(IsADirectoryError):
        await svc.submit(FAKE, C2, dry_run=False)  # the refusal's own audit row cannot land
    assert writes(svc) == 1


# -- the person's check: number and hash, exactly -------------------------------------------------


async def damaged_home(home: Path) -> tuple[ConnectorService, Path, str]:
    svc = await fake_home(home)
    audit = svc.audit(FAKE).path
    audit.write_bytes(audit.read_bytes()[:-1].replace(b'"sent":true', b'"sent":tr') + b"\n")
    raw = audit.read_bytes().split(b"\n")[0]
    return svc, audit, hashlib.sha256(raw).hexdigest()


def _line(**entry: Any) -> bytes:
    return json.dumps(entry).encode() + b"\n"


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param(lambda h: _line(v=1, line=2, sha256=h), id="wrong_number"),
        pytest.param(lambda h: _line(v=1, line=1, sha256="0" * 64), id="wrong_hash"),
        pytest.param(lambda h: _line(v=1, line=1, sha256=h.upper()), id="upper_hash"),
        pytest.param(lambda h: _line(v=1, line=1, sha256=h[:-1]), id="short_hash"),
        pytest.param(lambda h: _line(v=1, line=1, sha256=h, extra=1), id="extra_key"),
        pytest.param(lambda h: _line(v=1, line=1), id="missing_hash"),
        pytest.param(lambda h: _line(v=2, line=1, sha256=h), id="version_2"),
        pytest.param(lambda h: _line(v=True, line=1, sha256=h), id="version_true"),
        pytest.param(lambda h: _line(v=1, line=True, sha256=h), id="line_true"),
        pytest.param(lambda h: _line(v=1, line="1", sha256=h), id="line_string"),
        pytest.param(lambda h: _line(v=1, line=1, sha256=h, note=5), id="note_number"),
        pytest.param(
            lambda h: f'{{"v":1,"line":1,"sha256":"{h}","line":2}}\n'.encode(), id="duplicate_key"
        ),
        pytest.param(
            lambda h: f'{{"v":1,"line":2,"sha256":"{h}","line":1}}\n'.encode(),
            id="duplicate_key_last_matches",
        ),
        pytest.param(lambda h: f'{{"v":1,"line":1,"sha256":"{h}"'.encode(), id="cut"),
        pytest.param(lambda h: f'[1,"{h}"]\n'.encode(), id="array"),
        pytest.param(lambda h: b"\xff" + _line(v=1, line=1, sha256=h), id="invalid_utf8"),
    ],
)
@sync
async def test_a_check_that_is_not_exact_clears_nothing(
    tmp_path: Path, lines: Callable[[str], bytes]
) -> None:
    svc, audit, digest = await damaged_home(tmp_path)
    checked = audit.with_name("fake-main.audit-checked.jsonl")
    checked.write_bytes(lines(digest))
    assert await outcome(svc, C2) == REFUSED
    assert writes(svc) == 1


@sync
async def test_a_valid_check_clears_its_line_only(tmp_path: Path) -> None:
    svc, audit, digest = await damaged_home(tmp_path)
    audit.write_bytes(audit.read_bytes() + b"second damage\n")
    assert await outcome(svc, C2) == REFUSED  # its row is line 3
    checked = check(audit, 1, digest, note="checked at the venue: c1 exists")
    assert await outcome(svc, C2) == REFUSED  # line 2 still blocks
    check(audit, 2)
    checked.write_bytes(b"not json\n" + checked.read_bytes() + b"\n")  # a bad line beside them
    assert await outcome(svc, C2) == "sent"
    assert await outcome(svc, BUY) == "ORDER_UNKNOWN"
    assert await outcome(svc, {**BUY, "client_order_id": "c3"}) == "sent"
    assert writes(svc) == 3


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="POSIX file modes, no root")
@sync
async def test_an_unreadable_check_file_clears_nothing(tmp_path: Path) -> None:
    svc, audit, digest = await damaged_home(tmp_path)
    checked = check(audit, 1, digest)
    checked.chmod(0)
    try:
        assert await outcome(svc, C2) == REFUSED
    finally:
        checked.chmod(0o600)
    checked.rename(checked.with_suffix(".kept"))
    checked.mkdir()
    assert await outcome(svc, C2) == REFUSED
    assert writes(svc) == 1


def test_the_scan_reads_rows_and_names_damage_by_number_and_hash() -> None:
    row = b'{"at":"x","action":"submit","client_order_id":"c1","dry_run":false,"sent":true}'
    other = row.replace(b'"c1"', b'"c2"')
    cut = row[:60]
    scan = scan_audit(
        row + b"\n\n" + cut + other + other + b"\n" + row + other + b"\n" + cut + b"\n" + row
    )
    assert [item["client_order_id"] for item in scan.rows] == ["c1", "c2", "c2", "c1", "c2", "c1"]
    digest = hashlib.sha256(cut).hexdigest()
    assert [(item.number, item.sha256, item.ids) for item in scan.damaged] == [
        (3, digest, ("c1",)),
        (5, digest, ("c1",)),
    ]
    assert scan_audit(row).rows and not scan_audit(row).damaged  # whole, without its newline
    assert scan_audit(b"").damaged == []
