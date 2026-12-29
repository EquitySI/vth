# ruff: noqa: S101, PT018  # a pytest suite shipped inside the package: its checks are asserts
"""The connector contract suite: a pytest base class every connector subclasses.

A venue package (or a fake) subclasses ``ConnectorContract`` in its own test module, provides the
``config``, ``connector`` and ``transport`` fixtures, and overrides the small hooks for its
credentials. The tests below are the 25 behaviours of Spec 33 section 9 plus behaviours 27 and 28
of Spec 34 section 10 (one copy of the mapping, the environment fence), behaviour 29 of
Spec 35 (the touch, C22) and behaviours 30 to 32 of Spec 33 (one instrument, a connector that
takes no orders, the words of a stream); they are the only thing that makes two venues comparable.
For a connector whose
``supports_orders`` is false the order behaviours are skipped and 31 checks that it refuses.
Nothing here touches a network: the ``transport`` is whatever records the venue's requests (an
in-memory fake or an HTTP mock).
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import functools
import importlib
import inspect
import json
import logging
import re
import sys
from dataclasses import fields, is_dataclass, replace
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, ParamSpec, Protocol, TypeVar, cast

import pytest

from vector_trading.connectors import registry
from vector_trading.connectors.base import Connector, check_constraints, hostname
from vector_trading.connectors.errors import (
    ORDERS_REFUSED,
    AccountHalted,
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AuthKind,
    ConnectorConfig,
    Environment,
    FieldKind,
    Instrument,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    Side,
    StreamAnswer,
)
from vector_trading.connectors.stream import StreamsEvents, require_stream_url
from vector_trading.connectors.venues import SEALED, SEALED_PREFIXES, install_for

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence

__all__ = ["CONTRACT_HOOKS", "ConnectorContract", "ContractTransport", "assert_single_source"]

#: The members of ``ConnectorContract`` that a connector's own suite may define: its fixtures and
#: the data of its venue. Spec 33 section 9 has the same list. An override of any other member
#: replaces a check, so the check of a package refuses it (Spec 43, PKG-CON-R1).
CONTRACT_HOOKS = frozenset(
    {
        "config",
        "connector",
        "transport",
        "make_connector",
        "credentials",
        "bad_credentials",
        "answers",
        "foreign_cursor",
        "unknown_symbol",
        "echo_marker",
        "sample_order",
        "_fill_orders",
    }
)

P = ParamSpec("P")
T = TypeVar("T")

_OPEN = {
    OrderStatus.PENDING,
    OrderStatus.NEW,
    OrderStatus.PARTIALLY_FILLED,
    OrderStatus.UNKNOWN,
}
_ID = re.compile(r"^[a-z0-9-]+$")


class ContractTransport(Protocol):
    """What the suite needs from a connector's recording transport (a fake or an HTTP mock)."""

    #: Raw venue status word -> the ``OrderStatus`` it must normalize to; ``"???"``-style words
    #: that the venue does not define must be listed as ``UNKNOWN``.
    venue_statuses: Mapping[str, OrderStatus]
    #: Number of requests that changed venue state (submit, cancel).
    writes: int
    #: The host of every request sent, in order.
    hosts: list[str]
    #: The header set of every request sent, in order (Spec 33, C13).
    headers: list[dict[str, str]]

    def inject(self, kind: str) -> None:
        """Fail the next operation: ``rate_limited``, ``unavailable``, ``rejected``, ``halted``."""

    def expire_challenge(self) -> None:
        """Make the pending challenge expired."""

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the venue's own status word for one order."""

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill exactly one of these submitted orders at the venue; return which one it was.

        The venue chooses deterministically and the connector is never told: this is the
        attribution probe of behaviour 25. It must work when the venue echoes no order id.
        """


def _sync(func: Callable[P, Awaitable[None]]) -> Callable[P, None]:
    """Run an async test body on its own event loop; keeps the pytest fixture signature."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


def _walk(value: Any, path: str, *, allow_float: bool = False) -> None:
    """Assert ``value`` is JSON-native: str, int, bool, None, list, dict (float only if allowed)."""
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        assert allow_float, f"float at {path}: money and quantity are strings in JSON"
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _walk(item, f"{path}[{index}]", allow_float=allow_float)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            assert isinstance(key, str), f"non-string key at {path}"
            if key == "at" or key.endswith("_at"):
                assert item is None or str(item).endswith("Z"), f"{path}.{key} must end in Z"
            _walk(item, f"{path}.{key}", allow_float=allow_float)
        return
    raise AssertionError(f"{type(value).__name__} at {path} is not JSON-native")


def _ceil_to(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def _marker_paths(value: Any, marker: str, path: str) -> list[str]:
    """Every path inside ``value`` whose text contains ``marker``.

    Models are walked field by field, so a leak names the exact field
    (``OrderState.venue_order_id``) instead of only the object. Strings, dict keys and every
    sequence element are checked, which covers ``details``, ``warnings`` and the JSON view of a
    model.
    """
    if isinstance(value, str):
        return [path] if marker in value else []
    if isinstance(value, dict):
        found: list[str] = []
        for key, item in value.items():
            if isinstance(key, str) and marker in key:
                found.append(f"{path}.<key>")
            found.extend(_marker_paths(item, marker, f"{path}.{key}"))
        return found
    if isinstance(value, (list, tuple, set, frozenset)):
        found = []
        for index, item in enumerate(value):
            found.extend(_marker_paths(item, marker, f"{path}[{index}]"))
        return found
    if is_dataclass(value) and not isinstance(value, type):
        found = []
        for item in fields(value):
            found.extend(_marker_paths(getattr(value, item.name), marker, f"{path}.{item.name}"))
        return found
    return [path] if marker in str(value) else []


@contextlib.contextmanager
def _capture_records() -> Iterator[list[logging.LogRecord]]:
    """Collect every log record of the connector package, including child loggers."""
    records: list[logging.LogRecord] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Collector()
    logger = logging.getLogger("vector_trading.connectors")
    previous_level = logger.level
    # The fake logs venue responses at DEBUG; force the package level so a raw log call is caught.
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


# ---------------------------------------------------------------------- 27: one copy


def _is_sealed(name: str) -> bool:
    """Whether a module- or class-level name is a sealed part of the venue mapping."""
    return name in SEALED or any(name.startswith(prefix) for prefix in SEALED_PREFIXES)


def _is_package(path: Path) -> bool:
    return path.name == "__init__.py"


def _in_scope(module: str, packages: set[str]) -> bool:
    return any(module == package or module.startswith(package + ".") for package in packages)


def _parse(path: Path) -> ast.Module | None:
    """The module's AST, or ``None`` when the file is not readable Python."""
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None


def _module_source(module_name: str) -> Path | None:
    """The source file of a module, importing it when it is not loaded yet."""
    module = sys.modules.get(module_name)
    if module is None:
        try:
            module = importlib.import_module(module_name)
        except Exception:  # a module that cannot import defines nothing this scan can check
            return None
    try:
        source = inspect.getsourcefile(module)
    except TypeError:
        return None
    return Path(source) if source else None


def _sealed_definitions(path: Path) -> list[tuple[str, int]]:
    """Sealed names defined in one module, with the line of each definition.

    A definition is a top-level function/class, a method directly in a class body, or a
    module/class-level assignment of a sealed name. Imports are not definitions: a half that
    imports ``sign`` from ``wire.py`` is the intended shape. A second ``def sign`` in the same
    file is a definition too, so the list keeps every occurrence rather than collapsing them
    into one name.
    """
    tree = _parse(path)
    if tree is None:
        return []
    found: list[tuple[str, int]] = []

    def visit(body: list[ast.stmt]) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if _is_sealed(node.name):
                    found.append((node.name, node.lineno))
                if isinstance(node, ast.ClassDef):
                    visit(node.body)
                continue
            targets: list[ast.Name] = []
            if isinstance(node, ast.Assign):
                targets = [item for item in node.targets if isinstance(item, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target]
            found.extend((item.id, node.lineno) for item in targets if _is_sealed(item.id))

    visit(tree.body)
    return found


def _imported_modules(module_name: str, path: Path) -> set[str]:
    """Every module name a module imports, absolute or relative to its own package."""
    tree = _parse(path)
    if tree is None:
        return set()
    package = module_name if _is_package(path) else module_name.rpartition(".")[0]
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ""
            if node.level:
                parts = package.split(".") if package else []
                keep = len(parts) - (node.level - 1)
                if keep <= 0:
                    continue
                base = ".".join(parts[:keep])
            if node.module:
                base = f"{base}.{node.module}" if base else node.module
            if not base:
                continue
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def _own_files(cls: type[Connector]) -> dict[str, Path]:
    """Every source file of the folder an external connector's own package lives in.

    Each file is read, imported or not, but the module of another venue's connector. A class of
    core, or of a single module, has no folder of its own.
    """
    module = cls.__module__
    path = _module_source(module)
    if module.partition(".")[0] == "vector_trading" or path is None:
        return {}
    package = module if _is_package(path) else module.rpartition(".")[0]
    if not package:
        return {}
    venues = [
        (connector_id.removesuffix("-sandbox"), found)
        for (connector_id, _), found in registry.discover().items()
    ]
    own = {venue for venue, found in venues if found is cls}
    others = {found.__module__ for venue, found in venues if venue not in own} - {module}
    files: dict[str, Path] = {}
    for found in sorted(path.parent.rglob("*.py")):
        parts = list(found.relative_to(path.parent).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        name = ".".join([package, *parts])
        if name not in others:
            files[name] = found
    return files


def _sources_for(cls: type[Connector]) -> dict[str, Path]:
    """Module name -> source file: the class's import graph and the files of its own folder.

    The scan is per class, never over every venue: the same ``sign``/``HOSTS``/``map_status`` in
    two unrelated venues is two mappings, not a duplicate.
    """
    packages = {cls.__module__.partition(".")[0], "vector_trading"}
    sources: dict[str, Path] = {}
    for name in sorted({base.__module__ for base in cls.__mro__}):
        path = _module_source(name)
        if path is not None:
            sources[name] = path
    for name, path in _own_files(cls).items():
        sources.setdefault(name, path)
    pending = list(sources)
    while pending:
        name = pending.pop()
        for imported in sorted(_imported_modules(name, sources[name])):
            if imported in sources or not _in_scope(imported, packages):
                continue
            path = _module_source(imported)
            if path is not None:
                sources[imported] = path
                pending.append(imported)
    return sources


def assert_single_source(cls: type[Connector]) -> None:
    """Behaviour 27: every sealed name is defined in one module of the class's import graph.

    The scan covers the class's import graph and every file of its plugin's own folder, so a second
    copy is found whether it sits in a subclass or a sibling module.
    Another venue's ``wire.py`` is a different mapping, not a copy, and is not scanned. A
    connector with no mapping (the fakes) defines none of the sealed names and passes: the rule
    forbids a second copy, not a missing one. ``sign``, every ``parse_*``, ``map_status``,
    ``map_error`` / ``ERROR_TABLE``, the fills-cursor rule and the ``HOSTS`` / ``MARKERS`` data
    belong to ``wire.py``; a half that redefines one fails here, not at import (Spec 34,
    section 6). An external package calls this from its own suite.
    """
    defined: dict[str, list[tuple[Path, str, int]]] = {}
    for module, path in _sources_for(cls).items():
        resolved = path.resolve()
        for name, line in _sealed_definitions(path):
            defined.setdefault(name, []).append((resolved, module, line))
    duplicated = {name: sorted(entries) for name, entries in defined.items() if len(entries) > 1}
    assert not duplicated, (
        "the venue mapping is written once, in wire.py, but a sealed name is defined more than "
        f"once in {cls.__module__}'s import graph: "
        + "; ".join(
            f"{name} at "
            + " and ".join(f"{path}:{line} ({module})" for path, module, line in entries)
            for name, entries in sorted(duplicated.items())
        )
        + " (Spec 34, behaviour 27)"
    )


#: The behaviours that need an order; the others run for a connector that takes none.
_ORDER_TESTS = tuple(f"test_{number}_" for number in (11, 12, 13, 14, 15, 16, 17, 18, 25, 26))


class ConnectorContract:
    """Subclass in a test module; provide ``config``, ``connector`` and ``transport``."""

    #: Appears in every credential value and must never appear in any output.
    secret_marker: ClassVar[str] = "MARKER-7f3a9c-do-not-print"  # noqa: S105 - a test marker

    #: The fixed marker a connector's venue-echo fixture returns in every venue-supplied string,
    #: or ``None`` when the connector has no such fixture. Behaviour 26 runs for every connector;
    #: one that never echoes a secret has no marker and passes trivially (Spec 33 D7).
    echo_marker: ClassVar[str | None] = None

    @pytest.fixture(autouse=True)
    def _orders_only(self, request: pytest.FixtureRequest) -> None:
        """Skip an order behaviour for a connector whose ``supports_orders`` is false."""
        if request.function.__name__.startswith(_ORDER_TESTS) and not (
            request.getfixturevalue("connector").capabilities.supports_orders
        ):
            pytest.skip("the connector takes no orders (supports_orders is false)")

    # ------------------------------------------------------------------ fixtures to provide

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        """A ``SANDBOX`` config whose ``fields`` are ``self.credentials()``."""
        raise NotImplementedError

    @pytest.fixture
    def connector(self, config: ConnectorConfig) -> Connector:
        """A fresh, unconnected connector built from ``config``."""
        raise NotImplementedError

    @pytest.fixture
    def transport(self, connector: Connector) -> ContractTransport:
        """The recording transport of ``connector``."""
        raise NotImplementedError

    # ------------------------------------------------------------------ hooks to override

    #: The class of the ``connector`` fixture's connector, for ``make_connector``.
    _connector_type: type[Connector]

    def make_connector(self, config: ConnectorConfig) -> Connector:
        """A second connector of the same class, unconnected, built from ``config`` (behaviour 22d).

        The default gives the class nothing but ``config``. A connector that needs an HTTP client
        or a clock overrides it and gives the new one a mock venue of its own, as its ``connector``
        fixture does: the behaviour then runs offline without being replaced.
        """
        return self._connector_type(config)

    def credentials(self) -> dict[str, str]:
        """Valid inputs of the first step; every value contains ``secret_marker``."""
        raise NotImplementedError

    def bad_credentials(self) -> dict[str, str]:
        """Inputs of the first step the venue refuses (still containing the marker)."""
        raise NotImplementedError

    def answers(self) -> dict[str, dict[str, str]]:
        """Valid inputs for every later step, keyed by step id."""
        return {}

    def foreign_cursor(self) -> str:
        """A cursor this venue never issued."""
        return "not-a-cursor"

    def sample_order(
        self,
        instrument: Instrument,
        client_order_id: str,
        *,
        kind: OrderType = OrderType.LIMIT,
    ) -> OrderRequest:
        """A valid order on ``instrument``: on the lot step and the tick, above the minimums."""
        price = instrument.tick_size * 10000
        qty = max(
            _ceil_to(instrument.min_qty, instrument.step_size),
            _ceil_to(instrument.min_notional / price, instrument.step_size),
            instrument.step_size,
        )
        return OrderRequest(
            client_order_id=client_order_id,
            symbol=instrument.symbol,
            side=Side.BUY,
            type=kind,
            qty=qty,
            limit_price=price if kind is OrderType.LIMIT else None,
        )

    # ------------------------------------------------------------------ helpers

    async def _login(self, connector: Connector) -> None:
        """Connect and walk the whole auth plan."""
        await connector.connect()
        step = await connector.auth(self.credentials())
        guard = 0
        while step is not None:
            guard += 1
            assert guard < 10, "the auth plan does not terminate"
            step = await connector.auth(self.answers()[step.id])
        assert connector.authenticated

    async def _first(self, connector: Connector) -> Instrument:
        instruments = await connector.instruments()
        assert instruments, "the connector lists no instrument"
        return instruments[0]

    async def _ready(self, connector: Connector) -> Instrument:
        await self._login(connector)
        return await self._first(connector)

    async def _fill_orders(self, connector: Connector, instrument: Instrument, count: int) -> None:
        """Make ``count`` orders fill; venues whose sandbox needs another way override this.

        Each order's quantity differs by one lot, so a venue that echoes no order id can still
        attribute every fill to exactly one submission (behaviour 25).
        """
        for index in range(count):
            order = self.sample_order(instrument, f"fill-{index}", kind=OrderType.MARKET)
            await connector.submit(replace(order, qty=order.qty + instrument.step_size * index))

    @staticmethod
    async def _raises(awaitable: Awaitable[Any], error: type[ConnectorError]) -> ConnectorError:
        try:
            await awaitable
        except error as exc:
            return exc
        raise AssertionError(f"expected {error.__name__}")

    # ------------------------------------------------------------------ 1, 2: descriptor

    def test_01_descriptor_is_complete(self, connector: Connector) -> None:
        cls = type(connector)
        assert _ID.match(cls.id)
        for name in ("name", "version", "description"):
            assert getattr(cls, name).strip(), name
        assert isinstance(cls.fields, tuple)
        assert isinstance(cls.auth_steps, tuple)
        assert cls.auth_steps[0].kind is AuthKind.CREDENTIALS
        caps = cls.capabilities
        assert caps.markets
        assert caps.order_types
        assert caps.tifs
        assert caps.environments
        # A half serves exactly its declared environments (Spec 34 section 3): a LIVE-only
        # connector declares (LIVE,) and must not be forced to advertise a sandbox it has none of.

    def test_02_fields_are_well_formed(self, connector: Connector) -> None:
        specs = list(type(connector).fields)
        for step in type(connector).auth_steps:
            specs.extend(step.fields)
        for spec in specs:
            assert spec.label.strip()
            assert isinstance(spec.kind, FieldKind)
            if spec.kind is FieldKind.SELECT:
                assert spec.options, f"select field {spec.name} has no options"
            if spec.pattern is not None:
                re.compile(spec.pattern)

    # ------------------------------------------------------------------ 3: no value in output

    def test_03_descriptors_and_reprs_hold_no_value(
        self, connector: Connector, config: ConnectorConfig
    ) -> None:
        marker = self.secret_marker
        assert any(marker in value for value in config.fields.values()), "config must carry it"
        outputs = [
            json.dumps(type(connector).describe_class()),
            json.dumps(connector.describe()),
            json.dumps(config.to_dict()),
            repr(config),
            repr(connector),
            str(config),
            str(connector),
        ]
        for text in outputs:
            assert marker not in text

    # ------------------------------------------------------------------ 4: lifecycle

    @_sync
    async def test_04_lifecycle(self, connector: Connector) -> None:
        for operation in (connector.account, connector.instruments, connector.open_orders):
            await self._raises(operation(), VenueUnavailable)
        await connector.connect()
        await connector.connect()
        assert connector.connected
        await connector.close()
        await connector.close()
        assert not connector.connected
        error = await self._raises(connector.instruments(), VenueUnavailable)
        assert error.code == "VENUE_UNAVAILABLE"

    # ------------------------------------------------------------------ 5, 6, 7, 8: auth

    @_sync
    async def test_05_unauthenticated_operations_name_the_pending_step(
        self, connector: Connector
    ) -> None:
        await connector.connect()
        probe = OrderRequest("probe-1", "ZZZ", Side.BUY, OrderType.MARKET, Decimal("1"))

        async def check() -> None:
            pending = connector.next_step()
            assert pending is not None
            operations = [
                connector.account(),
                connector.open_orders(),
                connector.fills_since(None),
            ]
            if connector.capabilities.supports_orders:
                operations += [connector.submit(probe), connector.cancel("probe-1")]
            for operation in operations:
                error = await self._raises(operation, AuthRequired)
                assert error.code == "CONNECTOR_AUTH_REQUIRED"
                assert error.details["step"]["id"] == pending.id

        await check()
        returned = await connector.auth(self.credentials())
        if returned is not None:
            assert connector.next_step() == returned
            await check()

    @_sync
    async def test_06_steps_validate_input(self, connector: Connector) -> None:
        await connector.connect()
        first = type(connector).auth_steps[0]
        error = await self._raises(connector.auth({}), ConnectorConfigError)
        required = [spec.name for spec in first.fields if spec.required]
        assert error.details["field"] in required
        extra = {**self.credentials(), "no_such_field": "x"}
        error = await self._raises(connector.auth(extra), ConnectorConfigError)
        assert error.details["field"] == "no_such_field"
        for spec in first.fields:
            if spec.kind is FieldKind.SELECT:
                bad = {**self.credentials(), spec.name: "not-an-option"}
                error = await self._raises(connector.auth(bad), ConnectorConfigError)
                assert error.details["field"] == spec.name
        plan = {step.id for step in type(connector).auth_steps}
        step = await connector.auth(self.credentials())
        while step is not None:
            assert step.id in plan
            for spec in step.fields:
                if spec.kind is FieldKind.SELECT:
                    bad = {**self.answers()[step.id], spec.name: "not-an-option"}
                    error = await self._raises(connector.auth(bad), ConnectorConfigError)
                    assert error.details["field"] == spec.name
            step = await connector.auth(self.answers()[step.id])
        assert connector.authenticated
        assert connector.next_step() is None

    @_sync
    async def test_07_expired_challenge_restarts(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        challenge_ids = [
            step.id for step in type(connector).auth_steps if step.kind is AuthKind.CHALLENGE
        ]
        if not challenge_ids:
            pytest.skip("the connector has no challenge step")
        await connector.connect()
        step = await connector.auth(self.credentials())
        assert step is not None
        assert step.kind is AuthKind.CHALLENGE
        transport.expire_challenge()
        error = await self._raises(connector.auth(self.answers()[step.id]), ChallengeExpired)
        assert error.code == "CONNECTOR_CHALLENGE_EXPIRED"
        pending = connector.next_step()
        assert pending is not None
        assert pending.id == type(connector).auth_steps[0].id
        again = await connector.auth(self.credentials())
        assert again is not None
        assert again.id == step.id

    @_sync
    async def test_08_wrong_secret_fails_without_leaking(
        self, connector: Connector, caplog: pytest.LogCaptureFixture
    ) -> None:
        marker = self.secret_marker
        caplog.set_level(logging.DEBUG)
        await connector.connect()
        error = await self._raises(connector.auth(self.bad_credentials()), AuthFailed)
        assert error.code == "CONNECTOR_AUTH_FAILED"
        for text in (
            str(error),
            repr(error),
            json.dumps(error.details),
            json.dumps(error.to_dict()),
        ):
            assert marker not in text
        assert not connector.authenticated
        await self._login(connector)
        assert marker not in caplog.text

    # ------------------------------------------------------------------ 9, 10: instruments

    @_sync
    async def test_09_instruments(self, connector: Connector) -> None:
        await self._login(connector)
        instruments = await connector.instruments()
        symbols = [item.symbol for item in instruments]
        assert symbols
        assert len(symbols) == len(set(symbols))
        for item in instruments:
            for name in ("tick_size", "step_size", "min_qty", "max_qty", "min_notional"):
                assert isinstance(getattr(item, name), Decimal), name
            assert item.step_size > 0
            assert item.tick_size > 0

    @_sync
    async def test_10_constraints_match_instrument(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        instrument = await self._ready(connector)
        constraints = await connector.constraints(instrument.symbol)
        assert constraints.symbol == instrument.symbol
        for name in ("tick_size", "step_size", "min_qty", "max_qty", "min_notional"):
            assert getattr(constraints, name) == getattr(instrument, name), name
        error = await self._raises(connector.constraints("NO-SUCH-SYMBOL"), ConnectorConfigError)
        assert error.details["field"] == "symbol"

        # A MARKET order has no limit price. With a reference price its notional is decided
        # locally; without one the check is reported as not applicable, never passed.
        if instrument.min_notional > 0:
            market = self.sample_order(instrument, "c-market", kind=OrderType.MARKET)
            reference = instrument.min_notional / (market.qty * 2)
            assert reference > 0
            writes = transport.writes
            with pytest.raises(TypeError):
                check_constraints(
                    instrument,
                    market,
                    reference_price=float(reference),  # type: ignore[arg-type]
                )
            with pytest.raises(ConstraintViolation) as caught:
                check_constraints(instrument, market, reference_price=reference)
            assert caught.value.code == "ORDER_CONSTRAINT"
            assert caught.value.problems
            assert {problem["field"] for problem in caught.value.problems} == {"qty"}
            assert transport.writes == writes
            assert check_constraints(instrument, market) == ("min_notional",)

        # An unmarked position is null in JSON, never zero and never a float.
        position = Position(
            symbol=instrument.symbol,
            qty=Decimal("1"),
            avg_price=Decimal("1"),
            market_price=None,
            market_value=None,
        )
        document = position.to_dict()
        assert document["market_price"] is None
        assert document["market_value"] is None
        _walk(document, "position")
        json.dumps(document, allow_nan=False)

    # ------------------------------------------------------------------ 11: constraints

    @_sync
    async def test_11_constraint_violations_never_reach_the_venue(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        instrument = await self._ready(connector)
        good = self.sample_order(instrument, "c-good")
        step, tick = instrument.step_size, instrument.tick_size
        bad: dict[str, OrderRequest] = {
            "off_step": replace(good, client_order_id="c-1", qty=good.qty + step / 2),
            "above_max": replace(good, client_order_id="c-3", qty=instrument.max_qty + step),
            "off_tick": replace(
                good, client_order_id="c-4", limit_price=good.qty * 0 + tick * 7 + tick / 2
            ),
        }
        if instrument.min_qty - step > 0:
            bad["below_min"] = replace(good, client_order_id="c-2", qty=instrument.min_qty - step)
        writes = transport.writes
        for name, order in bad.items():
            error = await self._raises(connector.submit(order), ConstraintViolation)
            assert error.code == "ORDER_CONSTRAINT", name
            problems = error.details["problems"]
            assert isinstance(problems, list), name
            assert problems, name
            for problem in problems:
                assert set(problem) == {"field", "message"}, name
                assert problem["field"] and problem["message"]
            _walk(error.to_dict(), name, allow_float=True)
            json.dumps(error.to_dict(), allow_nan=False)
        assert transport.writes == writes

    # ------------------------------------------------------------------ 12, 13, 14: idempotency

    @_sync
    async def test_12_submit_is_idempotent(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        instrument = await self._ready(connector)
        order = self.sample_order(instrument, "idem-1")
        writes = transport.writes
        first = await connector.submit(order)
        second = await connector.submit(order)
        assert first.duplicate is False
        assert second.duplicate is True
        assert replace(second, duplicate=False) == first
        assert transport.writes == writes + 1

    @_sync
    async def test_13_same_id_other_content_is_duplicate_order(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        instrument = await self._ready(connector)
        order = self.sample_order(instrument, "dup-1")
        await connector.submit(order)
        writes = transport.writes
        other = replace(order, qty=order.qty + instrument.step_size)
        error = await self._raises(connector.submit(other), DuplicateOrder)
        assert error.code == "ORDER_DUPLICATE"
        assert transport.writes == writes

    @_sync
    async def test_14_first_submit_echoes_the_id(self, connector: Connector) -> None:
        instrument = await self._ready(connector)
        ack = await connector.submit(self.sample_order(instrument, "echo-1"))
        assert ack.client_order_id == "echo-1"
        assert ack.duplicate is False

    # ------------------------------------------------------------------ 15, 16: open orders

    @_sync
    async def test_15_open_orders_hold_only_open_statuses(self, connector: Connector) -> None:
        instrument = await self._ready(connector)
        for index, order_id in enumerate(("open-1", "open-2", "gone-1")):
            order = self.sample_order(instrument, order_id)
            await connector.submit(replace(order, qty=order.qty + instrument.step_size * index))
        await connector.cancel("gone-1")
        await self._fill_orders(connector, instrument, 1)
        orders = await connector.open_orders()
        ids = [item.client_order_id for item in orders]
        assert "open-1" in ids
        assert "open-2" in ids
        assert "gone-1" not in ids
        assert "fill-0" not in ids
        assert all(item.status in _OPEN for item in orders)
        assert orders == await connector.open_orders()

    @_sync
    async def test_16_cancel(self, connector: Connector) -> None:
        instrument = await self._ready(connector)
        await connector.submit(self.sample_order(instrument, "cancel-1"))
        await connector.cancel("cancel-1")
        assert "cancel-1" not in [item.client_order_id for item in await connector.open_orders()]
        for order_id in ("cancel-1", "never-sent"):
            error = await self._raises(connector.cancel(order_id), UnknownOrderState)
            assert error.code == "ORDER_UNKNOWN"
            assert error.exit_code == 5

    # ------------------------------------------------------------------ 17: fills cursor

    @_sync
    async def test_17_fills_cursor_is_a_resume_token(self, connector: Connector) -> None:
        instrument = await self._ready(connector)
        empty = await connector.fills_since(None)
        assert empty.fills == ()
        assert empty.cursor is None
        await self._fill_orders(connector, instrument, 3)
        seen: list[str] = []
        cursors: list[str | None] = [None]
        for _ in range(50):
            page = await connector.fills_since(cursors[-1])
            if not page.fills:
                assert page.cursor == cursors[-1]
                break
            assert page.cursor is not None
            assert page.cursor != cursors[-1]
            seen.extend(fill.fill_id for fill in page.fills)
            cursors.append(page.cursor)
        else:
            raise AssertionError("fills paging did not finish")
        assert len(seen) >= 3
        assert len(seen) == len(set(seen))
        assert len(cursors) >= 3, "a full page must be followed by another page"
        resumed = await connector.fills_since(cursors[1])
        assert [fill.fill_id for fill in resumed.fills] == seen[len(seen) - len(resumed.fills) :]
        assert not set(fill.fill_id for fill in resumed.fills) & set(
            seen[: len(seen) - len(resumed.fills)]
        )
        again = await connector.fills_since(cursors[-1])
        assert again.fills == ()
        assert again.cursor == cursors[-1]
        error = await self._raises(
            connector.fills_since(self.foreign_cursor()), ConnectorConfigError
        )
        assert error.code == "CONNECTOR_CONFIG"

    # ------------------------------------------------------------------ 18: status mapping

    @_sync
    async def test_18_status_mapping(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        instrument = await self._ready(connector)
        assert set(transport.venue_statuses.values()) <= set(OrderStatus)
        for index, (raw, expected) in enumerate(sorted(transport.venue_statuses.items())):
            order_id = f"status-{index}"
            order = self.sample_order(instrument, order_id)
            await connector.submit(replace(order, qty=order.qty + instrument.step_size * index))
            transport.force_venue_status(order_id, raw)
            found: list[OrderState] = [
                item for item in await connector.open_orders() if item.client_order_id == order_id
            ]
            if expected in _OPEN:
                assert [item.status for item in found] == [expected], raw
            else:
                assert found == [], raw
        assert OrderStatus.UNKNOWN in transport.venue_statuses.values()

    # ------------------------------------------------------------------ 19: error mapping

    @_sync
    async def test_19_error_mapping(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        instrument = await self._ready(connector)
        order = self.sample_order(instrument, "err-1")
        transport.inject("rate_limited")
        limited = await self._raises(connector.account(), RateLimited)
        assert limited.details["retry_after"] > 0
        assert (limited.code, limited.exit_code) == ("CONNECTOR_RATE_LIMITED", 5)
        transport.inject("unavailable")
        down = await self._raises(connector.account(), VenueUnavailable)
        assert (down.code, down.exit_code) == ("VENUE_UNAVAILABLE", 5)
        errors: list[ConnectorError] = [limited, down]
        if connector.capabilities.supports_orders:
            transport.inject("rejected")
            rejected = await self._raises(connector.submit(order), OrderRejected)
            assert rejected.code == "ORDER_REJECTED"
            assert "venue_code" in rejected.details
            assert isinstance(rejected.details["retryable"], bool)
            transport.inject("halted")
            halted = await self._raises(connector.submit(order), AccountHalted)
            assert halted.code == "CONNECTOR_HALTED"
            errors += [rejected, halted]
        for error in errors:
            _walk(error.to_dict(), error.code, allow_float=True)
            assert isinstance(error.exit_code, int)

    # ------------------------------------------------------------------ 20, 21: JSON

    @_sync
    async def test_20_no_float_and_utc_z(
        self, connector: Connector, config: ConnectorConfig
    ) -> None:
        instrument = await self._ready(connector)
        await self._leave_a_fill(connector, instrument, "json-1")
        for document in await self._documents(connector, config):
            _walk(document, "doc")

    @_sync
    async def test_21_documents_round_trip_through_json(
        self, connector: Connector, config: ConnectorConfig
    ) -> None:
        instrument = await self._ready(connector)
        await self._leave_a_fill(connector, instrument, "json-2")
        for document in await self._documents(connector, config):
            text = json.dumps(document, allow_nan=False)
            assert json.loads(text) == document

    async def _leave_a_fill(
        self, connector: Connector, instrument: Instrument, order_id: str
    ) -> None:
        """One open order and one fill, where the connector takes orders."""
        if connector.capabilities.supports_orders:
            await connector.submit(self.sample_order(instrument, order_id))
            await self._fill_orders(connector, instrument, 1)

    async def _documents(
        self, connector: Connector, config: ConnectorConfig
    ) -> list[dict[str, Any]]:
        instrument = await self._first(connector)
        documents: list[dict[str, Any]] = [
            type(connector).describe_class(),
            config.to_dict(),
            (await connector.constraints(instrument.symbol)).to_dict(),
            (await connector.account()).to_dict(),
            (await connector.fills_since(None)).to_dict(),
        ]
        if connector.capabilities.supports_orders:
            order = self.sample_order(instrument, "doc-1")
            documents.append((await connector.submit(order)).to_dict())
        documents.extend(item.to_dict() for item in await connector.instruments())
        documents.extend(item.to_dict() for item in await connector.open_orders())
        documents.extend(item.to_dict() for item in await connector.doctor())
        return documents

    # ------------------------------------------------------------------ 22: hosts and markers

    @staticmethod
    def _host_set(connector: Connector, environment: Environment) -> set[str]:
        """The hosts ``connector`` declares for ``environment``, lower case."""
        return {item.lower() for item in type(connector).hosts.get(environment, ())}

    @classmethod
    def _sandbox_host(cls, connector: Connector) -> str | None:
        """The host a ``SANDBOX`` account of ``connector`` talks to."""
        return hostname(connector.resolve_base_url(Environment.SANDBOX))

    @classmethod
    def _shares_live_host(cls, connector: Connector) -> bool:
        """Whether the sandbox host is also a declared ``LIVE`` host (C13)."""
        host = cls._sandbox_host(connector)
        return host is not None and host in cls._host_set(connector, Environment.LIVE)

    async def _exercise_every_request(self, connector: Connector) -> None:
        """Send one request through every operation that reaches the venue."""
        await self._login(connector)
        instrument = await self._first(connector)
        await connector.instruments()
        await connector.account()
        await connector.quote(instrument.symbol)
        if connector.capabilities.supports_orders:
            await connector.submit(self.sample_order(instrument, "host-1"))
            await connector.cancel("host-1")
        await connector.open_orders()
        await connector.fills_since(None)

    @_sync
    async def test_22_sandbox_on_a_distinct_host_carries_no_marker(
        self, connector: Connector, config: ConnectorConfig, transport: ContractTransport
    ) -> None:
        cls = type(connector)
        if Environment.SANDBOX not in cls.capabilities.environments:
            pytest.skip("the connector has no SANDBOX environment")
        if not cls.hosts:
            pytest.skip("the connector declares no hosts")
        if self._shares_live_host(connector):
            pytest.skip("the sandbox host is shared with the live host")
        # C14: the host table is complete for both environments even when this class serves one.
        # A SANDBOX-only half must still declare the LIVE hosts so the marker rule stays visible.
        assert cls.hosts.get(Environment.LIVE)
        assert config.environment is Environment.SANDBOX
        assert self._sandbox_host(connector) in self._host_set(connector, Environment.SANDBOX)
        foreign = replace(config, base_url="https://not-a-declared-host.invalid")
        with pytest.raises(ConnectorConfigError) as caught:
            cls(foreign)
        assert caught.value.code == "CONNECTOR_CONFIG"
        assert caught.value.details["field"] == "base_url"
        await self._exercise_every_request(connector)
        assert transport.headers, "the transport records no request headers"
        marker_names = {name.lower() for name in cls.sandbox_headers}
        for headers in transport.headers:
            assert not marker_names & {name.lower() for name in headers}
        assert transport.hosts
        assert not set(transport.hosts) & self._host_set(connector, Environment.LIVE)

    @_sync
    async def test_22b_sandbox_on_a_shared_host_carries_every_marker(
        self, connector: Connector, config: ConnectorConfig, transport: ContractTransport
    ) -> None:
        cls = type(connector)
        if Environment.SANDBOX not in cls.capabilities.environments:
            pytest.skip("the connector has no SANDBOX environment")
        if not cls.hosts or not self._shares_live_host(connector):
            pytest.skip("the sandbox host is distinct from the live host")
        host = self._sandbox_host(connector)
        assert cls.sandbox_headers, f"the shared host '{host}' needs sandbox headers"
        for name, value in cls.sandbox_headers.items():
            assert name.strip() and value, "a sandbox marker needs a name and a value"
        await self._exercise_every_request(connector)
        assert transport.headers, "the transport records no request headers"
        for headers in transport.headers:
            for name, value in cls.sandbox_headers.items():
                assert headers.get(name) == value, f"request without sandbox marker {name}"
        assert transport.hosts
        assert host in set(transport.hosts)

        undeclared = type(f"{cls.__name__}NoMarker", (cls,), {"sandbox_headers": {}})
        with pytest.raises(ConnectorConfigError) as caught:
            undeclared(replace(config, connector_id=cls.id))
        assert caught.value.code == "CONNECTOR_CONFIG"

        def forgetful(self: Connector, extra: Mapping[str, str] | None = None) -> dict[str, str]:
            return dict(extra or {})

        dropped = type(f"{cls.__name__}Dropped", (cls,), {"request_headers": forgetful})
        with pytest.raises(ConnectorConfigError) as caught:
            dropped(replace(config, connector_id=cls.id))
        assert caught.value.code == "CONNECTOR_CONFIG"

    @_sync
    async def test_22_live_hosts_and_markers(
        self, connector: Connector, config: ConnectorConfig, transport: ContractTransport
    ) -> None:
        """Behaviour 22 for a LIVE half: declared hosts, no marker, foreign host refused.

        A ``LIVE``-only class (the SSI shape) has no sandbox; a class serving both runs this
        probe on a LIVE instance built from the same fixture. Every request must resolve into
        ``hosts[LIVE]`` and none may carry a declared sandbox marker (C13/C14).
        """
        cls = type(connector)
        if Environment.LIVE not in cls.capabilities.environments:
            pytest.skip("the connector has no LIVE environment")
        if not cls.hosts:
            pytest.skip("the connector declares no hosts")
        assert cls.hosts.get(Environment.LIVE), "a LIVE half declares its LIVE hosts (C14)"

        live_config = config
        live = connector
        live_transport = transport
        if config.environment is not Environment.LIVE:
            live_config = replace(config, environment=Environment.LIVE, base_url=None)
            live = type(connector)(live_config)
            live_transport = getattr(live, "transport", transport)
        assert live.environment is Environment.LIVE

        foreign = replace(live_config, base_url="https://not-a-declared-host.invalid")
        with pytest.raises(ConnectorConfigError) as caught:
            cls(foreign)
        assert caught.value.code == "CONNECTOR_CONFIG"
        assert caught.value.details["field"] == "base_url"

        if Environment.SANDBOX not in cls.capabilities.environments:
            with pytest.raises(ConnectorEnvironmentUnavailable) as refused:
                cls(replace(live_config, environment=Environment.SANDBOX))
            assert refused.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
            assert refused.value.details["served"] == ["LIVE"]

        start_hosts = len(live_transport.hosts)
        start_headers = len(live_transport.headers)
        await self._exercise_every_request(live)
        hosts = live_transport.hosts[start_hosts:]
        headers = live_transport.headers[start_headers:]
        assert hosts, "the transport records no request host"
        assert set(hosts) <= self._host_set(live, Environment.LIVE)
        marker_names = {name.lower() for name in cls.sandbox_headers}
        for sent in headers:
            assert not marker_names & {name.lower() for name in sent}

    def test_22c_live_with_a_sandbox_marker_is_refused(
        self, connector: Connector, config: ConnectorConfig
    ) -> None:
        cls = type(connector)
        if not cls.sandbox_headers:
            pytest.skip("the connector declares no sandbox marker")
        if Environment.LIVE not in cls.capabilities.environments:
            pytest.skip("the connector has no LIVE environment")

        def leaky(self: Connector, extra: Mapping[str, str] | None = None) -> dict[str, str]:
            headers = cls.request_headers(self, extra)
            headers.update(type(self).sandbox_headers)
            return headers

        variant = type(f"{cls.__name__}Leaky", (cls,), {"request_headers": leaky})
        with pytest.raises(ConnectorConfigError) as caught:
            variant(replace(config, environment=Environment.LIVE))
        assert caught.value.code == "CONNECTOR_CONFIG"

    @_sync
    async def test_22d_base_url_is_normalized(
        self, connector: Connector, config: ConnectorConfig
    ) -> None:
        """C9: core removes a base URL's trailing slashes before any connector joins a path.

        Every connector builds its request paths as the resolved base plus ``/...``. A config
        ending in ``/`` therefore sent ``//api/v3/time`` — and a signature over that path failed
        with the venue's authentication error. The probe builds the connector from that config
        (``make_connector``),
        exercises every request and requires the value the connector receives to be the clean
        base, so no venue has to remember a normalization rule of its own.
        """
        environment = config.environment
        canonical = connector.resolve_base_url(environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/"), (
            f"the base URL of connector '{type(connector).id}' for {environment.value} ends in "
            "'/'; core must normalize it so the connector joins one slash, never '//' (C9)"
        )
        self._connector_type = type(connector)
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            variant = self.make_connector(dirty)
            resolved = variant.resolve_base_url(environment)
            assert resolved == canonical, (
                f"base_url '{dirty.base_url}' reaches the connector as '{resolved}'; core must "
                f"strip trailing slashes so the joined request path is '{canonical}/...' and "
                "never '...//...' (C9)"
            )
            await self._exercise_every_request(variant)

    # ------------------------------------------------------------------ 23: doctor

    @_sync
    async def test_23_doctor(self, connector: Connector) -> None:
        await self._login(connector)
        checks = await connector.doctor()
        names = {check.name for check in checks}
        assert {"credentials", "permissions", "clock_skew", "ip_allowlist"} <= names
        for check in checks:
            document = check.to_dict()
            assert set(document) == {"name", "ok", "detail", "fix"}
            assert self.secret_marker not in json.dumps(document)

    # ------------------------------------------------------------------ 25: attribution

    async def _probe_attribution(self, connector: Connector, transport: ContractTransport) -> None:
        """Submit two indistinguishable orders, fill one, and require proof or ``UNKNOWN`` (D9)."""
        instrument = await self._ready(connector)
        ids = ("attribute-a", "attribute-b")
        first = self.sample_order(instrument, ids[0])
        acks = [
            await connector.submit(first),
            await connector.submit(replace(first, client_order_id=ids[1])),
        ]
        before = {item.client_order_id: item for item in await connector.open_orders()}
        venue_ids: list[str | None] = [
            ack.venue_order_id or (before[order_id].venue_order_id if order_id in before else None)
            for ack, order_id in zip(acks, ids, strict=True)
        ]
        echoed = all(venue_ids) and len(set(venue_ids)) == len(ids)
        filled = transport.fill_one(ids)
        assert filled in ids, f"the transport filled {filled!r}, not one of {ids}"
        other = ids[1] if filled == ids[0] else ids[0]

        if echoed:
            page = await connector.fills_since(None)
            assert [fill.client_order_id for fill in page.fills] == [filled], (
                f"the venue filled '{filled}'; an echoed order id must bind that fill to "
                f"'{filled}', never to its indistinguishable twin."
            )
            states = {item.client_order_id: item for item in await connector.open_orders()}
            assert filled not in states, f"'{filled}' is filled, so it is not an open order"
            assert other in states, f"'{other}' did not fill, so it must stay open"
            assert states[other].status in _OPEN - {OrderStatus.UNKNOWN}, (
                f"'{other}' is provably open; its status is not UNKNOWN"
            )
            await connector.cancel(other)
            terminal = await self._raises(connector.cancel(filled), UnknownOrderState)
            assert terminal.code == "ORDER_UNKNOWN"
            return

        writes = transport.writes
        states = {item.client_order_id: item for item in await connector.open_orders()}
        missing = [order_id for order_id in ids if order_id not in states]
        assert not missing, (
            "the venue filled one of two orders identical in every attribute it echoes; neither "
            f"can be bound, so both must stay visible as UNKNOWN, but {missing} disappeared "
            "(a guess, not proof)"
        )
        for order_id in ids:
            assert states[order_id].status is OrderStatus.UNKNOWN, (
                f"order '{order_id}' cannot be proven from the venue's evidence; its state is "
                "UNKNOWN, never the status of its indistinguishable twin"
            )
        for order_id in ids:
            error = await self._raises(connector.cancel(order_id), UnknownOrderState)
            assert error.code == "ORDER_UNKNOWN"
            assert error.exit_code == 5
            assert error.details["client_order_id"] == order_id
            candidates = error.details.get("candidates")
            assert candidates == list(ids), (
                "an unattributable cancel raises ORDER_UNKNOWN with details.candidates naming "
                f"every client order id the venue cannot tell apart; got {candidates!r}"
            )
        assert transport.writes == writes, "a cancel whose target is not proven must send nothing"

    @_sync
    async def test_25_attribution_is_proven_or_unknown(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        await self._probe_attribution(connector, transport)

    # ------------------------------------------------------------------ 26: venue strings (D7)

    @staticmethod
    def _assert_no_marker(marker: str, value: Any, label: str) -> None:
        """Fail when ``marker`` survives in any field or in the model's JSON view."""
        leaked = _marker_paths(value, marker, label)
        document = getattr(value, "to_dict", None)
        if callable(document):
            leaked.extend(_marker_paths(document(), marker, f"{label}.to_dict()"))
        assert not leaked, (
            f"a venue-supplied string leaked the echo marker at {', '.join(leaked)}; sanitize "
            "every venue string at the parse boundary before it reaches a model, details, a log "
            "call, an audit row or an exception (Spec 33 D7)."
        )

    def _assert_error_without_marker(self, marker: str, error: ConnectorError, label: str) -> None:
        """Fail when ``marker`` survives in ``str``, ``repr``, ``details`` or ``to_dict()``."""
        view = {"str": str(error), "repr": repr(error), "details": error.details}
        self._assert_no_marker(marker, view, label)

    @_sync
    async def test_26_venue_strings_are_sanitized(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        """Every venue-supplied string is sanitized before it reaches the caller (D7).

        The sink list is deliberately redundant: the rejection message, the venue code, the
        venue order id, an ack warning and every fill id. A connector that scrubs only the
        message — the bug this behaviour exists for — fails on one of the others.
        """
        marker = self.echo_marker
        if marker is None:
            return
        await self._login(connector)
        instrument = await self._first(connector)
        with _capture_records() as records:
            ack = await connector.submit(self.sample_order(instrument, "echo-1"))
            self._assert_no_marker(marker, ack, "OrderAck")
            assert ack.warnings, "the venue-echo fixture must put the marker in a warning"

            transport.inject("rejected")
            rejected = await self._raises(
                connector.submit(self.sample_order(instrument, "echo-2")), OrderRejected
            )
            self._assert_error_without_marker(marker, rejected, "OrderRejected")
            assert rejected.details.get("venue_code"), "a venue rejection carries its code"

            await connector.submit(self.sample_order(instrument, "echo-cancel"))
            await connector.cancel("echo-cancel")
            unknown = await self._raises(connector.cancel("echo-never"), UnknownOrderState)
            self._assert_error_without_marker(marker, unknown, "UnknownOrderState")

            transport.force_venue_status("echo-1", "???")
            states = await connector.open_orders()
            assert states, "the venue-echo fixture must leave an open order"
            assert any(state.reject_reason for state in states), (
                "the venue-echo fixture must put the marker in an order field too"
            )
            for state in states:
                self._assert_no_marker(marker, state, f"OrderState[{state.client_order_id}]")

            await self._fill_orders(connector, instrument, 1)
            page = await connector.fills_since(None)
            assert page.fills, "the venue-echo fixture must produce a fill"
            for fill in page.fills:
                self._assert_no_marker(marker, fill, f"Fill[{fill.fill_id}]")

        for record in records:
            text = record.getMessage()
            assert marker not in text, (
                f"a log record leaked the venue echo marker in {record.name}: {text!r}; "
                "sanitize venue strings before the log call (Spec 33 D7)."
            )

    # ------------------------------------------------------------------ 31: no orders

    @_sync
    async def test_31_a_connector_without_orders_refuses_them(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        """With ``supports_orders`` false, submit and cancel refuse and send nothing."""
        if connector.capabilities.supports_orders:
            return
        instrument = await self._ready(connector)
        writes = transport.writes
        for operation in (
            connector.submit(self.sample_order(instrument, "none-1")),
            connector.cancel("none-1"),
        ):
            error = await self._raises(operation, AccountHalted)
            assert error.details.get("reason") == ORDERS_REFUSED
        assert transport.writes == writes

    # ------------------------------------------------------------------ 29: the touch

    @_sync
    async def test_29_quote_matches_the_flag(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        """C22 behaviour 29: a declared touch is a valid ``Quote`` and writes nothing.

        A connector whose ``supports_quote`` is false must return ``None`` without touching the
        venue; the executor's ``EXEC_NO_QUOTE`` is the refusal that follows. A true flag must
        answer a ``Quote`` with ``Decimal`` fields, ``bid < ask``, positive prices and sizes, an
        aware UTC ``at`` and a sanitised symbol, and the read must not count as a venue write.
        """
        cls = type(connector)
        if not cls.capabilities.supports_quote:
            assert await connector.quote("ZZZ") is None, (
                f"connector '{cls.id}' does not support quotes but did not return None."
            )
            return
        instrument = await self._ready(connector)
        writes = transport.writes
        quote = await connector.quote(instrument.symbol)
        assert isinstance(quote, Quote), (
            f"connector '{cls.id}' declares supports_quote but returned "
            f"{type(quote).__name__}, not Quote."
        )
        for name in ("bid", "ask", "bid_size", "ask_size"):
            value = getattr(quote, name)
            assert isinstance(value, Decimal), (
                f"Quote.{name} is {type(value).__name__}, not Decimal."
            )
        assert quote.bid > 0 and quote.ask > 0, f"Quote prices must be positive: {quote}."
        assert quote.bid_size > 0 and quote.ask_size > 0, f"Quote sizes must be positive: {quote}."
        assert quote.bid < quote.ask, f"Quote bid {quote.bid} is not below ask {quote.ask}."
        offset = quote.at.utcoffset()
        assert quote.at.tzinfo is not None and offset is not None and offset == timedelta(0), (
            f"Quote.at {quote.at!r} must be aware UTC."
        )
        assert quote.symbol == instrument.symbol, (
            f"Quote.symbol {quote.symbol!r} does not name the requested {instrument.symbol!r}."
        )
        assert self.secret_marker not in quote.symbol
        if self.echo_marker is not None:
            assert self.echo_marker not in json.dumps(quote.to_dict())
        _walk(quote.to_dict(), "Quote")
        assert transport.writes == writes, (
            f"connector '{cls.id}' counted a venue write while reading a Quote; a touch is a read."
        )

    # ------------------------------------------------------------------ 30: one instrument

    #: A symbol no venue lists; behaviour 30 expects ``instrument`` to refuse it.
    unknown_symbol: ClassVar[str] = "ZZZNOTLISTED"

    @_sync
    async def test_30_instrument_agrees_with_instruments(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        """Spec 33 D8 behaviour 30: ``instrument(symbol)`` is the listed instrument, read only.

        The service compares its ``quote`` with the account's caps currency, so it must name the
        same symbol and quote currency as ``instruments()``, be an ``Instrument``, write nothing,
        and refuse an unknown symbol as ``ConnectorConfigError``. The base default passes by
        construction; a per-symbol override must agree with the list.
        """
        cls = type(connector)
        await self._login(connector)
        listed = await connector.instruments()
        assert listed, "the connector lists no instrument"
        writes = transport.writes
        for item in listed[:3]:
            one = await connector.instrument(item.symbol)
            assert isinstance(one, Instrument), (
                f"connector '{cls.id}' answered instrument({item.symbol!r}) with "
                f"{type(one).__name__}, not Instrument."
            )
            assert (one.symbol, one.quote) == (item.symbol, item.quote), (
                f"instrument({item.symbol!r}) is {one.symbol}/{one.quote} but instruments() "
                f"lists {item.symbol}/{item.quote}."
            )
        await self._raises(connector.instrument(self.unknown_symbol), ConnectorConfigError)
        assert transport.writes == writes, (
            f"connector '{cls.id}' counted a venue write while reading an instrument."
        )

    # ------------------------------------------------------------------ 32: the event stream

    @_sync
    async def test_32_the_stream_matches_the_flag(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        """The words of the stream (Spec 33 section 14.12): asked only with ``supports_stream``.

        The address is one the core accepts, the sign-in is made anew for each connection, every
        message is text, and none of the four methods sends a request.
        """
        cls = type(connector)
        if not cls.capabilities.supports_stream:
            pytest.skip("this connector has no event stream (supports_stream is false)")
        assert isinstance(connector, StreamsEvents), "a method of StreamsEvents is missing"
        instrument = await self._ready(connector)
        sent = len(transport.hosts)
        environment = connector.environment
        require_stream_url(cls.id, environment, cls, connector.stream_url())
        now = connector.now()
        first, second = connector.stream_hello(now), connector.stream_hello(now)
        assert first and first != second, "a sign-in is used once: make it anew"
        for asked in (first, second, connector.stream_subscribe([instrument.symbol])):
            assert isinstance(asked, list) and all(isinstance(text, str) for text in asked)
        try:
            answer = connector.stream_read("\x00 no message of any venue")
        except Exception:  # an exception says "this cannot be read"
            answer = StreamAnswer()
        assert not (answer.signed_in or answer.events or answer.reply)
        assert len(transport.hosts) == sent, "the words of the stream send no request"

    # ------------------------------------------------------------------ 33: a check before a send

    @_sync
    async def test_33_a_check_refuses_what_the_send_refuses(
        self, connector: Connector, transport: ContractTransport
    ) -> None:
        """``check_order`` and ``check_cancel`` (Spec 33 section 5.6): both or neither.

        What a check refuses, ``submit`` or ``cancel`` refuses with the same code and no write.
        What it lets through reaches the venue. A check writes nothing.
        """
        cls = type(connector)
        names = ("check_order", "check_cancel")
        methods = {name: getattr(connector, name, None) for name in names}
        if not cls.capabilities.supports_orders or not any(map(callable, methods.values())):
            pytest.skip("this connector does not check an order before it is sent")
        for name, method in methods.items():
            assert callable(method), f"connector '{cls.id}' has no '{name}'; it needs {names}."
        check_order, check_cancel = (cast("Any", method) for method in methods.values())
        instrument = await self._ready(connector)
        good = self.sample_order(instrument, "check-1")
        step, tick = instrument.step_size, instrument.tick_size
        orders = {
            "good": good,
            "reduce_only": replace(good, client_order_id="check-2", reduce_only=True),
            "off_step": replace(good, client_order_id="check-3", qty=good.qty + step / 2),
            "above_max": replace(good, client_order_id="check-4", qty=instrument.max_qty + step),
            "off_tick": replace(good, client_order_id="check-5", limit_price=tick * 7 + tick / 2),
        }
        for name, order in orders.items():
            writes = transport.writes
            checked = await self._code(check_order(order))
            assert transport.writes == writes, f"{name}: 'check_order' counted a venue write."
            sent = await self._code(connector.submit(order))
            if checked:
                assert (sent, transport.writes) == (checked, writes), (
                    f"{name}: 'check_order' refuses it with {checked}, and 'submit' answers "
                    f"{sent or 'an order'} after {transport.writes - writes} writes."
                )
            else:
                assert transport.writes > writes, (
                    f"{name}: 'check_order' lets it through, and 'submit' refuses it with "
                    f"{sent} before any request."
                )
            assert name != "good" or not checked, f"'check_order' refuses a good order: {checked}."
        for order_id, over in (("check-1", False), ("check-1", True), ("check-0", True)):
            writes = transport.writes
            checked = await self._code(check_cancel(order_id))
            assert transport.writes == writes, "'check_cancel' counted a venue write."
            sent = await self._code(connector.cancel(order_id))
            wanted = "ORDER_UNKNOWN" if over else ""
            assert (checked, sent) == (wanted, wanted), (
                f"the cancel of {'an order that is not open' if over else 'an open order'}: "
                f"'check_cancel' answers {checked or 'yes'}, 'cancel' {sent or 'yes'}."
            )

    @staticmethod
    async def _code(awaitable: Awaitable[Any]) -> str:
        """The code of the refusal, or ``""``."""
        try:
            await awaitable
        except ConnectorError as error:
            return error.code
        return ""

    # ------------------------------------------------------------------ 27: one copy

    def test_27_the_mapping_is_defined_once(self, connector: Connector) -> None:
        """Every sealed name has at most one definition in the import graph (Spec 34, C19)."""
        assert_single_source(type(connector))

    # ------------------------------------------------------------------ 28: environment fence

    @staticmethod
    def _served_and_missing(cls: type[Connector]) -> tuple[Environment, Environment]:
        """The environment the class serves, and one it does not (SANDBOX first when both)."""
        environments = tuple(cls.capabilities.environments)
        served = Environment.SANDBOX if Environment.SANDBOX in environments else environments[0]
        missing = Environment.LIVE if served is Environment.SANDBOX else Environment.SANDBOX
        return served, missing

    async def _probe_service_fence(self, cls: type[Connector], tmp_path: Path) -> None:
        """28(c): the service never adds or reads a document whose half is missing.

        A document is written for the environment the synthetic class serves, then flipped to
        the other environment to model a package that lost a half after the account existed; the
        read path must raise the named error before any request. A second synthetic id serves
        both environments with distinct classes, and a ``LIVE`` document must get the ``LIVE``
        one.
        """
        from vector_trading.connectors.service import ConnectorService

        def half(suffix: str, connector_id: str, environment: Environment) -> type[Connector]:
            """A class of ``cls`` that serves only ``environment``. Where ``cls`` has no address
            for it, it gets one that no resolver knows: a constructor may refuse to run without
            one, and what is probed here is the service. No request is sent to it."""
            served: dict[str, Any] = {
                "id": connector_id,
                "capabilities": replace(cls.capabilities, environments=(environment,)),
            }
            if not cls.base_urls.get(environment):
                host = f"{environment.value.lower()}.fence.invalid"
                served["base_urls"] = {**cls.base_urls, environment: f"https://{host}"}
                hosts = (*cls.hosts.get(environment, ()), host)
                served["hosts"] = {**cls.hosts, environment: hosts}
            return type(f"{cls.__name__}{suffix}", (cls,), served)

        # A SANDBOX-only id ends with ``-sandbox`` and a LIVE one does not (Spec 34, 12.2), so
        # the two classes of the second probe have an id each.
        one_id = f"{cls.id}-fence-one-sandbox"
        both_id = f"{cls.id}-fence-both"
        both_sandbox_id = f"{cls.id}-fence-both-sandbox"
        sandbox_only = half("SandboxOnlyFence", one_id, Environment.SANDBOX)
        sandbox_half = half("SandboxHalfFence", both_sandbox_id, Environment.SANDBOX)
        live_half = half("LiveHalfFence", both_id, Environment.LIVE)
        service = ConnectorService(tmp_path)
        registry.register(sandbox_only)
        try:
            with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
                service.add_account(
                    f"{one_id}:live",
                    environment=Environment.LIVE,
                    fields=self.credentials(),
                )
            assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
            assert caught.value.details["served"] == ["SANDBOX"]
            assert caught.value.details["install"] == install_for(one_id, Environment.LIVE)
            assert service.store.load(one_id, "live") is None
            assert service._open == {}, "a refused add must not construct a connector"

            service.add_account(
                f"{one_id}:main",
                environment=Environment.SANDBOX,
                fields=self.credentials(),
            )
            document = service.store.load(one_id, "main")
            assert document is not None
            service.store.save(replace(document, environment=Environment.LIVE))
            with pytest.raises(ConnectorEnvironmentUnavailable):
                service.get_account(f"{one_id}:main")
            with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
                await service.account_snapshot(f"{one_id}:main")
            assert caught.value.details["served"] == ["SANDBOX"]
            assert service._open == {}, "a refused read must not construct a connector"

            registry.register(sandbox_half)
            registry.register(live_half)
            service.add_account(
                f"{both_id}:live",
                environment=Environment.LIVE,
                fields=self.credentials(),
            )
            live_document = service.store.load(both_id, "live")
            assert live_document is not None
            assert live_document.environment is Environment.LIVE
            resolved = service._connector_class(live_document.connector, live_document.environment)
            assert resolved is live_half, (
                f"a LIVE document resolved to {resolved.__module__}.{resolved.__qualname__}; "
                "the class handed to the constructor must be the LIVE half"
            )
            assert resolved is not sandbox_half
            assert type(resolved(service._config(live_document, resolved))) is live_half
        finally:
            registry.clear()

    @_sync
    async def test_28_the_environment_fence(
        self, connector: Connector, config: ConnectorConfig, tmp_path: Path
    ) -> None:
        """A class serves only its declared environments, and resolution never crosses (C19).

        (a) each registry key of the id resolves to a class that advertises it; (b) a class
        serving one environment refuses a config for the other with the named error and
        ``served``; (c) the service refuses to add or read a document whose half is missing,
        before any request, and hands a ``LIVE`` document the ``LIVE`` half. A connector this
        file does not register (a probe) skips only (a): there is no key to resolve.
        """
        cls = type(connector)
        available = registry.discover()
        for environment in sorted(
            (item for (known, item) in available if known == cls.id), key=str
        ):
            resolved = registry.resolve(cls.id, environment)
            assert issubclass(resolved, Connector)
            assert environment in resolved.capabilities.environments, (
                f"resolve('{cls.id}', {environment.value}) returned {resolved.__module__}."
                f"{resolved.__qualname__}, which does not advertise {environment.value} "
                "(Spec 34, behaviour 28a)"
            )

        served, missing = self._served_and_missing(cls)
        half = type(
            f"{cls.__name__}EnvironmentFence",
            (cls,),
            {"capabilities": replace(cls.capabilities, environments=(served,))},
        )
        with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
            half(replace(config, environment=missing))
        error = caught.value
        assert error.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert error.exit_code == 1
        assert error.details["connector_id"] == cls.id
        assert error.details["environment"] == missing.value
        assert error.details["served"] == [served.value], (
            "the constructor fence reports the class's own environments in details.served"
        )
        assert error.details["install"] == install_for(cls.id, missing)
        assert missing.value in str(error)

        await self._probe_service_fence(cls, tmp_path)
