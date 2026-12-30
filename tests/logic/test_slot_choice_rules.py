"""The rules of FINAL-64 on the real code (Spec 40 section 10.5, Spec 33 section 14.10), LIV-R25 to
LIV-R31; a failure starts with the rule.

A slot is what an account runs: a version, a mode (``paper`` or ``live``) and, where the version leaves
it open, the chosen symbols. ``Home`` is one demo account of the test connector with two saved versions
and a venue double: an order counts when the venue got it, below every layer of vth. What a rule expects
is worked out here from the rows of the assignments, never from what the code says of itself.
"""

from __future__ import annotations

import asyncio
import atexit
import functools
import json
import os
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import polars as pl
import pytest
from python import venue_double

from logic.live_world import MEMORY
from vector_trading.connectors.credentials import FileStore
from vector_trading.connectors.service import ConnectorService
from vector_trading.services import alpha_sources, live
from vector_trading.services import data as data_service
from vector_trading.services.profiles import get_profile
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import db

KEY = "binance-demo:main"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
#: The bars of the dataset, in hours from ``T0``.
BARS = range(-3, 9)
PAIR = ("BTCUSDT", "ETHUSDT")
#: The weight of each symbol in the versions 1 and 2 of ``pair``.
WEIGHTS = {1: {"BTCUSDT": 0.6, "ETHUSDT": 0.4}, 2: {"BTCUSDT": 0.2, "ETHUSDT": 0.8}}
ALPHA = '''"""Two constant weights. The volume tells the two symbols apart."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="pair", description="Two constant weights", lookback=1)
def pair(df: DataFrame, first: float = 0.6, second: float = 0.4) -> Series:
    return (df["volume"] == 10.0) * first + (df["volume"] == 20.0) * second
'''


def bar_at(hour: int) -> datetime:
    return T0 + HOUR * hour


class Row(NamedTuple):
    """One assignment: from the bar ``hour`` on. ``version`` 0 takes the version away. A row of before
    this change has neither a mode nor symbols."""

    hour: int
    version: int
    mode: str | None = None
    symbols: tuple[str, ...] | None = None


class Home:
    """One home with the account, the dataset and the versions ``pair@1`` and ``pair@2``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.settings = load_settings({"VT_HOME": str(root)})
        self.venue = venue_double.Exchange(self.clock)
        self.now = T0

    def clock(self) -> datetime:
        return self.now

    def service(self, **kwargs: Any) -> ConnectorService:
        return ConnectorService(
            self.root,
            store=FileStore(self.root / "connectors", env={}),
            clock=self.clock,
            actor="live",
            demo_only=True,
            demo_transport=httpx.MockTransport(self.venue.handler),
            **kwargs,
        )

    def fresh(self) -> Home:
        """The home as it was made: no assignment, no decision, no order anywhere."""
        shutil.rmtree(self.root / "connectors")
        shutil.copytree(self.root / "as_made", self.root / "connectors")
        with db.connect(self.settings) as conn:
            for table in ("account_assignments", "strategy_decisions"):
                conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
        self.venue = venue_double.Exchange(self.clock)
        self.now = T0
        return self

    def assign(self, row: Row) -> None:
        """The row as ``confirm`` stores it."""
        chosen: dict[str, Any] = {}
        if row.mode is not None:
            chosen["run_mode"] = row.mode
        if row.symbols is not None:
            chosen["symbols"] = list(row.symbols)
        action, target = ("assign", ("pair", row.version)) if row.version else ("unassign", None)
        with db.connect(self.settings) as conn:
            db.add_assignment(conn, KEY, action, target, db.stamp(bar_at(row.hour)), "ap_test", [],
                              "terminal:t", db.stamp(T0), **chosen)  # fmt: skip

    async def run(self, hour: int, **options: Any) -> dict[str, Any]:
        """``vth live run`` on the bar ``hour``, two minutes after it closed."""
        self.now = bar_at(hour) + timedelta(minutes=2)
        async with self.service() as service:
            return await live.run_live(
                self.settings,
                service=service,
                target=KEY,
                alpha="",
                dataset=None,
                bar=bar_at(hour),
                max_order_value=1_000_000.0,
                clock=self.clock,
                **options,
            )

    def sends(self) -> list[tuple[int, str, str, str]]:
        """The hour of the bar, the symbol, the side and the quantity of every order the venue got."""
        kept = self.service().send_journal(KEY).read()
        named = {venue_double.CLASSES["binance-demo"].sent_as(name): name for name in kept}
        prefix = KEY.replace(":", "-") + "-"
        found = []
        for seen in self.venue.requests:
            if (seen.method, seen.path) == ("POST", "/order"):
                name = named[seen.body["client_order_id"]]
                epoch = int(name.removeprefix(prefix).split("-")[0])
                hour = (epoch - int(T0.timestamp())) // 3600
                found.append((hour, seen.body["symbol"], seen.body["side"], seen.body["qty"]))
        return found

    def decisions(self) -> list[tuple[int, int, int, dict[str, float]]]:
        """``(hour, dry run, version, targets)`` of every decision that is stored."""
        with db.connect(self.settings) as conn:
            rows = conn.execute("SELECT * FROM strategy_decisions ORDER BY bar, dry_run").fetchall()
        return [
            (
                int((datetime.fromisoformat(row["bar"]) - T0) / HOUR),
                row["dry_run"],
                row["version"],
                json.loads(row["targets_json"]),
            )
            for row in rows
        ]


@functools.cache
def home() -> Home:
    """The one home of this process. ``Home.fresh`` empties it for the next case."""
    root = Path(tempfile.mkdtemp(prefix="vth-slot-", dir=MEMORY))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    made = Home(root)
    made.settings.ensure()
    rows = [
        (bar_at(hour), symbol, 6e4, 6e4, 6e4, 6e4, volume)
        for hour in BARS
        for symbol, volume in zip(PAIR, (10.0, 20.0), strict=True)
    ]
    names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    frame = pl.DataFrame(rows, schema=names, orient="row")
    frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
    data_service.write_parquet_atomic(frame, made.settings.data_dir / "feed.parquet")
    profile = get_profile(made.settings, "binance_spot").to_dict()
    with db.connect(made.settings) as conn:
        held = alpha_sources.record(conn, ALPHA, "pair", "save", T0)
    for number, weights in WEIGHTS.items():
        first, second = (weights[symbol] for symbol in PAIR)
        member = {
            "alpha": "pair",
            "source_hash": held,
            "params": {"first": first, "second": second},
            "weight": 1.0,
            "first_saved": db.stamp(T0),
        }
        pins = {
            "members": [member],
            "operators": [],
            "data": {"dataset": "feed", "interval": "60m"},
            "profile": {"id": "binance_spot", "content": profile},
            "backtest": {},
            "risk": {},
            "metrics": {"out_of_sample": {}, "in_sample": {}, "equal_weight": {}},
            "warnings": [],
        }
        with db.connect(made.settings) as conn:  # each save takes the write lock itself
            db.add_version(conn, "pair", f"fit{number}", None, pins, "", "terminal:t", db.stamp(T0))

    async def account() -> None:
        async with made.service() as service:
            fields = venue_double.CREDENTIALS
            service.add_account(KEY, fields=fields, max_order_value="1000000", caps_currency="USDT")
            await service.auth(KEY)

    asyncio.run(account())
    shutil.copytree(root / "connectors", root / "as_made")
    return made


@pytest.fixture(autouse=True)
def _served(monkeypatch: pytest.MonkeyPatch) -> None:
    venue_double.serve(monkeypatch, *venue_double.CLASSES.values())
    monkeypatch.setattr(os, "fsync", lambda descriptor: None)


# -- LIV-R25: a paper slot sends no order ------------------------------------------------------------


def test_liv_r25_a_paper_slot_sends_no_order() -> None:
    """A paper row and ``run_live(dry_run=False)`` on the test connector: no order at the venue."""
    slot = home().fresh()
    slot.assign(Row(0, 1, "paper"))
    for hour in (1, 2, 3):
        report = asyncio.run(slot.run(hour, dry_run=False))
        assert len(report["orders"]) == 2, report
    assert slot.sends() == [], f"LIV-R25: {len(slot.sends())} orders of a paper slot at the venue"
    assert [(hour, dry) for hour, dry, *_ in slot.decisions()] == [(1, 1), (2, 1), (3, 1)]
