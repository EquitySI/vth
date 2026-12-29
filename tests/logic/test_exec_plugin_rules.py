"""The rules of installed algorithms, EXE-R12 to EXE-R14 and EXE-R20 to EXE-R22 (Spec 43 section 3), on
the real discovery and the real runtime; a failure starts with the rule. What a rule expects is worked out
here from the packages of the case, never with the code under test."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from exec_algos import SAVED_NAMES, stand_in

from logic import plugin_world as world
from logic.every import Drawn, drawn, every
from logic.exec_adapter import SYMBOL, at, constraints_of
from logic.plugin_world import OWNERS, Package, Shelf, package, price
from vector_trading.connectors.models import Quote
from vector_trading.services.execution.models import Snapshot

Case = dict[str, Any]
#: The names that the packages of a case declare, and one that none does.
NAMES, NOBODY = ("one", "two", "three"), "nobody"
FAILS = ("import", "lint", "last")
OFFICIAL = {name: f"equitysi.{name}" for name in ("twap", "vwap", "best-bid-ask")}


@pytest.fixture(scope="module", autouse=True)
def shelf() -> Iterator[Shelf]:
    global SHELF
    with world.shelf() as SHELF:
        yield SHELF


SHELF: Shelf


def text(rule: str, case: object, expected: object, got: object) -> str:
    return f"{rule}: {case}, expected {expected}, got {got}"


# ---------------------------------------------------------------------- which package runs


def names_of(rng: Drawn) -> tuple[str, ...]:
    first = rng.randint(0, len(NAMES) - 1)
    count = rng.choice((1, 1, 2))
    return tuple(NAMES[(first + step) % len(NAMES)] for step in range(count))


def installed_case(rng: Drawn, fails: Sequence[str]) -> Case:
    """Up to five packages, one of each owner, in any order, and the name that is asked for."""
    owners, found = list(range(len(OWNERS))), []
    for _ in range(rng.randint(0, len(OWNERS))):
        owner = owners.pop(rng.randint(0, len(owners) - 1))
        entry = rng.choice(("door", "door", *NAMES))
        found.append(package(owner, names_of(rng), rng.choice(fails), entry))
    return {"packages": tuple(found), "ask": rng.choice((*NAMES, *NAMES, NOBODY, "door"))}


def sets_with_broken(rng: Drawn) -> Case:
    return installed_case(rng, ("", "", "", *FAILS))


def healthy_sets(rng: Drawn) -> Case:
    return installed_case(rng, ("",))


def owners_of(case: Case) -> tuple[list[Package], list[Package], list[Package]]:
    """The healthy packages that declare the name of the case, the broken ones that claim it, and all
    broken ones."""
    broken = [item for item in case["packages"] if item.fails]
    healthy = [item for item in case["packages"] if not item.fails and case["ask"] in item.names]
    return healthy, [item for item in broken if case["ask"] in item.claims], broken


def check_run(rule: str, case: Case) -> None:
    """The one healthy package of the name runs, and is seen by its number of orders; any other name is
    refused before the plan row, and the refusal names who is in the way."""
    healthy, claiming, broken = owners_of(case)
    got = world.run(SHELF, case["packages"], case["ask"])
    if len(healthy) == 1 and not claiming:
        orders = OWNERS.index(healthy[0].dist) + 1
        assert (got.end, len(got.sent)) == ("DONE", orders), text(rule, case, orders, got)
        assert sum(map(Decimal, got.sent)) == 10, text(rule, case, "10 in all", got)
        return
    refused = "EXEC_PLUGIN" if claiming or healthy or broken else "EXEC_PARAM"
    assert (got.end, got.nothing) == (refused, True), text(rule, case, refused, got)
    if claiming or not healthy:
        named = claiming or broken
        assert not named or any(f"'{item.dist}'" in got.message for item in named), text(
            rule, case, named, got
        )
    else:
        assert all(f"'{item.dist}'" in got.message for item in healthy), text(
            rule, case, healthy, got
        )


ICEBERG = package(4, ["iceberg"])  # five slices of 2
ALPHA = package(0, ["alpha"], "import", "alpha")


@every(
    drawn(sets_with_broken),
    {"packages": (ALPHA, ICEBERG), "ask": "iceberg"},
    {"packages": (ALPHA, ICEBERG), "ask": "alpha"},
    {"packages": (ALPHA, ICEBERG), "ask": NOBODY},
)
def test_exe_r20_a_broken_package_stops_only_a_run_of_a_name_it_claims(case: Case) -> None:
    check_run("EXE-R20", case)


def test_exe_r20_the_healthy_neighbour_sends_five_slices_of_2() -> None:
    """The example of the rule."""
    assert world.run(SHELF, (ALPHA, ICEBERG), "iceberg").sent == ["2"] * 5


A, B = package(0, ["one"]), package(1, ["two"])
BOTH = package(1, ["one", "two"])


@every(
    drawn(healthy_sets),
    {"packages": (A, B), "ask": "one"},
    {"packages": (A, BOTH), "ask": "one"},
    {"packages": (BOTH, A), "ask": "one"},
    {"packages": (A, BOTH), "ask": "two"},
)
def test_exe_r21_a_name_that_two_packages_declare_runs_from_neither(case: Case) -> None:
    check_run("EXE-R21", case)
    turned = case | {"packages": case["packages"][::-1]}
    check_run("EXE-R21", turned)


# ---------------------------------------------------------------------- the names of the core


def core_case(rng: Drawn) -> Case:
    """Packages that are broken, or that take a name of the core, beside a run of a built-in."""
    found = []
    for owner in range(rng.randint(1, 4)):
        names = [rng.choice((*SAVED_NAMES, *NAMES))]
        entry = rng.choice(("door", *SAVED_NAMES))
        found.append(package(owner, names, rng.choice(("", *FAILS)), entry))
    return {
        "packages": tuple(found),
        "side": rng.choice(("BUY", "SELL")),
        "qty": rng.randint(10, 60),
        "dry_run": rng.choice((False, False, True)),
    }


THREE = tuple(package(owner, ["market"], fails, "market") for owner, fails in enumerate(FAILS))


@pytest.mark.parametrize("algo", SAVED_NAMES)
def test_exe_r22_a_built_in_run_loads_no_package(algo: str) -> None:
    @every(
        drawn(core_case), {"packages": THREE, "side": "SELL", "qty": 5 if algo == "market" else 10}
    )
    def holds(case: Case) -> None:
        world.forget()
        order = {"stop": 180} | {key: item for key, item in case.items() if key != "packages"}
        order |= {"limit": 10_500 if case["side"] == "BUY" else 9_500} if algo == "limit" else {}
        order["built_in"] = stand_in(algo)
        got = world.run(SHELF, case["packages"], algo, **order)
        assert (got.asked, world.imported()) == (0, []), text("EXE-R22", case, "none loaded", got)
        alone = world.run(SHELF, (), algo, **order)
        assert got == alone, text("EXE-R22", case, alone, got)
        assert got.end in ("DONE", "PLANNED"), text("EXE-R22", case, "a whole run", got)
        if algo == "market":
            assert got.sent == [str(case["qty"])], text("EXE-R22", case, "1 child", got)

    holds()


#: Every state of a name that belongs to an official package: is it in the core, and what is installed?
OFFICIAL_STATES = [
    (in_core, official, other, turned)
    for in_core in (True, False)
    for official in (None, "", "import", "last")
    for other in (None, "", "import", "last")
    for turned in (False, True)
]


@pytest.mark.parametrize("name", OFFICIAL)
def test_exe_r12_a_name_of_the_core_runs_from_the_core_or_its_official_package(name: str) -> None:
    assert len(set(OFFICIAL_STATES)) == 2 * 4 * 4 * 2
    for state in OFFICIAL_STATES:
        check_official(name, *state)


def check_official(
    name: str, in_core: bool, official: str | None, other: str | None, turned: bool
) -> None:
    installed = []
    if official is not None:
        installed.append(Package(OFFICIAL[name], (name,), official, name, ("market",) * 2))
    if other is not None:
        installed.append(Package(f"someone.{name}", (name,), other, name, ("market",) * 3))
    case = installed[::-1] if turned else installed
    world.forget()
    core = {"built_in": stand_in(name)} if in_core else {"without": (name,)}
    got = world.run(SHELF, case, name, **core, stop=180)
    if in_core:
        assert (got.asked, world.imported()) == (0, []), text("EXE-R12", case, "the core", got)
        alone = world.run(SHELF, (), name, **core, stop=180)
        assert got == alone, text("EXE-R12", case, alone, got)
        if name == "twap":
            assert got.sent == ["3", "3", "4"], text("EXE-R12", case, "3, 3, 4", got)
    elif official == "":
        assert (got.end, len(got.sent)) == ("DONE", 2), text("EXE-R12", case, "the official", got)
    else:
        refused = "EXEC_PLUGIN" if installed else "EXEC_PARAM"
        assert (got.end, got.nothing) == (refused, True), text("EXE-R12", case, refused, got)


# ---------------------------------------------------------------------- the touch


class Touches:
    """A market whose touch in minute k is the touch k of the case: bid, spread and age, or none."""

    def __init__(self, touches: Sequence[Any]) -> None:
        self.rules, self.touches = constraints_of(world.ORDER), touches

    async def constraints(self, *_: Any) -> Any:
        return self.rules

    async def history(self, *_: Any, **__: Any) -> tuple[()]:
        return ()

    async def snapshot(self, target: str, symbol: str, moment: Any) -> Snapshot:
        touch, quote = self.touches[(moment - at(0)) // timedelta(minutes=1)], None
        if touch is not None:
            bid, spread, age = touch
            sides = Decimal(price(bid)), Decimal(price(bid + spread))
            stamp = moment - timedelta(milliseconds=age)
            quote = Quote(SYMBOL, *sides, Decimal(1), Decimal(1), stamp)
        return Snapshot(moment, self.rules, quote, (), Decimal(100))


def touch_case(rng: Drawn) -> Case:
    """A touch for each minute of up to five slices, one a minute; most are usable, so that later ones are
    reached."""
    touches: list[Any] = []
    for _ in range(5):
        kind = rng.randint(0, 19)
        spread = rng.choice((0, -1, -5)) if kind == 0 else rng.randint(1, 50)
        age = rng.choice((0, 0, 1_000, 4_999, 5_000)) if kind > 2 else rng.randint(4_990, 5_010)
        if kind == 3:
            age = rng.randint(5_001, 60_000)
        touches.append(None if kind == 4 else (rng.randint(60, 20_000), spread, age))
    algo = rng.choice(("best-bid-ask", "joins"))
    rules = tuple(
        rng.choice(("touch-join", "touch-take", "touch-clamped", "market"))
        for _ in range(rng.randint(1, 5))
    )
    return {"algo": algo, "touches": touches, "rules": rules, "side": rng.choice(("BUY", "SELL"))}


def unusable(touch: Any) -> str | None:
    if touch is None:
        return "missing"
    bid, spread, age = touch
    if bid <= 0 or spread <= 0:
        return "inverted"
    return "stale" if age > 5_000 else None


FIVE_OLD = {"algo": "joins", "rules": ("touch-join",), "side": "BUY"}


@every(
    drawn(touch_case, 128),
    FIVE_OLD | {"touches": [(10_000, 5, 5_000)] * 5},
    FIVE_OLD | {"touches": [(10_000, 5, 6_000)] * 5},
)
def test_exe_r13_no_child_without_a_young_touch(case: Case) -> None:
    """Both an installed algorithm and the built-in one: each child has a touch of its own, and the first
    slice without a usable one ends the run."""
    joins = Package("ann.joins", ("joins",), "", "joins", case["rules"], "needs_touch = True")
    slices = len(case["rules"]) if case["algo"] == "joins" else 5
    market = Touches(case["touches"])
    order = {"side": case["side"], "stop": 60 * slices}
    built_in = None if case["algo"] == "joins" else stand_in(case["algo"])
    got = world.run(SHELF, (joins,), case["algo"], market=market, built_in=built_in, **order)
    reasons = [unusable(touch) for touch in case["touches"][:slices]]
    good = next((index for index, reason in enumerate(reasons) if reason), slices)
    expected = ("DONE", None) if good == slices else ("EXEC_NO_QUOTE", reasons[good])
    assert (got.end, got.reason) == expected, text("EXE-R13", case, expected, got)
    assert len(got.sent) == good, text("EXE-R13", case, f"{good} children", got)
    if case["algo"] == "joins":
        for rule, touch, sent in zip(case["rules"], case["touches"], got.prices, strict=False):
            bid, spread, _ = touch
            own_side = (rule != "touch-take") == (case["side"] == "BUY")
            wanted = "None" if rule == "market" else price(bid if own_side else bid + spread)
            assert sent == wanted, text("EXE-R13", case, wanted, got)


RULES = ("market", "limit", "touch-join", "touch-take", "touch-clamped")


def plan_case(rng: Drawn) -> Case:
    rules = tuple(rng.choice(("market", "limit", *RULES)) for _ in range(rng.randint(1, 5)))
    return {
        "rules": rules,
        "touch": rng.choice(("", "needs_touch = False", "needs_touch = True")),
        "side": rng.choice(("BUY", "SELL")),
        "built_in": rng.choice((False, False, True)),
        "dry_run": rng.choice((False, False, True)),
    }


JOIN = {"rules": ("touch-join",), "side": "BUY", "built_in": False, "dry_run": False}


@every(
    drawn(plan_case),
    JOIN | {"touch": "needs_touch = True"},
    JOIN | {"touch": ""},
    JOIN | {"touch": "", "built_in": True},
)
def test_exe_r14_a_touch_price_is_planned_only_by_an_algorithm_that_needs_the_touch(
    case: Case,
) -> None:
    """An algorithm of the core is held to it too; its refusal blames no package."""
    item = Package("ann.plans", ("plans",), "", "plans", case["rules"], case["touch"])
    built_in = SHELF.entry(item).load()()[0] if case["built_in"] else None
    order = {"side": case["side"], "dry_run": case["dry_run"], "built_in": built_in}
    got = world.run(SHELF, (item,), "plans", **order)
    if case["touch"].endswith("True") or not any("touch" in rule for rule in case["rules"]):
        end = "PLANNED" if case["dry_run"] else "DONE"
        assert (got.end, len(got.sent)) == (end, len(case["rules"])), text(
            "EXE-R14", case, end, got
        )
        return
    refused = ("EXEC_PARAM" if case["built_in"] else "EXEC_PLUGIN", "needs_touch")
    assert (got.end, got.reason) == refused, text("EXE-R14", case, refused, got)
    assert got.nothing, text("EXE-R14", case, "no plan row and no order", got)


def test_the_cases_reach_every_answer() -> None:
    """The generators above are no use if they draw one answer only."""
    import random

    def draw(case: Any, size: int = 64) -> list[Case]:
        rng = random.Random(1196)  # noqa: S311 - repeatable cases, no secret
        return [case(Drawn(rng.randbytes(size))) for _ in range(2_000)]

    seen = {"runs beside a broken one": 0, "claimed": 0, "nobody's": 0}
    for case in draw(sets_with_broken):
        healthy, claiming, broken = owners_of(case)
        seen["claimed"] += bool(claiming)
        seen["runs beside a broken one"] += len(healthy) == 1 and not claiming and bool(broken)
        seen["nobody's"] += not healthy and not claiming
    healthy_counts = [len(owners_of(case)[0]) for case in draw(healthy_sets)]
    seen["two packages"] = sum(count > 1 for count in healthy_counts)
    seen["one package"] = healthy_counts.count(1)
    reasons = [unusable(touch) for case in draw(touch_case, 128) for touch in case["touches"][:1]]
    seen |= {str(reason): reasons.count(reason) for reason in set(reasons)}
    assert {"None", "missing", "inverted", "stale"} <= set(seen)
    assert min(seen.values()) >= 40, seen
