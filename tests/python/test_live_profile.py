"""A live session works the orders of its bars by an execution profile (FINAL-7615, EXP-R13).

The venue is the stand-in of ``venue_double``. The session, its dataset and its clock are those of
``tests/cli/test_live_session.py``, with bars of one minute on a clock that moves second by second.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from exec_algos import EvenSteps, installed

from tests.cli.test_live_session import ALPHA, KEY, MINUTE, T0, Minutes, _clean, at  # noqa: F401
from tests.python import venue_double
from vector_trading.services import alpha_sources, live_orders
from vector_trading.services import data as data_service
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.errors import ExecutionProfileBar
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.profiles import store
from vector_trading.services.profiles import get_profile
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies import evidence

#: Window 10m, pace 1m, the latest end 14m after the decision, a price that rests: BUY 10 goes out
#: as ten orders of 1, one in each minute.
TEN = """\
schema: vt.exec.profile.v1
id: ten
version: 1.0.0
title: Ten slices
summary: A tenth of the order each minute, resting at the bid.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 10m
  pace: 1m
  latest_end: {after: 14m, before_close: none}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {first: passive, rest_for: 1m, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.1, value: none}, volume_share: none}
data: {max_quote_age: 5s}
"""


@pytest.fixture(autouse=True)
def _even_steps() -> Iterator[None]:
    """The algorithm of the profiles of these tests is installed."""
    with installed(EvenSteps()):
        yield


def follow(world: Minutes, text: str, name: str) -> None:
    """The account of the world follows the profile ``text``, as a person picks it."""
    store.publish(world.settings, store.LOCAL, text.encode(), source={"kind": "file"})
    profile_choice.pick(world.settings, KEY, f"local/{name}", world.clock())


#: How long an order rests before the venue of these tests fills it.
WAIT = timedelta(seconds=20)


class Desk(Minutes):
    """Bars of one minute that the dataset holds a second before their close, so a bar is decided at
    its close. The account is worth 3,000,000 at a price of 60,000, so a weight of 0.2 is 10 of a
    coin. An open order fills 20 s after it is sent while ``fills``, and what ``live status`` says
    30 s and 58 s into a minute is kept. ``steps`` holds what a test does at a second."""

    late = timedelta(seconds=-1)
    coins: tuple[str, ...] = ("BTCUSDT",)
    step = MINUTE

    def __init__(self, root: Path) -> None:
        self.wanted = {coin: Decimal(10) for coin in self.coins}
        self.volumes: dict[tuple[datetime, str], float] = {}
        super().__init__(root)
        self.mock.listed = [venue_double.coin(coin) for coin in self.coins]
        self.mock.cash = Decimal("3000000")
        self.mock.settles = True
        self.fills = True
        self.steps: dict[datetime, Callable[[], None]] = {}
        self.said: dict[datetime, dict[str, Any]] = {}

    def _write_bars(self) -> None:
        """The volume of a bar is ``2 * wanted`` of its coin at the time the bar is first written."""
        rows = []
        for bar in self.bars:
            for coin in self.coins:
                volume = self.volumes.setdefault((bar, coin), float(2 * self.wanted[coin]))
                rows.append((bar, coin, 6e4, 6e4, 6e4, 6e4, volume))
        names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        frame = pl.DataFrame(rows, schema=names, orient="row")
        frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
        data_service.write_parquet_atomic(frame, self.settings.data_dir / "feed.parquet")

    def write(self, moment: datetime) -> None:
        known = len(self.bars)
        while (bar := self.bars[-1] + self.step) <= min(moment, self.closes):
            self.bars.append(bar)
        if len(self.bars) > known:
            self._write_bars()

    def second(self) -> None:
        super().second()
        now = self.clock()
        for due in sorted(due for due in self.steps if due <= now):
            self.steps.pop(due)()
        for row in list(self.mock.orders.values()) if self.fills else []:
            if row["status"] == "NEW" and now - datetime.fromisoformat(row["created"]) >= WAIT:
                self.mock.fill(row["id"])
        if now.second in (30, 58):
            self.said[now] = self.status()

    def sent(self) -> list[tuple[int, str, str, Decimal]]:
        """The minute of the bar, coin, side and quantity of every order, in the order sent."""
        rows = self.mock.orders.values()
        return [
            (minute, row["symbol"].removesuffix("USDT"), row["side"], Decimal(row["qty"]))
            for minute, row in zip(self.minutes(), rows, strict=True)
        ]

    def runs(self) -> list[str]:
        """The names of the runs that were begun."""
        rows = ExecJournal(journal_path(self.home, "binance-demo", "main")).read()
        return [row["parent_id"] for row in rows if row["row"] == "profile_plan"]

    def shown(self, moment: str, seconds: int = 58) -> list[tuple[Any, ...]]:
        """Of each run that ``live status`` showed ``seconds`` into the minute of ``moment``: its
        coin, side, quantity, filled quantity, latest end and why it waits."""
        found = self.said[at(moment) + timedelta(seconds=seconds)]["runs"]
        return [
            (one["symbol"].removesuffix("USDT"), one["side"], Decimal(one["qty"]),
             Decimal(one["filled_qty"]), one["latest_end"], one["waits"])
            for one in found
        ]  # fmt: skip


#: The weight of a coin is a hundredth of the volume of its bar, so a test says what a bar wants.
#: Its name is its own: a process keeps the first alpha of a name.
BY_VOLUME = '''"""A hundredth of the volume of the bar."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="by_volume", description="A hundredth of the volume", lookback=1)
def by_volume(df: DataFrame, weight: float = 0.1) -> Series:
    return df["volume"] / 100
'''


class Weighted(Desk):
    """:class:`Desk` whose alpha wants ``wanted`` of each coin, as its bar says."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        (self.home / "alphas" / "by_volume.py").write_text(BY_VOLUME)
        self.paper(100, alpha="by_volume")

    def options(self, **changes: Any) -> Any:
        return super().options(**{"alpha": "by_volume", **changes})

    def want(self, coin: str, qty: str | Decimal) -> Callable[[], None]:
        """The bars that are written after this want ``qty`` of ``coin``."""
        return lambda: self.wanted.update({coin: Decimal(qty)})


class Three(Weighted):
    coins = ("BTCUSDT", "ETHUSDT", "SOLUSDT")

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        # The account holds 15 BTC, 5 more than it should, and no other coin.
        self.mock.held = {"BTCUSDT": Decimal(15)}
        self.mock.cash = Decimal("2100000")


def minutes_later(moment: str, seconds: int = 45) -> datetime:
    return at(moment) + timedelta(seconds=seconds)


#: Two halves in a run of two minutes.
TWO = (
    TEN.replace("id: ten", "id: two")
    .replace("window: 10m", "window: 2m")
    .replace("after: 14m", "after: 2m")
    .replace("share_of_order: 0.1", "share_of_order: 0.5")
)
#: Hours of UTC that a daily bar of a market that never closes, 00:00, is before.
LATER = """  hours:
    timezone: UTC
    days: [mon, tue, wed, thu, fri, sat, sun]
    sessions: ["00:30-01:00"]
"""
#: Hours that are over when that bar closes: 00:00 UTC is 19:00 in New York.
OVER = """  hours:
    timezone: America/New_York
    days: [mon, tue, wed, thu, fri, sat, sun]
    sessions: ["09:30-16:00"]
"""


def in_hours(hours: str, name: str) -> str:
    return TEN.replace("id: ten", f"id: {name}").replace("  hours: always\n", hours)


class Daily(Desk):
    """Bars of one day."""

    step = timedelta(days=1)

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.bars = [T0 - self.step * n for n in (3, 2, 1)]
        self.volumes = {}
        self._write_bars()


def test_exp_r13_ten_bars_of_one_minute_are_one_run_that_ends_at_00_14(tmp_path: Path) -> None:
    """The example of point 5 of the issue: BUY 10 is decided at 00:00 and each bar until 00:09
    still wants the rest of it. One run works it, by the clock it started with."""
    world = Desk(tmp_path / "home")
    follow(world, TEN, "ten")

    ended = world.play("00:10", poll=1.0)

    assert (ended["state"], ended["stop"]["code"]) == ("stopped", "LIVE_SESSION_STOPPED")
    bars = [int((T0 + MINUTE * n).timestamp()) for n in range(10)]
    ids = list(world.service(lambda: True).send_journal(KEY).read())
    assert ids == [f"binance-demo-main-{bar}-BTCUSDT-1-{n:04d}" for n, bar in enumerate(bars)]
    orders = list(world.mock.orders.values())
    assert [(one["side"], one["type"], Decimal(one["qty"])) for one in orders] == [
        ("BUY", "LIMIT", Decimal(1))
    ] * 10
    assert sum(Decimal(one["filled"]) for one in orders) == 10
    assert world.mock.held == {"BTCUSDT": Decimal(10)}
    # One run, named by the id its first order has today, shown with its latest end while it works.
    rows = ExecJournal(journal_path(world.home, "binance-demo", "main")).read()
    runs = [row["parent_id"] for row in rows if row["row"] == "profile_plan"]
    assert runs == [f"binance-demo-main-{bars[0]}-BTCUSDT-1"]
    shown = world.said[at("00:05") + timedelta(seconds=30)]["runs"]
    assert [(one["symbol"], one["side"], one["latest_end"]) for one in shown] == [
        ("BTCUSDT", "BUY", "2026-01-01T00:14:00Z")
    ]


def test_exp_r13_an_order_that_grows_shrinks_turns_and_ends_is_worked_by_the_pace(
    tmp_path: Path,
) -> None:
    """``EXP-R13``: the same side goes on by the same clock with what is still wanted, the other
    side starts a new run, and no order for the coin ends it."""
    world = Weighted(tmp_path / "home")
    follow(world, TEN, "ten")
    world.steps = {
        minutes_later("00:01"): world.want("BTCUSDT", "12"),
        minutes_later("00:03"): world.want("BTCUSDT", "6"),
        minutes_later("00:05"): world.want("BTCUSDT", "3"),
        # What the account holds then: nothing more is wanted.
        minutes_later("00:07"): lambda: world.want("BTCUSDT", world.mock.held["BTCUSDT"])(),
    }

    world.play("00:11", poll=1.0)

    assert world.sent() == [
        (0, "BTC", "BUY", Decimal("1")),
        (1, "BTC", "BUY", Decimal("1")),
        (2, "BTC", "BUY", Decimal("1.2")),  # a tenth of 12
        (3, "BTC", "BUY", Decimal("1.2")),
        # At 6 wanted, 4.4 bought: nothing is due until slice 8, and the order turns first.
        (6, "BTC", "SELL", Decimal("0.14")),
        (7, "BTC", "SELL", Decimal("0.14")),
    ]
    assert world.mock.held == {"BTCUSDT": Decimal("4.12")}
    assert [name.split("-")[3] for name in world.runs()] == [
        str(int((T0 + MINUTE * n).timestamp())) for n in (0, 6)
    ]
    # Each run keeps the latest end it started with, whatever the bars after it want.
    assert world.shown("00:01") == [("BTC", "BUY", 10, 2, "2026-01-01T00:14:00Z", None)]
    assert world.shown("00:04") == [("BTC", "BUY", 6, Decimal("4.4"), "2026-01-01T00:14:00Z", None)]
    assert world.shown("00:06") == [
        ("BTC", "SELL", Decimal("1.4"), Decimal("0.14"), "2026-01-01T00:20:00Z", None)
    ]
    assert world.shown("00:08") == []


def test_exp_r13_a_bar_is_not_decided_while_the_answer_to_a_cancel_is_open(tmp_path: Path) -> None:
    """The venue takes the cancel and does it only later: no order goes out meanwhile, the one
    cancel is not repeated, and the bar after it is decided from what is filled."""
    world = Desk(tmp_path / "home")
    follow(world, TEN, "ten")
    world.fills = False
    first = lambda: next(iter(world.mock.orders.values()))  # noqa: E731
    world.mock.inject(lambda request: httpx.Response(200, json=first()), "DELETE", "/order")

    def done() -> None:
        first()["status"], world.fills = "CANCELED", True

    world.steps = {minutes_later("00:01", 30): done}

    world.play("00:04", poll=1.0)

    assert [(call.method, call.path) for call in world.mock.writes] == [
        ("POST", "/order"), ("DELETE", "/order"), ("POST", "/order"), ("POST", "/order")
    ]  # fmt: skip
    assert world.sent() == [(minute, "BTC", "BUY", Decimal(1)) for minute in (0, 2, 3)]
    decided = {
        event[1]["bar"]["at"]: (event[1]["bar"]["state"], event[1]["bar"]["reason"])
        for event in world.events
        if event[1]["bar"] is not None and event[1]["bar"]["state"] != "deciding"
    }
    assert decided["2026-01-01T00:01:00Z"] == ("skipped", live_orders.STILL_OPEN)
    assert [decided[f"2026-01-01T00:0{n}:00Z"][0] for n in (0, 2, 3)] == ["done"] * 3
    assert len(world.runs()) == 1  # the same run, by the clock it started with
    assert world.shown("00:02")[0][4] == "2026-01-01T00:14:00Z"


def test_exp_r13_a_run_whose_feed_stops_sends_nothing_for_a_bar_more_than_two_bars_old(
    tmp_path: Path,
) -> None:
    """The run goes on by its clock while the newest decided bar is young enough, and then holds."""
    world = Desk(tmp_path / "home")
    follow(world, TEN, "ten")
    world.closes = at("00:02")  # no bar closes after it

    ended = world.play("00:16", poll=1.0)

    # The orders of 00:03 and 00:04 are named by the bar of 00:02; at 00:05 it is too old.
    assert world.sent() == [(minute, "BTC", "BUY", Decimal(1)) for minute in (0, 1, 2, 2, 2)]
    assert world.shown("00:05") == [("BTC", "BUY", 10, 5, "2026-01-01T00:14:00Z", "next_bar")]
    assert world.shown("00:15") == [] and ended["runs"] == []
    assert ended["state"] == "stopped"


def filled_at(world: Desk, side: str) -> list[tuple[str, str]]:
    """When each order of ``side`` was created and last changed, in the order sent."""
    rows = world.mock.orders.values()
    return [(row["created"], row["updated"]) for row in rows if row["side"] == side]


def test_exp_r13_one_sale_works_first_and_two_purchases_of_the_same_bar_wait_for_it(
    tmp_path: Path,
) -> None:
    """``EXP-R13``: no purchase goes out while the sale that makes room for it works. Its start,
    its slices and its latest end count from the moment it may begin."""
    world = Three(tmp_path / "home")
    follow(world, TEN, "ten")

    world.play("00:22", poll=1.0)

    sales = [one for one in world.sent() if one[2] == "SELL"]
    assert sales == [(minute, "BTC", "SELL", Decimal("0.5")) for minute in range(10)]
    assert world.mock.held == {"BTCUSDT": 10, "ETHUSDT": 10, "SOLUSDT": 10}
    last_sale = max(updated for _, updated in filled_at(world, "SELL"))
    assert min(created for created, _ in filled_at(world, "BUY")) >= last_sale
    assert [(c, side, latest, waits) for c, side, _, _, latest, waits in world.shown("00:03")] == [
        ("BTC", "SELL", "2026-01-01T00:14:00Z", None),
        ("ETH", "BUY", None, "smaller_first"),
        ("SOL", "BUY", None, "smaller_first"),
    ]
    later = world.said[at("00:11") + timedelta(seconds=58)]["runs"]
    for one in later:  # wanted at 00:00, and it may begin when the last sale is filled
        latest = datetime.fromisoformat(one["latest_end"])
        assert one["waited_seconds"] == int((latest - timedelta(minutes=14) - T0).total_seconds())
        assert last_sale <= (latest - timedelta(minutes=14)).isoformat()
    assert [one["symbol"] for one in later] == ["ETHUSDT", "SOLUSDT"]


def test_exp_r13_a_purchase_that_waits_is_given_its_new_quantity_or_dropped(tmp_path: Path) -> None:
    world = Three(tmp_path / "home")
    follow(world, TEN, "ten")
    world.steps = {
        minutes_later("00:01"): world.want("ETHUSDT", "8"),
        minutes_later("00:02"): world.want("SOLUSDT", "0"),
    }

    world.play("00:22", poll=1.0)

    assert [one[:2] for one in world.shown("00:02")] == [("BTC", "SELL"), ("ETH", "BUY"),
                                                         ("SOL", "BUY")]  # fmt: skip
    assert world.shown("00:02")[1][2] == 8
    assert [one[:2] for one in world.shown("00:03")] == [("BTC", "SELL"), ("ETH", "BUY")]
    assert world.mock.held == {"BTCUSDT": 10, "ETHUSDT": 8}
    assert {(c, side) for _, c, side, _ in world.sent() if c != "BTC"} == {("ETH", "BUY")}


def test_a_rule_that_refuses_one_of_three_orders_leaves_the_other_two(tmp_path: Path) -> None:
    """The step of SOL is 5, so a tenth of 10 cannot be sent: that order is a rejected row of the
    bar, not a failed bar."""
    world = Three(tmp_path / "home")
    world.mock.held, world.mock.cash = {}, Decimal("3000000")
    world.mock.listed[2]["step"] = "5"
    follow(world, TEN, "ten")

    ended = world.play("00:02", poll=1.0)

    assert [one[:3] for one in world.sent()] == [(0, "BTC", "BUY"), (0, "ETH", "BUY"),
                                                 (1, "BTC", "BUY"), (1, "ETH", "BUY")]  # fmt: skip
    assert ended["counts"]["failed"] == 0 and ended["counts"]["errors"] == 0
    said = [shown["bar"] for name, shown in world.events if name == "bar"]
    assert [bar["reason"] for bar in said if bar["state"] == "done" and bar["reason"]] == [
        "rejected: SOLUSDT EXEC_RULE_SLICE"
    ] * 2


def test_the_next_bar_sees_a_rest_and_decides_from_the_real_position(tmp_path: Path) -> None:
    world = Desk(tmp_path / "home")
    follow(world, TEN, "ten")
    world.fills = False
    world.steps = {
        minutes_later("00:00", 20): lambda: world.mock.fill("1001", "0.4"),
        minutes_later("00:00", 50): lambda: setattr(world, "fills", True),
    }

    world.play("00:02", poll=1.0)

    first, second = list(world.mock.orders.values())
    assert (first["status"], Decimal(first["filled"])) == ("CANCELED", Decimal("0.4"))
    assert (second["status"], Decimal(second["qty"])) == ("FILLED", Decimal(1))
    # Behind by 0.6 and the slice of this minute is used.
    assert world.shown("00:01") == [
        ("BTC", "BUY", 10, Decimal("1.4"), "2026-01-01T00:14:00Z", "size.largest_slice")
    ]


def test_a_run_that_ran_out_leaves_a_rest_that_the_next_bar_starts_anew(tmp_path: Path) -> None:
    world = Desk(tmp_path / "home")
    follow(world, TWO, "two")
    world.fills = False
    world.steps = {minutes_later("00:02", 30): lambda: setattr(world, "fills", True)}

    world.play("00:06", poll=1.0)

    assert len(world.runs()) == 2
    assert world.mock.held == {"BTCUSDT": 10}
    second = world.runs()[1]
    rows = ExecJournal(journal_path(world.home, "binance-demo", "main")).read()
    plans = {row["parent_id"]: row for row in rows if row["row"] == "profile_plan"}
    assert Decimal(plans[second]["qty"]) == 10  # nothing was filled of the first one


@pytest.mark.parametrize("hours", ["always", "00:30-01:00"])
def test_a_daily_bar_inside_and_before_the_hours(tmp_path: Path, hours: str) -> None:
    """Inside the hours the run works at once; before them it waits for the opening."""
    world = Daily(tmp_path / "home")
    name, text = ("ten", TEN) if hours == "always" else ("later", in_hours(LATER, "later"))
    follow(world, text, name)

    world.play("00:45", poll=1.0)

    created = [row["created"][11:16] for row in world.mock.orders.values()]
    start = 0 if hours == "always" else 30
    assert created == [f"00:{start + n:02d}" for n in range(10)]
    assert world.mock.held == {"BTCUSDT": 10}


def test_a_daily_bar_after_the_hours_is_refused_before_anything_is_decided(
    tmp_path: Path,
) -> None:
    world = Daily(tmp_path / "home")
    follow(world, in_hours(OVER, "over"), "over")

    with pytest.raises(ExecutionProfileBar) as refused:
        world.play("00:01", poll=1.0)

    assert refused.value.details["bar"]["trading_ends"] == "16:00"
    assert world.sends() == [] and world.events == []


def choose_none(world: Desk) -> Callable[[], None]:
    return lambda: profile_choice.pick(world.settings, KEY, "none", world.clock())


def on(world: Desk, method: str, part: str, act: Callable[[], None]) -> None:
    """Do ``act`` once, before the venue answers the next request of ``method`` for ``part``."""
    done: list[str] = []

    def look(request: httpx.Request) -> None:
        if request.method == method and part in request.url.path and not done:
            done.append(part)
            act()

    world.on_request = look


@pytest.mark.parametrize(
    ("moment", "sent", "cancelled"),
    [
        ("before the first order", 0, 0),
        ("while an order is open", 1, 1),
        ("between two orders", 1, 0),
        ("while the order is taken back", 1, 1),
        ("while a purchase waits", 1, 1),
    ],
)
def test_exp_r17_a_changed_choice_ends_the_session_at_every_step_of_a_run(
    tmp_path: Path, moment: str, sent: int, cancelled: int
) -> None:
    """``EXP-R17``: the open order is taken back, no order follows, the session ends."""
    world = (Three if "purchase" in moment else Desk)(tmp_path / "home")
    follow(world, TEN, "ten")
    change = choose_none(world)
    if moment == "before the first order":
        on(world, "GET", "/quote/", change)
    elif moment == "while an order is open":
        world.steps = {minutes_later("00:00", 10): change}
    elif moment == "between two orders":
        world.steps = {minutes_later("00:00", 45): change}
    elif moment == "while the order is taken back":
        world.fills = False
        on(world, "DELETE", "/order", change)
    else:
        world.fills = False
        world.steps = {minutes_later("00:00", 10): change}

    ended = world.play("00:05", poll=1.0)

    assert (ended["state"], ended["stop"]["code"]) == ("stopped", "LIVE_SESSION_ERROR")
    assert "does not run what its session was started with" in ended["stop"]["message"]
    writes = [call.method for call in world.mock.writes]
    assert (writes.count("POST"), writes.count("DELETE")) == (sent, cancelled), writes
    assert all(row["status"] in ("FILLED", "CANCELED") for row in world.mock.orders.values())
    assert "may still rest" not in ended["stop"]["message"]


def versioned(world: Desk, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """The alpha ``steady`` saved as ``core@1`` on bars of one minute, with its evidence; the call
    stores an assignment of it that counts from the bar ``since`` on."""
    with strategy_db.connect(world.settings) as conn:
        held = alpha_sources.record(conn, ALPHA, "steady", "save", T0)
    member = {"alpha": "steady", "source_hash": held, "params": {"weight": 0.2}, "weight": 1.0,
              "first_saved": strategy_db.stamp(T0)}  # fmt: skip
    pins = {
        "members": [member], "operators": [], "backtest": {}, "risk": {}, "warnings": [],
        "data": {"dataset": "feed", "interval": "1m"},
        "profile": {"id": "binance_spot",
                    "content": get_profile(world.settings, "binance_spot").to_dict()},
        "metrics": {"out_of_sample": {}, "in_sample": {}, "equal_weight": {}},
    }  # fmt: skip
    with strategy_db.connect(world.settings) as conn:
        strategy_db.add_version(conn, "core", "fit1", None, pins, "", "t:t", strategy_db.stamp(T0))
    monkeypatch.setattr(evidence, "reproducible", lambda *args: (True, "reproduced."))
    monkeypatch.setattr(evidence, "paper_stage", lambda *args: (True, "Paper stage: passed."))

    def put(since: datetime, action: str = "assign", **chosen: Any) -> None:
        with strategy_db.connect(world.settings) as conn:
            strategy_db.add_assignment(
                conn, KEY, action, ("core", 1), strategy_db.stamp(since), "ap_t", [],
                "t:t", strategy_db.stamp(T0), **chosen,
            )  # fmt: skip

    return put


def choice_of(world: Desk, name: str) -> dict[str, str]:
    """The choice of a published profile as an assignment keeps it."""
    found = store.stored(world.settings, store.LOCAL, name, "1.0.0")
    assert found is not None
    return {"id": f"local/{name}", "version": "1.0.0", "sha256": found.sha256}


def test_exp_r17_a_roll_back_while_a_run_works_ends_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The assignment with the profile is rolled back to the one without: the open order of the
    run is taken back and no order follows (``LIV-R30``, ``EXP-R17``)."""
    world = Desk(tmp_path / "home")
    store.publish(world.settings, store.LOCAL, TEN.encode(), source={"kind": "file"})
    put = versioned(world, monkeypatch)
    put(T0 - timedelta(days=1))
    put(T0 - timedelta(hours=1), execution_profile=choice_of(world, "ten"))
    world.fills = False
    world.steps = {minutes_later("00:00", 10): lambda: put(at("00:00"), "rollback")}

    ended = world.play("00:05", poll=1.0, alpha=None, dataset=None)

    assert ended["execution_profile"]["from"] == "strategy"
    assert ended["stop"]["code"] == "LIVE_SESSION_ERROR"
    assert [call.method for call in world.mock.writes] == ["POST", "DELETE"]
    assert [row["status"] for row in world.mock.orders.values()] == ["CANCELED"]


def test_on_paper_the_bar_shows_the_schedule_and_nothing_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = Desk(tmp_path / "home")
    follow(world, TEN, "ten")
    versioned(world, monkeypatch)(T0 - timedelta(days=1), run_mode="paper")

    ended = world.play("00:02", poll=1.0, alpha=None, dataset=None)

    assert world.sends() == [] and not any(row.startswith("POST") for row in world.reached)
    assert ended["counts"] == {"decided": 2, "skipped": 0, "failed": 0, "orders": 0, "errors": 0}
    (foreseen,) = ended["bar"]["schedule"]
    assert (foreseen["symbol"], foreseen["side"]) == ("BTCUSDT", "BUY")
    # The order is 16.66666, --max-order-value at 60,000; a slice is a tenth of it.
    assert [Decimal(one["qty"]) for one in foreseen["schedule"]] == [Decimal("1.66666")] * 10
    assert [one["due_at"][14:19] for one in foreseen["schedule"]] == [
        f"{1 + n:02d}:00" for n in range(10)
    ]
    assert ended["runs"] == [] and world.runs() == []
