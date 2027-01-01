"""``vth exec run --execution-profile`` as it is typed (Spec 44 section 12), on the fake connector.

The venue of these tests fills a LIMIT order that crosses when it arrives. The clock is a fake one
that only the run moves, but for the one test of 15 seconds.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from exec_algos import EvenSteps, installed

from vector_trading.cli.commands import exec as exec_cmd
from vector_trading.connectors.fake import FakeConnector
from vector_trading.services.execution import FakeClock
from vector_trading.services.execution.profiles import store
from vector_trading.services.settings import load_settings

NOW = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CREDENTIALS = json.dumps({"api_key": "key-exec-0123456789", "api_secret": "MARKER-exec-s3cr3t"})
#: Two slices of half the order, then the last order, in 15 seconds.
TRY = """\
schema: vt.exec.profile.v1
id: try
version: 1.0.0
title: Try
summary: Two slices that cross in ten seconds, and the rest at the end.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 10s
  pace: 5s
  latest_end: {after: 15s, before_close: none}
  pauses: none
  at_end: last-order
  last_order_before: 5s
price: {first: cross, rest_for: none, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.5, value: none}, volume_share: none}
data: {max_quote_age: 2s}
"""
Pbt = Any


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch, home: Path) -> FakeClock:
    """One fake clock for the service, the run and the journal; no sleep."""
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    fake = FakeClock(NOW)
    monkeypatch.setattr(exec_cmd, "_clock", fake)
    monkeypatch.setattr(exec_cmd, "_sleep_until", fake.sleep_until)
    return fake


@pytest.fixture(autouse=True)
def _even_steps() -> Iterator[None]:
    """One algorithm of contract revision 2 is installed."""
    with installed(EvenSteps()):
        yield


@pytest.fixture(autouse=True)
def _crossing_orders_fill(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake venue fills a LIMIT order that crosses its touch when it arrives."""
    submit = FakeConnector.submit

    async def crossing(venue: FakeConnector, order: Any) -> Any:
        quote = await venue.quote(order.symbol)
        ack = await submit(venue, order)
        buys = order.side.value == "BUY"
        price = order.limit_price
        if price is not None and (price >= quote.ask if buys else price <= quote.bid):
            venue.transport.fill_one([order.client_order_id])
        return ack

    monkeypatch.setattr(FakeConnector, "submit", crossing)


def add_account(pbt: Pbt, *, cap: str = "1000000") -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    flags = ("--max-order-value", cap, "--caps-currency", "USDT", "--json")
    enabled = pbt("connectors", "enable", "fake:main", *flags)
    assert enabled.code == 0, enabled.stdout + enabled.stderr


def save(home: Path, text: str = TRY) -> store.Stored:
    """The profile as ``vth exec profiles save`` stores it."""
    settings = load_settings({"VT_HOME": str(home)})
    return store.publish(settings, store.LOCAL, text.encode(), source={"kind": "file"})[0]


def run(pbt: Pbt, *extra: str, qty: str = "0.1", mode: str = "--json") -> Any:
    return pbt(
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", qty, mode, *extra,
    )  # fmt: skip


def data_of(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    return json.loads(out.stdout)["data"]


def venue_orders(home: Path) -> list[dict[str, Any]]:
    path = home / "connectors" / "fake-main.fake.json"
    return list(json.loads(path.read_text(encoding="utf-8"))["orders"].values())


def test_a_live_run_ends_with_its_profile_in_the_report(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    stored = save(home)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    assert (data["state"], data["filled_qty"], data["unfilled_qty"]) == ("DONE", "0.100", "0")
    told = data["execution_profile"]
    assert (told["id"], told["version"], told["sha256"], told["from"]) == (
        "local/try", "1.0.0", stored.sha256, "order",
    )  # fmt: skip
    assert {row["kind"] for row in told["rules"]} == {"hard", "aim"} and len(told["rules"]) == 14
    orders = venue_orders(home)
    assert [(Decimal(row["qty"]), row["status"]) for row in orders] == [
        (Decimal("0.05"), "FILLED"), (Decimal("0.05"), "FILLED"),
    ]  # fmt: skip
