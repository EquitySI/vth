"""Spec 35 section 12: external execution algorithms, the seam checks and ``lint_algo``.

The fixture modules live in ``exec_plugins/``; each test puts that folder (and, for generated
hostile modules, ``tmp_path``) on ``sys.path`` and patches ``plugins._entry_points``. Orders go
through the fake connector in a temporary home; nothing here touches a network.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from collections.abc import Iterator
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from exec_algos import TEST_ALGOS, in_core

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Constraints, Side
from vector_trading.connectors.service import ConnectorService
from vector_trading.extensions.testing import ExtensionCheckError, check_algo
from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    EXEC_MAX_CONTRACT_REVISION,
    ExecutionParam,
    ExecutionPluginError,
    ExecutionRuntime,
    ExecutionUnfilled,
    FakeClock,
    Finish,
    ParentOrder,
    ParentState,
    Send,
    Snapshot,
    Wait,
    Window,
    builtin_algos,
    discover_algos,
    get_algo,
    lint_algo,
    plugins,
    run_algo,
)
from vector_trading.services.execution.journal import journal_path

FIXTURES = Path(__file__).resolve().parent / "exec_plugins"
T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
TARGET = "fake:main"
CREDS = {"api_key": "public-key-1234", "api_secret": "MARKER-plugin-api-s3cr3t"}
CONSTRAINTS = Constraints(
    symbol="BTCUSDT",
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    max_qty=Decimal("1000"),
    min_notional=Decimal("10"),
)
WINDOW = Window(T0, T0 + timedelta(minutes=30), None)
MARKERS = ("MARKER-plugin-s3cr3t-9f2e", "MARKER-plugin-api-s3cr3t", "Traceback", 'File "')


# ---------------------------------------------------------------------- harness


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fixture folder on ``sys.path``, no installed entry point, no module left behind."""
    monkeypatch.syspath_prepend(str(FIXTURES))
    monkeypatch.setattr(plugins, "_entry_points", list)
    monkeypatch.setattr(plugins, "_packages", {})
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        if name.startswith(("xp_", "hx_")):
            del sys.modules[name]


def installed(value: str) -> Any:
    """The distribution of an entry point value: named as its top module, whose files it lists."""
    top = value.partition(":")[0].partition(".")[0]
    files = [
        path
        for folder in map(Path, sys.path)
        for path in [folder / f"{top}.py", *(folder / top).rglob("*.py")]
        if top and path.is_file()
    ]
    return SimpleNamespace(name=top, files=files or [Path(top)], locate_file=Path)


def use(monkeypatch: pytest.MonkeyPatch, *values: str) -> None:
    """Install entry points ``name=value`` in the given order."""
    entries = []
    for index, value in enumerate(values):
        entry = EntryPoint(name=f"ep{index}", value=value, group=plugins.ENTRY_POINT_GROUP)
        vars(entry)["dist"] = installed(value)
        entries.append(entry)
    monkeypatch.setattr(plugins, "_entry_points", lambda: entries)


def hostile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, source: str) -> str:
    """Write one generated module ``hx_<name>`` into ``tmp_path`` and put it on ``sys.path``."""
    module = f"hx_{name}"
    (tmp_path / f"{module}.py").write_text(source, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    return module


GOOD_BASE = "from xp_good import HalvesAlgo\n"


def refused(run: str = "nobody", **expected: str) -> ExecutionPluginError:
    """The error of the refused package, as a run of the algorithm ``run`` gets it."""
    assert expected.get("algo", run) not in discover_algos()
    with pytest.raises(ExecutionPluginError) as caught:
        get_algo(run)
    error = caught.value
    assert error.code == "EXEC_PLUGIN"
    for key, value in expected.items():
        assert error.details[key] == value, error.details
    assert set(error.details) <= {"package", "algo", "reason"}
    text = str(error) + json.dumps(error.to_dict())
    for marker in MARKERS:
        assert marker not in text
    assert error.__cause__ is None
    return error


def snap(at: datetime, reference: Decimal | None = None) -> Snapshot:
    return Snapshot(
        at=at, constraints=CONSTRAINTS, quote=None, history=(), reference_price=reference
    )


class MemoryFake(FakeConnector):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)


class FixedSource:
    """Fixed constraints and reference price, no touch, no history."""

    async def constraints(self, target: str, symbol: str) -> Constraints:
        del target, symbol
        return CONSTRAINTS

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[()]:
        del target, symbol, before
        return ()

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        del target, symbol
        return snap(at, Decimal("31000"))


async def make_service(home: Path, clock: FakeClock, cap: Decimal | None) -> ConnectorService:
    service = ConnectorService(
        home,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": MemoryFake},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET, environment="sandbox", fields=CREDS, max_order_value=cap, caps_currency="USDT"
    )
    await service.auth(TARGET)
    return service


def parent(algo: str = "xp-halves", **changes: Any) -> ParentOrder:
    values: dict[str, Any] = {
        "parent_id": "plug-1",
        "account": TARGET,
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "qty": Decimal("0.301"),
        "limit_price": None,
        "window": WINDOW,
        "algo": algo,
        "options": {},
    }
    values.update(changes)
    return ParentOrder(**values)


def execute(
    home: Path,
    order: ParentOrder,
    *,
    dry_run: bool = True,
    cap: Decimal | None = Decimal("100000"),
    before: Any = None,
) -> tuple[Any, ConnectorService]:
    """Run one parent through the real runtime and service over the in-memory fake."""

    async def go() -> tuple[Any, ConnectorService]:
        clock = FakeClock(T0)
        service = await make_service(home, clock, cap)
        if before is not None:
            before(service)
        engine = ExecutionRuntime(service, FixedSource(), clock, clock.sleep_until, home)
        try:
            return await engine.run(order, dry_run=dry_run), service
        except Exception as error:
            error.service = service  # type: ignore[attr-defined]
            raise

    return asyncio.run(go())


def writes(service: ConnectorService) -> int:
    venue: Any = service._open.get(TARGET)
    return 0 if venue is None else int(venue.transport.writes)


def sent_audit(service: ConnectorService) -> list[dict[str, Any]]:
    return [row for row in service.audit(TARGET).read() if row.get("sent")]


# ---------------------------------------------------------------------- discovery


@pytest.mark.parametrize("value", ["xp_good:ALGORITHM", "xp_good:HalvesAlgo", "xp_good:algorithms"])
def test_a_fixture_package_loads_in_each_entry_point_shape(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    use(monkeypatch, value)
    found = discover_algos()
    assert list(found) == ["xp-halves"]
    assert found["xp-halves"].version == "1.0.0"
    assert plugins.algo_package("xp-halves") == "xp_good"
    assert plugins.algo_package("market") == "builtin"
    assert get_algo("xp-halves").name == "xp-halves"


def test_discovery_is_sorted_by_name_and_repeatable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = hostile(
        tmp_path, monkeypatch, "aaa", GOOD_BASE + "class A(HalvesAlgo):\n    name = 'aaa'\n"
    )
    use(monkeypatch, "xp_good:HalvesAlgo", f"{other}:A")
    assert list(discover_algos()) == ["aaa", "xp-halves"]
    assert list(discover_algos()) == ["aaa", "xp-halves"]


def test_the_package_is_the_distribution_name_when_there_is_one() -> None:
    entry = EntryPoint(name="xa", value="xp_good:algorithms", group=plugins.ENTRY_POINT_GROUP)
    assert plugins._entry_package(entry) == "xp_good"
    named = SimpleNamespace(
        name="xa", value=entry.value, dist=SimpleNamespace(name="vector-trading-exec")
    )
    assert plugins._entry_package(named) == "vector-trading-exec"  # type: ignore[arg-type]


def test_the_good_algorithm_runs_against_the_fake_through_run_algo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, "xp_good:algorithms")
    algo = discover_algos()["xp-halves"]
    middle = T0 + timedelta(minutes=15)
    snapshots = [
        snap(T0, Decimal("31000")),
        snap(T0 + timedelta(minutes=1)),
        snap(middle),
        snap(middle + timedelta(minutes=1)),
    ]
    first = run_algo(algo, parent(), snapshots)
    assert [type(item) for item in first] == [Send, Wait, Send, Finish]
    assert [item.child.qty for item in first if isinstance(item, Send)] == [
        Decimal("0.150"),
        Decimal("0.151"),
    ]
    assert run_algo(algo, parent(), snapshots) == first


def test_an_algorithm_of_revision_2_runs_without_a_profile_as_one_of_revision_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    said = []
    for value in ("xp_good:HalvesAlgo", "xp_steps:StepsAlgo"):
        use(monkeypatch, value)
        home = tmp_path / value.partition(":")[0]
        report, service = execute(home, parent(), dry_run=False)
        assert report["state"] == "DONE" and writes(service) == 2
        journal = journal_path(home, "fake", "main").read_text(encoding="utf-8")
        said.append(json.dumps(report) + journal)
    assert discover_algos()["xp-halves"].contract_revision == 2
    assert said[1].replace("xp_steps", "xp_good") == said[0]


def test_the_revision_of_a_class_without_next_step_stays_1() -> None:
    """The released algorithms take theirs from this name, and their manifests say 1."""
    assert (EXEC_CONTRACT_REVISION, EXEC_MAX_CONTRACT_REVISION) == (1, 2)
    assert {algo.contract_revision for algo in builtin_algos().values()} == {1}
    assert importlib.import_module("xp_good").HalvesAlgo.contract_revision == 1


def test_the_file_of_next_step_is_read_by_the_lint_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    step = "import random\n\n\ndef next_step(self, view):\n    return random.choice([1, 2])\n"
    module = importlib.import_module(hostile(tmp_path, monkeypatch, "elsewhere", step))
    steps = importlib.import_module("xp_steps").StepsAlgo
    body = {"next_step": module.next_step, "__module__": steps.__module__}
    borrowed: Any = type("Borrowed", (steps,), body)
    with pytest.raises(ExtensionCheckError, match="imports random"):
        check_algo(borrowed)
    check_algo(steps)
    borrowed.contract_revision = 1  # nothing calls it, so it is not read
    check_algo(borrowed)


def test_an_algorithm_receives_no_service_connector_clock_or_sleeper() -> None:
    """A direct-submit attempt has nothing to submit with: only (snapshot, state) arrive."""
    allowed = {"at", "constraints", "quote", "history", "reference_price"}
    assert {item.name for item in fields(Snapshot)} == allowed
    assert {item.name for item in fields(ParentState)} == {
        "parent",
        "attempt",
        "children",
        "filled_qty",
        "remaining_qty",
        "next_index",
    }


# ---------------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("value", "reason", "algo", "words"),
    [
        ("xp_bad_revision:NextRevision", "contract_revision", "xp-next",
         ("xp_bad_revision", "contract_revision 3", "implements 1 to 2")),
        ("xp_bad_revision:NoNextStep", "method", "xp-no-next-step",
         ("xp_bad_revision", "no callable next_step")),
        ("xp_bad_builtin:FakeTwap", "reserved", "twap", ("xp_bad_builtin", "'twap'")),
        ("xp_bad_httpx:Fetching", "lint", None, ("xp_bad_httpx", "imports httpx")),
        ("xp_bad_submit:Submitting", "lint", None,
         ("xp_bad_submit", "imports vector_trading.connectors")),
        ("xp_bad_random:Shuffled", "lint", None, ("xp_bad_random", "imports random")),
        ("xp_bad_raises:anything", "import", None, ("xp_bad_raises", "RuntimeError")),
        ("xp_missing_module:X", "import", None, ("xp_missing_module", "ModuleNotFoundError")),
    ],
)  # fmt: skip
def test_a_broken_package_is_exec_plugin(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    reason: str,
    algo: str | None,
    words: tuple[str, ...],
) -> None:
    use(monkeypatch, value)
    expected = {"reason": reason, "package": value.partition(":")[0]}
    if algo is not None:
        expected["algo"] = algo
    error = refused(**expected)
    if algo is None:
        assert "algo" not in error.details
    for word in words:
        assert word in str(error)


@pytest.mark.parametrize("module", ["xp_bad_httpx", "xp_bad_submit", "xp_bad_random"])
def test_a_lint_refusal_runs_none_of_the_package(
    monkeypatch: pytest.MonkeyPatch, module: str
) -> None:
    use(monkeypatch, f"{module}:anything")
    refused(reason="lint")
    assert module not in sys.modules


def test_a_float_quantity_passes_discovery_and_fails_in_the_core_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, "xp_float:FloatAlgo")
    algo = discover_algos()["xp-float"]
    snapshot = snap(T0, Decimal("31000"))
    with pytest.raises(TypeError, match="Decimal"):
        run_algo(algo, parent("xp-float"), [snapshot])


def test_a_collision_between_two_packages_names_both(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    twin = hostile(tmp_path, monkeypatch, "twin", GOOD_BASE + "ALGORITHM = HalvesAlgo()\n")
    use(monkeypatch, "xp_good:algorithms", f"{twin}:ALGORITHM")
    error = refused("xp-halves", reason="collision", algo="xp-halves", package=twin)
    assert "'xp_good'" in str(error) and f"'{twin}'" in str(error)


def test_a_collision_inside_one_package_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, "xp_good:algorithms", "xp_good:HalvesAlgo")
    refused(reason="collision", algo="xp-halves", package="xp_good")


ATTRIBUTE_CASES = {
    "upper_name": ("name = 'Bad'", "name"),
    "underscore_name": ("name = 'bad_name'", "name"),
    "empty_name": ("name = ''", "name"),
    "newline_name": ("name = 'bad\\nname'", "name"),
    "int_name": ("name = 5", "name"),
    "str_subclass_name": ("class S(str): pass\n    name = S('sub')", "name"),
    "empty_version": ("version = '  '", "version"),
    "int_version": ("version = 1", "version"),
    "bool_revision": ("contract_revision = True", "contract_revision"),
    "str_revision": ("contract_revision = '1'", "contract_revision"),
    "zero_revision": ("contract_revision = 0", "contract_revision"),
    "list_schema": ("options_schema = ['clip']", "options_schema"),
    "upper_option": ("options_schema = {'Clip': 'int'}", "options_schema"),
    "dash_option": ("options_schema = {'clip-qty': 'int'}", "options_schema"),
    "float_kind": ("options_schema = {'clip': 'float'}", "options_schema"),
    "int_key": ("options_schema = {1: 'int'}", "options_schema"),
    "plan_not_callable": ("plan = None", "method"),
    "history_not_callable": ("plan_with_history = 3", "method"),
}


@pytest.mark.parametrize("case", sorted(ATTRIBUTE_CASES))
def test_every_declared_attribute_is_checked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    line, reason = ATTRIBUTE_CASES[case]
    source = GOOD_BASE + f"class Bad(HalvesAlgo):\n    {line}\n"
    module = hostile(tmp_path, monkeypatch, case, source)
    use(monkeypatch, f"{module}:Bad")
    error = refused(reason=reason, package=module)
    assert "\n" not in str(error)


def test_a_wrong_revision_names_the_package_and_both_numbers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = hostile(
        tmp_path,
        monkeypatch,
        "rev0",
        GOOD_BASE + "class B(HalvesAlgo):\n    contract_revision = 0\n",
    )
    use(monkeypatch, f"{module}:B")
    error = refused(reason="contract_revision", algo="xp-halves", package=module)
    assert "contract_revision 0" in str(error) and "implements 1" in str(error)


ODD_CASES = {
    "an_int": ("VALUE = 7\n", "VALUE", "shape"),
    "a_dict": ("def VALUE():\n    return {'a': 1}\n", "VALUE", "shape"),
    "a_generator": ("def VALUE():\n    yield from ()\n", "VALUE", "shape"),
    "a_list_with_an_int": ("def VALUE():\n    return [1]\n", "VALUE", "shape"),
    "a_callable_needing_args": ("def VALUE(x):\n    return []\n", "VALUE", "load"),
    "a_class_needing_args": (
        GOOD_BASE + "class VALUE(HalvesAlgo):\n    def __init__(self, x):\n        pass\n",
        "VALUE",
        "load",
    ),
    "a_raising_callable": (
        "def VALUE():\n    raise ValueError('MARKER-plugin-s3cr3t-9f2e')\n",
        "VALUE",
        "load",
    ),
    "a_raising_property": (
        GOOD_BASE + "class VALUE(HalvesAlgo):\n    @property\n    def version(self):\n"
        "        raise KeyError('MARKER-plugin-s3cr3t-9f2e')\n",
        "VALUE",
        "load",
    ),
    "a_system_exit_on_import": ("raise SystemExit(3)\n", "VALUE", "import"),
    "a_system_exit_in_callable": ("import sys\ndef VALUE():\n    sys.exit(4)\n", "VALUE", "load"),
    "too_many": (
        GOOD_BASE + "def VALUE():\n    return [HalvesAlgo() for _ in range(65)]\n",
        "VALUE",
        "shape",
    ),
    "a_missing_attribute": ("X = 1\n", "VALUE", "import"),
    "no_decide": (
        "class VALUE:\n    name = 'xp-none'\n    version = '1'\n    options_schema = {}\n"
        "    contract_revision = 1\n    def validate(self, p, c): pass\n"
        "    def plan(self, p, c): return ()\n",
        "VALUE",
        "method",
    ),
    "a_hostile_exception_name": (
        "class Meta(type):\n    def __getattribute__(cls, name):\n"
        "        raise RuntimeError('MARKER-plugin-s3cr3t-9f2e')\n"
        "class Weird(Exception, metaclass=Meta): pass\n"
        "def VALUE():\n    raise Weird('MARKER-plugin-s3cr3t-9f2e')\n",
        "VALUE",
        "load",
    ),
}


@pytest.mark.parametrize("case", sorted(ODD_CASES))
def test_odd_objects_and_exceptions_are_exec_plugin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    source, attribute, reason = ODD_CASES[case]
    module = hostile(tmp_path, monkeypatch, case, source)
    use(monkeypatch, f"{module}:{attribute}")
    refused(reason=reason, package=module)


def test_a_malformed_entry_point_value_is_exec_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, "::")
    refused(reason="import")


def test_an_algorithm_without_python_source_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = (
        "from types import SimpleNamespace\n"
        "VALUE = SimpleNamespace(name='xp-ns', version='1', options_schema={},\n"
        "    contract_revision=1, validate=print, plan=print, decide=print)\n"
    )
    module = hostile(tmp_path, monkeypatch, "namespace", source)
    use(monkeypatch, f"{module}:VALUE")
    refused(reason="lint", algo="xp-ns", package=module)


def test_an_algorithm_defined_outside_the_entry_point_module_is_linted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    hostile(
        tmp_path,
        monkeypatch,
        "hidden",
        "import time\n" + GOOD_BASE + "class Hidden(HalvesAlgo):\n    name = 'xp-hidden'\n",
    )
    front = hostile(tmp_path, monkeypatch, "front", "from hx_hidden import Hidden\n")
    use(monkeypatch, f"{front}:Hidden")
    error = refused(reason="lint", algo="xp-hidden", package=front)
    assert "imports time" in str(error)


def test_a_package_tree_is_linted_before_any_of_it_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    package = tmp_path / "hx_pkg"
    (package / "sub").mkdir(parents=True)
    (package / "__init__.py").write_text("RAN = True\n", encoding="utf-8")
    (package / "sub" / "__init__.py").write_text("", encoding="utf-8")
    (package / "sub" / "deep.py").write_text("import socket\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    use(monkeypatch, "hx_pkg:RAN")
    error = refused(reason="lint", package="hx_pkg")
    assert "deep.py" in str(error)
    assert "hx_pkg" not in sys.modules


def test_a_package_printing_on_import_cannot_write_to_stdout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = hostile(
        tmp_path,
        monkeypatch,
        "printer",
        "print('{\"ok\": true}')\n" + GOOD_BASE + "class P(HalvesAlgo):\n    name = 'xp-p'\n",
    )
    use(monkeypatch, f"{module}:P")
    assert list(discover_algos()) == ["xp-p"]
    assert capsys.readouterr().out == ""


# ---------------------------------------------------------------------- get_algo


def test_a_built_in_run_imports_no_package(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def forbidden() -> list[EntryPoint]:
        raise AssertionError("a built-in run read the entry points")

    monkeypatch.setattr(plugins, "_entry_points", forbidden)
    with in_core(*TEST_ALGOS):
        for name in ("market", "limit", *(algo.name for algo in TEST_ALGOS)):
            assert get_algo(name).name == name
        window = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=15))
        report, _service = execute(tmp_path, parent("even-slices", window=window))
    assert report["state"] == "PLANNED"


def test_an_unknown_name_lists_built_in_and_installed_algorithms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, "xp_good:algorithms")
    with pytest.raises(ExecutionParam) as caught:
        get_algo("nope")
    message = str(caught.value)
    assert "is not built in or installed" in message
    assert ": limit, market, xp-halves." in message
    assert caught.value.details == {"field": "algo", "value": "nope"}


def test_a_broken_package_refuses_an_unknown_name_with_exec_plugin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, "xp_good:algorithms", "xp_bad_raises:x")
    with pytest.raises(ExecutionPluginError):
        get_algo("nope")
    assert get_algo("xp-halves").name == "xp-halves"


# ---------------------------------------------------------------------- the runtime


def test_a_plugin_dry_run_is_the_default_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use(monkeypatch, "xp_good:algorithms")
    report, service = execute(tmp_path, parent())
    assert report["dry_run"] is True and report["state"] == "PLANNED"
    assert [row["client_order_id"] for row in report["slices"]] == ["plug-1-0000", "plug-1-0001"]
    assert all(row["would_submit"] is True for row in report["slices"])
    assert writes(service) == 0 and sent_audit(service) == []


def test_a_plugin_live_run_repeats_ids_and_a_retry_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use(monkeypatch, "xp_good:algorithms")

    async def twice() -> tuple[Any, Any, ConnectorService]:
        clock = FakeClock(T0)
        service = await make_service(tmp_path, clock, Decimal("100000"))
        engine = ExecutionRuntime(service, FixedSource(), clock, clock.sleep_until, tmp_path)
        first = await engine.run(parent(), dry_run=False)
        clock.set(T0)
        again = await engine.run(parent(), dry_run=False)
        return first, again, service

    first, again, service = asyncio.run(twice())
    assert first["state"] == "DONE"
    ids = ["plug-1-0000", "plug-1-0001"]
    assert [row["client_order_id"] for row in first["slices"]] == ids
    assert [row["client_order_id"] for row in sent_audit(service)][:2] == ids
    # The retry repeats the plan and the ids; the venue sees no second order.
    assert again["journal"]["plan_hash"] == first["journal"]["plan_hash"]
    assert [row["client_order_id"] for row in again["slices"]] == ids
    assert all(row["duplicate"] is True for row in again["slices"])
    assert writes(service) == 2


def test_a_plugin_live_run_without_a_cap_is_refused_by_the_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use(monkeypatch, "xp_good:algorithms")
    report, service = execute(tmp_path, parent(), dry_run=False, cap=None)
    assert report["state"] == "STOPPED"
    assert report["errors"][-1]["code"] == "CONNECTOR_CONFIG"
    assert writes(service) == 0


def test_a_plugin_live_run_on_a_halted_account_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use(monkeypatch, "xp_good:algorithms")
    report, service = execute(
        tmp_path,
        parent(),
        dry_run=False,
        before=lambda service: service.halt(TARGET, reason="test"),
    )
    assert report["state"] == "STOPPED" and report["halted"] is True
    assert report["errors"][-1]["code"] == "CONNECTOR_HALTED"
    assert writes(service) == 0


def test_a_plugin_over_the_cap_is_skipped_by_the_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use(monkeypatch, "xp_good:algorithms")
    with pytest.raises(ExecutionUnfilled) as caught:
        execute(tmp_path, parent(), dry_run=False, cap=Decimal("100"))
    report = caught.value.details
    assert [row["plan_status"] for row in report["slices"]] == ["skipped", "skipped"]
    assert writes(caught.value.service) == 0  # type: ignore[attr-defined]


DEVIATIONS = {
    "a_short_plan": (
        "    def plan(self, parent, constraints):\n"
        "        return super().plan(parent, constraints)[:1]\n",
        "plan",
    ),
    "a_list_plan": (
        "    def plan(self, parent, constraints):\n"
        "        return list(super().plan(parent, constraints))\n",
        "plan",
    ),
    "a_plan_outside_the_window": (
        "    def plan(self, parent, constraints):\n"
        "        from dataclasses import replace\n"
        "        first, second = super().plan(parent, constraints)\n"
        "        return (first, replace(second, due_at=parent.window.end))\n",
        "plan",
    ),
    "an_odd_decision": (
        "    def decide(self, snapshot, state):\n        return 'SEND'\n",
        "decision",
    ),
    "a_send_subclass": (
        "    def decide(self, snapshot, state):\n"
        "        from vector_trading.services.execution import Send\n"
        "        class S(Send): pass\n"
        "        decision = super().decide(snapshot, state)\n"
        "        return S(decision.child) if isinstance(decision, Send) else decision\n",
        "decision",
    ),
    "a_larger_child": (
        "    def decide(self, snapshot, state):\n"
        "        from dataclasses import replace\n"
        "        decision = super().decide(snapshot, state)\n"
        "        return replace(decision, child=replace(decision.child, qty=decision.child.qty * 10))"
        " if hasattr(decision, 'child') else decision\n",
        "plan deviation",
    ),
    "a_limit_child_for_a_market_slice": (
        "    def decide(self, snapshot, state):\n"
        "        from dataclasses import replace\n"
        "        from vector_trading.services.execution import OrderType, Send, TimeInForce\n"
        "        decision = super().decide(snapshot, state)\n"
        "        if not isinstance(decision, Send):\n            return decision\n"
        "        child = replace(decision.child, order_type=OrderType.LIMIT,\n"
        "            price=snapshot.reference_price * 2, tif=TimeInForce.GTC)\n"
        "        return Send(child)\n",
        "price rule",
    ),
}


@pytest.mark.parametrize("case", sorted(DEVIATIONS))
@pytest.mark.parametrize("dry_run", [True, False])
def test_a_deviating_plugin_is_exec_plugin_before_any_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str, dry_run: bool
) -> None:
    body, reason = DEVIATIONS[case]
    module = hostile(tmp_path, monkeypatch, case, GOOD_BASE + "class Dev(HalvesAlgo):\n" + body)
    use(monkeypatch, f"{module}:Dev")
    with pytest.raises(ExecutionPluginError) as caught:
        execute(tmp_path, parent(), dry_run=dry_run)
    error = caught.value
    assert error.details["package"] == module and error.details["reason"] == reason
    service = error.service  # type: ignore[attr-defined]
    assert writes(service) == 0
    assert service.audit(TARGET).read() == []


def test_a_plugin_limit_child_worse_than_the_parent_limit_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    body = (
        "    def plan(self, parent, constraints):\n"
        "        from vector_trading.services.execution import PriceRule, Slice\n"
        "        return (Slice(0, parent.window.start, parent.qty, PriceRule.LIMIT, None),)\n"
        "    def decide(self, snapshot, state):\n"
        "        from vector_trading.services.execution import (Child, Finish, OrderType,\n"
        "            Send, TimeInForce)\n"
        "        if state.next_index:\n            return Finish('done')\n"
        "        price = state.parent.limit_price + 1\n"
        "        return Send(Child(0, state.parent.qty, price, OrderType.LIMIT, TimeInForce.GTC))\n"
    )
    module = hostile(tmp_path, monkeypatch, "worse", GOOD_BASE + "class W(HalvesAlgo):\n" + body)
    use(monkeypatch, f"{module}:W")
    with pytest.raises(ExecutionPluginError) as caught:
        execute(tmp_path, parent(limit_price=Decimal("31000")), dry_run=False)
    assert caught.value.details["reason"] == "price rule"
    assert "worse than the parent limit 31000" in str(caught.value)
    assert writes(caught.value.service) == 0  # type: ignore[attr-defined]


def test_a_plan_refusal_writes_no_plan_row(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    body, _reason = DEVIATIONS["a_short_plan"]
    module = hostile(tmp_path, monkeypatch, "short", GOOD_BASE + "class S(HalvesAlgo):\n" + body)
    use(monkeypatch, f"{module}:S")
    with pytest.raises(ExecutionPluginError, match=r"planned 0\.150"):
        execute(tmp_path, parent(), dry_run=False)
    assert not journal_path(tmp_path, "fake", "main").exists()


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_parent_off_the_step_is_refused_for_a_plugin_that_accepts_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dry_run: bool
) -> None:
    """``xp-halves`` never looks at the step: the core refuses before the plan row, and rounds nothing."""
    use(monkeypatch, "xp_good:algorithms")
    with pytest.raises(ExecutionParam, match=r"nearest multiples are 0\.301 and 0\.302") as caught:
        execute(tmp_path, parent(qty=Decimal("0.3015")), dry_run=dry_run)
    assert caught.value.details == {"field": "qty", "value": "0.3015"}
    assert not journal_path(tmp_path, "fake", "main").exists()
    service = caught.value.service  # type: ignore[attr-defined]
    assert writes(service) == 0 and service.audit(TARGET).read() == []


def test_a_plugin_keeps_its_own_say_over_the_limit_price(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The core's check is the step alone: a parent limit off the tick still reaches the plugin."""
    use(monkeypatch, "xp_good:algorithms")
    report, _service = execute(tmp_path, parent(limit_price=Decimal("31000.005")))
    assert [row["plan_status"] for row in report["slices"]] == ["would_submit", "would_submit"]


# ---------------------------------------------------------------------- declared options

ICEBERG = """\
\"\"\"An installed iceberg algorithm: parts of ``clip_qty`` over the window, the rest last.\"\"\"

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Child,
    Decision,
    ExecutionParam,
    Finish,
    OrderType,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    TimeInForce,
    Wait,
)

DEFAULT_CLIP = Decimal("0.1")


class IcebergAlgo:
    name = "iceberg"
    version = "1.0.0"
    options_schema: Mapping[str, str] = {"clip_qty": "decimal"}
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history = None

    def _clip(self, parent: ParentOrder) -> Decimal:
        clip = Decimal(str(parent.options.get("clip_qty", DEFAULT_CLIP)))
        if not Decimal("0") < clip <= parent.qty:
            raise ExecutionParam(
                f"option 'clip_qty' of 'iceberg' must be above 0 and at most {parent.qty}.",
                details={"field": "clip_qty", "value": str(clip)},
            )
        return clip

    def validate(self, parent: ParentOrder, constraints: Any) -> None:
        clip = self._clip(parent)
        if clip % constraints.step_size:
            raise ExecutionParam(
                f"option 'clip_qty' of 'iceberg' must be a multiple of {constraints.step_size}.",
                details={"field": "clip_qty", "value": str(clip)},
            )

    def plan(self, parent: ParentOrder, constraints: Any) -> tuple[Slice, ...]:
        del constraints
        clip = self._clip(parent)
        count, rest = divmod(parent.qty, clip)
        sizes = [clip] * int(count) + ([rest] if rest else [])
        span = (parent.window.end - parent.window.start) / len(sizes)
        return tuple(
            Slice(index, parent.window.start + index * span, size, PriceRule.MARKET, None)
            for index, size in enumerate(sizes)
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        slices = self.plan(state.parent, snapshot.constraints)
        if state.next_index >= len(slices):
            return Finish("plan-complete")
        due = slices[state.next_index]
        if snapshot.at < due.due_at:
            return Wait(due.due_at)
        return Send(Child(due.index, due.qty, None, OrderType.MARKET, TimeInForce.DAY))
"""


def iceberg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    module = hostile(tmp_path, monkeypatch, "iceberg", ICEBERG)
    use(monkeypatch, f"{module}:IcebergAlgo")
    return get_algo("iceberg")


def test_an_installed_algorithm_takes_its_declared_option(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from vector_trading.cli.commands.exec import param_options

    algo = iceberg(tmp_path, monkeypatch)
    options = param_options(algo, ["clip_qty=0.15"], {})
    assert options == {"clip_qty": "0.15"}
    report, service = execute(tmp_path, parent("iceberg", options=options))
    assert [row["qty"] for row in report["slices"]] == ["0.15", "0.15", "0.001"]
    default, _service = execute(tmp_path / "default", parent("iceberg"))
    assert [row["qty"] for row in default["slices"]] == ["0.1", "0.1", "0.1", "0.001"]
    assert writes(service) == 0 and sent_audit(service) == []


@pytest.mark.parametrize(
    ("items", "field", "words"),
    [
        (["depth=3"], "depth", "Known options: clip_qty"),
        (["clip_qty=abc"], "clip_qty", "is not a decimal"),
        (["clip_qty=NaN"], "clip_qty", "finite"),
        (["clip_qty=0.1", "clip_qty=0.2"], "clip_qty", "more than once"),
    ],
)
def test_an_installed_algorithm_refuses_an_option_it_does_not_declare_as_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, items: list[str], field: str, words: str
) -> None:
    from vector_trading.cli.commands.exec import param_options

    algo = iceberg(tmp_path, monkeypatch)
    with pytest.raises(ExecutionParam, match=words) as caught:
        param_options(algo, items, {})
    assert caught.value.details["field"] == field


def test_an_out_of_range_option_is_refused_before_the_plan_row(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from vector_trading.cli.commands.exec import param_options

    algo = iceberg(tmp_path, monkeypatch)
    options = param_options(algo, ["clip_qty=0"], {})
    with pytest.raises(ExecutionParam, match="above 0") as caught:
        execute(tmp_path, parent("iceberg", options=options), dry_run=False)
    assert caught.value.details == {"field": "clip_qty", "value": "0"}
    assert not journal_path(tmp_path, "fake", "main").exists()
    service = caught.value.service  # type: ignore[attr-defined]
    assert writes(service) == 0 and sent_audit(service) == []


# ---------------------------------------------------------------------- lint_algo


def lint_source(tmp_path: Path, name: str, source: str) -> list[str]:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return lint_algo(path)


def test_lint_refuses_every_from_import_form_of_the_reference(tmp_path: Path) -> None:
    """Every from-import form that reaches ``vector_trading.connectors`` is refused."""
    cases = {
        "from_connectors.py": "from vector_trading import connectors\n",
        "from_connectors_as.py": "from vector_trading import connectors as c\n",
        "from_connectors_service.py": "from vector_trading.connectors import service\n",
        "plain_import.py": "import vector_trading.connectors.service as svc\n",
        "clean_from_import.py": "from vector_trading.services.execution import Send\n",
    }
    for name, source in cases.items():
        found = lint_source(tmp_path, name, source)
        if name.startswith("clean_"):
            assert found == [], f"{name} was refused: {found}"
            continue
        assert any("vector_trading.connectors" in item for item in found), name


LINT_REFUSED = {
    "import_httpx.py": ("import httpx\n", "imports httpx"),
    "import_httpx_sub.py": ("import httpx._client as c\n", "imports httpx._client"),
    "import_socket_as.py": ("import socket as s\n", "imports socket"),
    "from_socket.py": ("from socket import create_connection\n", "imports socket"),
    "import_time.py": ("import time\n", "imports time"),
    "from_time.py": ("from time import monotonic as m\n", "imports time"),
    "import_random.py": ("import random\n", "imports random"),
    "from_random.py": ("from random import choice\n", "imports random"),
    "nested_import.py": ("def f():\n    import random\n", "imports random"),
    "many_names.py": ("import os, time\n", "imports time"),
    "from_vt_connectors_star.py": ("from vector_trading.connectors import *\n", "connectors"),
    "dynamic_import.py": ("__import__('socket')\n", "imports socket"),
    "import_module.py": (
        "import importlib\nimportlib.import_module('vector_trading.connectors')\n",
        "imports vector_trading.connectors",
    ),
    "datetime_now.py": ("from datetime import datetime\ndatetime.now()\n", ".now"),
    "aliased_now.py": ("from datetime import datetime as D\nD.now(tz=None)\n", ".now"),
    "module_now.py": ("import datetime\ndatetime.datetime.now()\n", ".now"),
    "now_reference.py": ("import datetime\nclock = datetime.datetime.now\n", ".now"),
    "utcnow.py": ("import datetime\ndatetime.datetime.utcnow()\n", ".utcnow"),
    "today.py": ("import datetime\ndatetime.date.today()\n", ".today"),
    "orphan_relative.py": ("from . import helper\n", "relative import"),
    "syntax_error.py": ("def (:\n", "cannot be read or parsed"),
}


@pytest.mark.parametrize("name", sorted(LINT_REFUSED))
def test_lint_refuses(tmp_path: Path, name: str) -> None:
    source, reason = LINT_REFUSED[name]
    found = lint_source(tmp_path, name, source)
    assert found, name
    assert any(reason in item for item in found), found
    assert all(item.startswith(f"{tmp_path / name}:") for item in found)


def test_lint_names_the_offending_line(tmp_path: Path) -> None:
    found = lint_source(tmp_path, "lines.py", "import os\n\nimport socket\n")
    assert found == [f"{tmp_path / 'lines.py'}:3: imports socket"]


def test_lint_resolves_relative_imports_from_the_package(tmp_path: Path) -> None:
    root = tmp_path / "vector_trading"
    deep = root / "services" / "plug"
    deep.mkdir(parents=True)
    for folder in (root, root / "services", deep):
        (folder / "__init__.py").write_text("", encoding="utf-8")
    cases = {
        "up_two.py": ("from ...connectors import service\n", True),
        "up_two_name.py": ("from ... import connectors\n", True),
        "up_two_alias.py": ("from ... import connectors as c\n", True),
        "own_time.py": ("from .time import helper\n", False),
        "sibling.py": ("from . import helper\n", False),
        "too_far.py": ("from .... import x\n", True),
        "beyond_top.py": ("from .... import connectors\n", True),
    }
    for name, (source, bad) in cases.items():
        path = deep / name
        path.write_text(source, encoding="utf-8")
        assert bool(lint_algo(path)) is bad, (name, lint_algo(path))


LINT_CLEAN = {
    "exec_imports.py": "from vector_trading.services.execution import Send, Wait\n",
    "datetime_ok.py": "from datetime import datetime, timedelta\nx = timedelta(seconds=1)\n",
    "timedelta_mod.py": "import datetime\nx = datetime.timedelta(1)\n",
    "time_like_names.py": "import timeit\nimport randomly_named\nfrom sockets import a\n",
    "vt_other.py": "from vector_trading import services\nimport vector_trading.errors\n",
    "dynamic_non_constant.py": "import importlib\nname = 'x'\nimportlib.import_module(name)\n",
    "decimal.py": "from decimal import Decimal, ROUND_DOWN\n",
}


@pytest.mark.parametrize("name", sorted(LINT_CLEAN))
def test_lint_passes_clean_sources(tmp_path: Path, name: str) -> None:
    assert lint_source(tmp_path, name, LINT_CLEAN[name]) == []


def test_the_fixture_sources_lint_as_expected() -> None:
    assert lint_algo(FIXTURES / "xp_good.py") == []
    assert lint_algo(FIXTURES / "xp_float.py") == []
    for name in ("xp_bad_httpx", "xp_bad_submit", "xp_bad_random"):
        assert lint_algo(FIXTURES / f"{name}.py"), name
