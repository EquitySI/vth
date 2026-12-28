"""Fill metrics of the drift report (DRIFT-04): ``services/drift_fills.py`` over the fill journal.

The journal is written by DRIFT-03's own ``FillJournal.record_locked`` and the audit by the
connector service's ``OrderAudit.write``, so every fixture has the shape the service stores. The
rule under test: a metric, a zero or ``read`` appears only where the fills were read; anything
else is ``null`` (or ``not_read``) with its reason.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from vector_trading.connectors import fill_journal as journal_module
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.fill_journal import FillJournal
from vector_trading.connectors.models import (
    Environment,
    Fill,
    FillsPage,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import AccountRef, ConnectorService, OrderAudit
from vector_trading.services import drift, drift_fills, paper
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden" / "drift_fills"
SCHEMA = ROOT / "vector_trading" / "cli" / "schemas" / "vt.live.drift.v1.json"
BAR = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
AT = BAR + timedelta(seconds=5)
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)


@dataclass(frozen=True)
class Profile:
    currency: str = "USDT"
    taker_fee_bps: float = 10.0
    maker_fee_bps: float = 2.0


@pytest.fixture(autouse=True)
def fresh_cache() -> Iterator[None]:
    journal_module._TAILS.clear()
    yield
    journal_module._TAILS.clear()


# -- fixtures written by the stores' own writers ---------------------------------------------------


def submit(
    home: Path,
    symbol: str = "BTCUSDT",
    side: Side = Side.BUY,
    qty: str = "1",
    *,
    account: str = "fake:main",
    bar: datetime = BAR,
    index: int = 1,
    at: datetime = AT,
    order_type: OrderType = OrderType.MARKET,
    sent: bool = True,
    duplicate: bool = False,
    client_order_id: str | None = None,
) -> str:
    """One real submit row; returns its ``client_order_id`` (a ``live run`` id by default)."""
    ref = AccountRef.parse(account)
    order_id = (
        client_order_id or f"{ref.connector}-{ref.account}-{int(bar.timestamp())}-{symbol}-{index}"
    )
    limit = Decimal("100") if order_type is OrderType.LIMIT else None
    OrderAudit(drift.audit_path(home, ref)).write(
        at=at,
        action="submit",
        account=ref.key,
        environment=Environment.SANDBOX,
        dry_run=False,
        client_order_id=order_id,
        request=OrderRequest(
            client_order_id=order_id,
            symbol=symbol,
            side=side,
            type=order_type,
            qty=Decimal(qty),
            limit_price=limit,
        ),
        risk={"ok": True, "price": "100", "price_source": "reference_price", "quote": None},
        sent=sent,
        result={"client_order_id": order_id, "status": "NEW", "duplicate": duplicate},
        error=None,
        latency_ms=30,
    )
    return order_id


def fill(
    fill_id: str,
    order_id: str,
    qty: str,
    price: str,
    *,
    fee: str = "0",
    fee_currency: str = "USDT",
    symbol: str = "BTCUSDT",
    side: Side = Side.BUY,
    at: datetime = AT + timedelta(seconds=1),
) -> Fill:
    return Fill(
        fill_id=fill_id,
        client_order_id=order_id,
        symbol=symbol,
        side=side,
        qty=Decimal(qty),
        price=Decimal(price),
        fee=Decimal(fee),
        fee_currency=fee_currency,
        at=at,
    )


def journal(home: Path, account: str = "fake:main") -> FillJournal:
    ref = AccountRef.parse(account)
    return FillJournal.for_account(home / "connectors", ref.connector, ref.account)


def record(j: FillJournal, cursor: str | None, page: FillsPage, read_at: datetime) -> None:
    assert j.lock.try_acquire()
    try:
        j.record_locked(cursor, page, read_at)
    finally:
        j.lock.release()


def read_to_end(
    home: Path, fills: list[Fill], through: datetime | None, *, account: str = "fake:main"
) -> FillJournal:
    """A chain link with ``fills`` from the stored cursor, then (with ``through``) the empty
    page that claims every fill up to ``through``."""
    j = journal(home, account)
    cursor = j.state().cursor
    if fills:
        after = f"{cursor or ''}+{len(fills)}"
        record(j, cursor, FillsPage(tuple(fills), after), (through or NOW) - timedelta(seconds=1))
        cursor = after
    if through is not None:
        record(j, cursor, FillsPage((), cursor), through)
    return j


def paper_state(home: Path, closes: dict[str, str], profile: str | None = "binance_spot") -> Path:
    path = home / "data" / "paper.sqlite3"
    with paper.connect(path) as conn:
        conn.executemany(
            "INSERT INTO bars VALUES (?,?,?,?,?,?,?)",
            [(BAR.strftime("%Y-%m-%dT%H:%M:%SZ"), s, c, c, c, c, 1.0) for s, c in closes.items()],
        )
        if profile is not None:
            conn.execute(
                "INSERT INTO sessions (id, started_at, profile) VALUES (?, ?, ?)",
                ("s1", "2026-11-20T00:00:00Z", profile),
            )
    return path


def report(home: Path, account: str = "fake:main", **kwargs: Any) -> dict[str, Any]:
    kwargs.setdefault("paper_db", home / "data" / "paper.sqlite3")
    kwargs.setdefault("settings", load_settings({"VT_HOME": str(home)}))
    return drift.drift_report(home, account, clock=lambda: NOW, **kwargs)


def order(data: dict[str, Any], order_id: str) -> dict[str, Any]:
    return next(row for row in data["orders"] if row["client_order_id"] == order_id)


def digest(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def facts(qty: str = "1", **kwargs: Any) -> drift_fills.OrderFacts:
    values: dict[str, Any] = {
        "client_order_id": "c1",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "order_type": "MARKET",
        "qty": Decimal(qty),
        "at": AT,
        "bar": BAR,
        "sent": True,
        "decision": Decimal("100"),
    }
    values.update(kwargs)
    return drift_fills.OrderFacts(**values)


def row(fill_id: str, order_id: str, qty: str, price: str, **kwargs: Any) -> dict[str, Any]:
    document = fill(fill_id, order_id, qty, price, **kwargs).to_dict()
    return {"v": 1, **document, "read_at": "2026-11-24T10:00:00.000Z"}


def claimed(rows: list[dict[str, Any]], through: datetime = AT + timedelta(hours=1)) -> Any:
    state = journal_module.FillState("c", through, None, None)
    return drift_fills.Snapshot(True, rows, 0, state)


def measure(
    orders: list[drift_fills.OrderFacts], snap: Any, profile: Any = Profile()
) -> drift_fills.FillReport:
    return drift_fills.measure_fills(orders, snap, profile, account="fake:main", profile_id="p")


# -- one test per definition, exact Decimal values -------------------------------------------------


def test_the_fill_price_over_partial_fills_is_the_exact_weighted_price() -> None:
    rows = [row("f1", "c1", "0.3", "100.10"), row("f2", "c1", "0.7", "100.25")]
    got = measure([facts()], claimed(rows)).orders["c1"]
    assert got["filled_qty"] == "1"
    assert got["fill_price"] == "100.205"  # (0.03003e3 + 70.175) / 1
    assert got["fill_state"] == "filled"
    assert got["shortfall_bps"] == 20.5  # (100.205 - 100) / 100 x 10000


def test_a_repeating_fill_price_is_rounded_half_even_to_12_places() -> None:
    rows = [row("f1", "c1", "1", "100"), row("f2", "c1", "1", "100"), row("f3", "c1", "1", "101")]
    got = measure([facts("3")], claimed(rows)).orders["c1"]
    assert got["fill_price"] == "100.333333333333"
    assert got["shortfall_bps"] == 33.3333


@pytest.mark.parametrize(("seconds", "state"), [(59, "not_read"), (60, "partial"), (61, "partial")])
def test_an_order_settles_60_s_after_its_audit_time(seconds: int, state: str) -> None:
    rows = [row("f1", "c1", "0.4", "100")]
    snap = claimed(rows, through=AT + timedelta(seconds=seconds))
    got = measure([facts()], snap).orders["c1"]
    assert got["fill_state"] == state
    if state == "not_read":
        assert got["filled_qty"] is None and got["shortfall_bps"] is None
        assert "less than 60 s after the order" in got["fill_unknown_reason"]
    else:
        assert got["filled_qty"] == "0.4"


def test_unfilled_needs_a_settled_claim_and_is_a_real_zero() -> None:
    assert (
        measure([facts()], claimed([], AT + timedelta(seconds=59))).orders["c1"]["fill_state"]
        == "not_read"
    )
    got = measure([facts()], claimed([], AT + timedelta(seconds=60))).orders["c1"]
    assert (got["fill_state"], got["filled_qty"], got["shortfall_bps"]) == ("unfilled", "0", None)
    assert got["fill_unknown_reason"] == "not filled"


def test_a_filled_order_needs_no_claim_but_a_partial_one_does() -> None:
    rows = [row("f1", "c1", "1", "100"), row("f2", "c2", "0.5", "100")]
    orders = [facts(), facts(client_order_id="c2")]
    got = measure(orders, drift_fills.Snapshot(True, rows)).orders
    assert got["c1"]["fill_state"] == "filled"
    assert got["c2"]["fill_state"] == "not_read"
    assert got["c2"]["fill_unknown_reason"] == "the fills were not read to the end"


@pytest.mark.parametrize(
    ("side", "price", "bps"),
    [("BUY", "101", 100.0), ("BUY", "99", -100.0), ("SELL", "99", 100.0), ("SELL", "101", -100.0)],
)
def test_the_shortfall_is_signed_as_a_cost(side: str, price: str, bps: float) -> None:
    rows = [row("f1", "c1", "1", price, side=Side(side))]
    got = measure([facts(side=side)], claimed(rows)).orders["c1"]
    assert got["shortfall_bps"] == bps


def test_no_decision_price_leaves_the_shortfall_and_the_summary_unknown() -> None:
    rows = [row("f1", "c1", "1", "101"), row("f2", "c2", "1", "101")]
    orders = [facts(), facts(client_order_id="c2", decision=None)]
    got = measure(orders, claimed(rows))
    assert got.orders["c2"]["shortfall_bps"] is None
    assert "no decision price" in got.orders["c2"]["fill_unknown_reason"]
    assert got.block["implementation_shortfall_bps"] is None
    assert got.block["reasons"]["implementation_shortfall_bps"].startswith(
        "shortfall unknown for 1 filled orders"
    )
    assert got.block["tracking_error_bps"] is None


def test_an_order_not_read_leaves_every_summary_value_unknown() -> None:
    """Leaving the order out would show a rate over the orders that happened to be read."""
    rows = [row("f1", "c1", "1", "100"), row("f2", "c2", "0.5", "100")]
    orders = [
        facts(),
        facts(client_order_id="c2", qty=Decimal(2)),
        facts(client_order_id="c3", at=AT + timedelta(minutes=59, seconds=30)),
    ]
    got = measure(orders, claimed(rows))
    block = got.block
    assert (block["orders_read"], block["orders_not_read"]) == (2, 1)
    assert block["state"] == "stale"
    for name in ("implementation_shortfall_bps", "fill_rate", "fee_delta", "tracking_error_bps"):
        assert block[name] is None
        assert block["reasons"][name].startswith("1 sent orders not read (fills read through")
    assert got.symbols["BTCUSDT"] == {"shortfall_bps": None, "fill_rate": None}
    assert got.orders["c2"]["filled_qty"] == "0.5"
    # Once c3 settles, the rate covers all three: (1 + 0.5 + 0) / (1 + 2 + 1).
    later = measure(orders, claimed(rows, AT + timedelta(hours=2))).block
    assert (later["fill_rate"], later["state"]) == (0.375, "read")


def test_the_fill_rate_rounds_half_even_to_4_places() -> None:
    rows = [row("f1", "c1", "1", "100")]
    block = measure([facts("3")], claimed(rows)).block
    assert block["fill_rate"] == 0.3333


def test_fees_in_the_quote_the_base_zero_in_a_third_and_bnb() -> None:
    rows = [
        row("f1", "c1", "1", "100", fee="0.1"),  # 10 bps in USDT
        row("f2", "c2", "1", "100", fee="0.001", fee_currency="BTC"),  # 0.1 USDT
        row("f3", "c3", "1", "100", fee="0", fee_currency="BNB"),
        row("f4", "c4", "1", "100", fee="0.0002", fee_currency="BNB"),
    ]
    orders = [facts(client_order_id=f"c{n}") for n in (1, 2, 3, 4)]
    got = measure(orders, claimed(rows))
    assert [got.orders[f"c{n}"]["fee_bps"] for n in (1, 2, 3)] == [10.0, 10.0, 0.0]
    assert [got.orders[f"c{n}"]["fee_delta_bps"] for n in (1, 2, 3)] == [0.0, 0.0, -10.0]
    assert got.orders["c4"]["fee_bps"] is None
    assert got.orders["c4"]["fill_unknown_reason"] == "fee paid in BNB"
    assert got.block["fee_delta"] is None
    assert "fee paid in BNB" in got.block["reasons"]["fee_delta"]


def test_a_base_asset_fee_matches_a_symbol_written_with_a_separator() -> None:
    rows = [row("f1", "c1", "2", "50", fee="0.004", fee_currency="ETH", symbol="ETH/USDT")]
    got = measure([facts("2", symbol="ETH/USDT")], claimed(rows)).orders["c1"]
    assert got["fee_bps"] == 20.0  # 0.004 x 50 / 100 x 10000


def test_market_takes_the_taker_fee_and_limit_the_maker_fee() -> None:
    rows = [row("f1", "c1", "1", "100", fee="0.05"), row("f2", "c2", "1", "100", fee="0.05")]
    orders = [facts(), facts(client_order_id="c2", order_type="LIMIT")]
    got = measure(orders, claimed(rows)).orders
    assert (got["c1"]["expected_fee_bps"], got["c1"]["fee_delta_bps"]) == (10.0, -5.0)
    assert (got["c2"]["expected_fee_bps"], got["c2"]["fee_delta_bps"]) == (2.0, 3.0)


def test_the_summary_fee_delta_is_weighted_by_the_fill_notional() -> None:
    rows = [row("f1", "c1", "1", "100", fee="0.2"), row("f2", "c2", "3", "100", fee="0.3")]
    orders = [facts(), facts("3", client_order_id="c2")]
    # c1: 20 - 10 = 10 bps on 100; c2: 10 - 10 = 0 bps on 300.
    assert measure(orders, claimed(rows)).block["fee_delta"] == 2.5


def test_a_negative_maker_rebate_is_kept_exactly() -> None:
    rows = [row("f1", "c1", "1", "100", fee="-0.01")]
    got = measure([facts(order_type="LIMIT")], claimed(rows)).orders["c1"]
    assert (got["fee_bps"], got["fee_delta_bps"]) == (-1.0, -3.0)


def test_tracking_error_is_null_at_one_bar_and_exact_at_three() -> None:
    one = measure([facts()], claimed([row("f1", "c1", "1", "101")])).block
    assert one["tracking_error_bps"] is None
    assert one["reasons"]["tracking_error_bps"] == "fewer than 2 decision bars with filled orders"
    orders, rows = [], []
    for n, price in enumerate(("101", "102", "106")):
        orders.append(facts(client_order_id=f"c{n}", bar=BAR + timedelta(hours=n)))
        rows.append(row(f"f{n}", f"c{n}", "1", price))
    three = measure(orders, claimed(rows, AT + timedelta(hours=9))).block
    # Bars at 100, 200 and 600 bps: mean 300, sample variance (40000 + 10000 + 90000) / 2.
    assert three["tracking_error_bps"] == float(round(Decimal(70000).sqrt(), 4))
    assert three["tracking_error_bps"] == 264.5751


def test_shortfall_is_weighted_by_filled_qty_times_decision() -> None:
    rows = [row("f1", "c1", "1", "101"), row("f2", "c2", "3", "100")]
    orders = [facts(), facts("3", client_order_id="c2")]
    assert measure(orders, claimed(rows)).block["implementation_shortfall_bps"] == 25.0


# -- fills that cannot be told apart ---------------------------------------------------------------


def test_fills_over_the_order_qty_are_not_read() -> None:
    rows = [row("f1", "c1", "0.6", "100"), row("f2", "c1", "0.6", "100")]
    got = measure([facts()], claimed(rows)).orders["c1"]
    assert got["fill_state"] == "not_read"
    assert got["fill_unknown_reason"] == "the fills (1.2) exceed the order quantity (1)"


def test_a_fill_of_another_symbol_or_side_is_not_read() -> None:
    for extra in ({"symbol": "ETHUSDT"}, {"side": Side.SELL}):
        got = measure([facts()], claimed([row("f1", "c1", "1", "100", **extra)])).orders["c1"]
        assert got["fill_state"] == "not_read"
        assert "another symbol or side" in got["fill_unknown_reason"]


def test_a_client_order_id_sent_twice_is_not_read(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    submit(tmp_path, client_order_id=order_id, at=AT + timedelta(seconds=1))
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW)
    got = order(report(tmp_path), order_id)
    assert got["fill_state"] == "not_read"
    assert "sent more than once" in got["fill_unknown_reason"]


def test_a_duplicate_answer_is_the_same_order(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    submit(tmp_path, client_order_id=order_id, duplicate=True, at=AT + timedelta(seconds=1))
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW)
    assert order(report(tmp_path), order_id)["fill_state"] == "filled"


def test_a_shared_fill_id_keeps_its_first_order() -> None:
    """The journal keeps the first line of a fill id (Spec 33 section 5.7)."""
    rows = [row("f1", "c1", "1", "100")]
    orders = [facts(), facts(client_order_id="c2")]
    got = measure(orders, claimed(rows)).orders
    assert got["c1"]["fill_state"] == "filled"
    assert got["c2"]["fill_state"] == "unfilled"


def test_the_same_id_on_another_account_is_another_journal(tmp_path: Path) -> None:
    mine = submit(tmp_path, client_order_id="shared-1")
    other = submit(tmp_path, client_order_id="shared-1", account="fake:other")
    read_to_end(tmp_path, [fill("f1", other, "1", "100")], NOW, account="fake:other")
    read_to_end(tmp_path, [], NOW)
    got = order(report(tmp_path), mine)
    assert (got["fill_state"], got["filled_qty"]) == ("unfilled", "0")


def test_fills_of_unknown_orders_are_counted_and_used_nowhere(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100"), fill("f2", "ghost", "5", "1")], NOW)
    data = report(tmp_path)
    assert data["fills"]["unmatched"] == 1
    assert data["fills"]["stored"] == 2
    assert data["fills"]["fill_rate"] == 1.0


# -- the claim, per connector and per window -------------------------------------------------------


def test_no_journal_keeps_the_v1_unknown_block(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    data = report(tmp_path)
    assert data["fills"] == {
        "state": "unknown",
        "reason": "unknown: fills not stored",
        "implementation_shortfall_bps": None,
        "fill_rate": None,
        "fee_delta": None,
        "tracking_error_bps": None,
    }
    got = order(data, order_id)
    assert got["fill_state"] is None and got["filled_qty"] is None
    assert got["fill_unknown_reason"] == "unknown: fills not stored"
    assert data["symbols"][0]["fill_rate"] is None


def test_a_journal_with_no_complete_read_is_stale_with_the_next_command(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    read_to_end(tmp_path, [fill("f1", order_id, "0.5", "100")], None)
    data = report(tmp_path)
    fills = data["fills"]
    assert (fills["state"], fills["reason"]) == ("stale", "the fills were not read to the end")
    assert fills["next"] == "vth connectors fills fake:main --since +1"
    assert fills["fill_rate"] is None and fills["read_through"] is None
    assert order(data, order_id)["fill_state"] == "not_read"


def test_a_settled_whole_read_on_fake_is_read(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    paper_state(tmp_path, {"BTCUSDT": "100"})
    read_to_end(tmp_path, [fill("f1", order_id, "1", "101")], AT + timedelta(minutes=2))
    fills = report(tmp_path)["fills"]
    assert (fills["state"], fills["reason"], fills["next"]) == ("read", None, None)
    assert fills["since"] is None
    assert fills["read_through"] == "2026-11-24T09:02:05Z"
    assert fills["implementation_shortfall_bps"] == 100.0
    assert fills["profile"] == "binance_spot"


def test_read_through_under_60_s_after_the_newest_order_is_stale(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    read_to_end(tmp_path, [fill("f1", order_id, "1", "101")], AT + timedelta(seconds=30))
    fills = report(tmp_path)["fills"]
    assert fills["state"] == "stale"
    assert "less than 60 s after the newest order" in fills["reason"]
    assert fills["implementation_shortfall_bps"] == 100.0  # the filled order was read whole


@pytest.mark.parametrize("connector", ["binance", "zzz"])
def test_binance_and_unknown_connectors_never_claim(tmp_path: Path, connector: str) -> None:
    account = f"{connector}:main"
    order_id = submit(tmp_path, account=account, client_order_id="c1")
    other = submit(tmp_path, account=account, client_order_id="c2", index=2)
    j = read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW, account=account)
    assert j.state().read_through is None  # DRIFT-03 makes no claim for them
    data = report(tmp_path, account=account)
    assert data["fills"]["state"] == "stale"
    assert data["fills"]["reason"] == f"{connector} fills are never claimed complete"
    assert data["fills"]["next"] is None
    assert order(data, order_id)["fill_state"] == "filled"
    assert order(data, other)["fill_state"] == "not_read"


def okx(home: Path, order_at: datetime, fills: list[Fill], first: datetime) -> dict[str, Any]:
    order_id = submit(home, account="okx:main", client_order_id="o1", at=order_at)
    j = journal(home, "okx:main")
    record(j, None, FillsPage(tuple(fills), "p1"), first)
    record(j, "p1", FillsPage((), "p1"), first + timedelta(seconds=1))
    # The claim starts at the reach of the read that made it: the empty page when fills came first.
    claimed_at = first + timedelta(seconds=1) if fills else first
    assert j.state().since == claimed_at - timedelta(days=80)
    return order(report(home, account="okx:main"), order_id)


def test_an_okx_order_before_since_is_not_read(tmp_path: Path) -> None:
    first = NOW - timedelta(hours=1)
    since = first - timedelta(days=80)
    got = okx(tmp_path, since - timedelta(seconds=1), [], first)
    assert got["fill_state"] == "not_read"
    assert "before the fill journal's since" in got["fill_unknown_reason"]


def test_an_okx_order_at_since_is_covered(tmp_path: Path) -> None:
    first = NOW - timedelta(hours=1)
    got = okx(tmp_path, first - timedelta(days=80), [], first)
    assert (got["fill_state"], got["filled_qty"]) == ("unfilled", "0")


def test_an_okx_fill_before_since_leaves_the_order_not_read(tmp_path: Path) -> None:
    first = NOW - timedelta(hours=1)
    since = first + timedelta(seconds=1) - timedelta(days=80)
    early = fill("f1", "o1", "0.5", "100", at=since - timedelta(seconds=1))
    got = okx(tmp_path, since, [early], first)
    assert got["fill_state"] == "not_read"
    assert "a fill of the order is before" in got["fill_unknown_reason"]


def test_an_order_after_read_through_is_not_read(tmp_path: Path) -> None:
    first = NOW - timedelta(hours=1)
    got = okx(tmp_path, first + timedelta(minutes=5), [], first)
    assert got["fill_state"] == "not_read"
    assert "less than 60 s" in got["fill_unknown_reason"]


def test_fills_after_read_through_still_count(tmp_path: Path) -> None:
    """A late fill read by a later, non-claiming read is presence: it is counted."""
    order_id = submit(tmp_path)
    read_to_end(tmp_path, [fill("f1", order_id, "0.4", "100")], AT + timedelta(minutes=2))
    j = journal(tmp_path)
    late = fill("f2", order_id, "0.2", "100", at=AT + timedelta(minutes=10))
    record(j, "elsewhere", FillsPage((late,), "x"), AT + timedelta(minutes=11))
    got = order(report(tmp_path), order_id)
    assert (got["fill_state"], got["filled_qty"]) == ("partial", "0.6")


def test_a_state_with_no_since_claims_nothing_outside_fake() -> None:
    state = journal_module.FillState("c", NOW, None, None)
    snap = drift_fills.Snapshot(True, [], 0, state)
    got = drift_fills.measure_fills([facts()], snap, Profile(), account="okx:main")
    assert got.orders["c1"]["fill_state"] == "not_read"
    assert got.block["reason"] == "the fill state has no since"


def test_a_dnse_claim_starts_at_the_venue_day(tmp_path: Path) -> None:
    day = datetime(2026, 11, 24, 17, 0, tzinfo=UTC)  # 00:00 on 25 November at UTC+7
    before = submit(
        tmp_path, account="dnse:main", client_order_id="d1", at=day - timedelta(hours=1)
    )
    after = submit(
        tmp_path, account="dnse:main", client_order_id="d2", at=day + timedelta(minutes=1)
    )
    j = journal(tmp_path, "dnse:main")
    record(j, None, FillsPage((), None), day + timedelta(hours=1))
    assert j.state().since == day
    data = report(tmp_path, account="dnse:main")
    assert order(data, before)["fill_state"] == "not_read"
    assert order(data, after)["fill_state"] == "unfilled"


def test_two_dnse_days_with_equal_fill_ids_are_both_filled(tmp_path: Path) -> None:
    """DNSE uses its order numbers again: 1001-100 is a fill of 24 and one of 25 November."""
    account = "dnse-sandbox:main"
    first = datetime(2026, 11, 24, 3, 0, tzinfo=UTC)
    for days, price in ((0, "25000"), (1, "27000")):
        at = first + timedelta(days=days)
        submit(tmp_path, "ACB", qty="100", account=account, client_order_id=f"d{days}", at=at)
        done = fill(
            "1001-100",
            f"d{days}",
            "100",
            price,
            symbol="ACB",
            fee_currency="VND",
            at=at + timedelta(seconds=5),
        )
        j = journal(tmp_path, account)
        record(j, None, FillsPage((done,), f"p{days}"), at + timedelta(minutes=2))
        record(j, f"p{days}", FillsPage((), f"p{days}"), at + timedelta(minutes=3))
    data = report(tmp_path, account=account)
    for order_id, price in (("d0", "25000"), ("d1", "27000")):
        row = order(data, order_id)
        assert (row["fill_state"], row["filled_qty"]) == ("filled", "100"), order_id
        assert row["fill_price"] == price
    assert data["fills"]["fill_rate"] == 1.0


# -- a damaged, cut or racing journal --------------------------------------------------------------


def test_an_edited_journal_voids_the_claim_and_every_stored_fill(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    j = read_to_end(tmp_path, [fill("f1", order_id, "0.5", "100")], NOW)
    j.path.write_bytes(j.path.read_bytes().replace(b'"0.5"', b'"1.0"'))
    data = report(tmp_path)
    assert data["fills"]["state"] == "stale"
    assert "Recovery in Spec 33 section 5.7" in data["fills"]["reason"]
    assert data["fills"]["next"] is None
    got = order(data, order_id)
    assert (got["fill_state"], got["filled_qty"], got["fill_price"]) == ("not_read", None, None)
    assert data["fills"]["fill_rate"] is None
    assert data["fills"]["implementation_shortfall_bps"] is None


def test_a_cut_journal_voids_the_claim(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    j = read_to_end(tmp_path, [fill("f1", order_id, "0.5", "100")], NOW)
    j.path.write_bytes(j.path.read_bytes()[:-10])
    data = report(tmp_path)
    assert data["fills"]["unreadable_lines"] == 1
    assert data["fills"]["stored"] == 0
    assert order(data, order_id)["fill_state"] == "not_read"
    assert data["fills"]["fill_rate"] is None


def test_an_unreadable_line_after_the_claim_is_counted_and_claims_nothing_new(
    tmp_path: Path,
) -> None:
    order_id = submit(tmp_path)
    j = read_to_end(tmp_path, [fill("f1", order_id, "0.5", "100")], NOW)
    with j.path.open("ab") as handle:
        handle.write(b'{"v":1,"fill_id":"f9"')
    data = report(tmp_path)
    assert data["fills"]["unreadable_lines"] == 1
    assert data["fills"]["state"] == "read"
    assert order(data, order_id)["fill_state"] == "partial"


def test_a_symlinked_journal_is_not_followed(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    j = read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW)
    real = tmp_path / "moved.jsonl"
    j.path.rename(real)
    j.path.symlink_to(real)
    data = report(tmp_path)
    assert data["fills"]["state"] == "stale"
    assert order(data, order_id)["fill_state"] == "not_read"


def test_a_state_that_moves_during_the_read_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An append and a claim between the state and the fills: the second try is consistent."""
    order_id = submit(tmp_path)
    j = read_to_end(tmp_path, [], AT - timedelta(seconds=1))
    real = FillJournal.read
    calls: list[int] = []

    def racing(self: FillJournal) -> tuple[list[dict[str, Any]], int]:
        got = real(self)
        if not calls:
            read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW)
        calls.append(1)
        return got

    monkeypatch.setattr(FillJournal, "read", racing)
    data = report(tmp_path)
    assert len(calls) == 2
    assert data["fills"]["state"] == "read"
    assert order(data, order_id)["fill_state"] == "filled"
    assert j.state().read_through == NOW


def test_a_state_that_keeps_moving_claims_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order_id = submit(tmp_path)
    read_to_end(tmp_path, [], AT + timedelta(minutes=2))
    real = FillJournal.read
    ticks = iter(range(1, 100))

    def racing(self: FillJournal) -> tuple[list[dict[str, Any]], int]:
        got = real(self)
        read_to_end(tmp_path, [], AT + timedelta(minutes=2 + next(ticks)))
        return got

    monkeypatch.setattr(FillJournal, "read", racing)
    data = report(tmp_path)
    assert data["fills"]["reason"] == "the fill journal changed while read"
    assert order(data, order_id)["fill_state"] == "not_read"


def test_reports_racing_real_appends_never_claim_unloaded_fills(tmp_path: Path) -> None:
    """A writer process appends a page and claims it while reports run: a report that calls an
    order unfilled must not have a claim that the writer's fill of that order was already in."""
    ids = [submit(tmp_path, index=n, client_order_id=f"r{n}") for n in range(40)]
    read_to_end(tmp_path, [], AT + timedelta(minutes=2))
    script = (
        "import sys\n"
        "from datetime import timedelta\n"
        f"sys.path.insert(0, {str(Path(__file__).parent)!r})\n"
        "import test_drift_fills as t\n"
        "from pathlib import Path\n"
        "home = Path(sys.argv[1])\n"
        "for n in range(40):\n"
        "    t.read_to_end(home, [t.fill(f'w{n}', f'r{n}', '1', '100')],\n"
        "                  t.AT + timedelta(minutes=3 + n))\n"
    )
    writer = subprocess.Popen([sys.executable, "-c", script, str(tmp_path)])
    try:
        seen = 0
        while writer.poll() is None or seen == 0:
            data = report(tmp_path, paper_db=None, settings=None)
            seen += 1
            through = data["fills"]["read_through"]
            for got in data["orders"]:
                if got["fill_state"] == "unfilled":
                    n = int(got["client_order_id"][1:])
                    # The writer claims fill w<n> at minute 3 + n: a claim that late would hold it.
                    assert through is None or through < (AT + timedelta(minutes=3 + n)).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
    finally:
        writer.wait(timeout=120)
    assert writer.returncode == 0
    final = report(tmp_path, paper_db=None, settings=None)
    assert {order(final, i)["fill_state"] for i in ids} == {"filled"}


def test_a_journal_over_the_limit_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order_id = submit(tmp_path)
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW)
    monkeypatch.setattr(drift_fills, "MAX_JOURNAL_BYTES", 10)

    def refuse(self: FillJournal) -> Any:
        raise AssertionError("an oversized journal was read")

    monkeypatch.setattr(FillJournal, "read", refuse)
    data = report(tmp_path)
    assert data["fills"]["reason"] == "the fill journal is over 10 bytes"
    assert order(data, order_id)["fill_state"] == "not_read"


def test_a_large_journal_reads_in_bounded_time(tmp_path: Path) -> None:
    orders = [submit(tmp_path, index=n, client_order_id=f"b{n}") for n in range(200)]
    many = [fill(f"x{n}", f"b{n % 200}", "0.001", "100") for n in range(20_000)]
    read_to_end(tmp_path, many, NOW)
    started = datetime.now(UTC)
    data = report(tmp_path, limit=500)
    assert (datetime.now(UTC) - started).total_seconds() < 60
    assert data["fills"]["stored"] == 20_000
    assert order(data, orders[0])["filled_qty"] == "0.1"


# -- the profile -----------------------------------------------------------------------------------


def test_no_paper_session_leaves_fee_delta_unknown(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    paper_state(tmp_path, {"BTCUSDT": "100"}, profile=None)
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100", fee="0.1")], NOW)
    data = report(tmp_path)
    assert data["fills"]["fee_delta"] is None
    assert "no paper session" in data["fills"]["reasons"]["fee_delta"]
    assert data["fills"]["profile"] is None
    assert order(data, order_id)["fee_bps"] is None


def test_the_newest_session_profile_gives_the_expected_fee(tmp_path: Path) -> None:
    order_id = submit(tmp_path)
    path = paper_state(tmp_path, {"BTCUSDT": "100"})
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO sessions (id, started_at, profile) VALUES ('s0', '2026-01-01', 'nope')"
        )
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100", fee="0.15")], NOW)
    data = report(tmp_path)
    assert data["fills"]["profile"] == "binance_spot"
    got = order(data, order_id)
    assert (got["fee_bps"], got["expected_fee_bps"], got["fee_delta_bps"]) == (15.0, 10.0, 5.0)


def test_a_profile_path_stored_in_a_session_is_not_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside" / "evil.yaml"
    outside.parent.mkdir()
    outside.write_text("market_id: evil\n")
    order_id = submit(tmp_path)
    paper_state(tmp_path, {"BTCUSDT": "100"}, profile=str(outside))
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100", fee="0.1")], NOW)
    seen: list[str] = []
    for name in ("open", "stat", "lstat"):
        real = getattr(os, name)

        def watch(path: Any, *args: Any, _real: Any = real, **kwargs: Any) -> Any:
            if "outside" in os.fspath(path) if isinstance(path, str | os.PathLike) else False:
                seen.append(os.fspath(path))
            return _real(path, *args, **kwargs)

        monkeypatch.setattr(os, name, watch)
    data = report(tmp_path)
    monkeypatch.undo()
    assert seen == []
    assert data["fills"]["profile"] is None
    assert "file path, which is not read" in data["fills"]["reasons"]["fee_delta"]


def test_an_unknown_profile_id_is_a_reason(tmp_path: Path) -> None:
    paper_state(tmp_path, {}, profile="nope")
    profile, profile_id, why = drift_fills.expected_profile(
        tmp_path / "data" / "paper.sqlite3", load_settings({"VT_HOME": str(tmp_path)})
    )
    assert (profile, profile_id) == (None, "nope")
    assert why == "profile 'nope' did not resolve (ConfigError)"


# -- read only, and the contract -------------------------------------------------------------------


def test_the_report_writes_nothing_and_takes_no_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order_id = submit(tmp_path)
    paper_state(tmp_path, {"BTCUSDT": "100"})
    read_to_end(tmp_path, [fill("f1", order_id, "1", "100")], NOW)
    before = digest(tmp_path)
    times = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}

    def refuse(*_: Any, **__: Any) -> Any:
        raise AssertionError("the report wrote or locked")

    monkeypatch.setattr(FillJournal, "record_locked", refuse)
    monkeypatch.setattr(FileLock, "try_acquire", refuse)
    monkeypatch.setattr(ConnectorService, "__init__", refuse)
    report(tmp_path)
    assert digest(tmp_path) == before
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == times


def _validate(document: dict[str, Any]) -> None:
    validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    errors = [e.message for e in validator.iter_errors(document)]
    assert errors == []


class Clock:
    def __init__(self) -> None:
        self.now = AT

    def __call__(self) -> datetime:
        return self.now


def test_the_command_and_the_route_report_fills_the_service_stored(tmp_path: Path) -> None:
    """Fills read through DRIFT-03's ``ConnectorService.fills`` on the fake venue, then the
    command and the HTTP route on that home: same data, valid against the schema."""
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from vector_trading.cli.main import app
    from vector_trading.server.app import create_app

    clock = Clock()
    creds = {"api_key": "public-key-5678", "api_secret": "secret-drift-04"}

    async def trade() -> None:
        async with ConnectorService(
            tmp_path, store=MemoryStore(), clock=clock, connectors={"fake": FakeConnector},
            monotonic=lambda: 0.0,
        ) as svc:  # fmt: skip
            svc.add_account(
                "fake:main", environment="sandbox", fields=creds, max_order_value="100000",
                caps_currency="USDT",
            )  # fmt: skip
            await svc.auth("fake:main")
            for n, symbol in enumerate(("BTCUSDT", "ETHUSDT"), start=1):
                await svc.submit(
                    "fake:main",
                    {"client_order_id": f"c{n}", "symbol": symbol, "side": "BUY",
                     "type": "MARKET", "qty": "0.01"},
                    dry_run=False,
                )  # fmt: skip
            clock.now = AT + timedelta(minutes=5)
            cursor = None
            for _ in range(5):
                page = await svc.fills("fake:main", cursor)
                if not page["fills"]:
                    break
                cursor = page["cursor"]

    asyncio.run(trade())
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    before = digest(tmp_path / "connectors")
    result = CliRunner().invoke(
        app, ["live", "drift", "fake:main", "--json", "--home", str(tmp_path)]
    )
    document = json.loads(result.stdout)
    assert document["ok"] is True, result.stdout
    _validate(document)
    data = document["data"]
    assert data["fills"]["state"] == "read"
    assert data["fills"]["stored"] == 2
    assert {row["fill_state"] for row in data["orders"]} == {"filled"}
    assert all(row["fill_price"] is not None for row in data["orders"])
    with TestClient(create_app(settings, scheduler=False)) as client:
        response = client.get("/api/v1/live/drift", params={"account": "fake:main"})
    assert response.status_code == 200, response.text
    served = response.json()
    assert {k: v for k, v in served.items() if k != "at"} == {
        k: v for k, v in data.items() if k != "at"
    }
    assert digest(tmp_path / "connectors") == before
    text = CliRunner().invoke(app, ["live", "drift", "fake:main", "--home", str(tmp_path)])
    assert "fill rate" in text.stdout and "100.00%" in text.stdout


# -- the recorded replay (money path) --------------------------------------------------------------


def _golden_home(home: Path, *, twice: bool = False, swap: bool = False) -> Path:
    connectors = home / "connectors"
    connectors.mkdir(parents=True, mode=0o700)
    audit = (GOLDEN / "audit.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
    if swap:
        bars = sorted({json.loads(line)["client_order_id"].split("-")[2] for line in audit})
        first = [line for line in audit if f"-{bars[0]}-" in line]
        second = [line for line in audit if f"-{bars[1]}-" in line]
        rest = [line for line in audit if line not in first and line not in second]
        audit = second + first + rest
    (connectors / "fake-main.orders.jsonl").write_text("".join(audit), encoding="utf-8")
    fills = (GOLDEN / "fills.jsonl").read_bytes()
    (connectors / "fake-main.fills.jsonl").write_bytes(fills + fills if twice else fills)
    state = (GOLDEN / "fills.state.json").read_bytes()
    (connectors / "fake-main.fills.state.json").write_bytes(state)
    path = home / "data" / "paper.sqlite3"
    with paper.connect(path) as conn:
        conn.executescript((GOLDEN / "paper.sql").read_text(encoding="utf-8"))
    return path


@pytest.mark.golden
@pytest.mark.parametrize("variant", ["once", "every line twice", "two bars swapped"])
def test_the_recorded_day_reports_the_golden_metrics(
    tmp_path: Path, variant: str, golden: Any
) -> None:
    paper_db = _golden_home(
        tmp_path, twice=variant == "every line twice", swap=variant == "two bars swapped"
    )
    data = report(tmp_path, paper_db=paper_db, limit=500)
    golden.check_json("drift_fills/report.golden.json", {k: data[k] for k in data if k != "at"})


def test_lines_doubled_inside_the_covered_bytes_void_the_claim(tmp_path: Path) -> None:
    paper_db = _golden_home(tmp_path)
    path = tmp_path / "connectors" / "fake-main.fills.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(line + line for line in lines))
    data = report(tmp_path, paper_db=paper_db, limit=500)
    assert data["fills"]["state"] == "stale"
    assert data["fills"]["stored"] == len(lines)
    assert "not_read" in {row["fill_state"] for row in data["orders"]}


# ------------------------------------------------------------------ the core sandbox connectors


def claimed_okx(home: Path, connector: str) -> dict[str, Any]:
    account = f"{connector}:main"
    first = NOW - timedelta(hours=1)
    order_id = submit(home, account=account, client_order_id="o1", at=first - timedelta(days=80))
    j = journal(home, account)
    record(j, None, FillsPage((), "p1"), first)
    record(j, "p1", FillsPage((), "p1"), first + timedelta(seconds=1))
    return order(report(home, account=account), order_id)


@pytest.mark.parametrize("connector", ["okx", "okx-sandbox"])
def test_an_old_and_a_new_okx_sandbox_account_claim_as_the_venue(
    tmp_path: Path, connector: str
) -> None:
    got = claimed_okx(tmp_path, connector)
    assert (got["fill_state"], got["filled_qty"]) == ("unfilled", "0")
    assert journal(tmp_path, f"{connector}:main").state().since == NOW - timedelta(hours=1, days=80)


@pytest.mark.parametrize("connector", ["binance-sandbox", "zzz-sandbox", "okx-sandbox-sandbox"])
def test_no_other_sandbox_name_claims(tmp_path: Path, connector: str) -> None:
    got = claimed_okx(tmp_path, connector)
    assert got["fill_state"] == "not_read"
    assert journal(tmp_path, f"{connector}:main").state().read_through is None
    data = report(tmp_path, account=f"{connector}:main")
    assert data["fills"]["reason"] == f"{connector} fills are never claimed complete"
    assert data["fills"]["next"] is None


def test_a_new_sandbox_account_is_offered_the_next_read(tmp_path: Path) -> None:
    submit(tmp_path, account="okx-sandbox:main", client_order_id="o1")
    record(
        journal(tmp_path, "okx-sandbox:main"), None, FillsPage((), "p1"), AT + timedelta(seconds=1)
    )
    data = report(tmp_path, account="okx-sandbox:main")
    assert data["fills"]["next"].startswith("vth connectors fills okx-sandbox:main")
