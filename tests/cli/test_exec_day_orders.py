"""``vth exec run`` on a venue that takes LIMIT day orders only and has no list of its instruments and no
market data (Spec 35 sections 5, 8 and 9), as a person runs it: each command in a process of its own.

The venue is the double ``BareVenue`` under the id ``dnse-sandbox``: its book is a file between the
processes and nothing opens a socket. The clock of the commands is a file too, so no test waits. The
command sleeps at the moments when an order may fill at the venue or the process may die: ``Desk.then``
says what happens at each of these sleeps.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.python.venue_double import ANSWER, API_SECRET, CREDENTIALS, Exchange, write_site

ROOT = Path(__file__).resolve().parents[2]
KEY = "dnse-sandbox:main"
MINUTES = 5  # between two slices
DESK = "EXEC_DAY_ORDERS_DESK"


# -- the program of the tests -----------------------------------------------------------------------


class DeskClock:
    """The clock of all processes of a desk, and what happens while one of them sleeps."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def __call__(self) -> datetime:
        return datetime.fromisoformat((self.folder / "clock").read_text("utf-8"))

    def set(self, now: datetime) -> None:
        (self.folder / "clock").write_text(now.isoformat(), "utf-8")

    async def sleep_until(self, at: datetime) -> None:
        plan = self.folder / "then.json"
        happens: list[str] = json.loads(plan.read_text("utf-8")) if plan.exists() else []
        if happens:
            plan.write_text(json.dumps(happens[1:]), "utf-8")
            if happens[0] == "dies":
                os.kill(os.getpid(), signal.SIGKILL)
            if happens[0]:
                fill_newest(self.folder / "book.json", happens[0])
        self.set(max(self(), at))


def fill_newest(book: Path, qty: str) -> None:
    """Fill ``qty`` of the order that the venue got last."""
    venue = Exchange(lambda: datetime.now(UTC), bare=True)
    venue.load(book)
    venue.fill(max(venue.orders, key=int), qty)
    venue.save(book)


def program() -> None:
    """``vth`` with the clock of the desk and the three slicing algorithms installed."""
    from exec_algos import KINDS, installed, stand_in

    from vector_trading.cli.commands import exec as exec_cmd
    from vector_trading.cli.main import main

    clock = DeskClock(Path(os.environ[DESK]))
    exec_cmd._clock, exec_cmd._sleep_until = clock, clock.sleep_until
    with installed(*map(stand_in, KINDS)):
        main()


# -- the desk ---------------------------------------------------------------------------------------


class Desk:
    """A scratch home with a signed-in account at the venue."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.home = folder, folder / "home"
        self.home.mkdir()
        self.book, self.wire = folder / "book.json", folder / "wire"
        self.paths = write_site(folder / "site", self.book, self.wire, "dnse-sandbox", bare=True)
        add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
        self.ok(*add, "--fields-file", "-", input=json.dumps(CREDENTIALS))
        assert self.vth("connectors", "auth", KEY, "--json").returncode == 6  # it asks for the code
        self.ok("connectors", "auth", KEY, "--fields-file", "-", input=json.dumps(ANSWER))
        cap = ("--max-order-value", "10000000", "--caps-currency", "VND")
        self.ok("connectors", "enable", KEY, *cap)
        # A whole second after the sign-in, whose session is good from then on.
        self.start = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=1)
        DeskClock(folder).set(self.start)

    def vth(self, *args: str, input: str = "") -> subprocess.CompletedProcess[str]:
        """One command in a process of its own."""
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        environ |= {
            "HOME": str(self.home),
            "PYTHONPATH": os.pathsep.join([self.paths, str(ROOT / "tests")]),
            DESK: str(self.folder),
        }
        code = "from tests.cli.test_exec_day_orders import program; program()"
        done = subprocess.run(
            [sys.executable, "-c", code, *args, "--home", str(self.home)],
            capture_output=True,
            text=True,
            env=environ,
            input=input,
            timeout=300,
        )
        assert API_SECRET not in done.stdout + done.stderr
        assert "Traceback" not in done.stderr, done.stderr
        return done

    def ok(self, *args: str, input: str = "") -> Any:
        done = self.vth(*args, "--json", input=input)
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(done.stdout)["data"]

    def then(self, *happens: str) -> None:
        """What happens at each sleep of the next commands: the newest order fills this much, the
        process ``dies``, or nothing (``""``)."""
        (self.folder / "then.json").write_text(json.dumps(happens), "utf-8")

    def run(self, algo: str, *extra: str, side: str = "buy", qty: str = "200", live: bool) -> Any:
        """``vth exec run`` over two slices of five minutes."""
        end = self.start + timedelta(minutes=2 * MINUTES)
        window = f"{self.start:%Y-%m-%dT%H:%M:%SZ}/{end:%Y-%m-%dT%H:%M:%SZ}"
        return self.vth(
            "exec", "run", "--account", KEY, "--symbol", "HPG", "--side", side, "--qty", qty,
            "--algo", algo, "--window", window, "--interval", f"{MINUTES}m", *extra,
            "--live" if live else "--dry-run", "--json",
        )  # fmt: skip

    @property
    def orders(self) -> list[dict[str, Any]]:
        """The orders at the venue, the first one first."""
        return list(json.loads(self.book.read_text("utf-8"))["orders"].values())

    @property
    def writes(self) -> list[str]:
        """The sends and the cancels that reached the venue, in turn."""
        lines = [line.split() for line in self.wire.read_text("utf-8").splitlines()]
        return [
            f"{verb} {path}"
            for verb, _, path in lines
            if path.startswith("/order") and verb != "GET"
        ]


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def sent(order: dict[str, Any]) -> tuple[str, ...]:
    return tuple(str(order[name]) for name in ("side", "type", "tif", "qty", "limit_price"))


def test_twap_sends_two_day_orders(desk: Desk) -> None:
    """200 at 25,000 over two slices, live: two LIMIT DAY orders of 100, both filled."""
    desk.then("100", "100")
    done = desk.run("twap", "--limit-price", "25000", live=True)
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)["data"]
    assert (report["state"], report["filled_qty"]) == ("DONE", "200")
    assert [sent(order) for order in desk.orders] == [("BUY", "LIMIT", "DAY", "100", "25000")] * 2
