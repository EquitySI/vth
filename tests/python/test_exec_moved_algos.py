"""The algorithms that moved to plugins (``twap``, ``vwap``, ``best-bid-ask``): ``scripts/compare_algos.py``
and the rules EXE-R16 to EXE-R19 (Spec 43 section 3) on the real runtime, discovery and journal. The
plugins themselves are not installed here: the algorithms of ``exec_algos`` stand in for them under their
names. No venue, no account and no network."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from exec_algos import in_core, installed, stand_in
from logic import plugin_world
from logic.every import drawn, every
from logic.plugin_world import Package

from vector_trading.services.execution import (
    ExecutionError,
    ExecutionRuntime,
    ExecutionUnfilled,
    get_algo,
    journal_path,
    plugins,
)
from vector_trading.services.execution.algos import BUILTIN_ALGOS, OFFICIAL_PACKAGES

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "compare_algos.py"
MOVED = ("twap", "vwap", "best-bid-ask")

_spec = importlib.util.spec_from_file_location("compare_algos", SCRIPT)
assert _spec is not None and _spec.loader is not None
compare_algos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare_algos)

Order = dict[str, Any]
#: 10 at step 1 in three slices of a minute: 3, 3 and 4.
TEN: Order = {
    "side": "BUY", "qty": "10", "limit": None, "step": "1", "tick": "0.01", "min_qty": "0",
    "min_notional": "0", "start": compare_algos.STARTS[0], "span": 180, "interval": 60,
    "options": {}, "days": 5, "volumes": [5, 5, 5], "price": "100",
    "quotes": [["99.99", "100.01", 0]] * 4, "early": 0, "late": 0, "fills": True,
}  # fmt: skip


def drawn_order(rng: Any, schema: Any) -> Order:
    return compare_algos.draw(random.Random(rng.randint(0, 2**63)), schema)  # noqa: S311


def orders(name: str) -> Any:
    """Random orders of ``name``; a failure prints its order whole, so nothing is made smaller."""
    return drawn(lambda rng: drawn_order(rng, stand_in(name).options_schema), 8)


# ---------------------------------------------------------------------- a run that can be killed


class Died(BaseException):
    """Not an ``Exception``, so no handler of the runtime survives it: a dead process runs nothing."""


class Once(compare_algos.Service):
    """The service with its audit: an id goes to the venue once, and a repeated one answers
    ``duplicate``. ``children`` is what the venue got; ``asked`` counts every submit."""

    def __init__(self, fills: bool) -> None:
        super().__init__(fills)
        self.asked = 0
        self.dies_after = 0

    async def submit(
        self, target: str, request: Any, *, dry_run: bool, reference_price: Any = None
    ) -> dict[str, Any]:
        self.asked += 1
        if dry_run:
            return {"would_submit": True, "risk": {"checks": []}}
        if request.client_order_id in self.quantities:
            assert self.quantities[request.client_order_id] == request.qty
            return {"ack": {"status": "FILLED" if self.fill else "NEW", "duplicate": True}}
        answer = await super().submit(
            target, request, dry_run=dry_run, reference_price=reference_price
        )
        if len(self.children) == self.dies_after:
            raise Died
        return answer


class Reads(compare_algos.Market):
    """The market; with ``dies_after`` the process dies at the reading after that child, when the
    journal has the row of the child."""

    service: Once
    dies_after = 0

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Any:
        if self.dies_after and len(self.service.children) == self.dies_after:
            raise Died
        return await super().snapshot(target, symbol, at)


class Desk:
    """One order, its journal and its venue, over as many processes as are started."""

    def __init__(self, name: str, order: Order, home: Path) -> None:
        self.name, self.order, self.home = name, order, home
        self.service = Once(order["fills"])
        self.now = datetime.fromisoformat(order["start"]) - timedelta(seconds=order["early"])

    def start(self, *, dry_run: bool = False, dies_after: int = 0, row: bool = False) -> Any:
        """The report of one process, ``None`` when it died."""
        market = Reads(self.order)
        market.service = self.service
        market.dies_after = dies_after if row else 0
        self.service.dies_after = 0 if row else dies_after

        async def sleep_until(moment: datetime) -> None:
            self.now = moment + timedelta(seconds=self.order["late"])

        runtime = ExecutionRuntime(self.service, market, lambda: self.now, sleep_until, self.home)
        parent = compare_algos.parent_of(self.order, self.name)
        try:
            return asyncio.run(runtime.run(parent, dry_run=dry_run))
        except Died:
            return None
        except ExecutionUnfilled as error:
            return error.details
        except ExecutionError as error:
            return {"state": error.code, "errors": [error.to_dict()]}

    def plan_rows(self) -> int:
        path = journal_path(self.home, "fake", "main")
        return path.read_text("utf-8").count('"row":"plan"') if path.exists() else 0

    def sizes(self) -> list[Decimal]:
        return [Decimal(child[4]) for child in self.service.children]


def new_home() -> Any:
    folder = compare_algos.MEMORY if compare_algos.MEMORY.is_dir() else None
    return tempfile.TemporaryDirectory(dir=folder, prefix="vth-moved-")


# ---------------------------------------------------------------------- EXE-R16


@pytest.mark.parametrize("name", MOVED)
def test_exe_r16_the_core_and_the_plugin_make_the_same_of_an_order(name: str) -> None:
    @every(orders(name))
    def holds(order: Order) -> None:
        with in_core(stand_in(name)):
            expected = compare_algos.answer(name, order)
        with installed(stand_in(name)):
            assert name not in BUILTIN_ALGOS
            got = compare_algos.answer(name, order)
        assert got == expected, f"EXE-R16: {name}, {order}, expected {expected}, got {got}"

    holds()


def test_exe_r16_ten_by_volume_is_2_5_and_3_from_both() -> None:
    """The example of the rule: ``vwap``, weights 0.25, 0.5 and 0.25."""
    order = TEN | {"volumes": [1, 2, 1]}
    for there in (in_core, installed):
        with there(stand_in("vwap")):
            got = compare_algos.answer("vwap", order)
        assert [child[4] for child in got["children"]] == ["2", "5", "3"], there


# ---------------------------------------------------------------------- EXE-R17


@pytest.fixture(scope="module")
def shelf() -> Iterator[plugin_world.Shelf]:
    with plugin_world.shelf() as found:
        yield found


def missing(name: str) -> str:
    return (
        f"The algorithm '{name}' is in the plugin 'equitysi/{name}'. "
        f"Run: vth plugins install equitysi/{name}"
    )


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry", "live"])
@pytest.mark.parametrize("name", MOVED)
def test_exe_r17_a_moved_name_without_its_plugin_plans_and_sends_nothing(
    shelf: plugin_world.Shelf, tmp_path: Path, name: str, dry_run: bool
) -> None:
    unrelated = Package("ann.a", ("one",), "import", "one")
    healthy = Package("ann.a", ("one",))
    for others in ((), (healthy,), (unrelated,), (unrelated, Package("bob.b", ("two",), "last"))):
        got = plugin_world.run(shelf, others, name, dry_run=dry_run, stop=180)
        why = f"EXE-R17: {name} beside {others}, expected EXEC_PARAM and nothing, got {got}"
        assert (got.end, got.message, got.nothing) == ("EXEC_PARAM", missing(name), True), why
    # A package that claims the name, and its own package when that is broken, is what is wrong.
    for package in (
        Package(f"someone.{name}", (name,), "", name),
        Package(f"someone.{name}", (name,), "import", name),
        Package(OFFICIAL_PACKAGES[name], (name,), "import", name),
        Package(OFFICIAL_PACKAGES[name], (name,), "lint", "door"),
    ):
        for others in ((package,), (unrelated, package), (package, unrelated)):
            got = plugin_world.run(shelf, others, name, dry_run=dry_run, stop=180)
            why = f"EXE-R17: {name} beside {others}, expected EXEC_PLUGIN and nothing, got {got}"
            assert (got.end, got.nothing) == ("EXEC_PLUGIN", True), why
            assert f"'{package.dist}'" in got.message, why
    # Installed, the same order is sent.
    with installed(stand_in(name)):
        desk = Desk(name, TEN, tmp_path)
        report = desk.start(dry_run=dry_run)
    assert (report["state"], desk.service.asked) == ("PLANNED" if dry_run else "DONE", 3)
    assert (len(desk.sizes()), sum(desk.sizes())) == ((0, 0) if dry_run else (3, 10))


# ---------------------------------------------------------------------- EXE-R18


def stopped_case(rng: Any) -> tuple[str, Order]:
    """An order of one to five slices of an algorithm that moved."""
    name = rng.choice(MOVED)
    draws = random.Random(rng.randint(0, 2**63))  # noqa: S311 - repeatable cases, no secret
    while True:
        order = compare_algos.draw(draws, stand_in(name).options_schema)
        if order["interval"] and order["span"] // order["interval"] <= 5:
            return name, order


@every(drawn(stopped_case, 9), ("twap", TEN), ("vwap", TEN), ("best-bid-ask", TEN))
def test_exe_r18_the_plugin_finishes_what_the_core_began(case: tuple[str, Order]) -> None:
    """The process dies after each child, before and after the journal has it. Whatever the plugin
    then sends, the venue has the children of a run that nobody stopped."""
    name, order = case
    with new_home() as home, in_core(stand_in(name)):
        whole = Desk(name, order, Path(home))
        expected = whole.start()
    for sent in range(1, len(whole.service.children) + 1):
        for row in (False, True):
            with new_home() as home:
                desk = Desk(name, order, Path(home))
                with in_core(stand_in(name)):
                    assert desk.start(dies_after=sent, row=row) is None
                begun = list(desk.service.children)
                with installed(stand_in(name)):
                    report = desk.start()
            story = f"EXE-R18: {name}, {order}, stopped after child {sent}"
            assert begun == whole.service.children[:sent], story
            got = desk.service.children
            assert got == whole.service.children, f"{story}, expected {expected}, got {report}"
            assert report["journal"]["plan_hash"] == expected["journal"]["plan_hash"], story
            assert report["filled_qty"] == expected["filled_qty"], story


def test_exe_r18_ten_stopped_after_the_first_slice_goes_on_with_3_and_4(tmp_path: Path) -> None:
    """The example of the rule."""
    desk = Desk("twap", TEN, tmp_path)
    with in_core(stand_in("twap")):
        assert desk.start(dies_after=1) is None
    assert desk.sizes() == [3]
    with installed(stand_in("twap")):
        report = desk.start()
    assert (desk.sizes(), sum(desk.sizes())) == ([3, 3, 4], 10)
    assert (report["state"], report["attempt"], desk.plan_rows()) == ("DONE", 2, 1)


# ---------------------------------------------------------------------- EXE-R19


def plain_case(rng: Any) -> tuple[str, Order]:
    """An order for ``market`` or ``limit``, nearly always with the price that the name asks for."""
    name, order = rng.choice(("market", "limit")), drawn_order(rng, {})
    if rng.randint(1, 20) > 1:
        price = order["limit"] or order["price"] or order["tick"]
        order["limit"] = None if name == "market" else price
    return name, order


@every(
    drawn(plain_case, 10),
    ("limit", TEN | {"side": "SELL", "qty": "5", "limit": "99.50"}),
    ("market", TEN),
)
def test_exe_r19_market_and_limit_send_the_whole_quantity_once(case: tuple[str, Order]) -> None:
    name, order = case
    with new_home() as home, mock.patch.object(plugins, "_entry_points", return_value=[]):
        desk = Desk(name, order, Path(home))
        report = desk.start()
    story, children = f"EXE-R19: {name}, {order}, got {report}", desk.service.children
    assert report["state"] != "EXEC_PLUGIN", story
    if not children:
        assert not sendable(name, order), f"{story}, expected one child"
        return
    ((_id, _symbol, side, kind, qty, price, *_),) = children
    assert (side, Decimal(qty)) == (order["side"], Decimal(order["qty"])), story
    if name == "market":
        assert (kind, price) == ("MARKET", None), story
        return
    better = Decimal(price) - Decimal(order["limit"])
    assert kind == "LIMIT" and (better <= 0 if side == "BUY" else better >= 0), story
    assert better == 0, story


def sendable(name: str, order: Order) -> bool:
    """Whether the order has nothing that is refused: worked out here, not by the code under test."""
    qty, limit = Decimal(order["qty"]), order["limit"]
    if order["options"] or (limit is None) != (name == "market") or order["late"] >= order["span"]:
        return False
    if qty % Decimal(order["step"]) or qty < Decimal(order["min_qty"]):
        return False
    if limit is not None and Decimal(limit) % Decimal(order["tick"]):
        return False
    value = order["price"] or limit
    return value is not None and qty * Decimal(value) >= Decimal(order["min_notional"])


def test_exe_r19_five_at_99_50_is_one_child(tmp_path: Path) -> None:
    """The example of the rule."""
    desk = Desk("limit", TEN | {"side": "SELL", "qty": "5", "limit": "99.50"}, tmp_path)
    assert desk.start()["state"] == "DONE"
    assert [child[2:6] for child in desk.service.children] == [["SELL", "LIMIT", "5", "99.50"]]


def test_the_cases_reach_a_send() -> None:
    """Refused orders alone would show nothing."""

    class Seeded:
        def __init__(self, seed: int) -> None:
            self.draws = random.Random(seed)  # noqa: S311 - repeatable cases, no secret

        def randint(self, a: int, b: int) -> int:
            return self.draws.randint(a, b)

        def choice(self, items: Any) -> Any:
            return self.draws.choice(items)

    plain = [plain_case(Seeded(number)) for number in range(1_000)]
    assert sum(sendable(*case) for case in plain) > 500
    sent = 0
    for number in range(200):
        name, order = stopped_case(Seeded(number))
        with in_core(stand_in(name)):
            sent += len(compare_algos.answer(name, order)["children"]) > 1
    assert sent > 60


# ---------------------------------------------------------------------- the script


class RestFirst:
    """A planted fault: the rest of the division on the first slice instead of the last, 4, 3, 3."""

    def __init__(self, algo: Any) -> None:
        self._algo = algo

    def __getattr__(self, name: str) -> Any:
        return getattr(self._algo, name)

    def validate(self, parent: Any, constraints: Any) -> None:
        self._algo.validate(parent, constraints)

    def plan(self, parent: Any, constraints: Any) -> tuple[Any, ...]:
        rows = self._algo.plan(parent, constraints)
        sizes = [rows[-1].qty, *(item.qty for item in rows[1:-1]), rows[0].qty]
        return tuple(replace(row, qty=qty) for row, qty in zip(rows, sizes, strict=False))

    def decide(self, snapshot: Any, state: Any) -> Any:
        decision = self._algo.decide(snapshot, state)
        rows = self.plan(state.parent, snapshot.constraints)
        child = getattr(decision, "child", None)
        if child is None:
            return decision
        return type(decision)(replace(child, qty=rows[child.index].qty))


def answers(algo: Any, count: int = 300) -> list[dict[str, Any]]:
    with in_core(algo):
        return [json.loads(line) for line in compare_algos.lines(algo.name, count, 5517)]


def test_a_rest_on_the_first_slice_is_noticed() -> None:
    """The refused case of the rule, 3, 3, 4 from the one and 4, 3, 3 from the other."""
    expected = answers(stand_in("twap"))
    uneven = [row["plan"][0]["qty"] != row["plan"][-1]["qty"] for row in expected if row["hash"]]
    got = answers(RestFirst(stand_in("twap")))
    different = sum(one != other for one, other in zip(expected, got, strict=True))
    assert different == sum(uneven) > 20


@pytest.mark.parametrize("name", MOVED)
def test_the_orders_show_every_kind_of_end(name: str) -> None:
    """Refused orders alone would show nothing."""
    rows = answers(stand_in(name), 400)
    ends = [(row["refusal"] or [{"code": row["end"][0]}])[-1]["code"] for row in rows]
    assert {"DONE", "EXEC_UNFILLED", "EXEC_PARAM", "EXEC_SLICE_TOO_SMALL"} <= set(ends)
    assert {"vwap": "EXEC_NO_PROFILE", "best-bid-ask": "EXEC_NO_QUOTE"}.get(name, "DONE") in ends
    assert ends.count("DONE") >= 100
    assert sum(len(row["children"]) for row in rows) > 400
    assert all(row["hash"] == row["run_hash"] for row in rows)


def test_the_command_writes_a_line_for_each_order_and_the_same_for_the_same_seed() -> None:
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, str(SCRIPT), *args]
        return subprocess.run(command, capture_output=True, text=True, check=False, timeout=100)

    first = run("limit", "--count", "20", "--seed", "1")
    assert (first.returncode, len(first.stdout.splitlines())) == (0, 20), first.stderr
    assert first.stderr.startswith("limit: vector_trading.services.execution.algos.limit.LimitAlgo")
    assert first.stdout == run("limit", "--count", "20", "--seed", "1").stdout
    assert first.stdout != run("limit", "--count", "20", "--seed", "2").stdout
    nobody = run("nobody-has-this", "--count", "1")
    assert (nobody.returncode, nobody.stdout) == (1, "")
    assert "nobody-has-this" in nobody.stderr


def test_the_core_has_market_and_limit_only() -> None:
    assert sorted(BUILTIN_ALGOS) == ["limit", "market"]
    assert set(OFFICIAL_PACKAGES) == set(MOVED)
    with mock.patch.object(plugins, "_entry_points", return_value=[]):
        for name in MOVED:
            with pytest.raises(ExecutionError) as caught:
                get_algo(name)
            assert (caught.value.code, str(caught.value)) == ("EXEC_PARAM", missing(name))
            assert caught.value.details["plugin"] == f"equitysi/{name}"
