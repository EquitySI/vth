"""An order whose answer never came, as a person at the terminal sees it (Spec 33 section 5.7).

Every command is a new process on one scratch home. The venue is the double of ``venue_double``: its
orders, the requests it got and the time of day are files, and nothing opens a socket.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.python.venue_double import ANSWER, CLOCK_FILE, CREDENTIALS, START, Exchange, write_site
from vector_trading.connectors.service import AccountRef
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_journal import Journal
from vector_trading.services.live_session_base import Files

ORDERS = {
    "binance-demo": {
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "0.001",
        "limit_price": "60000",
        "tif": "GTC",
    },
    "dnse-sandbox": {
        "symbol": "ACB",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "100",
        "limit_price": "25000",
        "tif": "DAY",
    },
}


class Terminal:
    """``vth`` on one home with one account of ``connector``, whose venue fills an order that it has when
    somebody reads its lists."""

    def __init__(self, folder: Path, connector: str) -> None:
        self.home, self.book, self.wire = folder / "home", folder / "book", folder / "wire"
        self.home.mkdir()
        self.connector, self.key = connector, f"{connector}:main"
        self.coded = connector.startswith("dnse")
        self.time = folder / "time"
        self.now = START
        self.at(0)
        path = write_site(folder / "site", self.book, self.wire, connector, fills=True)
        kept = {name: value for name, value in os.environ.items() if not name.startswith("VT_")}
        self.env = {
            **kept,
            "HOME": str(folder),
            "VT_HOME": str(self.home),
            "PYTHONPATH": path,
            CLOCK_FILE: str(self.time),
        }
        self.data(
            "connectors", "add", connector, "--account", "main", "--fields-file", "-",
            given=CREDENTIALS,
        )  # fmt: skip
        self.data(
            "connectors", "enable", self.key, "--max-order-value", "10000000",
            "--caps-currency", "VND" if self.coded else "USDT", "--max-orders-per-day", "5",
        )  # fmt: skip
        self.run("connectors", "auth", self.key)
        if self.coded:
            self.data("connectors", "auth", self.key, "--fields-file", "-", given=ANSWER)
        self.wire.write_text("")

    def at(self, seconds: float) -> None:
        """The time of day: so long after the start."""
        self.time.write_text((START + timedelta(seconds=seconds)).isoformat())

    def run(self, *args: str, given: Any = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", *args],
            env=self.env,
            input=None if given is None else json.dumps(given),
            stdin=subprocess.DEVNULL if given is None else None,
            capture_output=True,
            text=True,
            timeout=100,
            check=False,
        )

    def data(self, *args: str, given: Any = None) -> dict[str, Any]:
        done = self.run(*args, "--json", given=given)
        assert done.returncode == 0, done.stdout + done.stderr
        found: dict[str, Any] = json.loads(done.stdout)["data"]
        return found

    def send(self, order_id: str) -> dict[str, Any]:
        """The error of a real submit that did not end well."""
        order = {"client_order_id": order_id, **ORDERS[self.connector]}
        done = self.run(
            "connectors", "submit", self.key, "--order", "-", "--live", "--json", given=order
        )
        assert done.returncode != 0, done.stdout
        error: dict[str, Any] = json.loads(done.stdout)["error"]
        return error

    def fault(self, answer: str, method: str, path: str) -> None:
        """What the venue answers to the next such request."""
        venue = Exchange(coded=self.coded)
        if self.book.exists():
            venue.load(self.book)
        venue.inject(answer, method, path)
        venue.save(self.book)

    def orders(self, *args: str) -> dict[str, Any]:
        return self.data("connectors", "orders", self.key, *args)

    def fills(self) -> list[str]:
        page = self.data("connectors", "fills", self.key)
        return [fill["client_order_id"] for fill in page["fills"]]

    def requests(self) -> list[tuple[str, str]]:
        """The method and the path of each request since the last call, without the sign-in with a
        key, which each new process does."""
        lines = [line.split() for line in self.wire.read_text().splitlines()]
        self.wire.write_text("")
        return [(method, path) for method, _, path in lines if path != "/account"]


@pytest.fixture
def terminal(tmp_path: Path) -> Callable[[str], Terminal]:
    return lambda connector: Terminal(tmp_path, connector)


@pytest.mark.parametrize("connector", ORDERS)
def test_an_order_without_an_answer_is_unknown_then_found_and_never_sent_again(
    terminal: Callable[[str], Terminal], connector: str
) -> None:
    vth = terminal(connector)
    vth.fault("lost", "POST", "/order")
    assert vth.send("d-1")["code"] == "ORDER_UNKNOWN"
    assert [r for r in vth.requests() if r[0] != "GET"] == [("POST", "/order")]

    def the_order(found: dict[str, Any]) -> tuple[str, str | None, str | None]:
        (row,) = found["unknown"]
        assert row["client_order_id"] == "d-1"
        return row["state"], row["venue_order_id"], row["settled_at"]

    # At once, and one second too early: it is unknown, and nobody asks the venue for it.
    for moment in (1, 89):
        vth.at(moment)
        found = vth.orders()
        assert the_order(found) == ("result unknown", None, None)
        (note,) = found["notes"]
        assert "asks the venue for it, by reading only, from 90 seconds" in note
        assert "does not send it again" in note
        assert vth.requests() == [("GET", "/orders")]
    assert "result unknown" in vth.run("connectors", "orders", vth.key).stdout
    vth.requests()

    # A venue that keeps no client id shows the fill under its own number until then.
    name = "desk-1001" if vth.coded else "d-1"
    assert vth.fills() == [name]
    vth.requests()

    vth.at(90)
    found = vth.orders()
    assert the_order(found) == ("at_venue", "1001", "2026-03-24T03:01:30Z")
    assert found["notes"] == []
    asked = vth.requests()
    assert asked == [("GET", "/orders"), ("GET", "/orders" if vth.coded else "/order")]
    assert vth.fills() == ["d-1"]
    vth.requests()

    vth.at(200)
    assert the_order(vth.orders()) == ("at_venue", "1001", "2026-03-24T03:01:30Z")
    assert vth.requests() == [("GET", "/orders")]  # a settled order is not asked for again
    refused = vth.send("d-1")
    assert (refused["code"], "never sent again" in refused["message"]) == ("ORDER_UNKNOWN", True)
    assert all(method == "GET" for method, _ in vth.requests())
    assert len(json.loads(vth.book.read_text())["orders"]) == 1

    # ``live status`` reads the line of an account that never had a session.
    status = vth.data("live", "status", vth.key)
    assert (status["state"], status["session"], status["needs_restart"]) == ("none", None, False)
    assert vth.requests() == []


def test_an_order_that_the_venue_does_not_have_stays_unknown(
    terminal: Callable[[str], Terminal],
) -> None:
    vth = terminal("binance-demo")
    vth.fault("timeout", "POST", "/order")  # it never arrives
    assert vth.send("d-1")["code"] == "ORDER_UNKNOWN"
    vth.requests()
    for moment in (90, 100, 86_400):
        vth.at(moment)
        (row,) = vth.orders()["unknown"]
        assert (row["state"], row["settled_at"]) == ("result unknown", None)
        assert vth.requests() == [("GET", "/orders"), ("GET", "/order")]
    vth.at(86_401)
    assert vth.orders()["unknown"][0]["state"] == "result unknown"
    assert vth.requests() == [("GET", "/orders")]
    assert vth.send("d-1")["code"] == "ORDER_UNKNOWN"
    assert all(method == "GET" for method, _ in vth.requests())


def test_a_session_that_holds_the_lock_keeps_its_journal(
    terminal: Callable[[str], Terminal],
) -> None:
    vth = terminal("dnse-sandbox")
    vth.fault("lost", "POST", "/order")
    vth.send("d-1")
    vth.at(90)
    ref = AccountRef.parse(vth.key)
    journal, lock = Journal(vth.home, ref), FileLock(Files(vth.home, ref).lock)
    assert lock.try_acquire()
    try:
        (row,) = vth.orders()["unknown"]
    finally:
        lock.release()
    assert (row["state"], row["venue_order_id"], row["settled_at"]) == ("at_venue", "1001", None)
    assert journal.read() == []
    assert not vth.orders("--open")["unknown"]  # it asks for no order
    assert journal.read() == []
    (row,) = vth.orders()["unknown"]
    assert (row["state"], row["venue_order_id"]) == ("at_venue", "1001")
    (line,) = journal.read()
    assert (line["client_order_id"], line["result"]) == ("d-1", "at_venue")
    assert datetime.fromisoformat(line["at"]) == START + timedelta(seconds=90)


def test_an_order_of_a_live_run_is_not_asked_for(terminal: Callable[[str], Terminal]) -> None:
    """Its id is like one of a session, which settles its own. The note says what a person can do."""
    vth = terminal("binance-demo")
    order_id = "binance-demo-main-1774324800-BTCUSDT-1"
    vth.fault("lost", "POST", "/order")
    vth.send(order_id)
    vth.requests()
    vth.at(90)
    found = vth.orders()
    assert [(row["client_order_id"], row["state"]) for row in found["unknown"]] == [
        (order_id, "result unknown")
    ]
    assert vth.requests() == [("GET", "/orders")]
    note = found["notes"][-1]
    assert "look at the venue's own order list" in note
    assert "vth will not send it again" in note
