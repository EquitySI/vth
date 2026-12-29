"""Spec 38 section 4.1: the read-only sources of the export feed, on stores written by the real
writers in a temporary home."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors import registry
from vector_trading.connectors.credentials import FileStore
from vector_trading.connectors.errors import OrderRejected
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    Environment,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService, OrderAudit
from vector_trading.services import paper
from vector_trading.services.execution import ExecutionRuntime, ParentOrder, PriceRule, Slice
from vector_trading.services.execution.journal import ExecJournal, journal_path, plan_document
from vector_trading.services.execution.models import Window
from vector_trading.services.export import sources
from vector_trading.services.export.events import Change, order_change
from vector_trading.services.export.feed import Feed
from vector_trading.services.export.sources import (
    MAX_READ,
    AccountsSource,
    ExecutionsSource,
    JsonlTail,
    OrdersSource,
    PaperSource,
    RunsSource,
    default_sources,
    read_only_uri,
)
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
NOW = T0
CANARY = "sk-live-CANARY-0123456789-FAKE"
CREDS = {"api_key": "public-key-1234", "api_secret": CANARY}
BAD_ACCOUNTS = (
    "../x",
    "*",
    "/etc/passwd",
    "fake:../x",
    "fake:*",
    "../../fake:main",
    "fake:main/../../x",
    "fake:main\x00",
    "",
)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DB_PATH", "VT_CONNECTORS_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path


@pytest.fixture
def root(home: Path) -> Path:
    path = home / "connectors"
    path.mkdir()
    return path


def _leaks(changes: list[Change]) -> bool:
    return CANARY in json.dumps(changes, default=str)


def _fingerprint(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


@contextmanager
def _counting_opens() -> Iterator[list[str]]:
    """Every path ``os.open`` is called with while the block runs."""
    opened: list[str] = []
    real = os.open

    def spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        opened.append(os.fspath(path))
        return real(path, flags, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "open", spy)
        yield opened


@contextmanager
def _sql_trace() -> Iterator[list[str]]:
    """Every SQL statement and URI of the read-only connections opened while the block runs."""
    statements: list[str] = []
    real = sqlite3.connect

    def spy(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        statements.append(f"CONNECT {database}")
        conn: sqlite3.Connection = real(database, *args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sqlite3, "connect", spy)
        yield statements


# ------------------------------------------------------------------------------- JsonlTail


def _append(path: Path, data: bytes) -> None:
    with path.open("ab") as handle:
        handle.write(data)


def _line(index: int, pad: int = 0) -> bytes:
    return json.dumps({"n": index, "pad": "x" * pad}).encode() + b"\n"


def test_tail_returns_complete_lines_and_finishes_a_split_line(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(_line(1) + b'{"n": 2, "pa')
    tail = JsonlTail(path, start_at_end=False)

    assert [row["n"] for row in tail.read_new()] == [1]
    assert tail.read_new() == []
    _append(path, b'd": "x"}\n' + _line(3))
    assert [row["n"] for row in tail.read_new()] == [2, 3]
    assert tail.skipped == 0


def test_tail_started_at_end_skips_old_rows_and_the_line_being_written(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(_line(1) + _line(2) + b'{"n": 3, "pa')
    tail = JsonlTail(path, start_at_end=True)

    assert tail.read_new() == []
    _append(path, b'd": ""}\n' + _line(4))
    assert [row["n"] for row in tail.read_new()] == [4]
    assert tail.skipped == 0


def test_tail_restarts_after_truncation_and_replacement(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(_line(1) + _line(2))
    tail = JsonlTail(path, start_at_end=False)
    assert [row["n"] for row in tail.read_new()] == [1, 2]

    path.write_bytes(_line(3))
    assert [row["n"] for row in tail.read_new()] == [3]

    other = tmp_path / "b.jsonl"
    other.write_bytes(_line(4) + _line(5) + _line(6, pad=200))
    os.replace(other, path)
    assert [row["n"] for row in tail.read_new()] == [4, 5, 6]
    assert tail.read_new() == []


def test_tail_of_a_removed_or_late_file_reads_nothing_then_starts_at_zero(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    tail = JsonlTail(path, start_at_end=True)
    assert tail.read_new() == []

    path.write_bytes(_line(1))
    assert [row["n"] for row in tail.read_new()] == [1]
    path.unlink()
    assert tail.read_new() == []


def test_tail_reads_at_most_the_limit_per_call_without_loss_or_repeat(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    total = 0
    with path.open("wb") as handle:
        while handle.tell() < MAX_READ + MAX_READ // 2:
            handle.write(_line(total, pad=150))
            total += 1
    tail = JsonlTail(path, start_at_end=False)

    first = tail.read_new()
    second = tail.read_new()

    assert 0 < len(first) < total
    assert [row["n"] for row in first + second] == list(range(total))
    assert tail.read_new() == []


def test_tail_skips_a_line_longer_than_the_limit_and_goes_on(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(_line(1) + _line(2, pad=MAX_READ + 10) + _line(3))
    tail = JsonlTail(path, start_at_end=False)

    seen: list[int] = []
    for _ in range(4):
        seen += [row["n"] for row in tail.read_new()]

    assert seen == [1, 3]
    assert tail.skipped == 1


def test_tail_counts_invalid_utf8_malformed_json_and_non_objects(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(_line(1) + b"\xff\xfe{bad\n" + b"{not json\n" + b"[1, 2]\n" + b"\n" + _line(2))
    tail = JsonlTail(path, start_at_end=False)

    assert [row["n"] for row in tail.read_new()] == [1, 2]
    assert tail.skipped == 3


@pytest.mark.skipif(os.name != "posix", reason="links and FIFOs as POSIX makes them")
def test_tail_does_not_follow_a_link_or_open_a_fifo(tmp_path: Path) -> None:
    outside = tmp_path / "outside.jsonl"
    outside.write_bytes(_line(1))
    link = tmp_path / "link.jsonl"
    link.symlink_to(outside)
    fifo = tmp_path / "fifo.jsonl"
    os.mkfifo(fifo)

    assert JsonlTail(link, start_at_end=False).read_new() == []
    assert JsonlTail(fifo, start_at_end=False).read_new() == []


def test_tail_with_nothing_new_only_stats(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(_line(1))
    tail = JsonlTail(path, start_at_end=False)
    tail.read_new()

    with _counting_opens() as opened:
        assert tail.read_new() == []
    assert opened == []


# ----------------------------------------------------------------------------------- orders


def _request(cid: str) -> OrderRequest:
    return OrderRequest(
        client_order_id=cid,
        symbol="BTCUSDT",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("0.010"),
        limit_price=Decimal("31000.50"),
        tif=TimeInForce.GTC,
        note=f"note {CANARY}",
    )


def _write_order(root: Path, target: str, cid: str, at: datetime, failed: bool = False) -> None:
    connector, _, account = target.partition(":")
    OrderAudit(root / f"{connector}-{account}.orders.jsonl").write(
        at=at,
        action="submit",
        account=target,
        environment=Environment.SANDBOX,
        dry_run=False,
        client_order_id=cid,
        request=_request(cid),
        risk={
            "ok": not failed,
            "cap": CANARY,
            "checks": [{"name": "halt", "ok": not failed, "detail": f"detail {CANARY}"}],
        },
        sent=not failed,
        result=None if failed else {"status": "NEW", "warnings": [CANARY]},
        error=OrderRejected(f"refused {CANARY}") if failed else None,
        latency_ms=7,
    )


def test_orders_start_at_the_end_and_read_late_files_from_zero(root: Path) -> None:
    _write_order(root, "fake:main", "old-1", T0)
    source = OrdersSource(root)
    assert source.poll(NOW) == []

    _write_order(root, "fake:main", "new-1", T0 + timedelta(seconds=1))
    _write_order(root, "fake:b", "late-1", T0 + timedelta(seconds=2), failed=True)
    changes = source.poll(NOW)

    rows = (
        OrderAudit(root / "fake-b.orders.jsonl").read()
        + OrderAudit(root / "fake-main.orders.jsonl").read()[1:]
    )
    assert changes == [order_change(row) for row in rows]
    assert [change[2]["client_order_id"] for change in changes] == ["late-1", "new-1"]
    assert changes[0][2]["error_code"] == "ORDER_REJECTED"
    assert not _leaks(changes)
    assert source.poll(NOW) == []


def test_orders_partial_line_truncation_and_replacement(root: Path) -> None:
    source = OrdersSource(root)
    source.poll(NOW)
    path = root / "fake-main.orders.jsonl"
    _write_order(root, "fake:main", "c1", T0)
    whole = path.read_bytes()
    path.write_bytes(whole[:-20])

    assert source.poll(NOW) == []
    path.write_bytes(whole)
    assert [c[2]["client_order_id"] for c in source.poll(NOW)] == ["c1"]

    path.write_bytes(b"")
    _write_order(root, "fake:main", "x", T0)
    assert [c[2]["client_order_id"] for c in source.poll(NOW)] == ["x"]

    replacement = root / "replacement"
    replacement.write_bytes(whole + whole)
    os.replace(replacement, path)
    assert [c[2]["client_order_id"] for c in source.poll(NOW)] == ["c1", "c1"]


def test_orders_recent_newest_by_time_and_by_account(root: Path) -> None:
    _write_order(root, "fake:main", "m1", T0 + timedelta(seconds=3))
    _write_order(root, "fake:main", "m2", T0 + timedelta(seconds=1))
    _write_order(root, "fake:b", "b1", T0 + timedelta(seconds=2))
    source = OrdersSource(root)

    assert [c[2]["client_order_id"] for c in source.recent(2, None)] == ["b1", "m1"]
    assert [c[2]["client_order_id"] for c in source.recent(5, "fake:main")] == ["m2", "m1"]
    assert source.recent(0, None) == []
    assert source.recent(5, "fake:nobody") == []


def test_orders_recent_reads_only_the_last_mebibyte(root: Path) -> None:
    for index in range(4000):
        _write_order(root, "fake:main", f"c{index:05d}", T0 + timedelta(seconds=index))
    assert (root / "fake-main.orders.jsonl").stat().st_size > 2 * sources.RECENT_BYTES

    rows = OrdersSource(root).recent(10**6, None)

    assert 0 < len(rows) < 4000
    assert rows[-1][2]["client_order_id"] == "c03999"


def test_orders_recent_never_builds_a_path_from_the_account(root: Path, home: Path) -> None:
    _write_order(home, "x:y", "outside", T0)
    _write_order(root, "fake:main", "inside", T0)
    source = OrdersSource(root)

    for account in BAD_ACCOUNTS:
        with _counting_opens() as opened:
            assert source.recent(10, account) == []
        assert opened == [], account


def test_orders_ambiguous_file_name_keeps_only_the_named_account(root: Path) -> None:
    _write_order(root, "fake:x-main", "one", T0)
    rows = OrdersSource(root).recent(10, "fake-x:main")
    assert rows == []


# ------------------------------------------------------------------------------- executions

WINDOW = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=5))
SLICES = tuple(
    Slice(index, T0 + timedelta(minutes=5 * index), Decimal("0.01"), PriceRule.MARKET, None)
    for index in range(3)
)


def _parent(target: str, parent_id: str = "p-1") -> ParentOrder:
    return ParentOrder(
        parent_id=parent_id,
        account=target,
        symbol="BTCUSDT",
        side=Side.BUY,
        qty=Decimal("0.03"),
        limit_price=None,
        window=WINDOW,
        algo="even-slices",
        options={"note": CANARY},
    )


def _journal(home: Path, target: str) -> ExecJournal:
    connector, _, account = target.partition(":")
    return ExecJournal(journal_path(home, connector, account))


def _plan(home: Path, target: str, parent_id: str = "p-1") -> None:
    parent = _parent(target, parent_id)
    _journal(home, target).append(
        plan_document(parent=parent, slices=SLICES, attempt=1, at=T0, profile="default")
    )


def _exec_row(home: Path, target: str, kind: str, **fields: Any) -> None:
    row = ExecutionRuntime._row(kind, _parent(target), 1, T0 + timedelta(minutes=1), **fields)
    _journal(home, target).append(row)


def test_executions_account_comes_from_the_key_that_matches_the_name(home: Path) -> None:
    root = home / "connectors"
    _exec_row(home, "fake-x:main", "run_started")
    source = ExecutionsSource(root, lambda: ["fake:x-other", "fake-x:main"])
    source.poll(NOW)

    _exec_row(home, "fake-x:main", "slice_failed", index=1, code="X", message=CANARY)
    changes = source.poll(NOW)

    assert [(kind, data["account"]) for kind, _, data in changes] == [
        ("exec.slice_failed", "fake-x:main")
    ]
    assert not _leaks(changes)


def test_executions_account_from_the_first_plan_row(home: Path) -> None:
    root = home / "connectors"
    source = ExecutionsSource(root, list)
    source.poll(NOW)

    _plan(home, "fake-x:main-2")
    _exec_row(home, "fake-x:main-2", "run_started")
    changes = source.poll(NOW)

    assert [(kind, data["account"]) for kind, _, data in changes] == [
        ("exec.plan", "fake-x:main-2"),
        ("exec.run_started", "fake-x:main-2"),
    ]
    assert changes[0][2]["slice_count"] == 3
    assert not _leaks(changes)


def test_executions_unresolved_file_is_held_until_its_account_appears(home: Path) -> None:
    root = home / "connectors"
    keys: list[str] = []
    calls: list[int] = []

    def accounts() -> list[str]:
        calls.append(1)
        return list(keys)

    source = ExecutionsSource(root, accounts)
    source.poll(NOW)
    _exec_row(home, "fake:main", "run_started")

    assert source.poll(NOW) == []
    assert source.poll(NOW) == []
    assert len(calls) == 1

    keys.append("fake:main")
    (root / "fake-main.enc").write_bytes(b"x")
    assert [kind for kind, _, _ in source.poll(NOW)] == ["exec.run_started"]


def test_executions_accounts_error_falls_back_to_the_plan_row(
    home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def accounts() -> list[str]:
        raise RuntimeError(f"key file {CANARY}")

    source = ExecutionsSource(home / "connectors", accounts)
    source.poll(NOW)
    _plan(home, "fake:main")
    with caplog.at_level(logging.WARNING):
        changes = source.poll(NOW)

    assert [kind for kind, _, _ in changes] == ["exec.plan"]
    assert CANARY not in caplog.text
    assert "RuntimeError" in caplog.text


def test_executions_of_two_accounts_that_once_shared_a_name_stay_apart(home: Path) -> None:
    root = home / "connectors"
    keys = ["fake-otp:main", "fake:otp-main"]
    source = ExecutionsSource(root, lambda: keys)
    source.poll(NOW)
    for key in keys:
        _exec_row(home, key, "run_started")
    _plan(home, "fake:otp-main")

    changes = source.poll(NOW)
    assert sorted((kind, data["account"]) for kind, _, data in changes) == [
        ("exec.plan", "fake:otp-main"),
        ("exec.run_started", "fake-otp:main"),
        ("exec.run_started", "fake:otp-main"),
    ]
    assert sorted(path.name for path in root.glob("*.exec.jsonl")) == [
        "fake%2Dotp-main.exec.jsonl",
        "fake-otp%2Dmain.exec.jsonl",
    ]
    assert [data["account"] for _, _, data in source.recent(10, "fake-otp:main")] == [
        "fake-otp:main"
    ]
    assert len(source.recent(10, "fake:otp-main")) == 2


def test_executions_read_a_journal_only_under_its_account_name(home: Path) -> None:
    """A journal under a name that is not its account's own is held, whatever its plan names."""
    root = home / "connectors"
    _plan(home, "fake-otp:main")
    (root / "fake%2Dotp-main.exec.jsonl").rename(root / "fake-otp-main.exec.jsonl")
    source = ExecutionsSource(root, lambda: ["fake-otp:main", "fake:otp-main"])

    assert source.poll(NOW) == []
    assert source.recent(10, None) == []
    assert source.recent(10, "fake-otp:main") == []
    (root / "fake-otp-main.exec.jsonl").rename(root / "fake%2Dotp-main.exec.jsonl")
    assert [kind for kind, _, _ in source.recent(10, "fake-otp:main")] == ["exec.plan"]


def test_executions_recent_by_account_and_bad_accounts(home: Path) -> None:
    root = home / "connectors"
    _plan(home, "fake:main")
    _exec_row(home, "fake:main", "run_started")
    _plan(home, "fake:b")
    source = ExecutionsSource(root, list)

    assert [kind for kind, _, _ in source.recent(10, "fake:main")] == [
        "exec.plan",
        "exec.run_started",
    ]
    assert len(source.recent(10, None)) == 3
    for account in BAD_ACCOUNTS:
        with _counting_opens() as opened:
            assert source.recent(10, account) == []
        assert opened == [], account


# --------------------------------------------------------------------------------- accounts


class RaisingVenue(FakeConnector):
    """A fake connector that fails as soon as anything builds it or calls the venue."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("a source built a connector")

    async def _fail(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a source called the venue")

    connect = close = auth = refresh = instruments = constraints = account = _fail
    submit = cancel = open_orders = fills_since = quote = doctor = _fail


class GhostConnector(FakeConnector):
    """A connector that is installed only while the test adds its account."""

    id = "ghost"


def _setup_service(home: Path) -> ConnectorService:
    return ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": FakeConnector, "ghost": GhostConnector},
        order_proof=lambda connector_id, cls: None,
    )


@pytest.fixture
def accounts_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    setup = _setup_service(home)
    setup.add_account("fake:main", environment="sandbox", fields=CREDS)
    setup.add_account("ghost:one", environment="sandbox", fields=CREDS)
    asyncio.run(setup.auth("fake:main"))

    def no_discovery() -> Any:
        raise AssertionError("a source loaded the connector plugins")

    monkeypatch.setattr(registry, "discover", no_discovery)
    return home


def _enc_files(home: Path) -> dict[str, tuple[str, int]]:
    return {path.name: _fingerprint(path) for path in sorted((home / "connectors").glob("*.enc"))}


def _service_factory(home: Path, calls: list[int]) -> Callable[[], ConnectorService]:
    def factory() -> ConnectorService:
        calls.append(1)
        return ConnectorService(
            home, connectors={"fake": RaisingVenue}, order_proof=lambda connector_id, cls: None
        )

    return factory


def test_accounts_baseline_then_halt_resume_change_and_remove(accounts_home: Path) -> None:
    home = accounts_home
    setup = _setup_service(home)
    calls: list[int] = []
    source = AccountsSource(_service_factory(home, calls), home / "connectors")
    before = _enc_files(home)

    assert source.poll(NOW) == []
    assert source.poll(NOW) == []
    assert len(calls) == 1
    assert _enc_files(home) == before

    setup.halt("fake:main", reason=f"ops {CANARY}")
    halted = source.poll(NOW)
    setup.resume("fake:main")
    resumed = source.poll(NOW)
    setup.enable_live("fake:main", max_order_value="1000", caps_currency="USDT")
    changed = source.poll(NOW)
    asyncio.run(setup.remove_account("ghost:one"))
    removed = source.poll(NOW)

    assert [(kind, data["account"]) for kind, _, data in halted] == [
        ("account.halted", "fake:main")
    ]
    assert halted[0][2]["halted"] is True
    assert [kind for kind, _, _ in resumed] == ["account.resumed"]
    assert [(kind, data["max_order_value"]) for kind, _, data in changed] == [
        ("account.changed", "1000")
    ]
    assert [(kind, data["account"]) for kind, _, data in removed] == [
        ("account.removed", "ghost:one")
    ]
    assert not _leaks(halted + resumed + changed + removed)


def test_accounts_snapshot_lists_an_uninstalled_connector_and_no_secret(
    accounts_home: Path,
) -> None:
    home = accounts_home
    before = _enc_files(home)
    source = AccountsSource(_service_factory(home, []), home / "connectors")

    snapshot = source.snapshot()

    assert [(kind, data["account"]) for kind, _, data in snapshot] == [
        ("account.snapshot", "fake:main"),
        ("account.snapshot", "ghost:one"),
    ]
    assert snapshot[0][2]["session_present"] is True
    assert not _leaks(snapshot)
    assert [c[2]["account"] for c in source.recent(10, "ghost:one")] == ["ghost:one"]
    assert source.recent(10, "../x") == []
    assert _enc_files(home) == before


def test_accounts_error_logs_the_class_only_and_gives_no_events(
    accounts_home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    home = accounts_home
    source = AccountsSource(_service_factory(home, []), home / "connectors")
    source.poll(NOW)
    key = home / "connectors" / "key"
    key.write_text("bm90IGEga2V5\n", encoding="ascii")
    (home / "connectors" / "fake-main.halt").write_text(CANARY, encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        assert source.poll(NOW) == []
        assert source.poll(NOW) == []
        assert source.snapshot() != []

    assert caplog.text.count("export source accounts failed: ConnectorConfigError") == 1
    assert CANARY not in caplog.text
    assert str(home) not in caplog.text


# ------------------------------------------------------------------------------------ paper


def _paper_rows(db: Path, start: int, count: int, session: bool = True) -> None:
    with paper.connect(db) as conn:
        if session:
            conn.execute(
                "INSERT INTO sessions (id, started_at, alpha, params, profile, feed, interval,"
                " config, risk, max_order_value, max_orders_per_bar)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"s-{start}",
                    "2026-11-27T09:00:00Z",
                    "momo",
                    CANARY,
                    "default",
                    "binance",
                    "1h",
                    CANARY,
                    CANARY,
                    1000.0,
                    5,
                ),
            )
        for index in range(start, start + count):
            at = (T0 + timedelta(hours=index)).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                "INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    f"f-{index}",
                    f"c-{index}",
                    at,
                    "BTCUSDT",
                    "BUY",
                    0.01,
                    31000.5,
                    0.31,
                    0.0,
                    CANARY,
                ),
            )
            conn.execute("INSERT INTO equity VALUES (?,?,?,?,?,?)", (at, 9690.0, 310.0, 1e4, 0, 1))
        conn.execute(
            "INSERT INTO events (at, code, details) VALUES (?,?,?)",
            ("2026-11-27T10:00:01Z", "ALPHA_ERROR", CANARY),
        )


def _set_control(db: Path, state: str) -> None:
    with paper.connect(db) as conn:
        conn.execute(
            "UPDATE control SET state = ?, updated_at = ?, updated_by = 'cli' WHERE id = 1",
            (state, "2026-11-27T11:00:00Z"),
        )


def test_paper_baseline_then_new_rows_and_control(home: Path) -> None:
    db = home / "data" / "paper.sqlite3"
    _paper_rows(db, 0, 2)
    source = PaperSource(db)
    assert source.poll(NOW) == []

    _paper_rows(db, 2, 1)
    _set_control(db, "paused")
    changes = source.poll(NOW)

    assert [kind for kind, _, _ in changes] == [
        "paper.session",
        "paper.fill",
        "paper.equity",
        "paper.event",
        "paper.control",
    ]
    assert changes[1][2]["fill_id"] == "f-2"
    assert changes[-1][2]["state"] == "paused"
    assert not _leaks(changes)
    assert source.poll(NOW) == []


def test_paper_poll_leaves_the_database_unchanged_and_creates_no_file(home: Path) -> None:
    db = home / "data" / "paper.sqlite3"
    _paper_rows(db, 0, 3)
    source = PaperSource(db)
    before = _fingerprint(db)
    names = sorted(path.name for path in db.parent.iterdir())

    source.poll(NOW)
    source.poll(NOW)
    source.recent(5, None)

    assert _fingerprint(db) == before
    assert sorted(path.name for path in db.parent.iterdir()) == names


def test_paper_database_that_appears_later_starts_at_zero(home: Path) -> None:
    db = home / "data" / "paper.sqlite3"
    source = PaperSource(db)
    assert source.poll(NOW) == []
    assert not db.exists()

    _paper_rows(db, 0, 1)
    kinds = [kind for kind, _, _ in source.poll(NOW)]

    assert kinds == ["paper.session", "paper.fill", "paper.equity", "paper.event", "paper.control"]


def test_paper_half_created_or_garbage_database_gives_nothing(home: Path) -> None:
    db = home / "paper.sqlite3"
    db.write_bytes(b"")
    source = PaperSource(db)
    assert source.poll(NOW) == []
    _paper_rows(db, 0, 1)
    assert len(source.poll(NOW)) == 5

    garbage = home / "garbage.sqlite3"
    garbage.write_bytes(b"not a database " * 100)
    assert PaperSource(garbage).poll(NOW) == []
    assert PaperSource(garbage).recent(5, None) == []


def test_paper_more_than_a_batch_arrives_over_polls_without_loss(home: Path) -> None:
    db = home / "paper.sqlite3"
    _paper_rows(db, 0, 0, session=False)
    source = PaperSource(db)
    source.poll(NOW)
    _paper_rows(db, 0, 2500, session=False)

    fills: list[str] = []
    for _ in range(4):
        fills += [data["fill_id"] for kind, _, data in source.poll(NOW) if kind == "paper.fill"]

    assert fills == [f"f-{index}" for index in range(2500)]


def test_paper_replaced_or_shrunk_database_loses_and_repeats_nothing(home: Path) -> None:
    db = home / "paper.sqlite3"
    _paper_rows(db, 0, 5)
    source = PaperSource(db)
    source.poll(NOW)

    fresh = home / "fresh.sqlite3"
    _paper_rows(fresh, 100, 1)
    os.replace(fresh, db)
    replaced = [data.get("fill_id") for kind, _, data in source.poll(NOW) if kind == "paper.fill"]

    _paper_rows(db, 101, 2, session=False)
    source.poll(NOW)
    with paper.connect(db) as conn:
        conn.execute("DELETE FROM fills WHERE fill_id != 'f-100'")
    assert source.poll(NOW) == []
    _paper_rows(db, 200, 1, session=False)
    shrunk = [data.get("fill_id") for kind, _, data in source.poll(NOW) if kind == "paper.fill"]

    assert replaced == ["f-100"]
    assert shrunk == ["f-200"]
    assert source.poll(NOW) == []


def test_paper_locked_database_gives_nothing_then_every_row(home: Path) -> None:
    db = home / "paper.sqlite3"
    _paper_rows(db, 0, 1)
    source = PaperSource(db)
    source.poll(NOW)

    with closing(sqlite3.connect(db, isolation_level=None)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        writer.execute(
            "INSERT INTO events (at, code, details) VALUES ('2026-11-27T12:00:00Z', 'X', '')"
        )
        assert source.poll(NOW) == []
        writer.execute("COMMIT")

    assert [kind for kind, _, _ in source.poll(NOW)] == ["paper.event"]


def test_paper_first_poll_on_a_locked_database_takes_the_baseline_later(home: Path) -> None:
    db = home / "paper.sqlite3"
    _paper_rows(db, 0, 1)
    source = PaperSource(db)
    with closing(sqlite3.connect(db, isolation_level=None)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        assert source.poll(NOW) == []
        writer.execute("COMMIT")

    assert source.poll(NOW) == []
    _paper_rows(db, 1, 1, session=False)
    assert [kind for kind, _, _ in source.poll(NOW)] == [
        "paper.fill",
        "paper.equity",
        "paper.event",
    ]


def test_paper_recent_session_fills_equity_and_control(home: Path) -> None:
    db = home / "paper.sqlite3"
    _paper_rows(db, 0, 4)
    source = PaperSource(db)

    recent = source.recent(2, "ignored")

    assert [(kind, data.get("fill_id")) for kind, _, data in recent] == [
        ("paper.session", None),
        ("paper.fill", "f-2"),
        ("paper.fill", "f-3"),
        ("paper.equity", None),
        ("paper.control", None),
    ]
    assert not _leaks(recent)
    assert PaperSource(home / "missing.sqlite3").recent(2, None) == []


@pytest.mark.parametrize(
    "name",
    ["a#b.sqlite3", "a?mode=rw&x=1.sqlite3", "a%20b.sqlite3", "sp ace.sqlite3", "ñ文.sqlite3"],
)
def test_read_only_uri_keeps_mode_ro_for_any_path(home: Path, name: str) -> None:
    db = home / name
    _paper_rows(db, 0, 1)
    names = sorted(path.name for path in home.iterdir())
    before = _fingerprint(db)

    with closing(sqlite3.connect(read_only_uri(db), uri=True)) as conn:
        assert conn.execute("SELECT count(*) FROM fills").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("INSERT INTO events (at, code) VALUES ('x', 'y')")
    source = PaperSource(db)
    source.poll(NOW)
    _paper_rows(db, 1, 1, session=False)
    after_write = _fingerprint(db)
    assert [kind for kind, _, _ in source.poll(NOW)] == [
        "paper.fill",
        "paper.equity",
        "paper.event",
    ]

    assert before != after_write
    assert _fingerprint(db) == after_write
    assert sorted(path.name for path in home.iterdir()) == names


def test_naive_uri_with_a_hash_opens_another_file_for_writing(home: Path) -> None:
    """Why the path is encoded: ``#`` ends the path and drops ``?mode=ro``."""
    db = home / "a#b.sqlite3"
    _paper_rows(db, 0, 1)

    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
        conn.execute("CREATE TABLE written (x)")

    assert (home / "a").exists()


# ------------------------------------------------------------------------------------- runs


def _run(store: Store, run_id: str, alpha: str = "momo") -> None:
    store.create_run(
        run_id, "backtest", {"secret": CANARY}, alpha=alpha, dataset="d", profile="default"
    )


def test_runs_baseline_created_state_and_deleted(home: Path) -> None:
    db = home / "data" / "vt.sqlite"
    store = Store(db)
    _run(store, "r-old")
    source = RunsSource(db)
    assert source.poll(NOW) == []

    _run(store, "r-new")
    created = source.poll(NOW)
    store.finish_run("r-new", "succeeded", 12, metrics={"x": CANARY}, error=CANARY)
    finished = source.poll(NOW)
    store.delete_run("r-old")
    deleted = source.poll(NOW)
    store.close()

    assert [(kind, data["id"]) for kind, _, data in created] == [("run.created", "r-new")]
    assert [(kind, data["state"]) for kind, _, data in finished] == [("run.state", "succeeded")]
    assert [(kind, data["id"]) for kind, _, data in deleted] == [("run.deleted", "r-old")]
    assert not _leaks(created + finished + deleted)


def test_runs_leaving_the_window_is_not_a_deletion(home: Path) -> None:
    db = home / "vt.sqlite"
    store = Store(db)
    source = RunsSource(db)
    source.poll(NOW)
    for index in range(sources.RUNS_WINDOW):
        _run(store, f"r-{index:04d}")
    assert len(source.poll(NOW)) == sources.RUNS_WINDOW

    _run(store, "r-last")
    changes = source.poll(NOW)
    store.close()

    assert [(kind, data["id"]) for kind, _, data in changes] == [("run.created", "r-last")]


def test_runs_wal_reads_leave_the_database_file_unchanged(home: Path) -> None:
    db = home / "vt.sqlite"
    store = Store(db)
    _run(store, "r-1")
    store.finish_run("r-1", "succeeded", 1)
    source = RunsSource(db)
    before = _fingerprint(db)

    source.poll(NOW)
    source.recent(5, None)
    live = _fingerprint(db)
    store.close()
    closed = _fingerprint(db)
    source.poll(NOW)
    source.recent(5, None)

    assert live == before
    assert _fingerprint(db) == closed
    assert not (home / "vt.sqlite-journal").exists()
    reopened = Store(db)
    _run(reopened, "r-2")
    assert [data["id"] for _, _, data in source.poll(NOW)] == ["r-2"]
    reopened.close()


def test_runs_database_that_appears_later_and_missing_table(home: Path) -> None:
    db = home / "vt.sqlite"
    source = RunsSource(db)
    assert source.poll(NOW) == []
    assert not db.exists()

    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE other (x)")
    assert source.poll(NOW) == []
    db.unlink()

    store = Store(db)
    _run(store, "r-1")
    assert [kind for kind, _, _ in source.poll(NOW)] == ["run.created"]
    store.close()


def test_runs_recent_binds_the_alpha(home: Path) -> None:
    db = home / "vt.sqlite"
    store = Store(db)
    _run(store, "r-1", alpha="momo")
    _run(store, "r-2", alpha="mean")
    store.close()
    source = RunsSource(db)

    assert [data["id"] for _, _, data in source.recent(10, "momo")] == ["r-1"]
    assert {data["id"] for _, _, data in source.recent(10, None)} == {"r-1", "r-2"}
    assert source.recent(10, "momo' OR '1'='1") == []
    assert source.recent(0, None) == []
    assert RunsSource(home / "missing.sqlite").recent(5, None) == []


# ------------------------------------------------------------------------------ performance


def test_a_poll_with_nothing_new_only_stats_and_runs_one_query_per_database(
    accounts_home: Path,
) -> None:
    home = accounts_home
    settings = load_settings({"VT_HOME": str(home)})
    _write_order(home / "connectors", "fake:main", "c1", T0)
    _plan(home, "fake:main")
    _paper_rows(paper.default_db(settings), 0, 1)
    store = Store(settings.db_path)
    _run(store, "r-1")
    calls: list[int] = []
    every = default_sources(settings, _service_factory(home, calls))
    for source in every:
        source.poll(NOW)
    factory_calls = len(calls)

    with _counting_opens() as opened, _sql_trace() as statements:
        for source in every:
            assert source.poll(NOW) == []
    store.close()

    assert opened == []
    assert len(calls) == factory_calls
    queries = [line for line in statements if not line.startswith("CONNECT")]
    assert len([line for line in statements if line.startswith("CONNECT")]) == 2
    assert len(queries) == 2, queries
    assert all("mode=ro" in line for line in statements if line.startswith("CONNECT"))


# ---------------------------------------------------------------------------------- wiring


def test_default_sources_read_the_home_and_feed_every_change(
    accounts_home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    home = accounts_home
    settings = load_settings({"VT_HOME": str(home)})
    every = default_sources(settings, _service_factory(home, []))
    assert [(source.topic, source.interval_s) for source in every] == [
        ("orders", 1.0),
        ("executions", 1.0),
        ("accounts", 2.0),
        ("paper", 2.0),
        ("runs", 2.0),
    ]
    clock = [NOW]
    feed = Feed(every, clock=lambda: clock[0], boot="abc123")
    feed.poll_once()

    _write_order(home / "connectors", "fake:main", "c1", T0)
    _plan(home, "fake:main")
    _setup_service(home).halt("fake:main", reason=CANARY)
    _paper_rows(paper.default_db(settings), 0, 1)
    store = Store(settings.db_path)
    _run(store, "r-1")
    store.close()
    clock[0] = NOW + timedelta(seconds=5)
    with caplog.at_level(logging.DEBUG):
        feed.poll_once()

    events = feed.recent(["orders", "executions", "accounts", "paper", "runs"], 100)
    assert {event.topic for event in events} == {
        "orders",
        "executions",
        "accounts",
        "paper",
        "runs",
    }
    assert feed.dropped == 0
    assert CANARY not in "".join(event.to_json() for event in events)
    assert CANARY not in caplog.text


# ------------------------------------------------------------------------------------ links

posix_only = pytest.mark.skipif(os.name != "posix", reason="links and FIFOs as POSIX makes them")


@posix_only
def test_runs_database_through_a_link(tmp_path: Path, home: Path) -> None:
    disk = tmp_path / "disk"
    disk.mkdir()
    Store(disk / "vt.sqlite").close()
    link = home / "vt.sqlite"
    link.symlink_to(disk / "vt.sqlite")
    source = RunsSource(link)
    assert source.poll(NOW) == []

    store = Store(link)
    _run(store, "r-1")
    store.close()

    assert [(kind, data["id"]) for kind, _, data in source.poll(NOW)] == [("run.created", "r-1")]
    assert [data["id"] for _, _, data in source.recent(5, None)] == ["r-1"]
    assert sorted(path.name for path in home.iterdir()) == ["vt.sqlite"]
    assert "vt.sqlite-wal" in {path.name for path in disk.iterdir()}


@posix_only
def test_paper_database_through_a_link_and_a_replaced_or_retargeted_target(
    tmp_path: Path, home: Path
) -> None:
    disk = tmp_path / "disk"
    _paper_rows(disk / "a.sqlite3", 0, 3)
    link = home / "paper.sqlite3"
    link.symlink_to(disk / "a.sqlite3")
    source = PaperSource(link)
    assert source.poll(NOW) == []

    _paper_rows(link, 3, 1, session=False)
    fills = [d["fill_id"] for k, _, d in source.poll(NOW) if k == "paper.fill"]
    assert fills == ["f-3"]

    _paper_rows(disk / "fresh.sqlite3", 100, 1)
    os.replace(disk / "fresh.sqlite3", disk / "a.sqlite3")
    replaced = [d["fill_id"] for k, _, d in source.poll(NOW) if k == "paper.fill"]
    assert replaced == ["f-100"]

    _paper_rows(disk / "b.sqlite3", 200, 1)
    link.unlink()
    link.symlink_to(disk / "b.sqlite3")
    retargeted = [d["fill_id"] for k, _, d in source.poll(NOW) if k == "paper.fill"]
    assert retargeted == ["f-200"]
    assert sorted(path.name for path in home.iterdir()) == ["paper.sqlite3"]


@posix_only
@pytest.mark.parametrize("target", ["missing", "fifo", "directory"])
def test_database_link_to_nothing_a_fifo_or_a_directory_gives_nothing(
    tmp_path: Path, home: Path, target: str
) -> None:
    aim = tmp_path / target
    if target == "fifo":
        os.mkfifo(aim)
    elif target == "directory":
        aim.mkdir()
    for name, source_class in (("paper.sqlite3", PaperSource), ("vt.sqlite", RunsSource)):
        link = home / name
        link.symlink_to(aim)
        source = source_class(link)
        with _sql_trace() as statements:
            assert source.poll(NOW) == []
            assert source.poll(NOW) == []
            assert source.recent(5, None) == []
        assert statements == []


@posix_only
def test_accounts_see_a_linked_halt_file_and_a_linked_document(
    tmp_path: Path, accounts_home: Path
) -> None:
    home = accounts_home
    root = home / "connectors"
    disk = tmp_path / "disk"
    disk.mkdir()
    (root / "fake-main.halt").symlink_to(disk / "fake-main.halt")
    os.replace(root / "ghost-one.enc", disk / "ghost-one.enc")
    (root / "ghost-one.enc").symlink_to(disk / "ghost-one.enc")
    source = AccountsSource(_service_factory(home, []), root)
    assert source.poll(NOW) == []

    (disk / "fake-main.halt").write_text("{}", encoding="utf-8")
    halted = source.poll(NOW)
    key = (root / "key").read_text(encoding="ascii").strip()
    other = FileStore(disk, env={"VT_CONNECTORS_KEY": key})
    document = other.load("ghost", "one")
    assert document is not None
    other.save(replace(document, max_order_value=Decimal("77"), updated_at=T0 + timedelta(days=1)))
    changed = source.poll(NOW)

    assert [(kind, data["account"]) for kind, _, data in halted] == [
        ("account.halted", "fake:main")
    ]
    assert [(kind, data["account"], data["max_order_value"]) for kind, _, data in changed] == [
        ("account.changed", "ghost:one", "77")
    ]


@posix_only
def test_a_linked_journal_is_not_read_and_is_logged_once_without_its_path(
    tmp_path: Path, root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    disk = tmp_path / "disk"
    disk.mkdir()
    _write_order(disk, "fake:main", "elsewhere", T0)
    (root / "fake-main.orders.jsonl").symlink_to(disk / "fake-main.orders.jsonl")
    source = OrdersSource(root)
    source.poll(NOW)
    _write_order(disk, "fake:main", "later", T0)

    with caplog.at_level(logging.WARNING):
        assert source.poll(NOW) == []
        assert source.poll(NOW) == []

    assert caplog.text.count("export source orders does not read a journal that is a link") == 1
    assert str(tmp_path) not in caplog.text
