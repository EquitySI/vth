"""Each execution package is judged alone (Spec 35 section 12): a broken one blocks only itself.

Every test installs small packages as pip leaves them, runs the real discovery, and sends its orders
through the real runtime and connector service to the fake connector, which counts what it is told to
write. Nothing here touches a network.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from exec_algos import in_core, stand_in

from tests.python import test_exec_plugins as seam
from tests.python.test_exec_plugins import CONSTRAINTS, ICEBERG, T0, TARGET, execute, parent, writes
from tests.python.test_exec_plugins_namespace import Site
from vector_trading.connectors.models import Quote, Side
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.execution import (
    ExecutionParam,
    ExecutionPluginError,
    ExecutionUnfilled,
    Snapshot,
    Window,
    discover_algos,
    get_algo,
)
from vector_trading.services.execution.algos import BUILTIN_ALGOS
from vector_trading.services.execution.journal import journal_path

CAP = Decimal(10) ** 9
BUILT_IN_FILES = Path(sys.modules["vector_trading.services.execution.algos"].__file__).parent  # type: ignore[arg-type]
THREE = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=10))

ONE_SLICE = """\
from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION, Child, Finish, OrderType, PriceRule, Send, Slice, TimeInForce)


class Whole:
    name = "NAME"
    version = "1.0.0"
    options_schema = {}
    contract_revision = EXEC_CONTRACT_REVISION

    def validate(self, parent, constraints):
        return None

    def plan(self, parent, constraints):
        return (Slice(0, parent.window.start, parent.qty, PriceRule.MARKET, None),)

    def decide(self, snapshot, state):
        if state.next_index:
            return Finish("plan-complete")
        return Send(Child(0, state.parent.qty, None, OrderType.MARKET, TimeInForce.DAY))
"""

TOUCH = """\
from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION, Child, Finish, OrderType, PriceRule, Send, Slice, TimeInForce)


class Joins:
    name = "joins"
    version = "1.0.0"
    options_schema = {}
    contract_revision = EXEC_CONTRACT_REVISION
    # needs_touch

    def validate(self, parent, constraints):
        return None

    def plan(self, parent, constraints):
        return (Slice(0, parent.window.start, parent.qty, PriceRule.TOUCH_JOIN, None),)

    def decide(self, snapshot, state):
        if state.next_index:
            return Finish("plan-complete")
        price = snapshot.quote.bid
        return Send(Child(0, state.parent.qty, price, OrderType.LIMIT, TimeInForce.GTC))
"""


def whole(name: str) -> str:
    """A healthy algorithm that sends its parent in one ``MARKET`` slice."""
    return ONE_SLICE.replace("NAME", name)


class Packages(Site):
    """The installed packages of one test."""

    def add(self, name: str, source: str, *classes: str, entry: str = "") -> None:
        """Install the package ``name`` (``owner.slug``) with one entry point, called ``entry`` or
        like its slug."""
        owner, _, slug = name.partition(".")
        module = f"vth.community_{owner}.{slug.replace('-', '_')}"
        values = classes or ("Whole",)
        points = "".join(
            f"{entry or slug}{index or ''} = {module}:{value}\n"
            for index, value in enumerate(values)
        )
        self.install(
            name,
            {f"{module.replace('.', '/')}/__init__.py": source},
            f"[vector_trading.execution]\n{points}",
        )

    def ran(self) -> list[str]:
        """The packages whose code was imported."""
        return sorted(
            name for name in sys.modules if name.startswith("vth.") and name.count(".") == 2
        )


@pytest.fixture
def packages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Packages]:
    folder = tmp_path / "site"
    folder.mkdir()
    monkeypatch.syspath_prepend(str(folder))
    yield Packages(folder)
    for name in [name for name in sys.modules if name.partition(".")[0] == "vth"]:
        del sys.modules[name]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


def refused(home: Path, algo: str, *named: str, **changes: Any) -> ExecutionPluginError:
    """A live run of ``algo`` is ``EXEC_PLUGIN`` and names each package of ``named``; it leaves no plan
    row, no audit row and no order."""
    with pytest.raises(ExecutionPluginError) as caught:
        execute(home, parent(algo, **changes), dry_run=False, cap=CAP)
    error = caught.value
    for name in named:
        assert f"'{name}'" in str(error), str(error)
    no_order(home, error.service)  # type: ignore[attr-defined]
    return error


def no_order(home: Path, service: ConnectorService) -> None:
    assert writes(service) == 0 and service.audit(TARGET).read() == []
    assert not journal_path(home, "fake", "main").exists()


def sizes(home: Path, algo: str, **changes: Any) -> list[str]:
    """The quantities a live run of ``algo`` sends; every one reaches the fake connector once."""
    report, service = execute(home, parent(algo, **changes), dry_run=False, cap=CAP)
    assert report["state"] == "DONE", report["errors"]
    assert writes(service) == len(report["slices"])
    return [row["qty"] for row in report["slices"]]


BROKEN = {
    "raises": "raise RuntimeError('no')\n",
    "needs a module": "import a_module_nobody_has\n",
    "reads a clock": "import time\n",
    "is no Python": "def (:\n",
    "exits": "import sys\nsys.exit(3)\n",
    "is interrupted": "class Stop(BaseException): pass\nraise Stop\n",
    "has another revision": whole("alpha").replace("= EXEC_CONTRACT_REVISION", "= 2"),
    "has no class": "X = 1\n",
    "is called market": whole("market"),
}


# ---------------------------------------------------------------------- a broken package


@pytest.mark.parametrize("why", BROKEN)
def test_a_good_package_runs_beside_a_broken_one(packages: Packages, home: Path, why: str) -> None:
    """``alpha`` is broken and ``iceberg`` is not: 10 with a clip of 2 is 5 slices of 2."""
    packages.add("ann.iceberg", ICEBERG, "IcebergAlgo")
    packages.add("abe.alpha", BROKEN[why])
    refused(home, "alpha", "abe.alpha")
    order = {"qty": Decimal(10), "options": {"clip_qty": "2"}}
    assert sizes(home, "iceberg", **order) == ["2"] * 5
    assert list(discover_algos()) == ["iceberg"]


def test_a_broken_package_claims_every_name_it_declared(packages: Packages, home: Path) -> None:
    """Its entry point is called ``alpha`` and its first algorithm ``one``; the second has no version.
    A healthy package with the name ``one`` cannot have been the one that was meant for sure."""
    second = whole("three").replace("Whole", "Third").replace('"1.0.0"', '""')
    packages.add("abe.alpha", whole("one") + second, "Whole", "Third")
    packages.add("bea.beta", whole("one"))
    packages.add("cid.gamma", whole("two"))
    for name in ("alpha", "one", "three"):
        refused(home, name, "abe.alpha")
    assert sizes(home, "two", qty=Decimal(5)) == ["5"]


def test_an_unknown_name_is_exec_plugin_only_while_a_package_is_broken(
    packages: Packages, home: Path
) -> None:
    packages.add("ann.iceberg", ICEBERG, "IcebergAlgo")
    with pytest.raises(ExecutionParam, match="best-bid-ask, iceberg, limit"):
        get_algo("nobody")
    packages.add("abe.alpha", BROKEN["raises"])
    refused(home, "nobody", "abe.alpha")


@pytest.mark.parametrize("file", ["METADATA", "entry_points.txt"])
@pytest.mark.parametrize("text", [b"\xff\xfe", b"[vector_trading.execution]\njust words\n"])
def test_a_package_with_a_damaged_description_blocks_only_itself(
    packages: Packages, home: Path, file: str, text: bytes
) -> None:
    """A half-finished install: a file of ``alpha`` is unreadable or malformed. Without the list of
    its entry points it cannot run; without a name it is known by its module, as it always was."""
    packages.add("abe.alpha", whole("alpha"))
    packages.add("ann.iceberg", ICEBERG, "IcebergAlgo")
    (packages.folder / "abe.alpha-1.0.0.dist-info" / file).write_bytes(text)
    assert sizes(home, "iceberg", qty=Decimal(10), options={"clip_qty": "2"}) == ["2"] * 5
    if file == "METADATA":
        assert sizes(home / "alpha", "alpha", qty=Decimal(5)) == ["5"]
    else:
        refused(home / "alpha", "alpha", "abe.alpha")


# ---------------------------------------------------------------------- one name, two packages


@pytest.mark.parametrize("first", ["ann", "bob"])
def test_two_packages_with_one_name_are_both_refused(
    packages: Packages, home: Path, first: str
) -> None:
    """In both load orders. The other algorithm of the second package still runs."""
    also = whole("two").replace("Whole", "Two")
    packages.add("ann.a", whole("one"), entry="a" if first == "ann" else "z")
    packages.add("bob.b", whole("one") + also, "Whole", "Two", entry="m")
    refused(home, "one", "ann.a", "bob.b")
    assert sizes(home, "two", qty=Decimal(5)) == ["5"]
    with pytest.raises(ExecutionParam):
        get_algo("nobody")


def test_an_algorithm_may_have_another_name_than_its_entry_point(
    packages: Packages, home: Path
) -> None:
    packages.add("ann.a", whole("one"), entry="two")
    packages.add("bob.b", whole("two"), entry="one")
    assert sizes(home, "one", qty=Decimal(5)) == sizes(home / "2", "two", qty=Decimal(5)) == ["5"]


# ---------------------------------------------------------------------- the core's names


def three_broken(packages: Packages) -> None:
    packages.add("abe.alpha", BROKEN["raises"])
    packages.add("bea.market", whole("market"))
    packages.add("cid.limit", BROKEN["needs a module"])


def test_market_closes_a_position_beside_three_broken_packages(
    packages: Packages, home: Path
) -> None:
    three_broken(packages)
    order = {"qty": Decimal(5), "side": Side.SELL}
    assert sizes(home, "market", **order) == ["5"]
    limit = {"qty": Decimal(5), "limit_price": Decimal(31_000)}
    with pytest.raises(ExecutionUnfilled) as caught:
        execute(home / "limit", parent("limit", **limit), dry_run=False, cap=CAP)
    assert [row["plan_status"] for row in caught.value.details["slices"]] == ["sent"]
    assert packages.ran() == []


@pytest.mark.parametrize("name", ["market", "limit"])
def test_nobody_can_take_market_or_limit(packages: Packages, home: Path, name: str) -> None:
    """Not even an official package, and the try blocks nothing else."""
    packages.add(f"equitysi.{name}", whole(name))
    packages.add("ann.a", whole("one"))
    assert get_algo(name) is BUILTIN_ALGOS[name]
    assert list(discover_algos()) == ["one"]
    assert sizes(home, "one", qty=Decimal(5)) == ["5"]


OFFICIAL = ("twap", "vwap", "best-bid-ask")


@pytest.mark.parametrize("name", OFFICIAL)
def test_the_core_algorithm_runs_while_the_core_has_it(
    packages: Packages, home: Path, name: str
) -> None:
    packages.add(f"equitysi.{name}", whole(name))
    packages.add(f"someone.{name}", whole(name))
    packages.add("ann.a", whole("one"))
    with in_core(stand_in(name)):
        assert get_algo(name) is BUILTIN_ALGOS[name]
        assert packages.ran() == []
        assert list(discover_algos()) == ["one"]
        if name == "twap":
            order = {"qty": Decimal("0.010"), "window": THREE}
            assert sizes(home, name, **order) == ["0.003", "0.003", "0.004"]


@pytest.mark.parametrize("other", [False, True])
@pytest.mark.parametrize("official", [False, True])
@pytest.mark.parametrize("name", OFFICIAL)
def test_an_algorithm_that_left_the_core_runs_from_its_official_package_only(
    packages: Packages,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    official: bool,
    other: bool,
) -> None:
    monkeypatch.delitem(BUILTIN_ALGOS, name, raising=False)
    if official:
        packages.add(f"equitysi.{name}", whole(name))
    if other:
        packages.add(f"someone.{name}", whole(name))
    if official:
        assert sizes(home, name, qty=Decimal(5)) == ["5"]
        assert type(get_algo(name)).__module__.startswith("vth.community_equitysi.")
    elif other:
        refused(home, name, f"someone.{name}")
    else:
        with pytest.raises(ExecutionParam):
            get_algo(name)


# ---------------------------------------------------------------------- the touch


class Touch(seam.FixedSource):
    """A touch of 100.00 to 100.05 that is ``age`` seconds old at every reading."""

    age = 0

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        sides = (Decimal("100.00"), Decimal("100.05"), Decimal(1), Decimal(1))
        quote = Quote("BTCUSDT", *sides, at - timedelta(seconds=self.age))
        return Snapshot(at, CONSTRAINTS, quote, (), Decimal("100.02"))


def touching(
    packages: Packages, monkeypatch: pytest.MonkeyPatch, *, age: int, declared: str
) -> None:
    packages.add("ann.joins", TOUCH.replace("# needs_touch", declared), "Joins")
    monkeypatch.setattr(Touch, "age", age)
    monkeypatch.setattr(seam, "FixedSource", Touch)


def test_an_algorithm_that_needs_the_touch_sends_on_a_young_quote(
    packages: Packages, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    touching(packages, monkeypatch, age=5, declared="needs_touch = True")
    with pytest.raises(ExecutionUnfilled) as caught:  # it rests at the bid
        execute(home, parent("joins", qty=Decimal(5)), dry_run=False, cap=CAP)
    report = caught.value.details
    assert report["profile"] == "touch"
    assert [(row["qty"], row["price"]) for row in report["slices"]] == [("5", "100.00")]
    assert report["slices"][0]["plan_status"] == "sent"


def test_an_algorithm_that_needs_the_touch_sends_nothing_on_an_old_quote(
    packages: Packages, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    touching(packages, monkeypatch, age=6, declared="needs_touch = True")
    report, service = execute(home, parent("joins", qty=Decimal(5)), dry_run=False, cap=CAP)
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["code"] == "EXEC_NO_QUOTE"
    assert report["errors"][0]["details"]["reason"] == "stale"
    assert writes(service) == 0


@pytest.mark.parametrize("declared", ["pass", "needs_touch = False"])
@pytest.mark.parametrize("rule", ["TOUCH_JOIN", "TOUCH_TAKE", "TOUCH_CLAMPED"])
def test_a_touch_price_without_the_declaration_is_refused_before_the_plan_row(
    packages: Packages, home: Path, monkeypatch: pytest.MonkeyPatch, declared: str, rule: str
) -> None:
    monkeypatch.setattr(sys.modules[__name__], "TOUCH", TOUCH.replace("TOUCH_JOIN", rule))
    touching(packages, monkeypatch, age=0, declared=declared)
    refused(home, "joins", "ann.joins", qty=Decimal(5))


@pytest.mark.parametrize("value", ["1", "None", "'yes'"])
def test_needs_touch_is_true_or_false(packages: Packages, home: Path, value: str) -> None:
    packages.add("ann.joins", TOUCH.replace("# needs_touch", f"needs_touch = {value}"), "Joins")
    assert refused(home, "joins", "ann.joins").details["reason"] == "needs_touch"


# ---------------------------------------------------------------------- a plugin needs no private name


@pytest.mark.parametrize("name", sorted(BUILTIN_ALGOS))
def test_a_copy_of_a_built_in_with_another_name_passes_the_checker(
    packages: Packages, name: str
) -> None:
    from vector_trading.extensions.testing import check_algo

    file = BUILT_IN_FILES / f"{name.replace('-', '_')}.py"
    source = file.read_text(encoding="utf-8").replace(f'name = "{name}"', 'name = "a-copy"')
    packages.add("ann.a", source, type(BUILTIN_ALGOS[name]).__name__)
    algo = get_algo("a-copy")
    check_algo(algo)
    assert getattr(algo, "needs_touch", False) is (name == "best-bid-ask")


def test_the_public_helpers_are_exported() -> None:
    from vector_trading.connectors import models as venue
    from vector_trading.services import execution
    from vector_trading.services.execution.algos import common

    helpers = [
        "parse_options",
        "check_parent",
        "grid",
        "standard_slices",
        "uniform_weights",
        "vwap_slices",
        "slice_too_small",
        "resolve_standard",
    ]
    for name in helpers:
        assert getattr(execution, name) is getattr(common, name)
    assert (execution.Constraints, execution.Side) == (venue.Constraints, venue.Side)
    assert {*helpers, "Constraints", "Side", "algo_problems"} <= set(execution.__all__)


# ---------------------------------------------------------------------- what vth plugins shows


def test_vth_plugins_shows_a_broken_package_as_broken_and_its_neighbour_as_well(
    packages: Packages,
) -> None:
    from types import SimpleNamespace

    from vector_trading.services.plugin_check import _algo_provides

    packages.add("abe.alpha", BROKEN["raises"])
    packages.add("ann.iceberg", ICEBERG, "IcebergAlgo")
    spec: Any = SimpleNamespace(name="Ann.Iceberg")
    assert _algo_provides(spec, conform=True) == ["iceberg"]
    with pytest.raises(ExecutionPluginError, match=r"'abe\.alpha'"):
        _algo_provides(SimpleNamespace(name="abe-alpha"), conform=True)  # type: ignore[arg-type]


def test_vth_plugins_shows_what_an_official_package_provides_beside_the_core(
    packages: Packages,
) -> None:
    from types import SimpleNamespace

    from vector_trading.services.plugin_check import _algo_provides

    packages.add("equitysi.twap", whole("twap"))
    packages.add("ann.iceberg", ICEBERG, "IcebergAlgo")
    spec: Any = SimpleNamespace(name="equitysi.twap")
    with in_core(stand_in("twap")):
        assert _algo_provides(spec, conform=True) == ["twap"]
        assert list(discover_algos()) == ["iceberg"]
