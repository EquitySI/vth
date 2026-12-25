"""The terminal confirm of a proposal (Spec 38 section 7.4.3): what the FAKE venue receives.

Every test counts the requests that reached the fake venue (``venue.log``) and the orders its
book holds, not only what the act store says. The store, the connector service and the fake
venue are the real ones; the key check, the clock, ``read_code`` and ``show`` are injected.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import multiprocessing
import os
import signal
import sqlite3
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.errors import (
    AuthFailed,
    ConnectorError,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.export import act_send
from vector_trading.services.export.act import (
    LIVE_ACT_ALLOWED,
    ActRefused,
    ActStore,
    GrantSymbol,
    Proposal,
)

T0 = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
KEY = "k_0123456789"
ACCOUNT = "fake:main"
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
ORDER = {"symbol": "BTCUSDT", "qty": "0.01", "limit_price": "30000", "tif": "GTC"}
ALL_TIFS = ("DAY", "IOC", "FOK", "GTC")
PROCESS_TIMEOUT = 60.0
RECONCILE = ("vth connectors orders fake:main --open", "vth connectors fills fake:main")


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class Keys:
    def __init__(self, *active: str) -> None:
        self.active = set(active)

    def is_active(self, key_id: str, now: datetime) -> bool:
        return key_id in self.active


class Venue(FakeConnector):
    """The fake venue over the home's book. Every request that reaches it is a line of
    ``venue.log``; ``plan`` makes it fail or kill its process at a chosen point."""

    book: ClassVar[Path]
    plan: ClassVar[dict[str, Any]] = {}

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=self.book)

    def _log(self, line: str) -> None:
        with (self.book / "venue.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    @property
    def authenticated(self) -> bool:
        return False if self.plan.get("auth_fails") else super().authenticated

    async def auth(self, inputs: dict[str, str]) -> Any:
        if self.plan.get("auth_fails"):
            raise AuthFailed("the venue refused the credentials")
        return await super().auth(inputs)

    async def constraints(self, symbol: str) -> Any:
        error = self.plan.get("constraints_error")
        if error is not None:
            raise error
        return await super().constraints(symbol)

    async def submit(self, order: OrderRequest) -> OrderAck:
        self._log(f"submit {order.client_order_id}")
        if self.plan.get("kill_before_submit"):
            os.kill(os.getpid(), signal.SIGKILL)
        ack = await super().submit(order)
        if self.plan.get("kill_after_submit"):
            os.kill(os.getpid(), signal.SIGKILL)
        error = self.plan.get("raise_after_submit")
        if error is not None:
            raise error
        return ack

    async def cancel(self, client_order_id: str) -> None:
        self._log(f"cancel {client_order_id}")
        await super().cancel(client_order_id)
        error = self.plan.get("raise_after_cancel")
        if error is not None:
            raise error


def venue_class(book: Path, plan: dict[str, Any] | None = None) -> type[Venue]:
    book.mkdir(parents=True, exist_ok=True)
    return type("BookedVenue", (Venue,), {"book": book, "plan": dict(plan or {})})


class Ctx:
    """One throwaway home: the act store, the fake venue's book and the service factory."""

    def __init__(self, home: Path, clock: Clock | None = None, **plan: Any) -> None:
        self.home = home
        self.clock = clock or Clock()
        self.keys = Keys(KEY)
        self.store = ActStore(home / "export" / "act.sqlite3", self.keys, self.clock)
        self.venue = venue_class(home / "connectors", plan)
        self.shown: list[str] = []

    def service(self, **kwargs: Any) -> ConnectorService:
        return ConnectorService(
            self.home,
            clock=self.clock,
            connectors={"fake": self.venue},
            order_proof=lambda connector_id, cls: None,
            **kwargs,
        )

    def requests(self) -> list[str]:
        path = self.home / "connectors" / "venue.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def orders(self) -> dict[str, Any]:
        path = self.home / "connectors" / "fake-main.fake.json"
        if not path.exists():
            return {}
        orders: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["orders"]
        return orders

    def audit(self) -> list[dict[str, Any]]:
        return self.service().audit(ACCOUNT).read()

    def rows_of(self, order_id: str) -> list[dict[str, Any]]:
        return [row for row in self.audit() if row["client_order_id"] == order_id]


def sync(func: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))

    return wrapper


async def ready(ctx: Ctx, *, mode: str = "send", **over: Any) -> str:
    """The account (SANDBOX, signed in, caps set) and an active grant; returns the grant id."""
    caps = {
        "max_order_value": "1000",
        "max_orders_per_day": 50,
        "max_notional_per_day": "100000",
        "caps_currency": "USDT",
    }
    caps.update(over.pop("caps", {}))
    async with ctx.service() as svc:
        svc.add_account(ACCOUNT, environment="sandbox", fields=CREDS, **caps)
        await svc.auth(ACCOUNT)
        view = svc.get_account(ACCOUNT)
    args: dict[str, Any] = {
        "symbols": {"BTCUSDT": GrantSymbol("BTC", "USDT", Decimal("0.05"))},
        "tifs": ALL_TIFS,
        "mode": mode,
        "max_order_value": "900",
        "max_orders_per_day": 5,
        "max_notional_per_day": "5000",
        "max_pending": 3,
        "allow_cancel": True,
    }
    args.update(over)
    return ctx.store.grant(KEY, ACCOUNT, caps=view, **args).id


def propose(ctx: Ctx, request_id: str = "req-0001", **fields: Any) -> Proposal:
    return ctx.store.propose(KEY, ACCOUNT, "order", request_id, {**ORDER, **fields}, "127.0.0.1")


def propose_cancel(ctx: Ctx, target: str, request_id: str = "req-cancel") -> Proposal:
    return ctx.store.propose(KEY, None, "cancel", request_id, {"target": target}, "127.0.0.1")


async def confirm(
    ctx: Ctx,
    proposal_id: str,
    *,
    typed: str | None = None,
    before_code: Callable[[], Any] | None = None,
    service: ConnectorService | None = None,
    key_name: str = "agent",
) -> act_send.Confirmed:
    def read_code(prompt: str) -> str:
        ctx.shown.append(prompt)
        if before_code is not None:
            before_code()
        return ctx.store.code(proposal_id) if typed is None else typed

    svc = service or ctx.service()
    async with svc:
        return await act_send.confirm(
            ctx.store,
            svc,
            proposal_id,
            read_code=read_code,
            show=ctx.shown.append,
            clock=ctx.clock,
            key_name=lambda key_id: key_name,
        )


async def refused(code: str, call: Coroutine[Any, Any, Any]) -> ActRefused:
    with pytest.raises(ActRefused) as info:
        await call
    assert info.value.code == code, (info.value.code, str(info.value), info.value.details)
    return info.value


def calls_of(ctx: Ctx, proposal_id: str) -> list[tuple[str, str]]:
    return [(row.tool, row.result) for row in ctx.store.proposal_calls(proposal_id)]


def state(ctx: Ctx, proposal_id: str) -> str:
    found = ctx.store.get(proposal_id)
    assert found is not None
    return found.state


# -- the card's tests 1 to 11 ----------------------------------------------------------------


@sync
async def test_a_grant_on_the_service_view_in_another_currency_is_refused(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path)
    for currency in ("EUR", None):
        with pytest.raises(ActRefused) as info:
            await ready(ctx, caps={"caps_currency": currency})
        assert (info.value.code, info.value.details) == ("ACT_INVALID", {"field": "caps_currency"})
        assert ctx.store.grants(include_inactive=True) == []
        async with ctx.service() as svc:
            await svc.remove_account(ACCOUNT)
    assert not ctx.store.path.exists()
    assert ctx.requests() == []
    assert ctx.orders() == {}


@sync
async def test_1_a_dry_run_grant_ends_checked_and_sends_nothing(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx, mode="dry-run")
    p = propose(ctx)
    done = await confirm(ctx, p.id)
    assert done.proposal.state == "CHECKED"
    assert done.proposal.outcome is not None
    assert done.proposal.outcome["would_submit"] is True
    assert ctx.requests() == []
    assert ctx.orders() == {}
    (row,) = ctx.rows_of(f"mcp-{p.id}")
    assert (row["dry_run"], row["sent"]) == (True, False)
    assert done.exit_code == 0


@sync
async def test_2_a_send_grant_sends_once_and_a_replayed_confirm_sends_nothing(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    done = await confirm(ctx, p.id)
    assert done.proposal.state == "SENT"
    assert done.ack is not None and done.ack["duplicate"] is False
    assert list(ctx.orders()) == [f"mcp-{p.id}"]
    await refused("ACT_STATE", confirm(ctx, p.id))
    assert ctx.requests() == [f"submit mcp-{p.id}"]
    assert list(ctx.orders()) == [f"mcp-{p.id}"]


@sync
async def test_3_a_replayed_send_through_the_service_is_a_duplicate(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    request = act_send.order_request(p.id, json.loads(ctx.store.body(p.id)))
    async with ctx.service() as svc:
        again = await svc.submit(ACCOUNT, request, dry_run=False)
    assert again["ack"]["duplicate"] is True
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_4_a_wrong_code_keeps_it_pending_and_writes_a_calls_row(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    for typed in ("0000-0000", "", "\x1b[2J"):
        await refused("ACT_CODE_MISMATCH", confirm(ctx, p.id, typed=typed))
    assert state(ctx, p.id) == "PENDING"
    assert calls_of(ctx, p.id).count(("export actions confirm", "ACT_CODE_MISMATCH")) == 3
    assert ctx.requests() == []


@sync
async def test_5_a_revoke_between_the_dry_run_and_the_code_voids_it(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    grant_id = await ready(ctx)
    p = propose(ctx)
    await refused(
        "ACT_STATE",
        confirm(ctx, p.id, before_code=lambda: ctx.store.revoke(grant_id=grant_id, actor="x")),
    )
    assert state(ctx, p.id) == "VOIDED"
    assert ctx.requests() == []


@sync
async def test_5b_a_key_revoked_before_the_code_voids_it(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await refused(
        "ACT_NOT_GRANTED", confirm(ctx, p.id, before_code=lambda: ctx.keys.active.clear())
    )
    assert state(ctx, p.id) == "VOIDED"
    assert ctx.requests() == []


@sync
async def test_6_an_expired_proposal_ends_expired(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    ctx.clock.advance(minutes=5)
    await refused("ACT_STATE", confirm(ctx, p.id))
    assert state(ctx, p.id) == "EXPIRED"
    assert ctx.rows_of(f"mcp-{p.id}") == []


@sync
async def test_6b_expiry_while_the_code_is_typed_ends_expired(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await refused("ACT_STATE", confirm(ctx, p.id, before_code=lambda: ctx.clock.advance(minutes=6)))
    assert state(ctx, p.id) == "EXPIRED"
    assert ctx.requests() == []


@sync
async def test_7_a_venue_timeout_after_it_booked_the_order_is_unknown(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, raise_after_submit=TimeoutError("read timed out"))
    await ready(ctx)
    p = propose(ctx)
    done = await confirm(ctx, p.id)
    assert done.proposal.state == "UNKNOWN"
    assert done.exit_code == 3
    assert list(ctx.orders()) == [f"mcp-{p.id}"]
    await refused("ACT_STATE", confirm(ctx, p.id))
    ctx.clock.advance(seconds=121)
    await refused("ACT_STATE", confirm(ctx, p.id))
    assert state(ctx, p.id) == "UNKNOWN"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_8_an_authentication_failure_at_the_send_is_failed(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    done = await confirm(ctx, p.id, before_code=lambda: ctx.venue.plan.update(auth_fails=True))
    assert done.proposal.state == "FAILED"
    assert done.proposal.outcome is not None
    assert done.proposal.outcome["code"] == "CONNECTOR_AUTH_REQUIRED"
    assert done.exit_code == 1
    (row,) = [r for r in ctx.rows_of(f"mcp-{p.id}") if not r["dry_run"]]
    assert row["sent"] is False
    assert ctx.requests() == []


@sync
async def test_9_an_interruption_after_the_venue_write_is_unknown_and_stays_so(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path, raise_after_submit=asyncio.CancelledError())
    await ready(ctx)
    p = propose(ctx)
    with pytest.raises(asyncio.CancelledError):
        await confirm(ctx, p.id)
    assert state(ctx, p.id) == "UNKNOWN"
    ctx.clock.advance(seconds=121)
    await refused("ACT_STATE", confirm(ctx, p.id))
    assert state(ctx, p.id) == "UNKNOWN"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_10_a_halt_before_the_send_is_failed_and_the_venue_gets_nothing(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    done = await confirm(ctx, p.id, before_code=lambda: ctx.service().halt(ACCOUNT))
    assert done.proposal.state == "FAILED"
    assert done.proposal.outcome is not None
    assert done.proposal.outcome["code"] == "CONNECTOR_HALTED"
    assert ctx.requests() == []
    assert ctx.orders() == {}
    usage = ctx.store.usage(p.grant_id)
    assert (usage.orders, usage.notional) == (0, Decimal("0"))


@sync
async def test_11_a_cancel_sends_cancel_for_the_target_only(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    c = propose_cancel(ctx, p.id)
    done = await confirm(ctx, c.id)
    assert done.proposal.state == "SENT"
    assert ctx.requests() == [f"submit mcp-{p.id}", f"cancel mcp-{p.id}"]
    assert ctx.orders()[f"mcp-{p.id}"]["status"] == "CANCELED"
    assert ctx.rows_of(f"mcp-{c.id}") == []


# -- FAILED only when nothing reached the venue (decision on #300) ----------------------------


@sync
async def test_p1_an_earlier_send_whose_answer_was_lost_is_unknown(tmp_path: Path) -> None:
    """A restored act store (or a clock set back) shows the proposal PENDING again; the journal
    holds its id, so the service refuses with "Nothing was sent", yet the venue holds it."""
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    request = act_send.order_request(p.id, json.loads(ctx.store.body(p.id)))
    ctx.venue.plan["raise_after_submit"] = VenueUnavailable("timeout")
    async with ctx.service() as svc:
        with pytest.raises(ConnectorError):
            await svc.submit(ACCOUNT, request, dry_run=False)
    ctx.venue.plan.clear()
    done = await confirm(ctx, p.id)
    assert done.proposal.state == "UNKNOWN"
    assert done.error is not None and done.error["code"] == "ORDER_UNKNOWN"
    text = done.text()
    assert "Nothing was sent" not in text
    assert text.splitlines()[0].startswith("UNKNOWN: the order may be at the venue")
    assert text.index(RECONCILE[0]) < text.index("ORDER_UNKNOWN")
    assert done.to_dict()["reconcile"] == list(RECONCILE)
    assert ctx.requests() == [f"submit mcp-{p.id}"]
    assert list(ctx.orders()) == [f"mcp-{p.id}"]


@sync
async def test_p2_the_same_id_sent_first_for_another_order_is_unknown(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    other = act_send.order_request(p.id, {**json.loads(ctx.store.body(p.id)), "qty": "0.02"})
    async with ctx.service() as svc:
        await svc.submit(ACCOUNT, other, dry_run=False)
    done = await confirm(ctx, p.id)
    assert done.proposal.state == "UNKNOWN"
    assert done.error is not None and done.error["code"] == "ORDER_DUPLICATE"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_p3_a_parallel_refusal_row_newer_than_the_send_is_unknown(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, raise_after_submit=VenueUnavailable("timeout"))
    await ready(ctx)
    p = propose(ctx)
    svc = ctx.service()
    real = svc.submit

    async def submit(target: str, order: Any, **kwargs: Any) -> Any:
        try:
            return await real(target, order, **kwargs)
        except ConnectorError:
            if not kwargs.get("dry_run", True):
                async with ctx.service() as other:
                    with pytest.raises(UnknownOrderState):
                        await other.submit(ACCOUNT, order, dry_run=False)
            raise

    svc.submit = submit  # type: ignore[method-assign]
    done = await confirm(ctx, p.id, service=svc)
    sends = [r for r in ctx.rows_of(f"mcp-{p.id}") if not r["dry_run"]]
    assert [r["sent"] for r in sends] == [True, False]
    assert done.proposal.state == "UNKNOWN"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_p4_a_damaged_journal_after_an_earlier_send_is_unknown(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    request = act_send.order_request(p.id, json.loads(ctx.store.body(p.id)))
    async with ctx.service() as svc:
        await svc.submit(ACCOUNT, request, dry_run=False)
    with (tmp_path / "connectors" / "fake-main.sends.jsonl").open("ab") as handle:
        handle.write(b'{"v":1,"client_order_id":"x"')
    done = await confirm(ctx, p.id)
    assert done.proposal.state == "UNKNOWN"
    assert done.error is not None and done.error["code"] == "CONNECTOR_CONFIG"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_p6_a_cancel_with_a_newer_parallel_refusal_row_is_unknown(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    c = propose_cancel(ctx, p.id)
    ctx.venue.plan["raise_after_cancel"] = VenueUnavailable("timeout")
    svc = ctx.service()
    real = svc.cancel

    async def cancel(target: str, order_id: str) -> Any:
        try:
            return await real(target, order_id)
        except ConnectorError:
            lock = FileLock(tmp_path / "connectors" / "locks" / "fake-main.lock")
            assert lock.try_acquire()
            try:
                async with ctx.service(lock_wait=0.0) as other:
                    with pytest.raises(ConnectorError):
                        await other.cancel(ACCOUNT, order_id)
            finally:
                lock.release()
            raise

    svc.cancel = cancel  # type: ignore[method-assign]
    done = await confirm(ctx, c.id, service=svc)
    rows = [r for r in ctx.rows_of(f"mcp-{p.id}") if r["action"] == "cancel"]
    assert [r["sent"] for r in rows] == [True, False]
    assert done.proposal.state == "UNKNOWN"
    assert ctx.requests() == [f"submit mcp-{p.id}", f"cancel mcp-{p.id}"]


@sync
async def test_a_cancel_refused_before_the_venue_is_failed(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    c = propose_cancel(ctx, p.id)
    done = await confirm(ctx, c.id, before_code=lambda: ctx.venue.plan.update(auth_fails=True))
    assert done.proposal.state == "FAILED"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_the_rule_gives_failed_when_the_venue_received_nothing(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx, caps={"max_orders_per_day": 1}, max_orders_per_day=1)
    first = propose(ctx)
    second = propose(ctx, "req-0002")
    async with ctx.service() as svc:
        await svc.submit(
            ACCOUNT, {**ORDER, "client_order_id": "manual-1", "side": "BUY", "type": "LIMIT"},
            dry_run=False,
        )  # fmt: skip
    done = await confirm(ctx, first.id)
    assert done.proposal.state == "FAILED"
    assert done.proposal.outcome is not None
    assert done.proposal.outcome["code"] == "ORDER_CONSTRAINT"
    assert ctx.requests() == ["submit manual-1"]
    assert state(ctx, second.id) == "PENDING"


@sync
async def test_a_failure_while_judging_the_outcome_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)

    def broken(*args: Any) -> Any:
        raise RuntimeError("the journal reader broke")

    monkeypatch.setattr(act_send, "reservations", broken)
    done = await confirm(ctx, p.id, before_code=lambda: ctx.service().halt(ACCOUNT))
    assert done.proposal.state == "UNKNOWN"
    assert ctx.requests() == []


@sync
async def test_an_audit_unreadable_before_the_send_can_only_give_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    q = propose(ctx, "req-0002")

    def unreadable(path: Path) -> bytes:
        raise PermissionError(path)

    monkeypatch.setattr(act_send, "read_audit", unreadable)
    done = await confirm(ctx, p.id, before_code=lambda: ctx.service().halt(ACCOUNT))
    assert done.proposal.state == "UNKNOWN"
    assert ctx.requests() == []
    ctx.service().resume(ACCOUNT)
    sent = await confirm(ctx, q.id)  # the send itself is the service's, unchanged
    assert sent.proposal.state == "SENT"
    assert ctx.requests() == [f"submit mcp-{q.id}"]


@sync
async def test_an_interruption_while_judging_still_records_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)

    def interrupted(*args: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(act_send, "reservations", interrupted)
    with pytest.raises(KeyboardInterrupt):
        await confirm(ctx, p.id, before_code=lambda: ctx.service().halt(ACCOUNT))
    assert state(ctx, p.id) == "UNKNOWN"


def unknown_shown(ctx: Ctx) -> bool:
    """Whether ``show`` got the UNKNOWN line and both reconcile commands, in that order."""
    lead = "UNKNOWN: the order may be at the venue. It is never sent again. Check it with:"
    return f"{lead}\n  {RECONCILE[0]}\n  {RECONCILE[1]}" in ctx.shown


@sync
async def test_an_interrupted_order_shows_unknown_and_the_reconcile_commands(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path, raise_after_submit=KeyboardInterrupt())
    await ready(ctx)
    p = propose(ctx)
    with pytest.raises(KeyboardInterrupt):
        await confirm(ctx, p.id)
    assert state(ctx, p.id) == "UNKNOWN"
    assert unknown_shown(ctx)
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_an_interrupted_cancel_shows_unknown_and_the_reconcile_commands(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    c = propose_cancel(ctx, p.id)
    ctx.venue.plan["raise_after_cancel"] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await confirm(ctx, c.id)
    assert state(ctx, c.id) == "UNKNOWN"
    assert unknown_shown(ctx)
    assert ctx.requests() == [f"submit mcp-{p.id}", f"cancel mcp-{p.id}"]


@sync
async def test_an_interruption_while_judging_shows_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)

    def interrupted(*args: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(act_send, "reservations", interrupted)
    with pytest.raises(KeyboardInterrupt):
        await confirm(ctx, p.id, before_code=lambda: ctx.service().halt(ACCOUNT))
    assert state(ctx, p.id) == "UNKNOWN"
    assert unknown_shown(ctx)
    assert ctx.requests() == []


@pytest.mark.parametrize("gone", [OSError("the terminal is gone"), KeyboardInterrupt()])
@sync
async def test_a_terminal_that_fails_to_show_unknown_changes_nothing(
    tmp_path: Path, gone: BaseException
) -> None:
    ctx = Ctx(tmp_path, raise_after_submit=asyncio.CancelledError())
    await ready(ctx)
    p = propose(ctx)

    def show(text: str) -> None:
        if text.startswith("UNKNOWN"):
            raise gone
        ctx.shown.append(text)

    svc = ctx.service()
    async with svc:
        with pytest.raises(asyncio.CancelledError):
            await act_send.confirm(
                ctx.store, svc, p.id, read_code=lambda _p: ctx.store.code(p.id), show=show,
                clock=ctx.clock,
            )  # fmt: skip
    assert state(ctx, p.id) == "UNKNOWN"
    assert ctx.store.get(p.id).outcome == {  # type: ignore[union-attr]
        "code": "INTERRUPTED",
        "message": act_send._UNKNOWN_MESSAGE,
    }
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@sync
async def test_unknown_is_shown_even_when_recording_it_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(tmp_path, raise_after_submit=asyncio.CancelledError())
    await ready(ctx)
    p = propose(ctx)
    real = ctx.store.finish

    def finish(proposal_id: str, outcome_state: str, outcome: Any) -> Proposal:
        if outcome_state == "UNKNOWN":
            raise sqlite3.OperationalError("database is locked")
        return real(proposal_id, outcome_state, outcome)

    monkeypatch.setattr(ctx.store, "finish", finish)
    with pytest.raises(sqlite3.OperationalError) as info:
        await confirm(ctx, p.id)
    assert isinstance(info.value.__context__, asyncio.CancelledError)
    assert unknown_shown(ctx)
    assert state(ctx, p.id) not in ("SENT", "FAILED")
    assert ctx.requests() == [f"submit mcp-{p.id}"]


@pytest.mark.parametrize("line", [b"plain text line\n", b"[1, 2, 3]\n"])
@sync
async def test_an_audit_line_that_is_not_a_json_object_gives_unknown(
    tmp_path: Path, line: bytes
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    path = ctx.service().audit(ACCOUNT).path

    def halt_and_add_line() -> None:
        ctx.service().halt(ACCOUNT)
        with path.open("ab") as handle:
            handle.write(line)

    done = await confirm(ctx, p.id, before_code=halt_and_add_line)
    rows = [json.loads(r) for r in path.read_bytes().splitlines() if r.startswith(b"{")]
    mine = [r for r in rows if r["client_order_id"] == f"mcp-{p.id}" and not r["dry_run"]]
    assert [r["sent"] for r in mine] == [False]
    assert done.proposal.state == "UNKNOWN"
    assert ctx.requests() == []


# -- the account, the stored body and the value (F9) -----------------------------------------


@sync
async def test_a_live_account_is_refused_before_the_dry_run(tmp_path: Path) -> None:
    assert LIVE_ACT_ALLOWED is False
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await make_live(ctx)
    await refused("ACT_LIVE_REFUSED", confirm(ctx, p.id))
    assert state(ctx, p.id) == "PENDING"
    assert ("export actions confirm", "ACT_LIVE_REFUSED") in calls_of(ctx, p.id)
    assert ctx.rows_of(f"mcp-{p.id}") == []
    assert ctx.requests() == []


@sync
async def test_a_live_account_is_refused_again_after_the_code(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    svc = ctx.service()
    original = svc.get_account
    reads: list[str] = []

    def get_account(target: str) -> dict[str, Any]:
        reads.append(target)
        view = original(target)
        return view if len(reads) == 1 else {**view, "environment": "LIVE"}

    svc.get_account = get_account  # type: ignore[method-assign]
    await refused("ACT_LIVE_REFUSED", confirm(ctx, p.id, service=svc))
    assert len(reads) == 2
    assert state(ctx, p.id) == "PENDING"
    assert ("export actions confirm", "ACT_LIVE_REFUSED") in calls_of(ctx, p.id)
    assert ctx.requests() == []


async def make_live(ctx: Ctx) -> None:
    async with ctx.service() as svc:
        await svc.remove_account(ACCOUNT)
        svc.add_account(
            ACCOUNT, environment="live", fields=CREDS, max_order_value="1000", caps_currency="USDT"
        )


def rewrite_body(ctx: Ctx, proposal_id: str, body: dict[str, Any], value: str | None) -> None:
    """Write a body straight into SQLite with a valid digest, as an older or broken build
    could have written it."""
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(text.encode("ascii")).hexdigest()
    with sqlite3.connect(ctx.store.path) as conn:
        conn.execute(
            "UPDATE proposals SET body = ?, digest = ?, order_value = ? WHERE id = ?",
            (text, digest, value, proposal_id),
        )


async def assert_invalid_and_untouched(ctx: Ctx, proposal_id: str) -> None:
    await refused("ACT_INVALID", confirm(ctx, proposal_id))
    assert state(ctx, proposal_id) == "PENDING"
    assert calls_of(ctx, proposal_id).count(("export actions confirm", "ACT_INVALID")) == 1
    assert ctx.rows_of(f"mcp-{proposal_id}") == []
    assert ctx.requests() == []
    assert ctx.orders() == {}


@sync
async def test_15_a_v1_market_body_with_a_reference_price_is_invalid(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    body = json.loads(ctx.store.body(p.id))
    body.update(type="MARKET", qty="1", reference_price="20")
    del body["limit_price"]
    rewrite_body(ctx, p.id, body, "20")
    await assert_invalid_and_untouched(ctx, p.id)


@pytest.mark.parametrize("change", [{"side": "SELL", "limit_price": "100"}, {"reduce_only": True}])
def test_16_a_sell_or_reduce_only_body_is_invalid(tmp_path: Path, change: dict[str, Any]) -> None:
    async def run() -> None:
        ctx = Ctx(tmp_path)
        await ready(ctx)
        p = propose(ctx)
        body = {**json.loads(ctx.store.body(p.id)), **change}
        value = str(Decimal(body["qty"]) * Decimal(body["limit_price"]))
        rewrite_body(ctx, p.id, body, value)
        await assert_invalid_and_untouched(ctx, p.id)

    asyncio.run(run())


@sync
async def test_17_neither_the_dry_run_nor_the_send_passes_a_reference_price(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    svc = ctx.service()
    real = svc.submit
    seen: list[tuple[Any, dict[str, Any]]] = []

    async def spy(target: str, order: Any, **kwargs: Any) -> Any:
        seen.append((order, kwargs))
        return await real(target, order, **kwargs)

    svc.submit = spy  # type: ignore[method-assign]
    await confirm(ctx, p.id, service=svc)
    assert [kwargs for _, kwargs in seen] == [{"dry_run": True}, {"dry_run": False}]
    for order, _ in seen:
        assert isinstance(order, OrderRequest)
        assert (order.side.value, order.type.value, order.reduce_only) == ("BUY", "LIMIT", False)
        assert order.note == f"mcp:{p.id}"


@sync
async def test_18_one_value_on_the_screen_in_the_grant_and_in_the_audit(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx, qty="0.013", limit_price="30000.55")
    assert p.order_value == "390.00715"
    await confirm(ctx, p.id)
    (row,) = [r for r in ctx.rows_of(f"mcp-{p.id}") if not r["dry_run"]]
    assert row["risk"]["order_value"] == "390.00715"
    assert Decimal(p.order_value) == Decimal("0.013") * Decimal("30000.55")
    screen = "\n".join(ctx.shown)
    assert "390.00715 USDT" in screen
    assert "the most this order can pay" in screen
    usage = ctx.store.usage(p.grant_id)
    assert usage.notional == Decimal("390.00715")


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "ETHUSDT"},
        {"qty": "0.06"},
        {"tif": "GTD"},
        {"account": "fake:other"},
        {"client_order_id": "mcp-p000000000000"},
        {"reference_price": "1"},
        {"note": "free text"},
    ],
)
def test_19_a_body_outside_the_grant_is_invalid(tmp_path: Path, change: dict[str, Any]) -> None:
    async def run() -> None:
        ctx = Ctx(tmp_path)
        await ready(ctx)
        p = propose(ctx)
        body = {**json.loads(ctx.store.body(p.id)), **change}
        value = str(Decimal(body["qty"]) * Decimal(body["limit_price"]))
        rewrite_body(ctx, p.id, body, value)
        await assert_invalid_and_untouched(ctx, p.id)

    asyncio.run(run())


@sync
async def test_19b_a_stored_value_that_is_not_qty_times_limit_is_invalid(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    rewrite_body(ctx, p.id, json.loads(ctx.store.body(p.id)), "20")
    await assert_invalid_and_untouched(ctx, p.id)


@sync
async def test_a_cancel_body_is_checked_against_the_grant_and_its_target(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    c = propose_cancel(ctx, p.id)
    body = {**json.loads(ctx.store.body(c.id)), "target": "p000000000000"}
    rewrite_body(ctx, c.id, body, None)
    await refused("ACT_INVALID", confirm(ctx, c.id))
    assert state(ctx, c.id) == "PENDING"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


# -- the screen and the code -------------------------------------------------------------------


def test_every_character_outside_printable_ascii_is_shown_as_hex() -> None:
    assert act_send.escape("ok A-z~") == "ok A-z~"
    assert act_send.escape("\x1b[2J\n\r\t\x7f") == "\\x1b[2J\\x0a\\x0d\\x09\\x7f"
    assert act_send.escape("é\\") == "\\xc3\\xa9\\x5c"


@sync
async def test_the_screen_cannot_be_repainted_by_any_value(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    evil = "\x1b]0;owned\x07\x1b[2J\ninjected\r‮"
    ctx.venue.plan["constraints_error"] = VenueUnavailable(evil)

    def read_code(prompt: str) -> str:
        raise AssertionError("no code is read after a failed dry run")

    async with ctx.service() as svc:
        with pytest.raises(ConnectorError):
            await act_send.confirm(
                ctx.store, svc, p.id, read_code=read_code, show=ctx.shown.append,
                clock=ctx.clock, key_name=lambda key_id: evil,
            )  # fmt: skip
    ctx.venue.plan.clear()
    await confirm(ctx, p.id, key_name=evil)
    shown = "".join(ctx.shown)
    assert all(ch == "\n" or " " <= ch <= "~" for ch in shown), repr(shown)
    assert "\\x1b]0;owned\\x07" in shown
    assert state(ctx, p.id) == "SENT"


@sync
async def test_the_screen_holds_what_the_spec_lists(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    await confirm(ctx, p.id)
    screen = "\n".join(ctx.shown)
    for text in (
        p.id, "agent", KEY, "fake:main", "SANDBOX", p.grant_id, "SEND",
        "BUY LIMIT 0.01 BTCUSDT @ 30000 GTC", "GTC rests until cancelled",
        "300 USDT (the most this order can pay)", "max_order_value 900 USDT", "max_qty 0.05",
        "0 of 5 orders", "0 of 5000 USDT", "ok  halt", ctx.store.code(p.id),
    ):  # fmt: skip
        assert text in screen, text


@sync
async def test_the_code_never_leaves_the_terminal(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    await ready(ctx)
    p = propose(ctx)
    code = ctx.store.code(p.id)
    forms = (code, code.replace("-", ""), code.lower(), code.replace("-", "").lower())
    await refused("ACT_CODE_MISMATCH", confirm(ctx, p.id, typed=code[:-1]))
    done = await confirm(ctx, p.id)
    sinks = [
        json.dumps(done.to_dict()),
        done.text(),
        json.dumps([c.to_dict() for c in ctx.store.calls()]),
        json.dumps(done.proposal.to_dict()),
    ]
    for path in (tmp_path / "connectors").glob("*.jsonl"):
        sinks.append(path.read_text(encoding="utf-8"))
    for sink in sinks:
        for form in forms:
            assert form not in sink


# -- concurrency: processes and SIGKILL --------------------------------------------------------


def _confirm_process(
    home: str, proposal_id: str, plan: dict[str, Any], kill_at: str, start: Barrier | None,
    results: Queue[tuple[str, str]] | None,
) -> None:  # fmt: skip
    ctx = Ctx(Path(home), **plan)
    store = ctx.store
    if kill_at == "after_begin":
        real_begin = store.begin

        def begin(*args: Any, **kwargs: Any) -> Any:
            real_begin(*args, **kwargs)
            os.kill(os.getpid(), signal.SIGKILL)

        store.begin = begin  # type: ignore[method-assign]
    if kill_at == "before_finish":

        def finish(*args: Any, **kwargs: Any) -> Any:
            os.kill(os.getpid(), signal.SIGKILL)

        store.finish = finish  # type: ignore[method-assign]
    before = functools.partial(os.kill, os.getpid(), signal.SIGKILL)
    if start is not None:
        start.wait(PROCESS_TIMEOUT)
    try:
        hook = before if kill_at == "before_begin" else None
        done = asyncio.run(confirm(ctx, proposal_id, before_code=hook))
        outcome = done.proposal.state
    except ActRefused as error:
        outcome = error.code
    if results is not None:
        results.put((proposal_id, outcome))


def _submit_process(
    home: str, order_id: str, start: Barrier, results: Queue[tuple[str, str]]
) -> None:
    async def run() -> str:
        ctx = Ctx(Path(home))
        async with ctx.service() as svc:
            order = {**ORDER, "client_order_id": order_id, "side": "BUY", "type": "LIMIT"}
            try:
                await svc.submit(ACCOUNT, order, dry_run=False)
            except ConnectorError as error:
                return error.code
        return "sent"

    start.wait(PROCESS_TIMEOUT)
    results.put((order_id, asyncio.run(run())))


def run_together(*targets: tuple[Callable[..., None], tuple[Any, ...]]) -> list[tuple[str, str]]:
    context = multiprocessing.get_context("spawn")
    start = context.Barrier(len(targets))
    results: Queue[tuple[str, str]] = context.Queue()
    procs = [
        context.Process(target=target, args=(*args, start, results)) for target, args in targets
    ]
    for proc in procs:
        proc.start()
    found = sorted(results.get(timeout=PROCESS_TIMEOUT) for _ in procs)
    for proc in procs:
        proc.join(PROCESS_TIMEOUT)
        assert proc.exitcode == 0
    return found


def test_two_processes_confirming_one_proposal_send_it_once(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    asyncio.run(ready(ctx))
    p = propose(ctx)
    found = run_together(
        (_confirm_process, (str(tmp_path), p.id, {}, "")),
        (_confirm_process, (str(tmp_path), p.id, {}, "")),
    )
    assert sorted(outcome for _, outcome in found) == ["ACT_STATE", "SENT"]
    assert state(ctx, p.id) == "SENT"
    assert ctx.requests() == [f"submit mcp-{p.id}"]


def test_13_two_proposals_of_a_one_order_grant_in_two_processes(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    asyncio.run(ready(ctx, max_orders_per_day=1))
    first, second = propose(ctx), propose(ctx, "req-0002")
    found = run_together(
        (_confirm_process, (str(tmp_path), first.id, {}, "")),
        (_confirm_process, (str(tmp_path), second.id, {}, "")),
    )
    assert sorted(outcome for _, outcome in found) == ["ACT_LIMIT", "SENT"]
    assert len(ctx.requests()) == 1
    assert len(ctx.orders()) == 1


def test_14_an_account_cap_of_one_against_a_parallel_service_submit(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    asyncio.run(ready(ctx, caps={"max_orders_per_day": 1}, max_orders_per_day=1))
    p = propose(ctx)
    found = run_together(
        (_confirm_process, (str(tmp_path), p.id, {}, "")),
        (_submit_process, (str(tmp_path), "manual-1")),
    )
    outcomes = dict(found)
    assert len(ctx.orders()) == 1
    if outcomes[p.id] == "SENT":
        assert outcomes["manual-1"] == "ORDER_CONSTRAINT"
    else:
        assert (outcomes[p.id], outcomes["manual-1"]) == ("FAILED", "sent")
        assert state(ctx, p.id) == "FAILED"


@pytest.mark.parametrize(
    ("kill_at", "plan", "venue_orders", "after_restart"),
    [
        ("before_begin", {}, 0, "SENT"),
        ("after_begin", {}, 0, "ACT_STATE"),
        ("during_send", {"kill_before_submit": True}, 0, "ACT_STATE"),
        ("during_send", {"kill_after_submit": True}, 1, "ACT_STATE"),
        ("before_finish", {}, 1, "ACT_STATE"),
    ],
)
def test_a_confirm_killed_at_any_point_never_sends_twice(
    tmp_path: Path, kill_at: str, plan: dict[str, Any], venue_orders: int, after_restart: str
) -> None:
    ctx = Ctx(tmp_path)
    asyncio.run(ready(ctx))
    p = propose(ctx)
    context = multiprocessing.get_context("spawn")
    proc = context.Process(
        target=_confirm_process, args=(str(tmp_path), p.id, plan, kill_at, None, None)
    )
    proc.start()
    proc.join(PROCESS_TIMEOUT)
    assert proc.exitcode == -signal.SIGKILL
    assert len(ctx.orders()) == venue_orders
    sent_before = len([line for line in ctx.requests() if line.startswith("submit")])
    try:
        outcome = asyncio.run(confirm(ctx, p.id)).proposal.state
    except ActRefused as error:
        outcome = error.code
    assert outcome == after_restart
    ctx.clock.advance(seconds=121)
    if after_restart == "SENT":
        assert state(ctx, p.id) == "SENT"
        assert len(ctx.orders()) == 1
    else:
        with pytest.raises(ActRefused):
            asyncio.run(confirm(ctx, p.id))
        assert state(ctx, p.id) == "UNKNOWN"
        assert len(ctx.orders()) == venue_orders
        submits = [line for line in ctx.requests() if line.startswith("submit")]
        assert len(submits) == sent_before


# -- replay (swe:replay-test): a recorded sequence, duplicated and redelivered -----------------

EVENTS: list[dict[str, Any]] = [
    {"op": "propose", "ref": "o1", "qty": "0.01", "limit_price": "30000", "tif": "GTC"},
    {"op": "confirm", "ref": "o1"},
    {"op": "propose", "ref": "o2", "qty": "0.013", "limit_price": "30000.55", "tif": "IOC"},
    {"op": "propose", "ref": "o3", "qty": "0.02", "limit_price": "29999.99", "tif": "GTC"},
    {"op": "confirm", "ref": "o3"},
    {"op": "confirm", "ref": "o2"},
    {"op": "cancel", "ref": "c1", "target": "o1"},
    {"op": "confirm", "ref": "c1"},
    {"op": "propose", "ref": "o4", "qty": "0.000000000000000001", "limit_price": "1", "tif": "FOK"},
    {"op": "confirm", "ref": "o4"},
    {"op": "propose", "ref": "o5", "qty": "0.001", "limit_price": "15000", "tif": "GTC"},
    {"op": "confirm", "ref": "o5"},
]

GOLDEN: dict[str, Any] = {
    "states": {
        "o1": ["SENT", "300"],
        "o2": ["SENT", "390.00715"],
        "o3": ["SENT", "599.9998"],
        "c1": ["SENT", None],
        "o4": ["FAILED", "0.000000000000000001"],
        "o5": ["SENT", "15"],
    },
    "usage": {"orders": 4, "notional": "1305.00695", "pending": 0},
    "venue": {
        "o1": ["0.01", "30000", "CANCELED"],
        "o2": ["0.013", "30000.55", "NEW"],  # the fake rests an IOC limit
        "o3": ["0.02", "29999.99", "NEW"],
        "o5": ["0.001", "15000", "NEW"],
    },
    "venue_requests": 5,
    "audit_sent_value": "1305.00695",
}


def replay(home: Path, events: list[dict[str, Any]]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        ctx = Ctx(home)
        await ready(ctx, max_orders_per_day=4, max_notional_per_day="2000")
        ids: dict[str, str] = {}
        for event in events:
            ctx.clock.advance(seconds=6)
            ref = event["ref"]
            if event["op"] == "propose":
                fields = {k: event[k] for k in ("qty", "limit_price", "tif")}
                ids[ref] = propose(ctx, f"req-{ref}-0000", **fields).id
            elif event["op"] == "cancel":
                ids[ref] = propose_cancel(ctx, ids[event["target"]], f"req-{ref}-0000").id
            else:
                found = ctx.store.get(ids[ref])
                if found is not None and found.state == "PENDING":
                    await confirm(ctx, ids[ref])
                else:
                    await refused("ACT_STATE", confirm(ctx, ids[ref]))
        names = {value: key for key, value in ids.items()}
        orders = ctx.orders()
        venue = {}
        for order_id, item in orders.items():
            venue[names[order_id.removeprefix("mcp-")]] = [
                format(Decimal(item["qty"]).normalize(), "f"),
                format(Decimal(item["limit_price"]).normalize(), "f"),
                item["status"],
            ]
        states = {}
        for ref, proposal_id in ids.items():
            found = ctx.store.get(proposal_id)
            assert found is not None
            states[ref] = [found.state, found.order_value]
        grant = ctx.store.grants()[0]
        sent = [
            Decimal(row["risk"]["order_value"])
            for row in ctx.audit()
            if row["action"] == "submit" and row["sent"]
        ]
        return {
            "states": states,
            "usage": ctx.store.usage(grant.id).to_dict(),
            "venue": venue,
            "venue_requests": len(ctx.requests()),
            "audit_sent_value": format(sum(sent, Decimal("0")).normalize(), "f"),
        }

    return asyncio.run(run())


def test_12_replay_gives_the_golden_end_state(tmp_path: Path) -> None:
    assert replay(tmp_path / "one", EVENTS) == GOLDEN
    assert replay(tmp_path / "two", EVENTS) == GOLDEN


def test_12_replay_with_every_event_duplicated(tmp_path: Path) -> None:
    doubled = [event for event in EVENTS for _ in range(2)]
    assert replay(tmp_path, doubled) == GOLDEN


def test_12_replay_with_redelivery(tmp_path: Path) -> None:
    redelivered: list[dict[str, Any]] = []
    for index, event in enumerate(EVENTS):
        redelivered.append(event)
        redelivered.extend(EVENTS[max(0, index - 3) : index])
    assert replay(tmp_path, redelivered) == GOLDEN
