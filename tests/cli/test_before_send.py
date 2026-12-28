"""What ends before its line in the send journal is not sent, as a person at the terminal sees it
(Spec 33 section 5.6). Every command is a new process on one scratch home. The venue is the double of
``venue_double``: its orders and the requests it got are files, and nothing opens a socket.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.python.venue_double import CREDENTIALS, write_site

ACCOUNT = "binance-demo:main"
ORDER = {
    "client_order_id": "g-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "50000",
    "tif": "GTC",
}
REDUCE = {**ORDER, "client_order_id": "r-1", "reduce_only": True}
REASON = "reduce_only is not available here"
#: A process with this set ends itself as soon as the line of its order is in the journal.
DIES = "TEST_DIES_AFTER_THE_LINE"
KILLER = f"""

def dies(module):
    import signal

    reserve = module.SendJournal.reserve

    def reserve_and_die(self, *given):
        reserve(self, *given)
        os.kill(os.getpid(), signal.SIGKILL)

    module.SendJournal.reserve = reserve_and_die


if os.environ.get("{DIES}"):
    After.does["vector_trading.connectors.send_journal"] = dies
"""


class Terminal:
    """``vth`` on one home, each command in its own process, and what the venue got."""

    def __init__(self, home: Path, *, checks: bool = True) -> None:
        self.home, self.wire = home / "home", home / "wire"
        self.home.mkdir()
        site = home / "site"
        path = write_site(site, home / "book", self.wire, "binance-demo", checks=checks)
        with (site / "sitecustomize.py").open("a", encoding="utf-8") as file:
            file.write(KILLER)
        kept = {name: value for name, value in os.environ.items() if not name.startswith("VT_")}
        self.env = {**kept, "HOME": str(home), "VT_HOME": str(self.home), "PYTHONPATH": path}
        self.data(
            "add", "binance-demo", "--account", "main", "--fields-file", "-", given=CREDENTIALS
        )
        self.data(
            "enable", ACCOUNT, "--max-order-value", "100", "--caps-currency", "USDT",
            "--max-orders-per-day", "2",
        )  # fmt: skip
        self.data("auth", ACCOUNT)

    def run(self, *args: str, given: Any = None, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", "connectors", *args],
            env={**self.env, **env},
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

    def send(self, order: dict[str, Any], **env: str) -> subprocess.CompletedProcess[str]:
        return self.run("submit", ACCOUNT, "--order", "-", "--live", "--json", given=order, **env)

    def refused(self, order: dict[str, Any]) -> dict[str, Any]:
        done = self.send(order)
        assert done.returncode != 0, done.stdout
        error: dict[str, Any] = json.loads(done.stdout)["error"]
        return error

    def history(self) -> list[tuple[str, bool]]:
        """The orders that ``connectors orders`` shows, oldest first, and whether each was sent."""
        rows = [row for row in self.data("orders", ACCOUNT)["history"] if not row["dry_run"]]
        return [
            (row["client_order_id"], row["sent"]) for row in sorted(rows, key=lambda r: r["at"])
        ]

    @property
    def writes(self) -> list[str]:
        lines = self.wire.read_text().splitlines() if self.wire.exists() else []
        return [line.split()[0] for line in lines if not line.startswith("GET ")]


@pytest.fixture
def terminal(tmp_path: Path) -> Callable[..., Terminal]:
    return lambda **options: Terminal(tmp_path, **options)


def checks_of(result: dict[str, Any]) -> dict[str, tuple[bool, str]]:
    return {row["name"]: (row["ok"], row["detail"]) for row in result["risk"]["checks"]}


def test_a_refused_order_is_not_sent_and_the_next_one_is_the_first(
    terminal: Callable[..., Terminal],
) -> None:
    vth = terminal()
    plain = vth.run("submit", ACCOUNT, "--order", "-", given=REDUCE)
    assert plain.returncode == 0, plain.stderr
    words = [line.split() for line in plain.stdout.splitlines()]
    assert ["would_submit", "no"] in words, plain.stdout
    assert REASON in plain.stdout
    dry = vth.data("submit", ACCOUNT, "--order", "-", given=REDUCE)
    assert (dry["would_submit"], checks_of(dry)["venue_rules"]) == (False, (False, REASON))

    first, second = vth.refused(REDUCE), vth.refused(REDUCE)
    assert first == second
    assert (first["code"], REASON in first["message"]) == ("ORDER_CONSTRAINT", True)
    assert vth.history() == [("r-1", False), ("r-1", False)]
    assert vth.writes == []

    good = vth.send(ORDER)
    assert good.returncode == 0, good.stdout
    counted = checks_of(json.loads(good.stdout)["data"])["max_orders_per_day"]
    assert counted == (True, "1 of 2 orders today")
    assert vth.history()[-1] == ("g-1", True)
    assert vth.writes == ["POST"]


def test_a_dry_run_of_a_used_id_gives_the_answer_of_live(
    terminal: Callable[..., Terminal],
) -> None:
    vth = terminal()
    sent = json.loads(vth.send(ORDER).stdout)["data"]
    dry = vth.data("submit", ACCOUNT, "--order", "-", given=ORDER)
    assert (dry["would_submit"], dry["duplicate"]) == (False, True)
    assert checks_of(dry)["order_id"][0] is False
    assert dry["ack"] == {**sent["ack"], "duplicate": True}
    other = {**ORDER, "qty": "0.0011"}
    dry = vth.data("submit", ACCOUNT, "--order", "-", given=other)
    assert (dry["would_submit"], dry["ack"]) == (False, None)
    assert checks_of(dry)["order_id"][1].startswith("ORDER_DUPLICATE")
    assert vth.refused(other)["code"] == "ORDER_DUPLICATE"
    assert vth.writes == ["POST"]


def test_a_cancel_that_the_venue_would_refuse_is_not_sent(
    terminal: Callable[..., Terminal],
) -> None:
    vth = terminal()
    assert vth.send(ORDER).returncode == 0
    vth.data("cancel", ACCOUNT, "--client-order-id", "g-1")
    done = vth.run("cancel", ACCOUNT, "--client-order-id", "g-1", "--json")
    assert json.loads(done.stdout)["error"]["code"] == "ORDER_UNKNOWN"
    assert vth.history() == [("g-1", True), ("g-1", True), ("g-1", False)]
    assert vth.writes == ["POST", "DELETE"]


@pytest.mark.skipif(os.name != "posix", reason="the process ends by SIGKILL")
@pytest.mark.parametrize("checks", [True, False], ids=["with-checks", "without"])
def test_a_process_killed_after_the_line_leaves_an_unknown_order(
    terminal: Callable[..., Terminal], checks: bool
) -> None:
    vth = terminal(checks=checks)
    killed = vth.send(ORDER, **{DIES: "1"})
    assert killed.returncode == -signal.SIGKILL, killed.stdout + killed.stderr
    assert vth.writes == []
    unknown = vth.data("orders", ACCOUNT)["unknown"]
    assert [row["client_order_id"] for row in unknown] == ["g-1"]
    for _ in range(2):
        assert vth.refused(ORDER)["code"] == "ORDER_UNKNOWN"
    dry = vth.data("submit", ACCOUNT, "--order", "-", given=ORDER)
    assert dry["would_submit"] is False
    assert checks_of(dry)["order_id"][1].startswith("ORDER_UNKNOWN")
    assert vth.writes == []
    good = vth.send({**ORDER, "client_order_id": "g-2"})  # and the caps count it
    counted = checks_of(json.loads(good.stdout)["data"])["max_orders_per_day"]
    assert counted == (True, "2 of 2 orders today")
    assert vth.writes == ["POST"]
