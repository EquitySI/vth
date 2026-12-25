"""A confirm killed while its ``UNKNOWN`` outcome is written is recovered after 120 s (Spec 38
sections 7.4.2 and 7.4.3).

Each test runs the confirm of one proposal in a child process it starts itself, on a temporary
home with the real act store, the real connector service and the FAKE venue (no network). The
child stops at a chosen point, writes a marker file with its pid and waits; the parent then sends
SIGKILL to that pid only and joins it. The kill points:

* ``in_venue_call``: the fake venue has booked the order and has not answered yet;
* ``before_unknown_write``: the venue call ended with an error that leaves the outcome open, and
  ``ActStore.finish(..., "UNKNOWN", ...)`` is called but has not opened its transaction;
* ``inside_unknown_tx``: inside that ``BEGIN IMMEDIATE`` transaction, after the ``UPDATE`` that
  moves the proposal to ``UNKNOWN`` and before its ``calls`` row and the ``COMMIT``; the change
  is in SQLite's page cache and its rollback journal;
* ``inside_unknown_tx_on_disk``: the same, with the change also written to the database file
  (a hot journal that the next connection rolls back).

The error that leads to ``UNKNOWN`` is a venue timeout (``ConnectorError``) or an interruption
(``asyncio.CancelledError``). After the kill the parent proves, with an injected clock and no
real waiting: the store is intact and the proposal is ``CONFIRMED`` with no outcome; every write
up to ``decided_at`` + 120 s leaves it so (each write here is a second confirm, which is refused
before any venue call); the first write after that moves it to
``UNKNOWN`` with ``STALE_CONFIRMED``; later writes change nothing; and the venue got exactly the
one order the child sent.
"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
import signal
import sqlite3
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.errors import VenueUnavailable
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.export import act_send
from vector_trading.services.export.act import (
    STALE_CONFIRMED,
    ActRefused,
    ActStore,
    GrantSymbol,
    Proposal,
)

T0 = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
CONFIRM_AT = T0 + timedelta(seconds=10, microseconds=400_000)
KEY = "k_0123456789"
ACCOUNT = "fake:main"
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
ORDER = {"symbol": "BTCUSDT", "qty": "0.01", "limit_price": "30000", "tif": "GTC"}
TOOL = "export actions confirm"
#: Spec 38 section 7.4.2: a proposal left CONFIRMED for more than 120 s is moved to UNKNOWN.
BOUND = timedelta(seconds=120)
WAIT_SECONDS = 60.0
CHILD_GIVES_UP = 120.0
TRIGGERS = {"none": None, "timeout": "VENUE_UNAVAILABLE", "interrupt": "ORDER_UNKNOWN"}
CASES = [
    ("in_venue_call", "none"),
    ("before_unknown_write", "timeout"),
    ("before_unknown_write", "interrupt"),
    ("inside_unknown_tx", "timeout"),
    ("inside_unknown_tx", "interrupt"),
    ("inside_unknown_tx_on_disk", "timeout"),
]


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Keys:
    def is_active(self, key_id: str, now: datetime) -> bool:
        return key_id == KEY


def reach(home: Path) -> None:
    """Mark the kill point with this pid, then wait to be killed."""
    marker = home / "reached"
    partial = home / "reached.partial"
    partial.write_text(str(os.getpid()), encoding="utf-8")
    partial.rename(marker)
    deadline = time.monotonic() + CHILD_GIVES_UP
    while time.monotonic() < deadline:
        time.sleep(0.05)
    os._exit(70)


class Venue(FakeConnector):
    """The fake venue over the home's book; every request it gets is a line of ``venue.log``."""

    home: ClassVar[Path]
    plan: ClassVar[dict[str, str]] = {}

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=self.home / "connectors")

    async def submit(self, order: OrderRequest) -> OrderAck:
        with (self.home / "connectors" / "venue.log").open("a", encoding="utf-8") as handle:
            handle.write(f"submit {order.client_order_id}\n")
        ack = await super().submit(order)
        if self.plan.get("kill_at") == "in_venue_call":
            reach(self.home)
        trigger = self.plan.get("trigger")
        if trigger == "timeout":
            raise VenueUnavailable("timeout")
        if trigger == "interrupt":
            raise asyncio.CancelledError()
        return ack


class Home:
    """One temporary home: the act store, the fake venue and the connector service."""

    def __init__(self, home: Path, now: datetime, **plan: str) -> None:
        (home / "connectors").mkdir(parents=True, exist_ok=True)
        self.home = home
        self.clock = Clock(now)
        self.store = ActStore(home / "export" / "act.sqlite3", Keys(), self.clock)
        self.venue = type("HomeVenue", (Venue,), {"home": home, "plan": dict(plan)})

    def service(self) -> ConnectorService:
        return ConnectorService(
            self.home,
            clock=self.clock,
            connectors={"fake": self.venue},
            order_proof=lambda connector_id, cls: None,
        )

    def requests(self) -> list[str]:
        path = self.home / "connectors" / "venue.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def booked(self) -> list[str]:
        path = self.home / "connectors" / "fake-main.fake.json"
        if not path.exists():
            return []
        return sorted(json.loads(path.read_text(encoding="utf-8"))["orders"])

    def proposal(self, proposal_id: str) -> Proposal:
        found = self.store.get(proposal_id)
        assert found is not None
        return found

    async def confirm(self, proposal_id: str) -> act_send.Confirmed:
        async with self.service() as svc:
            return await act_send.confirm(
                self.store,
                svc,
                proposal_id,
                read_code=lambda prompt: self.store.code(proposal_id),
                show=lambda text: None,
                clock=self.clock,
            )

    def reconfirm(self, proposal_id: str, at: datetime) -> ActRefused:
        """A second confirm at ``at``: refused, and a write, so it runs the stale recovery."""
        self.clock.now = at
        with pytest.raises(ActRefused) as info:
            asyncio.run(self.confirm(proposal_id))
        assert info.value.code == "ACT_STATE"
        return info.value


async def ready(home: Home) -> Proposal:
    """A SANDBOX account signed in, an active ``send`` grant and one order proposal at ``T0``."""
    async with home.service() as svc:
        svc.add_account(
            ACCOUNT,
            environment="sandbox",
            fields=CREDS,
            max_order_value="1000",
            max_orders_per_day=50,
            max_notional_per_day="100000",
            caps_currency="USDT",
        )
        await svc.auth(ACCOUNT)
        view = svc.get_account(ACCOUNT)
    home.store.grant(
        KEY,
        ACCOUNT,
        caps=view,
        symbols={"BTCUSDT": GrantSymbol("BTC", "USDT", Decimal("0.05"))},
        tifs=("GTC",),
        mode="send",
        max_order_value="900",
        max_orders_per_day=5,
        max_notional_per_day="5000",
        max_pending=3,
        allow_cancel=True,
    )
    return home.store.propose(KEY, ACCOUNT, "order", "req-0001", ORDER, "127.0.0.1")


# -- the child ---------------------------------------------------------------------------------


def _confirm_child(home: str, proposal_id: str, kill_at: str, trigger: str) -> None:
    """Confirm the proposal at ``CONFIRM_AT`` and stop at ``kill_at`` (see the module text)."""
    child = Home(Path(home), CONFIRM_AT, kill_at=kill_at, trigger=trigger)
    if kill_at == "before_unknown_write":
        real_finish = ActStore.finish

        def finish(self: ActStore, pid: str, state: str, outcome: Any) -> Proposal:
            if state == "UNKNOWN":
                reach(child.home)
            return real_finish(self, pid, state, outcome)

        ActStore.finish = finish  # type: ignore[method-assign,assignment]
    if kill_at.startswith("inside_unknown_tx"):
        real_call = ActStore._call

        def call(self: ActStore, tx: Any, key_id: Any, tool: str, result: str, *rest: Any) -> None:
            if (tool, result) == (TOOL, "ok") and rest[-1] == {"state": "UNKNOWN"}:
                row = tx.conn.execute("SELECT state FROM proposals WHERE id = ?", (proposal_id,))
                assert row.fetchone()[0] == "UNKNOWN"
                if kill_at == "inside_unknown_tx_on_disk":
                    # A one-page cache: reading the tables spills the change to the file.
                    tx.conn.execute("PRAGMA cache_size = 1;")
                    tx.conn.execute("SELECT * FROM grants;").fetchall()
                    tx.conn.execute("SELECT * FROM proposals;").fetchall()
                    tx.conn.execute("SELECT * FROM calls;").fetchall()
                reach(child.home)
            real_call(self, tx, key_id, tool, result, *rest)

        ActStore._call = call  # type: ignore[method-assign,assignment]
    asyncio.run(child.confirm(proposal_id))
    os._exit(71)


def run_and_kill(home: Home, proposal_id: str, kill_at: str, trigger: str) -> None:
    """Start the child, wait for its marker, check what another process sees, then SIGKILL
    exactly that child and join it."""
    context = multiprocessing.get_context("spawn")
    proc = context.Process(
        target=_confirm_child, args=(str(home.home), proposal_id, kill_at, trigger), daemon=True
    )
    proc.start()
    marker = home.home / "reached"
    deadline = time.monotonic() + WAIT_SECONDS
    try:
        while not marker.exists():
            assert proc.is_alive(), f"the child ended with {proc.exitcode} before {kill_at}"
            assert time.monotonic() < deadline, f"the child did not reach {kill_at}"
            time.sleep(0.02)
        assert proc.pid is not None
        assert int(marker.read_text(encoding="utf-8")) == proc.pid
        assert proc.is_alive()
        assert locked(home, "BEGIN IMMEDIATE;") is kill_at.startswith("inside_unknown_tx")
        if kill_at == "inside_unknown_tx_on_disk":
            assert locked(home, "SELECT COUNT(*) FROM proposals;"), "the file is not written"
        else:
            assert home.proposal(proposal_id).state == "CONFIRMED"
        os.kill(proc.pid, signal.SIGKILL)
    finally:
        proc.join(WAIT_SECONDS)
        if proc.is_alive():
            proc.kill()
            proc.join(WAIT_SECONDS)
    assert proc.exitcode == -signal.SIGKILL


def locked(home: Home, statement: str) -> bool:
    """Whether ``statement`` on a new connection is refused at once because the file is locked:
    a write while another one is open, a read while another connection writes the file."""
    conn = sqlite3.connect(home.store.path, timeout=0, isolation_level=None)
    try:
        conn.execute(statement).fetchall()
    except sqlite3.OperationalError as error:
        return "database is locked" in str(error)
    finally:
        conn.close()
    return False


def integrity(path: Path) -> list[str]:
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        return [str(row[0]) for row in conn.execute("PRAGMA integrity_check;").fetchall()]
    finally:
        conn.close()


# -- the tests ---------------------------------------------------------------------------------


def test_the_stale_bound_is_120_seconds() -> None:
    assert STALE_CONFIRMED == BOUND


@pytest.mark.parametrize(("kill_at", "trigger"), CASES)
def test_a_confirm_killed_around_its_unknown_write_is_unknown_after_120_s(
    tmp_path: Path, kill_at: str, trigger: str
) -> None:
    home = Home(tmp_path, T0)
    p = asyncio.run(ready(home))
    order_id = f"mcp-{p.id}"
    run_and_kill(home, p.id, kill_at, trigger)

    journal = home.store.path.with_name("act.sqlite3-journal")
    assert journal.exists() is kill_at.startswith("inside_unknown_tx")
    torn = home.store.path.read_bytes()
    assert integrity(home.store.path) == ["ok"]
    if kill_at == "inside_unknown_tx_on_disk":
        assert not journal.exists(), "the first read rolls the hot journal back"
        assert home.store.path.read_bytes() != torn
    assert not locked(home, "BEGIN IMMEDIATE;")
    killed = home.proposal(p.id)
    decided = datetime.fromisoformat(str(killed.decided_at))
    assert decided == CONFIRM_AT.replace(microsecond=0)
    assert (killed.state, killed.decided_by, killed.outcome) == ("CONFIRMED", "terminal", None)
    assert home.requests() == [f"submit {order_id}"]
    assert home.booked() == [order_id]

    for at in (CONFIRM_AT, decided + BOUND):
        refused = home.reconfirm(p.id, at)
        assert refused.details == {"state": "CONFIRMED"}
        assert home.proposal(p.id) == killed
        assert home.store.proposals(state="UNKNOWN") == []

    refused = home.reconfirm(p.id, decided + BOUND + timedelta(seconds=1))
    assert refused.details == {"state": "UNKNOWN"}
    recovered = home.proposal(p.id)
    assert recovered == replace(
        killed,
        state="UNKNOWN",
        outcome={
            "code": "STALE_CONFIRMED",
            "message": "the confirm did not finish within 120 s; reconcile at the venue",
        },
    )
    assert home.store.proposals(state="UNKNOWN") == [recovered]

    for later in (timedelta(seconds=122), timedelta(hours=1)):
        refused = home.reconfirm(p.id, decided + later)
        assert refused.details == {"state": "UNKNOWN"}
        assert home.proposal(p.id) == recovered

    assert home.requests() == [f"submit {order_id}"]
    assert home.booked() == [order_id]
    calls = [(c.tool, c.result, dict(c.detail)) for c in home.store.proposal_calls(p.id)]
    assert calls[:2] == [("propose_order", "ok", calls[0][2]), (TOOL, "ok", {"state": "CONFIRMED"})]
    assert calls[2:] == [(TOOL, "ACT_STATE", {})] * 5
    rows = home.service().audit(ACCOUNT).read()
    assert [(r["client_order_id"], r["dry_run"]) for r in rows if r["dry_run"]] == [
        (order_id, True)
    ]
    sends = [
        (r["client_order_id"], r["sent"], r["error"]["code"]) for r in rows if not r["dry_run"]
    ]
    code = TRIGGERS[trigger]
    assert sends == ([] if code is None else [(order_id, True, code)])
    assert list(home.service().send_journal(ACCOUNT).read()) == [order_id]
    assert not journal.exists()
    assert integrity(home.store.path) == ["ok"]


@pytest.mark.parametrize(
    ("kill_at", "trigger"), [("in_venue_call", "none"), ("inside_unknown_tx_on_disk", "timeout")]
)
def test_the_person_finds_the_recovered_order_at_the_venue(
    tmp_path: Path, kill_at: str, trigger: str
) -> None:
    home = Home(tmp_path, T0)
    p = asyncio.run(ready(home))
    run_and_kill(home, p.id, kill_at, trigger)
    decided = datetime.fromisoformat(str(home.proposal(p.id).decided_at))
    home.reconfirm(p.id, decided + BOUND + timedelta(seconds=1))
    (unknown,) = home.store.proposals(state="UNKNOWN")
    assert unknown.id == p.id

    async def open_orders() -> list[dict[str, Any]]:
        async with home.service() as svc:
            return await svc.open_orders(ACCOUNT)

    (order,) = asyncio.run(open_orders())
    assert (order["client_order_id"], order["status"]) == (f"mcp-{p.id}", "NEW")
    assert home.requests() == [f"submit mcp-{p.id}"]
