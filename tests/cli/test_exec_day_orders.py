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
from vector_trading.services import ohlcv
from vector_trading.services.settings import load_settings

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
        if (self.start + timedelta(minutes=15)).date() != self.start.date():
            self.start += timedelta(minutes=15)  # one day in the whole window, for the volumes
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

    def run(
        self,
        algo: str,
        *extra: str,
        symbol: str = "HPG",
        side: str = "buy",
        qty: str = "200",
        live: bool,
    ) -> subprocess.CompletedProcess[str]:
        """``vth exec run`` over two slices of five minutes."""
        end = self.start + timedelta(minutes=2 * MINUTES)
        window = f"{self.start:%Y-%m-%dT%H:%M:%SZ}/{end:%Y-%m-%dT%H:%M:%SZ}"
        return self.vth(
            "exec", "run", "--account", KEY, "--symbol", symbol, "--side", side, "--qty", qty,
            "--algo", algo, "--window", window, "--interval", f"{MINUTES}m", *extra,
            "--live" if live else "--dry-run", "--json",
        )  # fmt: skip

    def store_volume(self, days: int) -> None:
        """Minute bars of the symbol around the window's time of day, ``days`` days back: a quarter of
        the volume in the first slice and the rest in the second one."""
        rows: dict[str, list[Any]] = {name: [] for name in ("datetime", "symbol", *ohlcv.BARS)}
        for day in range(days, 0, -1):
            for minute in range(1, 2 * MINUTES + 1):
                rows["datetime"].append(
                    self.start - timedelta(days=day) + timedelta(minutes=minute)
                )
                rows["symbol"].append("HPG")
                for name in ("open", "high", "low", "close"):
                    rows[name].append(25_000.0)
                rows["volume"].append(100.0 if minute <= MINUTES else 300.0)
        settings = load_settings({"VT_HOME": str(self.home)}).ensure()
        ohlcv.ingest_columns(settings, rows, source="test", market="spot", interval="1m")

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


def day_order(qty: str, side: str = "BUY") -> tuple[str, ...]:
    return (side, "LIMIT", "DAY", qty, "25000")


def report_of(done: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """The report of a run, which an expired one has in its error."""
    answer = json.loads(done.stdout)
    data = answer.get("data") or answer["error"]["details"]
    assert data["schema"] == "vt.exec.run.v1", answer
    return dict(data)


def test_twap_sends_two_day_orders(desk: Desk) -> None:
    """200 at 25,000 over two slices, live: two LIMIT DAY orders of 100, both filled."""
    desk.then("100", "100")
    done = desk.run("twap", "--limit-price", "25000", live=True)
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)["data"]
    assert (report["state"], report["filled_qty"]) == ("DONE", "200")
    assert [sent(order) for order in desk.orders] == [("BUY", "LIMIT", "DAY", "100", "25000")] * 2


# -- the table of the page ``vth exec`` ---------------------------------------------------------------

LIMIT = ("--limit-price", "25000")
UNIFORM = ("--fallback", "twap")
ONE, TWO = ("200",), ("100", "100")
WITH_A_PRICE = [
    pytest.param("limit", (), ONE, "limit", id="limit"),
    pytest.param("market", (), ONE, "limit", id="market"),
    pytest.param("twap", (), TWO, "twap", id="twap"),
    pytest.param("vwap", UNIFORM, TWO, "vwap", id="vwap with the fallback"),
]


@pytest.mark.parametrize(("algo", "extra", "sizes", "runs"), WITH_A_PRICE)
def test_with_a_limit_price_it_sends_limit_day_orders(
    desk: Desk, algo: str, extra: tuple[str, ...], sizes: tuple[str, ...], runs: str
) -> None:
    """Dry, then live with nothing filled: each order is cancelled before the next one, and the last one
    at the end of the window."""
    dry = desk.run(algo, *LIMIT, *extra, "--parent-id", "dry", side="sell", live=False)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    plan = report_of(dry)
    assert (plan["state"], plan["algo"]) == ("PLANNED", runs)
    shown = [(row["qty"], row["price"], row["plan_status"]) for row in plan["slices"]]
    assert shown == [(qty, "25000", "would_submit") for qty in sizes]
    assert not desk.book.exists() or desk.orders == []

    live = desk.run(algo, *LIMIT, *extra, "--parent-id", "live", side="sell", live=True)
    report = report_of(live)
    assert (report["state"], report["algo"], report["filled_qty"]) == ("EXPIRED", runs, "0")
    assert [sent(order) for order in desk.orders] == [day_order(qty, "SELL") for qty in sizes]
    assert [line.split()[0] for line in desk.writes] == ["POST", "DELETE"] * len(sizes)
    for done in (dry, live):
        assert "day orders are used" in done.stderr
        assert "cancelled before the next slice" in done.stderr
        assert ("'market' with a price runs as 'limit'" in done.stderr) == (algo == "market")


@pytest.mark.parametrize("live", [False, True], ids=["dry", "live"])
@pytest.mark.parametrize("algo", ["limit", "market", "twap", "vwap"])
def test_without_a_limit_price_it_ends_before_the_plan(desk: Desk, algo: str, live: bool) -> None:
    done = desk.run(algo, *(UNIFORM if algo == "vwap" else ()), live=live)
    error = json.loads(done.stdout)["error"]
    assert (done.returncode, error["code"]) == (1, "EXEC_PARAM"), error
    assert error["details"]["field"] == "limit_price"
    if algo != "limit":
        assert error["message"] == "this venue takes LIMIT orders only: give --limit-price"
    assert desk.writes == []
    assert not list(desk.home.rglob("*.exec.jsonl"))


@pytest.mark.parametrize("live", [False, True], ids=["dry", "live"])
@pytest.mark.parametrize("price", [LIMIT, ()], ids=["limit price", "no price"])
def test_best_bid_ask_has_no_quote(desk: Desk, price: tuple[str, ...], live: bool) -> None:
    report = report_of(desk.run("best-bid-ask", *price, live=live))
    assert report["errors"][0]["code"] == "EXEC_NO_QUOTE"
    assert desk.writes == []


@pytest.mark.parametrize(("days", "sizes"), [(2, ()), (3, ("100", "300"))])
def test_vwap_needs_three_sessions_of_volume_in_the_store(
    desk: Desk, days: int, sizes: tuple[str, ...]
) -> None:
    """The first slice had a quarter of the volume: 100 of 400."""
    desk.store_volume(days)
    done = desk.run("vwap", *LIMIT, qty="400", live=True)
    if not sizes:
        assert json.loads(done.stdout)["error"]["code"] == "EXEC_NO_PROFILE"
        assert desk.writes == []
        return
    assert [sent(order) for order in desk.orders] == [day_order(qty) for qty in sizes]
    assert [line.split()[0] for line in desk.writes] == ["POST", "DELETE"] * 2


# -- between two slices ---------------------------------------------------------------------------------


def test_what_is_left_of_a_slice_is_cancelled_and_never_added_to_the_next(desk: Desk) -> None:
    """40 of the first 100 are filled: the cancel, then 100 again, and never 160."""
    desk.then("40", "100")
    report = report_of(desk.run("twap", *LIMIT, live=True))
    assert [sent(order) for order in desk.orders] == [day_order("100")] * 2
    assert [line.split()[0] for line in desk.writes] == ["POST", "DELETE", "POST"]
    assert (report["state"], report["filled_qty"], report["unfilled_qty"]) == (
        "EXPIRED",
        "140",
        "60",
    )


@pytest.mark.parametrize("filled", ["", "40", "100"], ids=["open", "in part", "filled"])
def test_a_run_that_is_killed_after_a_slice_goes_on_with_the_next_one(
    desk: Desk, filled: str
) -> None:
    """Each child is sent once, over both runs, and the first one is cancelled before the second."""
    desk.then("dies")
    killed = desk.run("twap", *LIMIT, "--parent-id", "p1", live=True)
    assert killed.returncode == -signal.SIGKILL
    assert [sent(order) for order in desk.orders] == [day_order("100")]
    if filled:
        fill_newest(desk.book, filled)
    desk.then("", "100")  # the second slice is filled before the window ends
    report = report_of(desk.run("twap", *LIMIT, "--parent-id", "p1", live=True))
    assert [sent(order) for order in desk.orders] == [day_order("100")] * 2
    cancel = [] if filled == "100" else ["DELETE"]
    assert [line.split()[0] for line in desk.writes] == ["POST", *cancel, "POST"]
    assert int(report["filled_qty"]) == 100 + int(filled or 0)
    assert [row["plan_status"] for row in report["slices"]] == ["duplicate", "sent"]


# -- the words ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("live", [False, True], ids=["dry", "live"])
def test_an_unknown_symbol_is_a_wrong_parameter(desk: Desk, live: bool) -> None:
    done = desk.run("twap", *LIMIT, symbol="NOPE", live=live)
    error = json.loads(done.stdout)["error"]
    assert (done.returncode, error["code"]) == (1, "EXEC_PARAM")
    assert error["details"] == {"field": "symbol", "value": "NOPE"}
    assert desk.writes == []


def test_the_help_tells_how_many_sessions_vwap_needs(desk: Desk) -> None:
    shown = " ".join(desk.vth("exec", "run", "--help").stdout.replace("│", " ").split())
    assert "3 to 20; 1 and 2 only with --fallback twap" in shown
