"""A live session works the orders of its bars by an execution profile (FINAL-7615, EXP-R13).

The venue is the stand-in of ``venue_double``. The session, its dataset and its clock are those of
``tests/cli/test_live_session.py``, with bars of one minute on a clock that moves second by second.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from exec_algos import EvenSteps, installed

from tests.cli.test_live_session import KEY, MINUTE, T0, Minutes, _clean, at  # noqa: F401
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.profiles import store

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


class Ten(Minutes):
    """The dataset holds each bar a second before its close, so a bar is decided at its close. An
    open order fills 30 s into its minute; what the session says then is kept."""

    late = timedelta(seconds=-1)

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.mock.cash = Decimal("3000000")  # a weight of 0.2 is 10 BTC
        self.mock.settles = True
        self.said: dict[datetime, dict[str, Any]] = {}

    def second(self) -> None:
        super().second()
        now = self.clock()
        if now.second != 30:
            return
        for row in list(self.mock.orders.values()):
            if row["status"] == "NEW":
                self.mock.fill(row["id"])
        self.said[now] = self.status()


def test_ten_bars_of_one_minute_are_one_run_that_ends_at_00_14(tmp_path: Path) -> None:
    """The example of point 5 of the issue: BUY 10 is decided at 00:00 and each bar until 00:09
    still wants the rest of it. One run works it, by the clock it started with."""
    world = Ten(tmp_path / "home")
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
