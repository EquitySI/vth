"""The fill journal (DRIFT-03, Spec 33 section 5.7): the file, the chain rule and every failure.

The first half drives ``FillJournal`` directly; the second goes through ``ConnectorService`` with
the in-memory fake in a temporary home, so nothing leaves the process.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import stat
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from venue_double import ANSWER, CLASSES, CREDENTIALS, Exchange, client, is_coded

from vector_trading.connectors import fill_journal as journal_module
from vector_trading.connectors import service as service_module
from vector_trading.connectors.account_files import account_stem
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.fill_journal import FillJournal, FillState
from vector_trading.connectors.models import Fill, FillsPage, Side
from vector_trading.connectors.service import ConnectorService
from vector_trading.services import drift_fills
from vector_trading.services.export import journals as export_journals

MARKER = "S3CR3T-MARKER-f111"
CREDS = {"api_key": "public-key-5678", "api_secret": f"secret-{MARKER}"}
T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
LINE_KEYS = {
    "v",
    "fill_id",
    "client_order_id",
    "symbol",
    "side",
    "qty",
    "price",
    "fee",
    "fee_currency",
    "at",
    "read_at",
}
POSIX = os.name == "posix"


def fill(n: int, *, qty: str = "0.0100", price: str = "31000.50", fee: str = "0.31000") -> Fill:
    return Fill(
        fill_id=f"f{n}",
        client_order_id=f"c{n}",
        symbol="BTCUSDT",
        side=Side.BUY,
        qty=Decimal(qty),
        price=Decimal(price),
        fee=Decimal(fee),
        fee_currency="USDT",
        at=T0 + timedelta(seconds=n),
    )


def page(*numbers: int, cursor: str | None) -> FillsPage:
    return FillsPage(tuple(fill(n) for n in numbers), cursor)


@pytest.fixture(autouse=True)
def fresh_cache() -> Iterator[None]:
    journal_module._TAILS.clear()
    yield
    journal_module._TAILS.clear()


@pytest.fixture
def journal(tmp_path: Path) -> FillJournal:
    return FillJournal.for_account(tmp_path / "connectors", "fake", "main")


def record(journal: FillJournal, cursor: str | None, data: FillsPage, at: datetime = T0) -> int:
    assert journal.lock.try_acquire()
    try:
        return journal.record_locked(cursor, data, at)
    finally:
        journal.lock.release()


def lines(journal: FillJournal) -> list[bytes]:
    return journal.path.read_bytes().splitlines()


def pos(journal: FillJournal) -> tuple[str | None, datetime | None]:
    state = journal.state()
    return state.cursor, state.read_through


def ids(journal: FillJournal) -> list[str]:
    return [row["fill_id"] for row in journal.read()[0]]


# ------------------------------------------------------------------ the chain rule


def test_a_chain_from_none_stores_exact_decimal_strings_and_moves_the_cursor(
    journal: FillJournal,
) -> None:
    exact = FillsPage((fill(1, qty="0.0100", price="31000.50", fee="1E-8"),), "1")
    assert record(journal, None, exact) == 1
    (row,) = [json.loads(line) for line in lines(journal)]
    assert set(row) == LINE_KEYS
    assert row == {
        "v": 1,
        "fill_id": "f1",
        "client_order_id": "c1",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "qty": "0.0100",
        "price": "31000.50",
        "fee": "1E-8",
        "fee_currency": "USDT",
        "at": "2026-11-24T09:00:01Z",
        "read_at": "2026-11-24T09:00:00.000Z",
    }
    assert b"0.0100" in journal.path.read_bytes()
    assert pos(journal) == ("1", None)
    assert record(journal, "1", page(2, 3, cursor="3")) == 2
    assert pos(journal) == ("3", None)
    assert ids(journal) == ["f1", "f2", "f3"]


def test_an_empty_page_at_the_stored_cursor_sets_read_through_and_it_never_goes_back(
    journal: FillJournal,
) -> None:
    record(journal, None, page(1, cursor="1"))
    later = T0 + timedelta(minutes=5)
    assert record(journal, "1", page(cursor="1"), later) == 0
    assert pos(journal) == ("1", later)
    record(journal, "1", page(cursor="1"), T0)
    assert pos(journal) == ("1", later)
    record(journal, None, page(cursor=None), later + timedelta(minutes=1))
    assert pos(journal) == ("1", later)


def test_a_page_from_another_cursor_stores_only_new_ids_and_leaves_the_state(
    journal: FillJournal,
) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    before = journal.state_path.read_bytes()
    assert record(journal, "0", page(1, 3, cursor="3")) == 1
    assert journal.state_path.read_bytes() == before
    assert record(journal, "3", page(cursor="3"), T0 + timedelta(hours=1)) == 0
    assert pos(journal) == ("2", None)
    assert ids(journal) == ["f1", "f2", "f3"]


def test_the_same_page_twice_and_a_repeated_id_inside_a_page_add_nothing(
    journal: FillJournal,
) -> None:
    twice = FillsPage((fill(1), fill(1), fill(2)), "2")
    assert record(journal, None, twice) == 2
    size = journal.path.stat().st_size
    assert record(journal, None, twice) == 0
    assert record(journal, "2", page(1, 2, cursor="2")) == 0
    assert journal.path.stat().st_size == size
    assert len(lines(journal)) == 2


def test_a_repeated_id_keeps_its_first_line(journal: FillJournal) -> None:
    record(journal, None, page(1, cursor="1"))
    changed = FillsPage((fill(1, qty="9"),), "1")
    assert record(journal, None, changed) == 0
    assert journal.read()[0][0]["qty"] == "0.0100"


# ------------------------------------------------------------------ damaged files


def test_a_torn_last_line_gets_a_newline_first_and_its_fill_is_stored_again(
    journal: FillJournal,
) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    whole = journal.path.read_bytes()
    journal.path.write_bytes(whole[: len(whole) - 20])
    journal_module._TAILS.clear()
    assert journal.read()[1] == 1
    assert ids(journal) == ["f1"]
    assert record(journal, "2", page(2, 3, cursor="3")) == 2
    assert journal.read()[1] == 1
    assert ids(journal) == ["f1", "f2", "f3"]
    assert journal.path.read_bytes().endswith(b"\n")


def test_a_torn_line_cut_just_before_its_newline_is_counted_once(journal: FillJournal) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    journal.path.write_bytes(journal.path.read_bytes()[:-1])
    journal_module._TAILS.clear()
    assert record(journal, "2", page(2, 3, cursor="3")) == 2
    assert ids(journal) == ["f1", "f2", "f3"]
    assert record(journal, "3", page(2, 3, cursor="3")) == 0


@pytest.mark.parametrize(
    "damage",
    [
        b"not json",
        b'{"v": 2}',
        b"[1, 2]",
        b'{"v": 1, "fill_id": "f9"}',
        b"\xff\xfe",
        b'{"v": true, "fill_id": "f2"}',
    ],
)
def test_a_damaged_line_is_counted_and_never_hides_a_fill(
    journal: FillJournal, damage: bytes
) -> None:
    record(journal, None, page(1, cursor="1"))
    with journal.path.open("ab") as handle:
        handle.write(damage + b"\n")
    good = json.loads(lines(journal)[0])
    for key, value in (("qty", 0.01), ("side", "HOLD"), ("price", "NaN"), ("at", "today")):
        with journal.path.open("ab") as handle:
            handle.write(json.dumps({**good, "fill_id": "f2", key: value}).encode() + b"\n")
    assert journal.read() == (journal.read()[0], 5)
    assert record(journal, "1", page(2, cursor="2")) == 1
    assert ids(journal) == ["f1", "f2"]


def test_a_journal_replaced_or_cut_behind_the_cache_is_read_again(journal: FillJournal) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    first = lines(journal)
    replacement = journal.path.with_name("other")
    replacement.write_bytes(first[0] + b"\n" + b"x" * 400 + b"\n")
    os.replace(replacement, journal.path)
    assert record(journal, "2", page(2, cursor="2")) == 1
    journal.path.write_bytes(first[0] + b"\n")
    assert record(journal, None, page(1, 2, cursor="2")) == 1
    assert ids(journal) == ["f1", "f2"]


def test_a_journal_rewritten_in_place_behind_the_cache_is_read_again(
    journal: FillJournal,
) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    data = journal.path.read_bytes()
    with journal.path.open("r+b") as handle:
        handle.write(b"x" * len(data[:-1]))
    assert record(journal, None, page(1, 2, cursor="2")) == 2


def test_a_huge_journal_is_read_in_chunks_without_losing_a_line(
    journal: FillJournal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(journal_module, "_CHUNK", 7)
    numbers = list(range(1, 2001))
    record(journal, None, page(*numbers, cursor="2000"))
    journal_module._TAILS.clear()
    assert record(journal, "2000", page(*numbers[-3:], 2001, cursor="2001")) == 1
    rows, unreadable = journal.read()
    assert (len(rows), unreadable) == (2001, 0)


# ------------------------------------------------------------------ the state file


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"[]",
        b'{"v": 1}',
        b'{"v": 1, "cursor": 5, "read_through": null, "bytes": 0}',
        b'{"v": 1, "cursor": null, "read_through": "noon", "bytes": 0}',
        b'{"v": 1, "cursor": null, "read_through": null, "bytes": -1}',
        b'{"v": 1, "cursor": null, "read_through": null, "bytes": true}',
        b'{"v": "1", "cursor": "9", "read_through": null, "bytes": 0}',
        b'{"v": 1, "cursor": "9", "read_through": null, "bytes": 0, "x": 1}',
        b"\xff",
    ],
)
def test_an_unreadable_state_file_reads_as_empty_and_is_rebuilt(
    journal: FillJournal, content: bytes
) -> None:
    journal.path.parent.mkdir(parents=True)
    journal.state_path.write_bytes(content)
    assert pos(journal) == (None, None)
    record(journal, None, page(1, cursor="1"))
    assert pos(journal) == ("1", None)


def test_a_state_of_another_version_is_read_as_empty_and_left_alone(
    journal: FillJournal,
) -> None:
    journal.path.parent.mkdir(parents=True)
    future = b'{"v": 2, "cursor": "9", "layout": "new"}'
    journal.state_path.write_bytes(future)
    assert record(journal, None, page(1, cursor="1")) == 1
    assert pos(journal) == (None, None)
    assert journal.state_path.read_bytes() == future


def test_a_state_ahead_of_a_cut_or_deleted_journal_claims_nothing(journal: FillJournal) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    record(journal, "2", page(cursor="2"), T0 + timedelta(minutes=1))
    assert journal.state().cursor == "2"
    journal.path.write_bytes(lines(journal)[0] + b"\n")
    assert pos(journal) == (None, None)
    journal.path.unlink()
    assert pos(journal) == (None, None)
    journal_module._TAILS.clear()
    record(journal, None, page(1, cursor="1"))
    assert journal.state() == FillState("1", None, None, "f1")
    assert ids(journal) == ["f1"]


def test_a_missing_state_file_counts_as_null(journal: FillJournal) -> None:
    record(journal, None, page(1, cursor="1"))
    journal.state_path.unlink()
    assert record(journal, "1", page(2, cursor="2")) == 1
    assert not journal.state_path.exists()
    record(journal, None, page(1, 2, cursor="2"))
    assert pos(journal) == ("2", None)


# ------------------------------------------------------------------ disk failures


def test_an_append_that_fails_leaves_the_state_and_the_next_read_stores_it(
    journal: FillJournal, monkeypatch: pytest.MonkeyPatch
) -> None:
    record(journal, None, page(1, cursor="1"))
    state = journal.state_path.read_bytes()

    def full(descriptor: int, data: Any) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(journal_module.os, "write", full)
    with pytest.raises(OSError, match="No space"):
        record(journal, "1", page(2, cursor="2"))
    monkeypatch.undo()
    assert journal.state_path.read_bytes() == state
    assert record(journal, "1", page(2, cursor="2")) == 1
    assert pos(journal) == ("2", None)


def test_a_short_write_then_a_failure_tears_one_line_and_loses_no_fill(
    journal: FillJournal, monkeypatch: pytest.MonkeyPatch
) -> None:
    record(journal, None, page(1, cursor="1"))
    real = os.write
    calls = []

    def half(descriptor: int, data: Any) -> int:
        calls.append(len(data))
        if len(calls) == 1:
            return real(descriptor, bytes(data[: len(data) // 2 + 5]))
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(journal_module.os, "write", half)
    with pytest.raises(OSError, match="No space"):
        record(journal, "1", page(2, 3, cursor="3"))
    monkeypatch.undo()
    assert pos(journal) == ("1", None)
    assert record(journal, "1", page(2, 3, cursor="3")) == 1
    rows, unreadable = journal.read()
    assert [row["fill_id"] for row in rows] == ["f1", "f2", "f3"]
    assert unreadable == 1
    assert pos(journal) == ("3", None)


def test_a_failed_fsync_leaves_the_state(
    journal: FillJournal, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(descriptor: int) -> None:
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(journal_module.os, "fsync", broken)
    with pytest.raises(OSError, match="I/O error"):
        record(journal, None, page(1, cursor="1"))
    monkeypatch.undo()
    assert pos(journal) == (None, None)
    assert record(journal, None, page(1, cursor="1")) == 0
    assert pos(journal) == ("1", None)


def test_a_crash_between_the_append_and_the_state_write_stores_each_fill_once(
    journal: FillJournal, tmp_path: Path
) -> None:
    record(journal, None, page(1, cursor="1"))
    script = (
        "import os, sys\n"
        "from datetime import UTC, datetime\n"
        "from decimal import Decimal\n"
        "from pathlib import Path\n"
        "from vector_trading.connectors import fill_journal as m\n"
        "from vector_trading.connectors.models import Fill, FillsPage\n"
        "m.atomic_write = lambda *a: os.kill(os.getpid(), 9)\n"
        "j = m.FillJournal.for_account(Path(sys.argv[1]), 'fake', 'main')\n"
        "f = Fill('f2', 'c2', 'BTCUSDT', 'BUY', Decimal('1'), Decimal('2'), Decimal('0'),"
        " 'USDT', datetime(2026, 11, 24, tzinfo=UTC))\n"
        "assert j.lock.try_acquire()\n"
        "j.record_locked('1', FillsPage((f,), '2'), datetime.now(UTC))\n"
    )
    run = subprocess.run(
        [sys.executable, "-c", script, str(journal.path.parent)], check=False, timeout=60
    )
    assert run.returncode == -9
    assert pos(journal) == ("1", None)
    assert len(lines(journal)) == 2
    assert record(journal, "1", FillsPage((fill(2),), "2")) == 0
    assert pos(journal) == ("2", None)
    assert len(lines(journal)) == 2


@pytest.mark.skipif(not POSIX or os.geteuid() == 0, reason="needs POSIX modes and no root")
def test_a_read_only_home_raises_and_writes_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    journal = FillJournal.for_account(home / "connectors", "fake", "main")
    home.chmod(0o500)
    try:
        with pytest.raises(PermissionError):
            record(journal, None, page(1, cursor="1"))
    finally:
        home.chmod(0o700)
    assert not journal.path.parent.exists()


@pytest.mark.skipif(not POSIX, reason="symlinks and O_NOFOLLOW are POSIX here")
def test_a_symlinked_journal_is_refused_and_its_target_untouched(
    journal: FillJournal, tmp_path: Path
) -> None:
    target = tmp_path / "elsewhere.txt"
    target.write_bytes(b"keep\n")
    journal.path.parent.mkdir()
    journal.path.symlink_to(target)
    with pytest.raises(OSError, match="symbolic links"):
        record(journal, None, page(1, cursor="1"))
    assert target.read_bytes() == b"keep\n"
    assert not journal.state_path.exists()


@pytest.mark.skipif(not POSIX, reason="POSIX modes")
def test_files_are_0600_and_folders_0700_at_creation(tmp_path: Path) -> None:
    old = os.umask(0o022)
    try:
        journal = FillJournal.for_account(tmp_path / "home" / "connectors", "fake", "main")
        record(journal, None, page(1, cursor="1"))
    finally:
        os.umask(old)
    for path in (journal.path, journal.state_path, journal.lock.path):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path
    for folder in (journal.path.parent, journal.lock.path.parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700, folder
    journal.path.chmod(0o644)
    record(journal, "1", page(2, cursor="2"))
    assert stat.S_IMODE(journal.path.stat().st_mode) == 0o600


# ------------------------------------------------------------------ names and concurrency


@pytest.mark.parametrize("account", ["a.b-c_D9", "main.fills", "x" * 120])
def test_odd_account_names_get_their_own_files_and_a_lock_no_account_lock_has(
    tmp_path: Path, account: str
) -> None:
    journal = FillJournal.for_account(tmp_path, "fake", account)
    stem = account_stem("fake", account)
    assert account_stem("fake", "a.b-c_D9") == "fake-a%2Eb%2Dc_%449"
    assert journal.path.name == f"{stem}.fills.jsonl"
    assert journal.state_path.name == f"{stem}.fills.state.json"
    assert journal.lock.path == tmp_path / "locks" / f"{stem}.fills-lock"
    assert not journal.lock.path.name.endswith(".lock")
    record(journal, None, page(1, cursor="1"))
    assert ids(journal) == ["f1"]


@pytest.mark.parametrize(("connector", "account"), [("fake", "../x"), ("fake", ""), ("../", "a")])
def test_names_that_are_not_account_ids_are_refused(
    tmp_path: Path, connector: str, account: str
) -> None:
    with pytest.raises(ConnectorConfigError):
        FillJournal.for_account(tmp_path, connector, account)


def test_two_threads_store_each_fill_once(tmp_path: Path) -> None:
    root = tmp_path / "connectors"
    errors: list[BaseException] = []

    def reader(numbers: list[int]) -> None:
        try:
            for start in range(0, len(numbers), 5):
                chunk = numbers[start : start + 10]
                journal = FillJournal.for_account(root, "fake", "main")
                while not journal.lock.try_acquire():
                    pass
                try:
                    journal.record_locked(None, page(*chunk, cursor=None), T0)
                finally:
                    journal.lock.release()
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=reader, args=(list(range(1, 201)),)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    journal = FillJournal.for_account(root, "fake", "main")
    assert len(lines(journal)) == 200
    assert ids(journal) == [f"f{n}" for n in range(1, 201)]


def test_two_processes_store_each_fill_once(tmp_path: Path) -> None:
    root = tmp_path / "connectors"
    script = (
        "import sys, time\n"
        "from datetime import UTC, datetime, timedelta\n"
        "from decimal import Decimal\n"
        "from pathlib import Path\n"
        "from vector_trading.connectors.fill_journal import FillJournal\n"
        "from vector_trading.connectors.models import Fill, FillsPage\n"
        "t = datetime(2026, 11, 24, tzinfo=UTC)\n"
        "def f(n): return Fill(f'f{n}', f'c{n}', 'BTCUSDT', 'SELL', Decimal('1'),"
        " Decimal('2'), Decimal('0.1'), 'USDT', t + timedelta(seconds=n))\n"
        "for start in range(1, 301, 7):\n"
        "    j = FillJournal.for_account(Path(sys.argv[1]), 'fake', 'main')\n"
        "    while not j.lock.try_acquire(): time.sleep(0.001)\n"
        "    try: j.record_locked(None, FillsPage(tuple(f(n) for n in range(start,"
        " min(start + 15, 301))), None), t)\n"
        "    finally: j.lock.release()\n"
    )
    runs = [subprocess.Popen([sys.executable, "-c", script, str(root)]) for _ in range(3)]
    assert [run.wait(timeout=120) for run in runs] == [0, 0, 0]
    journal = FillJournal.for_account(root, "fake", "main")
    assert len(lines(journal)) == 300
    assert len(set(ids(journal))) == 300


# ------------------------------------------------------------------ through the service


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class Ticks:
    """A monotonic clock that moves one second per reading."""

    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        self.value += 1.0
        return self.value


def service(home: Path, clock: Clock, **kwargs: Any) -> ConnectorService:
    kwargs.setdefault("monotonic", lambda: 0.0)
    return ConnectorService(
        home, store=MemoryStore(), clock=clock, connectors={"fake": FakeConnector}, **kwargs
    )


async def three_fills(svc: ConnectorService) -> None:
    svc.add_account(
        "fake:main",
        environment="sandbox",
        fields=CREDS,
        max_order_value="1000",
        caps_currency="USDT",
    )
    await svc.auth("fake:main")
    for n in (1, 2, 3):
        order = {
            "client_order_id": f"c{n}",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "qty": "0.01",
        }
        await svc.submit("fake:main", order, dry_run=False)


async def to_the_end(svc: ConnectorService, cursor: str | None = None) -> list[dict[str, Any]]:
    pages = []
    for _ in range(10):
        got = await svc.fills("fake:main", cursor)
        pages.append(got)
        if not got["fills"]:
            return pages
        cursor = got["cursor"]
    raise AssertionError("no end")


def test_three_submits_then_pages_to_the_end_store_three_lines(tmp_path: Path) -> None:
    clock = Clock()

    async def body() -> None:
        async with service(tmp_path, clock) as svc:
            await three_fills(svc)
            accounts = svc.accounts()
            cursor: str | None = None
            for _ in range(3):
                expected = (await svc._open["fake:main"].fills_since(cursor)).to_dict()
                got = await svc.fills("fake:main", cursor)
                assert got == expected
                cursor = got["cursor"]
            journal = svc.fill_journal("fake:main")
            rows, unreadable = journal.read()
            assert [row["client_order_id"] for row in rows] == ["c1", "c2", "c3"]
            assert unreadable == 0
            assert pos(journal) == ("3", T0)
            assert svc.accounts() == accounts
            assert [row["qty"] for row in rows] == ["0.01"] * 3

    asyncio.run(body())
    assert len((tmp_path / "connectors" / "fake-main.fills.jsonl").read_bytes().splitlines()) == 3
    folder = tmp_path / "connectors"
    for suffix in (export_journals._ORDERS, export_journals._EXEC):
        assert not any("fills" in name for name in export_journals._listing(folder, suffix))
    assert export_journals._listing(folder, export_journals._ORDERS) == ["fake-main.orders.jsonl"]


def test_the_journal_adds_no_venue_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(home: Path) -> tuple[list[str], int]:
        async with service(home, Clock()) as svc:
            await three_fills(svc)
            await to_the_end(svc)
            await to_the_end(svc, "1")
            await to_the_end(svc)
            transport = svc._open["fake:main"].transport
            return list(transport.hosts), int(transport.writes)

    with_journal = asyncio.run(run(tmp_path / "a"))

    async def nothing(*args: Any) -> None:
        return None

    monkeypatch.setattr(ConnectorService, "_keep_fills", nothing)
    without = asyncio.run(run(tmp_path / "b"))
    assert with_journal == without
    assert (tmp_path / "a" / "connectors" / "fake-main.fills.jsonl").exists()
    assert not (tmp_path / "b" / "connectors" / "fake-main.fills.jsonl").exists()


def test_a_held_lock_stores_nothing_after_two_seconds_and_returns_the_page(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ticks = Ticks()

    async def body() -> None:
        async with service(tmp_path, Clock(), monotonic=ticks) as svc:
            await three_fills(svc)
            holder = FillJournal.for_account(svc.root, "fake", "main")
            assert holder.lock.try_acquire()
            expected = (await svc._open["fake:main"].fills_since(None)).to_dict()
            start = ticks.value
            with caplog.at_level(logging.WARNING, logger=service_module.__name__):
                assert await svc.fills("fake:main") == expected
            assert 2.0 <= ticks.value - start <= 4.0
            holder.lock.release()
            assert not holder.path.exists()

    asyncio.run(body())
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["fills of fake:main were returned but not stored: TimeoutError"]


@pytest.mark.parametrize("failure", [OSError(errno.EROFS, "ro"), ValueError("bug")])
def test_a_journal_failure_returns_the_page_and_keeps_the_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
) -> None:
    async def body() -> None:
        async with service(tmp_path, Clock()) as svc:
            await three_fills(svc)
            first = await svc.fills("fake:main")
            journal = svc.fill_journal("fake:main")
            state = journal.state_path.read_bytes()
            real_open = os.open

            def broken(path: Any, *args: Any, **kwargs: Any) -> int:
                if str(path).endswith(".fills.jsonl"):
                    raise failure
                return real_open(path, *args, **kwargs)

            monkeypatch.setattr(journal_module.os, "open", broken)
            expected = (await svc._open["fake:main"].fills_since(first["cursor"])).to_dict()
            with caplog.at_level(logging.WARNING, logger=service_module.__name__):
                assert await svc.fills("fake:main", first["cursor"]) == expected
            monkeypatch.undo()
            assert journal.state_path.read_bytes() == state
            assert [row["fill_id"] for row in journal.read()[0]] == [
                item["fill_id"] for item in first["fills"]
            ]

    asyncio.run(body())
    name = type(failure).__name__
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [
        f"fills of fake:main were returned but not stored: {name}"
    ]


def test_a_caller_cancelled_during_the_write_still_stores_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()
    release = threading.Event()
    real = FillJournal.record_locked

    def slow(self: FillJournal, *args: Any) -> int:
        started.set()
        release.wait(30)
        return real(self, *args)

    monkeypatch.setattr(FillJournal, "record_locked", slow)

    async def body() -> None:
        async with service(tmp_path, Clock()) as svc:
            await three_fills(svc)
            task = asyncio.create_task(svc.fills("fake:main"))
            while not started.is_set():
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            release.set()
            journal = svc.fill_journal("fake:main")
            for _ in range(500):
                if journal.lock.try_acquire():
                    break
                await asyncio.sleep(0.01)
            journal.lock.release()
            assert [row["fill_id"] for row in journal.read()[0]] == [
                "fake-fill-000001",
                "fake-fill-000002",
            ]

    asyncio.run(body())


def test_no_file_or_log_line_holds_the_secret(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        async with service(tmp_path, Clock()) as svc:
            await three_fills(svc)
            with caplog.at_level(logging.DEBUG):
                await to_the_end(svc)

    asyncio.run(body())
    folder = tmp_path / "connectors"
    for path in (folder / "fake-main.fills.jsonl", folder / "fake-main.fills.state.json"):
        text = path.read_text(encoding="utf-8")
        assert MARKER not in text
        assert "public-key-5678" not in text
    assert MARKER not in caplog.text


def test_removing_and_adding_an_account_again_keeps_its_journal(tmp_path: Path) -> None:
    async def body() -> None:
        async with service(tmp_path, Clock()) as svc:
            await three_fills(svc)
            await to_the_end(svc)
            journal = svc.fill_journal("fake:main")
            before = journal.path.read_bytes(), journal.state()
            await svc.remove_account("fake:main")
            assert (journal.path.read_bytes(), journal.state()) == before
            svc.add_account("fake:main", environment="sandbox", fields=CREDS)
            await svc.auth("fake:main")
            await to_the_end(svc)
            assert journal.path.read_bytes() == before[0]

    asyncio.run(body())


# ------------------------------------------------------------- the rule of each venue, by its id


def _venue(connector_id: str) -> tuple[Exchange, Any]:
    """The venue and a connector over it with two fills a page."""
    from vector_trading.connectors.models import ConnectorConfig, Environment

    mock = Exchange(coded=is_coded(connector_id))
    config = ConnectorConfig(
        connector_id=connector_id,
        account="main",
        environment=Environment.SANDBOX,
        fields=CREDENTIALS,
        options={"fills_page_size": "2"},
    )
    return mock, CLASSES[connector_id](config, http=client(mock), clock=mock.clock)


async def _fill(mock: Exchange, count: int) -> None:
    for _ in range(count):
        mock.fill(mock.add_order())


async def _reconcile(connector: Any, journal: FillJournal, at: datetime) -> list[FillsPage]:
    """The execution runtime's read: from ``None`` to the end, each page kept."""
    pages: list[FillsPage] = []
    cursor: str | None = None
    for _ in range(20):
        got = await connector.fills_since(cursor)
        record(journal, cursor, got, at)
        pages.append(got)
        if not got.fills or got.cursor == cursor:
            return pages
        cursor = got.cursor
    raise AssertionError("no end")


@pytest.mark.parametrize("name", ["okx", "bybit", "dnse", "binance"])
def test_each_venue_follows_the_runtime_read_only_where_its_order_allows(
    tmp_path: Path, name: str
) -> None:
    """okx, bybit and dnse move with the anchor; binance keeps the plan's rule and stalls."""
    journal = FillJournal.for_account(tmp_path, name, "main")
    first = datetime(2026, 11, 24, 3, 0, tzinfo=UTC)
    second = first + timedelta(hours=1)

    async def body() -> None:
        mock, connector = _venue(f"{name}-sandbox")
        try:
            await connector.connect()
            await connector.auth(CREDENTIALS)
            if is_coded(connector.id):
                await connector.auth(ANSWER)
            await _fill(mock, 3)
            pages = await _reconcile(connector, journal, first)
            assert sum(len(item.fills) for item in pages) == 3
            end = pages[-1].cursor
            state = journal.state()
            assert (state.cursor, state.anchor) == (end, pages[-2].fills[-1].fill_id)
            await _fill(mock, 2)
            stored = journal.state_path.read_bytes()
            page_one = await connector.fills_since(None)
            assert state.anchor not in [item.fill_id for item in page_one.fills]
            record(journal, None, page_one, second)
            assert journal.state_path.read_bytes() == stored
            pages = await _reconcile(connector, journal, second)
            assert len(ids(journal)) == 5
            assert len(lines(journal)) == 5
            after = journal.state()
            if name == "binance":
                assert after == state
                assert after.read_through is None
                return
            assert after.cursor == pages[-1].cursor
            assert after.anchor == pages[-2].fills[-1].fill_id
            assert after.read_through == second
        finally:
            await connector.close()

    asyncio.run(body())


def test_the_fake_follows_the_runtime_read_through_the_service(tmp_path: Path) -> None:
    clock = Clock()

    async def body() -> None:
        async with service(tmp_path, clock) as svc:
            await three_fills(svc)
            await to_the_end(svc)
            journal = svc.fill_journal("fake:main")
            assert journal.state() == FillState("3", T0, None, "fake-fill-000003")
            for n in (4, 5):
                order = {
                    "client_order_id": f"c{n}",
                    "symbol": "BTCUSDT",
                    "side": "BUY",
                    "type": "MARKET",
                    "qty": "0.01",
                }
                await svc.submit("fake:main", order, dry_run=False)
            clock.now = T0 + timedelta(minutes=5)
            stored = journal.state_path.read_bytes()
            await svc.fills("fake:main")
            assert journal.state_path.read_bytes() == stored
            await to_the_end(svc)
            assert journal.state() == FillState("5", clock.now, None, "fake-fill-000005")

    asyncio.run(body())


# ------------------------------------------------------------------ the reach of a claim (since)


def claim(journal: FillJournal) -> tuple[datetime | None, datetime | None]:
    state = journal.state()
    return state.since, state.read_through


def empty_at(journal: FillJournal, at: datetime, cursor: str | None = None) -> None:
    record(journal, cursor, FillsPage((), cursor), at)


@pytest.mark.parametrize(
    ("name", "since"),
    [
        ("fake", None),
        ("okx", T0 - timedelta(days=80)),
        ("bybit", T0 - timedelta(days=7)),
        ("dnse", datetime(2026, 11, 23, 17, 0, tzinfo=UTC)),
    ],
)
def test_a_first_claim_reaches_only_as_far_back_as_the_venue(
    tmp_path: Path, name: str, since: datetime | None
) -> None:
    journal = FillJournal.for_account(tmp_path, name, "main")
    record(journal, None, page(1, cursor="1"))
    assert claim(journal) == (since, None)
    empty_at(journal, T0, "1")
    assert claim(journal) == (since, T0)


@pytest.mark.parametrize("name", ["binance", "contrib-venue", "fake-otp"])
def test_a_connector_without_a_known_reach_claims_nothing(tmp_path: Path, name: str) -> None:
    journal = FillJournal.for_account(tmp_path, name, "main")
    record(journal, None, page(1, cursor="1"))
    empty_at(journal, T0, "1")
    assert journal.state() == FillState("1", None, None, "f1")
    assert record(journal, "0", page(1, 2, cursor="2")) == 1
    assert journal.state().cursor == "1"


@pytest.mark.parametrize(
    ("gap", "kept"),
    [(timedelta(days=80), True), (timedelta(days=80, milliseconds=1), False)],
)
def test_okx_keeps_its_since_only_while_the_last_claim_is_within_80_days(
    tmp_path: Path, gap: timedelta, kept: bool
) -> None:
    journal = FillJournal.for_account(tmp_path, "okx", "main")
    empty_at(journal, T0)
    later = T0 + gap
    empty_at(journal, later)
    first = T0 - timedelta(days=80)
    assert claim(journal) == (first if kept else later - timedelta(days=80), later)


@pytest.mark.parametrize(
    ("gap", "cursor", "kept"),
    [
        (timedelta(days=7), None, True),
        (timedelta(days=7, milliseconds=1), None, False),
        (timedelta(days=300), "1", True),
    ],
)
def test_bybit_keeps_its_since_forward_from_a_cursor_and_within_7_days_from_none(
    tmp_path: Path, gap: timedelta, cursor: str | None, kept: bool
) -> None:
    journal = FillJournal.for_account(tmp_path, "bybit", "main")
    if cursor is not None:
        record(journal, None, page(1, cursor=cursor))
    empty_at(journal, T0, cursor)
    later = T0 + gap
    empty_at(journal, later, cursor)
    first = T0 - timedelta(days=7)
    assert claim(journal) == (first if kept else later - timedelta(days=7), later)


def test_a_bybit_chain_with_no_claim_yet_claims_from_its_last_7_days(tmp_path: Path) -> None:
    journal = FillJournal.for_account(tmp_path, "bybit", "main")
    record(journal, None, page(1, cursor="1"))
    later = T0 + timedelta(days=30)
    empty_at(journal, later, "1")
    assert claim(journal) == (later - timedelta(days=7), later)


DAY_START = datetime(2026, 11, 23, 17, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("first", "second", "since"),
    [
        (DAY_START, DAY_START + timedelta(hours=23, minutes=59), DAY_START),
        (DAY_START - timedelta(milliseconds=1), DAY_START, DAY_START),
        (DAY_START, DAY_START + timedelta(days=1), DAY_START + timedelta(days=1)),
    ],
)
def test_dnse_keeps_its_since_within_one_venue_day_and_restarts_on_the_next(
    tmp_path: Path, first: datetime, second: datetime, since: datetime
) -> None:
    journal = FillJournal.for_account(tmp_path, "dnse", "main")
    record(journal, None, page(1, cursor="1"), first)
    empty_at(journal, first, "1")
    empty_at(journal, second, "1")
    assert claim(journal) == (since, second)


def test_a_dnse_read_from_none_on_a_later_day_restarts_the_chain(tmp_path: Path) -> None:
    journal = FillJournal.for_account(tmp_path, "dnse", "main")
    record(journal, None, page(1, 2, cursor="2"), DAY_START + timedelta(hours=2))
    empty_at(journal, DAY_START + timedelta(hours=3), "2")
    same_day = DAY_START + timedelta(hours=4)
    stored = journal.state_path.read_bytes()
    record(journal, None, page(3, cursor="3"), same_day)
    assert journal.state_path.read_bytes() == stored
    next_day = DAY_START + timedelta(days=1, hours=1)
    record(journal, None, page(4, 5, cursor="5"), next_day)
    assert journal.state() == FillState("5", None, DAY_START + timedelta(days=1), "f5")
    empty_at(journal, next_day, "5")
    assert claim(journal) == (DAY_START + timedelta(days=1), next_day)
    day_after = next_day + timedelta(days=1)
    empty_at(journal, day_after)
    assert journal.state() == FillState(None, day_after, DAY_START + timedelta(days=2), None)


@pytest.mark.parametrize(
    "content",
    [
        b'{"v": 1, "cursor": "1", "read_through": "2026-11-24T09:00:00.000Z", "bytes": 0}',
        b'{"v": 1, "cursor": "1", "anchor": "f1", "read_through": null, "bytes": 0}',
        b'{"v": 1, "cursor": "1", "anchor": "f1", "since": "x", "read_through": null, "bytes": 0}',
        b'{"v": 1, "cursor": "1", "anchor": "", "since": null, "read_through": null, "bytes": 0}',
    ],
)
def test_a_state_without_a_readable_since_claims_nothing(
    journal: FillJournal, content: bytes
) -> None:
    journal.path.parent.mkdir(parents=True)
    journal.state_path.write_bytes(content)
    assert journal.state() == FillState(None, None)


# ------------------------------------------------------------------ calls POSIX and Windows both have


def test_the_journal_needs_no_pread_and_no_fchmod(
    journal: FillJournal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows has neither ``os.pread`` nor (before 3.13) ``os.fchmod``: a write, a cached rescan,
    a torn line and a read must work without them."""
    monkeypatch.delattr(journal_module.os, "pread", raising=False)
    monkeypatch.delattr(journal_module.os, "fchmod", raising=False)
    assert record(journal, None, page(1, 2, cursor="2")) == 2
    assert record(journal, "2", page(2, 3, cursor="3")) == 1
    with journal.path.open("ab") as handle:
        handle.write(b'{"v":1,"fill_id":"f4"')
    assert record(journal, "3", page(4, cursor="4")) == 1
    journal_module._TAILS.clear()
    assert record(journal, "4", page(1, 4, 5, cursor="5")) == 1
    rows, unreadable = journal.read()
    assert [row["fill_id"] for row in rows] == ["f1", "f2", "f3", "f4", "f5"]
    assert unreadable == 1
    assert journal.state().cursor == "5"
    empty_at(journal, T0 + timedelta(minutes=1), "5")
    assert claim(journal) == (None, T0 + timedelta(minutes=1))


# ------------------------------------------------------------------ a damaged line inside a claim


def claimed(journal: FillJournal) -> FillJournal:
    record(journal, None, page(1, 2, cursor="2"))
    empty_at(journal, T0 + timedelta(minutes=1), "2")
    assert claim(journal) == (None, T0 + timedelta(minutes=1))
    return journal


@pytest.mark.parametrize(
    ("old", "new"),
    [(b'"fill_id":"f1",', b'"fill_id":"f1";'), (b'"qty":"0.0100"', b'"qty":"0.0101"')],
)
def test_a_line_damaged_after_the_claim_empties_the_state_for_good(
    journal: FillJournal, old: bytes, new: bytes
) -> None:
    claimed(journal)
    before = journal.state_path.read_bytes()
    journal.path.write_bytes(journal.path.read_bytes().replace(old, new, 1))
    assert journal.state() == FillState(None, None)
    journal_module._TAILS.clear()
    empty_at(journal, T0 + timedelta(minutes=2), "2")
    empty_at(journal, T0 + timedelta(minutes=3))
    assert journal.state_path.read_bytes() == before
    assert journal.state() == FillState(None, None)


def test_an_unreadable_line_appended_after_the_claim_ends_it_at_the_next_state(
    journal: FillJournal,
) -> None:
    claimed(journal)
    with journal.path.open("ab") as handle:
        handle.write(b"not a fill\n")
    assert claim(journal) == (None, T0 + timedelta(minutes=1))
    empty_at(journal, T0 + timedelta(minutes=2), "2")
    assert claim(journal) == (None, None)


def test_a_cut_line_this_code_ended_is_excused_and_the_claim_stands(
    journal: FillJournal,
) -> None:
    claimed(journal)
    offset = journal.path.stat().st_size
    with journal.path.open("ab") as handle:
        handle.write(b'{"v":1,"fill_id":"f3","cli')
    assert record(journal, "2", page(3, cursor="3")) == 1
    stored = json.loads(journal.state_path.read_bytes())
    assert stored["excused"] == [offset]
    assert stored["bytes"] == journal.path.stat().st_size
    empty_at(journal, T0 + timedelta(minutes=3), "3")
    assert claim(journal) == (None, T0 + timedelta(minutes=3))
    assert journal.read()[1] == 1


def test_a_cut_line_repaired_by_a_read_that_moves_nothing_is_still_excused(
    journal: FillJournal,
) -> None:
    claimed(journal)
    offset = journal.path.stat().st_size
    with journal.path.open("ab") as handle:
        handle.write(b'{"v":1,"fi')
    assert record(journal, "0", page(7, cursor="9")) == 1
    assert json.loads(journal.state_path.read_bytes())["excused"] == [offset]
    assert pos(journal) == ("2", T0 + timedelta(minutes=1))


# ------------------------------------------------------------------ an old state is judged before it is carried


def chain_claimed(journal: FillJournal) -> None:
    record(journal, None, page(1, 2, cursor="2"))
    empty_at(journal, T0 + timedelta(minutes=1), "2")
    assert claim(journal) == (None, T0 + timedelta(minutes=1))


def test_a_cut_covered_line_is_never_claimed_again_after_the_journal_grows(
    journal: FillJournal,
) -> None:
    chain_claimed(journal)
    os.truncate(journal.path, journal.path.stat().st_size - 30)
    assert journal.state() == FillState(None, None)
    record(journal, "2", page(3, cursor="3"))
    empty_at(journal, T0 + timedelta(minutes=2), "3")
    assert ids(journal) == ["f1", "f3"]
    assert journal.read()[1] == 1
    assert journal.state() == FillState(None, None)
    journal_module._TAILS.clear()
    record(journal, None, page(1, 2, 3, cursor="3"))
    empty_at(journal, T0 + timedelta(minutes=3), "3")
    assert journal.state() == FillState(None, None)


def test_a_cut_covered_line_with_no_new_fill_writes_no_claim(journal: FillJournal) -> None:
    chain_claimed(journal)
    os.truncate(journal.path, journal.path.stat().st_size - 30)
    before = journal.state_path.read_bytes()
    empty_at(journal, T0 + timedelta(minutes=2), "2")
    record(journal, None, page(1, cursor="1"))
    assert journal.state_path.read_bytes() == before
    assert journal.state() == FillState(None, None)


@pytest.mark.parametrize("restarted", [False, True])
def test_a_covered_line_edited_into_another_valid_line_is_never_blessed(
    journal: FillJournal, restarted: bool
) -> None:
    chain_claimed(journal)
    data = journal.path.read_bytes()
    edited = data.replace(b'"qty":"0.0100"', b'"qty":"0.0900"', 1)
    journal.path.write_bytes(edited)
    if restarted:
        journal_module._TAILS.clear()
    assert journal.state() == FillState(None, None)
    record(journal, "2", page(3, cursor="3"))
    empty_at(journal, T0 + timedelta(minutes=2), "3")
    record(journal, None, page(1, 2, 3, cursor="3"))
    empty_at(journal, T0 + timedelta(minutes=3), "3")
    assert journal.state() == FillState(None, None)


def test_a_journal_replaced_by_a_larger_other_file_is_never_blessed(journal: FillJournal) -> None:
    chain_claimed(journal)
    other = FillJournal.for_account(journal.path.parent / "other", "fake", "main")
    record(other, None, page(1, 5, 6, cursor="3"))
    os.replace(other.path, journal.path)
    assert journal.state() == FillState(None, None)
    record(journal, None, page(1, 2, cursor="2"))
    empty_at(journal, T0 + timedelta(minutes=2), "2")
    assert journal.state() == FillState(None, None)


def test_a_restored_older_state_still_claims_its_older_window(journal: FillJournal) -> None:
    chain_claimed(journal)
    older = journal.state_path.read_bytes()
    record(journal, "2", page(3, cursor="3"))
    empty_at(journal, T0 + timedelta(minutes=2), "3")
    journal.state_path.write_bytes(older)
    assert journal.state() == FillState("2", T0 + timedelta(minutes=1), None, "f2")
    record(journal, "2", page(3, 4, cursor="4"))
    empty_at(journal, T0 + timedelta(minutes=3), "4")
    assert claim(journal) == (None, T0 + timedelta(minutes=3))


def test_a_journal_restored_shorter_than_its_state_is_never_claimed(
    journal: FillJournal,
) -> None:
    record(journal, None, page(1, cursor="1"))
    older = journal.path.read_bytes()
    record(journal, "1", page(2, cursor="2"))
    empty_at(journal, T0 + timedelta(minutes=1), "2")
    journal.path.write_bytes(older)
    assert journal.state() == FillState(None, None)
    record(journal, "2", page(3, 4, cursor="4"))
    empty_at(journal, T0 + timedelta(minutes=2), "4")
    assert journal.state() == FillState(None, None)


def test_a_deleted_journal_starts_over_from_none(journal: FillJournal) -> None:
    chain_claimed(journal)
    journal.path.unlink()
    assert journal.state() == FillState(None, None)
    record(journal, None, page(1, 2, cursor="2"))
    empty_at(journal, T0 + timedelta(minutes=2), "2")
    assert journal.state() == FillState("2", T0 + timedelta(minutes=2), None, "f2")


# ------------------------------------------------------------------ the core sandbox connectors


def claim_of(root: Path, connector: str) -> FillJournal:
    """One account's journal after a page of one fill and the empty page at its cursor."""
    j = FillJournal.for_account(root, connector, "main")
    record(j, None, page(1, cursor="p1"), T0)
    record(j, "p1", page(cursor="p1"), T0 + timedelta(seconds=1))
    return j


@pytest.mark.parametrize("venue", ["okx", "bybit", "dnse"])
def test_an_old_and_a_new_sandbox_account_follow_the_venues_claim(
    tmp_path: Path, venue: str
) -> None:
    old = claim_of(tmp_path / "old", venue).state()
    new = claim_of(tmp_path / "new", f"{venue}-sandbox").state()
    assert old.read_through == T0 + timedelta(seconds=1)
    assert old.since is not None
    assert new == old


@pytest.mark.parametrize(
    "connector",
    ["binance", "binance-sandbox", "ssi", "zzz-sandbox", "okx-sandbox-sandbox"],
)
def test_no_other_connector_claims(tmp_path: Path, connector: str) -> None:
    state = claim_of(tmp_path, connector).state()
    assert (state.read_through, state.since) == (None, None)


# ----------------------------------------------------- the key of a DNSE fill: its id and its day

DNSE = ("dnse", "dnse-sandbox", "dnse-lightspeed-api-v2", "dnse-lightspeed-api-v2-sandbox")
#: 10:00 on 28 December in Vietnam.
MONDAY = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)


def dnse_fill(price: str = "25000", *, days: int = 0, **other: Any) -> Fill:
    values = {
        "fill_id": "1001-100",
        "client_order_id": "c-1001",
        "symbol": "ACB",
        "side": Side.BUY,
        "qty": Decimal(100),
        "price": Decimal(price),
        "fee": Decimal(0),
        "fee_currency": "VND",
        "at": MONDAY + timedelta(days=days),
    }
    return Fill(**{**values, **other})


def two_days(journal: FillJournal) -> list[tuple[str, str]]:
    """The fill 1001-100 of 28 and of 29 December, read on their days: the quantity and price of
    each line."""
    for days, price in ((0, "25000"), (1, "27000")):
        one = FillsPage((dnse_fill(price, days=days),), f"p{days}")
        record(journal, None, one, MONDAY + timedelta(days=days, minutes=1))
        journal_module._TAILS.clear()
    rows = [json.loads(line) for line in lines(journal)]
    assert journal.read() == (rows, 0)
    return [(row["qty"], row["price"]) for row in rows]


@pytest.mark.parametrize("connector", DNSE)
def test_a_dnse_fill_id_of_two_days_is_two_fills(tmp_path: Path, connector: str) -> None:
    j = FillJournal.for_account(tmp_path, connector, "main")
    assert two_days(j) == [("100", "25000"), ("100", "27000")]


@pytest.mark.parametrize(
    "connector",
    ["fake", "binance", "binance-demo", "okx", "okx-sandbox", "bybit", "ssi", "dnse-v3", "my-dnse"],
)
def test_other_connectors_keep_fill_id_alone(
    tmp_path: Path, connector: str, caplog: pytest.LogCaptureFixture
) -> None:
    """One line and no warning, and a page with other content moves the state as before."""
    j = FillJournal.for_account(tmp_path, connector, "main")
    assert two_days(j) == [("100", "25000")]
    state = j.state()
    page_two = FillsPage((dnse_fill("26000"), dnse_fill(fill_id="1002-100")), "p2")
    record(j, state.cursor, page_two, MONDAY + timedelta(days=1, minutes=2))
    assert (j.state().cursor, j.state().anchor) == ("p2", "1002-100")
    assert caplog.records == []


def test_a_page_with_one_dnse_key_twice_is_one_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    assert record(j, None, FillsPage((dnse_fill(), dnse_fill("25000.0")), "p1"), MONDAY) == 1
    assert (j.state().cursor, caplog.records) == ("p1", [])
    # Twice with two prices on one page: the first one stays, and nobody knows which one is true.
    before = j.state()
    new = {"fill_id": "1002-100"}
    odd = FillsPage((dnse_fill(**new), dnse_fill("27000", **new), dnse_fill("28000", **new)), "p2")
    assert record(j, "p1", odd, MONDAY) == 1
    assert [json.loads(line)["price"] for line in lines(j)] == ["25000", "25000"]
    assert j.state() == before
    assert [record.getMessage() for record in caplog.records] == [
        "event=known_fill_other_content connector=dnse-sandbox fills=1"
    ]


def test_the_warning_holds_the_connector_and_the_count_and_nothing_else(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    j = FillJournal.for_account(tmp_path, "dnse-lightspeed-api-v2", "account-marker")
    known = [dnse_fill(fill_id=f"77{n}1-100", client_order_id=f"order-{n}") for n in range(3)]
    record(j, None, FillsPage(tuple(known), "p1"), MONDAY)
    assert caplog.records == []
    changed = (
        dnse_fill("31234", fill_id="7701-100"),
        dnse_fill(fill_id="7711-100", symbol="HPG", qty=Decimal(4321)),
        dnse_fill(fill_id="7721-100"),
    )
    record(j, "p1", FillsPage(changed, "p2"), MONDAY)
    (said,) = caplog.records
    assert said.levelno == logging.WARNING
    assert said.name == "vector_trading.connectors.fill_journal"
    assert said.args == ("dnse-lightspeed-api-v2", 2)
    assert (
        said.getMessage()
        == "event=known_fill_other_content connector=dnse-lightspeed-api-v2 fills=2"
    )
    assert said.exc_info is None
    assert said.stack_info is None


#: Two lines and the state that the version before the day was in the key wrote for these reads.
BEFORE_LINES = (
    b'{"v":1,"fill_id":"1001-100","client_order_id":"c-1001","symbol":"ACB","side":"BUY",'
    b'"qty":"100","price":"25000","fee":"0","fee_currency":"VND","at":"2026-12-28T03:00:00Z",'
    b'"read_at":"2026-12-28T03:01:00.000Z"}\n'
    b'{"v":1,"fill_id":"1002-200","client_order_id":"c-1002","symbol":"HPG","side":"SELL",'
    b'"qty":"200","price":"27300.0","fee":"0","fee_currency":"VND","at":"2026-12-28T03:00:30Z",'
    b'"read_at":"2026-12-28T03:01:00.000Z"}\n'
)
BEFORE_STATE = (
    b'{"v":1,"cursor":"p1","anchor":"1002-200","since":"2026-12-27T17:00:00.000Z",'
    b'"read_through":"2026-12-28T03:02:00.000Z","bytes":419,'
    b'"sha256":"5be3e367ed22043159157a7d029fa7d65f57fbf81304db405d63648d265b5009","excused":[]}\n'
)


def test_a_journal_from_before_gives_the_same_fills_and_no_line_is_rewritten(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    j.path.write_bytes(BEFORE_LINES)
    j.state_path.write_bytes(BEFORE_STATE)
    rows, unreadable = j.read()
    assert rows == [json.loads(line) for line in BEFORE_LINES.splitlines()]
    assert unreadable == 0
    claimed = FillState(
        "p1", MONDAY + timedelta(minutes=2), datetime(2026, 12, 27, 17, tzinfo=UTC), "1002-200"
    )
    assert j.state() == claimed

    first = dnse_fill()
    second = dnse_fill(
        "27300",
        fill_id="1002-200",
        client_order_id="c-1002",
        symbol="HPG",
        side=Side.SELL,
        qty=Decimal(200),
        at=MONDAY + timedelta(seconds=30),
    )
    record(j, None, FillsPage((first, second), "p1"), MONDAY + timedelta(minutes=5))
    assert (j.path.read_bytes(), j.state()) == (BEFORE_LINES, claimed)
    # The next day has a fill with the same id: a new line behind the old ones.
    next_day = MONDAY + timedelta(days=1)
    record(j, None, FillsPage((dnse_fill("27000", days=1),), "p2"), next_day)
    assert j.path.read_bytes().startswith(BEFORE_LINES)
    assert [row["fill_id"] for row in j.read()[0]] == ["1001-100", "1002-200", "1001-100"]
    assert caplog.records == []


def test_a_dnse_time_at_the_start_of_the_calendar_does_not_stop_the_journal(
    tmp_path: Path,
) -> None:
    """Some programs write year 1 for a time they do not have; its DNSE day would start before it."""
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    never = dnse_fill(at=datetime(1, 1, 1, tzinfo=UTC))
    later = dnse_fill(at=datetime(9999, 12, 31, 23, tzinfo=UTC))
    assert record(j, None, FillsPage((never, dnse_fill(), later), "p1"), MONDAY) == 3
    line = {**json.loads(lines(j)[1]), "at": "0001-01-01T00:00:00Z", "fill_id": "1009-100"}
    with j.path.open("ab") as handle:
        handle.write(json.dumps(line).encode() + b"\n")
    journal_module._TAILS.clear()
    assert record(j, "p1", FillsPage((dnse_fill(fill_id="1003-100"),), "p2"), MONDAY) == 1
    assert "1003-100" in ids(j)
    assert "1009-100" in ids(j)


def test_a_fill_that_a_page_brings_first_is_not_the_anchor(tmp_path: Path) -> None:
    """The claim of 28 December goes on over midnight. Then the 29th uses the anchor's id again."""
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    record(j, None, FillsPage((dnse_fill(),), "p1"), MONDAY)
    morning = MONDAY + timedelta(hours=23)
    record(j, "p1", FillsPage((), "p1"), morning)
    claimed = FillState("p1", morning, datetime(2026, 12, 28, 17, tzinfo=UTC), "1001-100")
    assert j.state() == claimed
    new = FillsPage((dnse_fill("27000", days=1),), "p9")
    assert record(j, "elsewhere", new, MONDAY + timedelta(days=1, minutes=5)) == 1
    assert j.state() == claimed
    # The anchor's own fill continues the chain.
    both = FillsPage((dnse_fill(), dnse_fill(days=1, fill_id="1002-100")), "p10")
    record(j, "elsewhere", both, MONDAY + timedelta(days=1, minutes=6))
    assert (j.state().cursor, j.state().anchor) == ("p10", "1002-100")


@pytest.mark.parametrize("line_of", ["another fill", "the day before"])
def test_an_anchor_whose_fill_is_not_in_the_journal_continues_no_chain(
    tmp_path: Path, line_of: str
) -> None:
    """The state names 1001-100 of 29 December. The journal has another fill only, or, as the version
    before the day was in the key left it, the fill 1001-100 of the 28th."""
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    held = dnse_fill(fill_id="1009-100" if line_of == "another fill" else "1001-100")
    day = MONDAY + timedelta(days=1)
    record(j, None, FillsPage((held,), "p1"), day)
    row = {**json.loads(j.state_path.read_bytes()), "anchor": "1001-100"}
    j.state_path.write_text(json.dumps(row))
    before = j.state()
    assert (before.cursor, before.anchor) == ("p1", "1001-100")
    listed = FillsPage((dnse_fill("27000", days=1), dnse_fill(days=1, fill_id="1002-100")), "p2")
    assert record(j, None, listed, day + timedelta(minutes=1)) == 2
    assert j.state() == before
    # The journal has the fill now, so the next read goes on by it: one read later, none is lost.
    assert record(j, None, listed, day + timedelta(minutes=2)) == 0
    assert (j.state().cursor, j.state().anchor) == ("p2", "1002-100")
    record(j, "p2", FillsPage((), "p2"), day + timedelta(minutes=3))
    assert j.state().read_through == day + timedelta(minutes=3)


@dataclass(frozen=True)
class NamingPage(FillsPage):
    incomplete: tuple[str, ...] = ()


@pytest.mark.parametrize(
    ("connector", "moves"),
    [*((name, False) for name in DNSE), ("fake", True), ("okx", True), ("binance", True)],
)
def test_the_field_incomplete_is_read_for_the_dnse_ids_only(
    tmp_path: Path, connector: str, moves: bool
) -> None:
    j = FillJournal.for_account(tmp_path, connector, "main")
    assert record(j, None, NamingPage((dnse_fill(),), "p1", ("c-1002",)), MONDAY) == 1
    assert j.state().cursor == ("p1" if moves else None)
    assert len(j.read()[0]) == 1


# -------------------------------------------------- a day with a known fill that had other content


@pytest.mark.parametrize("process", ["one process", "a new process"])
def test_a_day_with_other_content_for_a_known_fill_is_not_moved_over(
    tmp_path: Path, process: str
) -> None:
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    record(j, None, FillsPage((dnse_fill(),), "p1"), MONDAY + timedelta(seconds=30))
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(minutes=1))
    assert j.state().read_through == MONDAY + timedelta(minutes=1)
    # 11:01: the known fill with another price. 11:02: an empty page at the stored cursor.
    record(j, None, FillsPage((dnse_fill("27000"),), "p1"), MONDAY + timedelta(minutes=61))
    if process == "a new process":
        journal_module._TAILS.clear()
        j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(minutes=62))
    assert j.state().read_through == MONDAY + timedelta(minutes=1)


def in_doubt(root: Path) -> FillJournal:
    """Claimed until 10:01; at 11:01 the known fill came with another price."""
    j = FillJournal.for_account(root, "dnse-sandbox", "main")
    record(j, None, FillsPage((dnse_fill(),), "p1"), MONDAY + timedelta(seconds=30))
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(minutes=1))
    record(j, None, FillsPage((dnse_fill("27000"),), "p1"), MONDAY + timedelta(minutes=61))
    return j


def stored(journal: FillJournal) -> dict[str, Any]:
    row = json.loads(journal.state_path.read_bytes())
    assert isinstance(row, dict)
    return row


def test_a_day_in_doubt_still_moves_its_cursor_and_the_next_day_starts_without_the_field(
    tmp_path: Path,
) -> None:
    j = in_doubt(tmp_path)
    assert (stored(j)["v"], stored(j)["doubted"]) == (2, "2026-12-27T17:00:00.000Z")
    new = dnse_fill(fill_id="1002-100", at=MONDAY + timedelta(minutes=70))
    record(j, "p1", FillsPage((new,), "p2"), MONDAY + timedelta(minutes=71))
    record(j, "p2", FillsPage((), "p2"), MONDAY + timedelta(minutes=72))
    assert pos(j) == ("p2", MONDAY + timedelta(minutes=1))
    # 23:59:59 is of the same DNSE day, 00:00:00 of the next one.
    midnight = datetime(2026, 12, 28, 17, tzinfo=UTC)
    record(j, "p2", FillsPage((), "p2"), midnight - timedelta(seconds=1))
    assert pos(j) == ("p2", MONDAY + timedelta(minutes=1))
    record(j, "p2", FillsPage((), "p2"), midnight)
    assert j.state() == FillState("p2", midnight, midnight, "1002-100")
    assert stored(j)["v"] == 1
    assert "doubted" not in stored(j)


def test_a_read_of_the_day_before_that_is_stored_later_does_not_end_the_doubt(
    tmp_path: Path,
) -> None:
    j = in_doubt(tmp_path)
    record(j, "p1", FillsPage((), "p1"), MONDAY - timedelta(hours=12))
    record(j, None, FillsPage((dnse_fill("28000"),), "p1"), MONDAY - timedelta(hours=12))
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(minutes=62))
    assert pos(j) == ("p1", MONDAY + timedelta(minutes=1))
    assert stored(j)["doubted"] == "2026-12-27T17:00:00.000Z"


def test_a_state_from_before_is_not_rewritten_by_a_read_that_sets_nothing(tmp_path: Path) -> None:
    """The files byte for byte: the same page again, one that names an order, one from another cursor.
    Then the state moves as before, in the form of before."""
    j = FillJournal.for_account(tmp_path, "dnse-sandbox", "main")
    j.path.write_bytes(BEFORE_LINES)
    j.state_path.write_bytes(BEFORE_STATE)
    for cursor, data, minutes in (
        ("p1", FillsPage((), "p1"), 2),
        ("p1", NamingPage((dnse_fill(),), "p2", ("c-1002",)), 5),
        ("p1", NamingPage((), "p1", ("c-1002",)), 5),
        ("elsewhere", FillsPage((dnse_fill(),), "p2"), 5),
        ("elsewhere", FillsPage((), "elsewhere"), 5),
    ):
        record(j, cursor, data, MONDAY + timedelta(minutes=minutes))
        assert (j.path.read_bytes(), j.state_path.read_bytes()) == (BEFORE_LINES, BEFORE_STATE)
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(minutes=5))
    moved = BEFORE_STATE.replace(b"T03:02:00.000Z", b"T03:05:00.000Z")
    assert (j.path.read_bytes(), j.state_path.read_bytes()) == (BEFORE_LINES, moved)


def read_by_an_older_vth(raw: bytes) -> tuple[dict[str, Any] | None, bool]:
    """The checks of the reader before the field ``doubted``, copied: the state it takes, or
    ``None`` for an empty one, and whether it may write over the file."""
    row = json.loads(raw)
    keys = {"v", "cursor", "anchor", "since", "read_through", "bytes", "sha256", "excused"}
    if type(row.get("v")) is int and row["v"] != 1:
        return None, False
    return (row if set(row) == keys else None), True


def test_an_older_vth_claims_nothing_from_a_state_in_doubt_and_leaves_it_alone(
    tmp_path: Path,
) -> None:
    j = in_doubt(tmp_path)
    assert read_by_an_older_vth(j.state_path.read_bytes()) == (None, False)
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(days=1))
    row, writes = read_by_an_older_vth(j.state_path.read_bytes())
    assert writes
    assert row is not None
    assert (row["cursor"], row["read_through"]) == ("p1", "2026-12-29T03:00:00.000Z")


def test_a_state_in_doubt_over_a_cut_journal_is_not_written(tmp_path: Path) -> None:
    j = in_doubt(tmp_path)
    j.path.write_bytes(j.path.read_bytes()[:-5])
    before = j.state_path.read_bytes()
    journal_module._TAILS.clear()
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(days=1))
    record(j, None, FillsPage((dnse_fill(), dnse_fill("27000")), "p1"), MONDAY + timedelta(days=1))
    assert j.state_path.read_bytes() == before
    assert j.state() == FillState(None, None)


@pytest.mark.parametrize("doubted", [None, 5, "today", "2026-12-28T00:00:00"])
def test_a_state_whose_day_in_doubt_cannot_be_read_claims_nothing(
    tmp_path: Path, doubted: Any
) -> None:
    j = in_doubt(tmp_path)
    j.state_path.write_text(json.dumps({**stored(j), "doubted": doubted}))
    assert j.state() == FillState(None, None)


def test_the_drift_report_does_not_call_a_day_in_doubt_complete(tmp_path: Path) -> None:
    """An order of 10:30 without a fill: the empty page at 11:02 is no word on it."""
    order = drift_fills.OrderFacts(
        client_order_id="c-1002",
        symbol="ACB",
        side="BUY",
        order_type="LIMIT",
        qty=Decimal(100),
        at=MONDAY + timedelta(minutes=30),
        bar=MONDAY,
        sent=True,
        decision=Decimal(25000),
    )

    def report() -> tuple[str, str]:
        snap = drift_fills.read_snapshot(tmp_path, "dnse-sandbox", "main")
        data = drift_fills.measure_fills([order], snap, None, account="dnse-sandbox:main")
        assert data.block["stored"] == 1
        return data.block["state"], data.orders["c-1002"]["fill_state"]

    j = in_doubt(tmp_path)
    record(j, "p1", FillsPage((), "p1"), MONDAY + timedelta(minutes=62))
    assert report() == ("stale", "not_read")
