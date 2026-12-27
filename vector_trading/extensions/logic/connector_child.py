"""The process a connector package runs in (Spec 43 section 5.6): it runs the core's behaviours on
the package's connector and writes one JSON line per fact. It judges nothing; the check does.

    python -m vector_trading.extensions.logic.connector_child
        <src folder> <name> <module:attribute> <package folder> <sequences> <seed>

The package's own contract classes give the connector and its transport, and nothing else: each
class is run with every other member taken from the core, so an override changes no behaviour here.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import linecache
import os
import random
import sys
import types
from collections.abc import Callable, Iterator
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors import contract
from vector_trading.connectors.base import Connector
from vector_trading.connectors.contract import CONTRACT_HOOKS, ConnectorContract
from vector_trading.connectors.errors import AccountHalted, OrderRejected
from vector_trading.connectors.models import OrderType
from vector_trading.connectors.registry import ENTRY_POINT_GROUP

__all__ = ["SUBMITS", "SUITE", "main", "plan"]

#: Submits on one fresh connector.
SUBMITS = 20
#: The class pytest runs, and the name of its module before the number of the case.
SUITE = "TestPackage"
_MODULE = "test_package_"
_INJECTED = ("rate_limited", "unavailable", "rejected", "halted")
_MARKS = ("skip", "skipif", "xfail")
#: What a connection or a listener would raise as an audit event.
_NETWORK = (
    "socket.connect",
    "socket.bind",
    "socket.sendto",
    "socket.sendmsg",
    "socket.getaddrinfo",
    "socket.gethostbyname",
    "socket.gethostbyaddr",
)

Write = Callable[[dict[str, Any]], None]
#: One submit: the number of its id, and what the transport injects before it.
Submit = tuple[int, str | None]


def plan(seed: str, sequence: int) -> list[Submit]:
    """The submits of one sequence. The first sequence sends an id under each failure and repeats
    it twice; the others are drawn, and half of their submits repeat an id."""
    if sequence == 0:
        fixed: list[Submit] = [(0, None), (0, None)]
        for number, kind in enumerate(_INJECTED, start=1):
            fixed += [(number, kind), (number, None), (number, None)]
        return [*fixed, *((number, "unavailable") for number in range(SUBMITS - len(fixed)))]
    rng = random.Random(f"{seed} {sequence}")  # noqa: S311 - a repeatable test, no secret
    drawn: list[Submit] = []
    for _ in range(SUBMITS):
        new = max((number for number, _ in drawn), default=-1) + 1
        number = rng.randrange(new) if new and rng.random() < 0.5 else new
        drawn.append((number, rng.choice((None, None, *_INJECTED))))
    return drawn


def _message(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"[:300]


# ---------------------------------------------------------------------- the package's code


def _contracts(folder: Path, code: Path) -> tuple[list[type[ConnectorContract]], list[str]]:
    """The contract classes of the package, in ``src`` and in its test modules, without those that
    another one extends; and why a module could not be imported."""
    found: list[type[ConnectorContract]] = []
    failed: list[str] = []
    for path in sorted(folder.rglob("*.py")):
        inner = path.relative_to(folder)
        if any(part.startswith(".") or part == "__pycache__" for part in inner.parts):
            continue
        if "Contract" not in path.read_text(encoding="utf-8", errors="replace"):
            continue
        # A module of the package by its name in ``src``, a test module as pytest names it: from the
        # first folder above it that is no package.
        root = code
        if not path.is_relative_to(code) or code == folder:
            root = path.parent
            while (root / "__init__.py").is_file():
                root = root.parent
        if str(root) not in sys.path:
            sys.path.insert(1, str(root))
        parts = path.relative_to(root).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        try:
            module = importlib.import_module(name)
        except BaseException as error:
            failed.append(f"{inner}: {_message(error)}")
            continue
        found.extend(
            item
            for item in vars(module).values()
            if isinstance(item, type)
            and issubclass(item, ConnectorContract)
            and item.__module__ == name
            and item not in found
        )
    return [item for item in found if len(_heirs(item, found)) == 1], failed


def _heirs(base: type, found: list[type[ConnectorContract]]) -> list[type]:
    return [item for item in found if issubclass(item, base)]


def _members() -> dict[str, Any]:
    """What a package may not define: every member of the contract but its hooks."""
    own = vars(ConnectorContract)
    return {
        name: own[name]
        for name in sorted(own)
        if name not in CONTRACT_HOOKS and not (name.startswith("__") and name.endswith("__"))
    }


def _overrides(case: type[ConnectorContract]) -> Iterator[list[Any]]:
    """The members of the contract that a class outside the core defines again: name, file, line."""
    members = _members()
    for owner in case.__mro__:
        if owner.__module__.split(".")[0] in ("vector_trading", "builtins", "typing"):
            continue
        for name in sorted(members.keys() & vars(owner).keys()):
            value = inspect.unwrap(getattr(vars(owner)[name], "__func__", vars(owner)[name]))
            for item in (value, owner):
                try:
                    yield [name, inspect.getsourcefile(item) or "", inspect.getsourcelines(item)[1]]
                    break
                except (OSError, TypeError):
                    continue
            else:
                yield [name, "", 0]


# ---------------------------------------------------------------------- the run


def _suite(
    case: type[ConnectorContract], number: int, sequences: int, seed: str, write: Write
) -> type:
    """``case`` with the core's behaviours, and with the submits of PKG-CON-R2."""

    async def submits(self: Any, connector: Connector, transport: Any, sequence: int) -> None:
        instrument = await self._ready(connector)
        if not connector.capabilities.supports_orders:
            write({"case": number, "orders": False})
            return
        for step, (order_id, kind) in enumerate(plan(seed, sequence)):
            order_type = OrderType.MARKET if order_id % 2 else OrderType.LIMIT
            order = self.sample_order(instrument, f"a-{order_id}", kind=order_type)
            if kind is not None:
                transport.inject(kind)
            before = transport.writes
            outcome, refused = "acknowledged", False
            try:
                await connector.submit(order)
            except Exception as error:
                outcome = type(error).__name__
                refused = isinstance(error, (OrderRejected, AccountHalted))
            after = transport.writes
            write(
                {
                    "case": number,
                    "sequence": sequence,
                    "step": step,
                    "id": order.client_order_id,
                    "injected": kind,
                    "outcome": outcome,
                    "refused": refused,
                    "writes": after - before,
                }
            )

    @pytest.mark.parametrize("sequence", range(sequences))
    def test_submits(self: Any, connector: Connector, transport: Any, sequence: int) -> None:
        asyncio.run(submits(self, connector, transport, sequence))

    return type(SUITE, (case,), {**_members(), "__test__": True, "test_submits": test_submits})


class _Recorder:
    """The pytest plugin that writes what happened."""

    def __init__(self, write: Write, connectors: list[type[Connector]]) -> None:
        self._write = write
        self._connectors = connectors

    @staticmethod
    def _case(nodeid: str) -> tuple[int, str]:
        file, _, test = nodeid.partition("::")
        name = test.rpartition("::")[2].partition("[")[0]
        return int(file.removeprefix(_MODULE).removesuffix(".py")), name

    def pytest_itemcollected(self, item: pytest.Item) -> None:
        marks = [mark.name for mark in item.iter_markers() if mark.name in _MARKS]
        if marks:
            case, test = self._case(item.nodeid)
            self._write({"case": case, "test": test, "marks": marks})

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef: Any, request: Any) -> Any:
        value = yield
        if fixturedef.argname == "connector":
            case, _ = self._case(request.node.nodeid)
            # The class itself: a subclass made for the tests is not the connector that is shipped.
            kind = type(value)
            number = self._connectors.index(kind) if kind in self._connectors else None
            self._write({"case": case, "connector": number, "class": kind.__qualname__})
        return value

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
        report = yield
        if report.passed and report.when != "call":
            return report
        case, test = self._case(item.nodeid)
        told: dict[str, Any] = {"case": case, "test": test, "outcome": report.outcome}
        if call.excinfo is not None:
            path, line = self._raised(call.excinfo)
            source = linecache.getline(path, line).strip()
            told |= {"path": path, "line": line}
            told["message"] = f"{_message(call.excinfo.value)} at `{source}`"
        self._write(told)
        return report

    @staticmethod
    def _raised(error: pytest.ExceptionInfo[BaseException]) -> tuple[str, int]:
        """Where the error was raised, outside pytest. A report names the test for a skip in a
        fixture, so a skip of the package would look like one of the core."""
        for entry in reversed(error.traceback):
            if "_pytest" not in Path(entry.path).parts:
                return str(entry.path), entry.lineno + 1
        return "", 0


def _module(case: type[ConnectorContract], number: int, suite: type) -> str:
    """A test module with ``suite`` and the fixtures of the case's own module."""
    name = f"{_MODULE}{number}"
    module = types.ModuleType(name)
    module.__file__ = str(Path(f"{name}.py").resolve())
    for key, value in vars(sys.modules[case.__module__]).items():
        if not key.startswith(("__", "test", "Test", "pytest")):
            setattr(module, key, value)
    setattr(module, SUITE, suite)
    sys.modules[name] = module
    Path(module.__file__).write_text("", encoding="utf-8")
    return module.__file__


def main(argv: list[str]) -> int:
    source, name, value, folder, sequences, seed = argv
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    nowhere = os.open(os.devnull, os.O_RDWR)
    for stream in (0, 1, 2):
        os.dup2(nowhere, stream)

    def write(document: dict[str, Any]) -> None:
        answers.write(json.dumps(document) + "\n")
        answers.flush()

    def no_network(event: str, arguments: tuple[Any, ...]) -> None:
        if event in _NETWORK:
            asked = [item for item in arguments if isinstance(item, (str, bytes, int, tuple))]
            write({"network": f"{event} {asked[0] if asked else ''!r}"[:200]})
            raise PermissionError("the check of a package has no network")

    sys.addaudithook(no_network)
    sys.path.insert(0, source)
    try:
        loaded = metadata.EntryPoint(name, value, ENTRY_POINT_GROUP).load()
        listed: list[Any] = [loaded] if isinstance(loaded, type) else list(loaded())
        connectors: list[type[Connector]] = [i for i in listed if issubclass(i, Connector)]
        cases, failed = _contracts(Path(folder), Path(source))
    except BaseException as error:
        write({"error": _message(error)})
        return 1
    write(
        {
            "connectors": [str(item.id) for item in connectors],
            "contract": contract.__file__,
            "failed": failed,
            "cases": [
                {"name": f"{item.__module__}.{item.__qualname__}", "overrides": [*_overrides(item)]}
                for item in cases
            ],
        }
    )
    files = [
        _module(case, number, _suite(case, number, int(sequences), seed, write))
        for number, case in enumerate(cases)
    ]
    Path("pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    options = ["-c", "pytest.ini", "--rootdir", ".", "--noconftest", "-p", "no:cacheprovider"]
    if files:
        pytest.main([*options, *files], plugins=[_Recorder(write, connectors)])
    write({"end": True})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
