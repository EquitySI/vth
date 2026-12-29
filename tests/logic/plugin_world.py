"""The installed algorithm packages of a case, and one whole run beside them, for the rules EXE-R12 to
EXE-R14 and EXE-R20 to EXE-R22.

A package is written to disk once and then installed in any number of cases: the discovery gets its entry
point, and everything after that is the code under test. A run is the real ``ExecutionRuntime`` over a real
journal file; the venue is scripted and counts the orders that it is told to write. The package at place k
of ``OWNERS`` plans k + 1 slices, so the number of orders says which package ran.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import itertools
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from logic.builtin_orders import MEMORY, Market, Venue
from logic.exec_adapter import at, number, parent_of
from vector_trading.services.execution import plugins, runtime
from vector_trading.services.execution.algos import BUILTIN_ALGOS
from vector_trading.services.execution.errors import ExecutionError

OWNERS = ("ann.a", "bob.b", "cid.c", "dan.d", "eve.e")
#: 10 at step 1 in ten minutes, one slice a minute, a touch of 100.00 to 100.05, five earlier days.
ORDER = {
    "q": 0, "p": 2, "qty": 10, "step": 1, "min_qty": 1, "start": 0, "stop": 600, "interval": 60,
    "limit": None, "bid": 10_000, "spread": 5, "drift": 0, "age": 0, "reference": 10_000,
    "days": 5, "volumes": 100,
}  # fmt: skip

HEAD = """\
from datetime import timedelta
from decimal import Decimal

from vector_trading.services.execution import (
    Child, Finish, OrderType, PriceRule, Refuse, Send, Side, Slice, TimeInForce, Wait)

"""
ALGO = """

class {cls}:
    name = "{name}"
    version = "{version}"
    options_schema = {{}}
    contract_revision = 1
    {touch}

    def validate(self, parent, constraints):
        return None

    def plan(self, parent, constraints):
        rules = {rules!r}
        rows, left = [], parent.qty
        for index, rule in enumerate(rules):
            qty = left if index == len(rules) - 1 else max(Decimal(1), parent.qty // len(rules))
            due = parent.window.start + timedelta(minutes=index)
            price = Decimal("100.05") if rule == "limit" else None
            rows.append(Slice(index, due, qty, PriceRule(rule), price))
            left -= qty
        return tuple(rows)

    def decide(self, snapshot, state):
        rows = self.plan(state.parent, snapshot.constraints)
        if state.next_index == len(rows):
            return Finish("plan-complete")
        item = rows[state.next_index]
        if item.due_at > snapshot.at:
            return Wait(item.due_at)
        kind, price = OrderType.LIMIT, item.price
        if item.price_rule is PriceRule.MARKET:
            kind = OrderType.MARKET
        elif price is None:
            joins = item.price_rule is not PriceRule.TOUCH_TAKE
            buys = state.parent.side is Side.BUY
            price = snapshot.quote.bid if joins == buys else snapshot.quote.ask
        return Send(Child(item.index, item.qty, price, kind, TimeInForce.GTC))
"""


@dataclass(frozen=True)
class Package:
    """One installed distribution. ``fails``: ``""`` for a healthy one, ``import`` when its module
    raises, ``lint`` when it reads a clock, ``last`` when its last algorithm has no version."""

    dist: str
    names: tuple[str, ...]
    fails: str = ""
    entry: str = "door"
    rules: tuple[str, ...] = ("market",)
    touch: str = ""

    @property
    def claims(self) -> set[str]:
        """The names that it may have meant: its entry point's, and each that it got to declare."""
        return {self.entry, *(self.names if self.fails == "last" else ())}


def package(owner: int, names: Sequence[str], fails: str = "", entry: str = "door") -> Package:
    """The package at place ``owner``: one ``MARKET`` slice more than the one before it."""
    return Package(OWNERS[owner], tuple(names), fails, entry, ("market",) * (owner + 1))


class Shelf:
    """The packages written so far, in a folder on ``sys.path``."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._entries: dict[Package, EntryPoint] = {}

    def entry(self, item: Package) -> EntryPoint:
        """The entry point of a package, as an installer leaves it; its files are written once."""
        if item not in self._entries:
            self._entries[item] = self._write(item)
        return self._entries[item]

    def _write(self, item: Package) -> EntryPoint:
        module = f"vtq_{len(self._entries)}"
        parts = [HEAD]
        for index, name in enumerate(item.names):
            version = "" if item.fails == "last" and index == len(item.names) - 1 else "1.0.0"
            parts.append(
                ALGO.format(
                    cls=f"Algo{index}", name=name, version=version, touch=item.touch,
                    rules=item.rules,
                )
            )  # fmt: skip
        if item.fails == "import":
            parts.append('\n\nraise ValueError("broken")\n')
        if item.fails == "lint":
            parts.append("\n\nimport time\n")
        listed = ", ".join(f"Algo{index}()" for index in range(len(item.names)))
        parts.append(f"\n\ndef algorithms():\n    return [{listed}]\n")
        path = self.folder / f"{module}.py"
        path.write_text("".join(parts), encoding="utf-8")
        importlib.invalidate_caches()
        entry = EntryPoint(item.entry, f"{module}:algorithms", plugins.ENTRY_POINT_GROUP)
        vars(entry)["dist"] = SimpleNamespace(name=item.dist, files=[path], locate_file=Path)
        return entry


@contextlib.contextmanager
def shelf() -> Iterator[Shelf]:
    """A new, empty shelf; nothing of it stays imported."""
    with (
        tempfile.TemporaryDirectory(dir=MEMORY if MEMORY.is_dir() else None) as name,
        mock.patch.object(sys, "path", [name, *sys.path]),
    ):
        try:
            yield Shelf(Path(name))
        finally:
            forget()


def imported() -> list[str]:
    """The packages of a shelf whose code was imported."""
    return [name for name in sys.modules if name.startswith("vtq_")]


def forget() -> None:
    for name in imported():
        del sys.modules[name]


@dataclass
class Run:
    """What one run left behind: ``end`` is its state or the code of its refusal."""

    end: str
    message: str = ""
    reason: str | None = None
    #: The quantity of each order that the venue was told to write, and its price.
    sent: list[str] = field(default_factory=list)
    prices: list[str] = field(default_factory=list)
    plan_rows: int = 0
    asked: int = 0  # how often the installed packages were read

    @property
    def nothing(self) -> bool:
        """No plan row and no order."""
        return self.plan_rows == 0 and self.sent == []


def run(
    shelf: Shelf,
    installed: Sequence[Package],
    algo: str,
    *,
    dry_run: bool = False,
    without: Sequence[str] = (),
    market: Any = None,
    built_in: Any = None,
    **changes: Any,
) -> Run:
    """One run of ``algo`` with the packages ``installed``, in this order; ``without`` takes algorithms
    out of the core and ``built_in`` puts one in, ``changes`` are those of ``ORDER``."""
    case = ORDER | {"side": "BUY"} | changes
    entries = [shelf.entry(item) for item in installed]
    core = {name: item for name, item in BUILTIN_ALGOS.items() if name not in without}
    if built_in is not None:
        core[algo] = built_in
    clock = [at(case["start"])]
    asked = itertools.count()

    def entry_points() -> list[EntryPoint]:
        next(asked)
        return entries

    async def sleep_until(moment: datetime) -> None:
        clock[0] = max(moment, clock[0])

    venue = Venue(fills=True)
    with (
        tempfile.TemporaryDirectory(dir=MEMORY if MEMORY.is_dir() else None) as name,
        mock.patch.dict(BUILTIN_ALGOS, core, clear=True),
        mock.patch.object(plugins, "_entry_points", entry_points),
    ):
        home = Path(name)
        source = Market(case) if market is None else market
        engine = runtime.ExecutionRuntime(venue, source, lambda: clock[0], sleep_until, home)
        try:
            report = asyncio.run(engine.run(parent_of(case, algo), dry_run=dry_run))
            found = Run(report["state"])
            if report["errors"]:
                last = report["errors"][-1]
                found = Run(last["code"], last["message"], last["details"].get("reason"))
        except ExecutionError as error:
            details = error.details or {}
            found = Run(error.code, str(error), details.get("reason", details.get("field")))
        rows = "".join(path.read_text("utf-8") for path in sorted(home.rglob("*.jsonl")))
    writes = [row for row in venue.handed if row[0] is dry_run]
    found.sent, found.prices = [row[5] for row in writes], [row[6] for row in writes]
    found.plan_rows, found.asked = rows.count('"row":"plan"'), next(asked)
    return found


def price(units: int | None) -> str:
    return str(number(units, 2))
