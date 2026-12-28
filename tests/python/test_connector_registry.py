"""The registry keyed by ``(id, Environment)``, the environment fence, the contract revision.

Spec 34 sections 2.1, 4, 5 and 8: one class per environment, two classes on one key fail
loudly, a missing half is the named error with the distribution to install, ``describe_all()``
grows ``halves``, and the sealed ``KNOWN_LIVE`` table is data that imports nothing. Section 12
adds the id rule at registration, the alias of accounts made before the split and the rows of
live connectors that are not installed.
"""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from order_double import InstalledPackage, install_official

from vector_trading.connectors import registry, venues
from vector_trading.connectors.base import CONTRACT_REVISION, MIN_CONTRACT_REVISION, Connector
from vector_trading.connectors.demo_guard import ORDER_ROWS
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorNotFound,
)
from vector_trading.connectors.fake import (
    FakeConnector,
    FakeOtpConnector,
    FakeSharedHostConnector,
)
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService

if TYPE_CHECKING:
    from collections.abc import Iterator

VENUES = Path(venues.__file__).resolve()

#: The distribution that ships every live half, as published. A literal, never read back from
#: ``KNOWN_LIVE``: a table value that names a package nobody publishes must fail here, not at
#: ``pip install``.
LIVE_DISTRIBUTION = "vector-trading-connectors"

#: Every distribution this project publishes: this repository's wheel and the connector wheel (the
#: live halves). Literal on purpose, for the same reason.
PUBLISHED_DISTRIBUTIONS = frozenset({"vector-trading", "vector-trading-connectors"})


#: The package that ships each sandbox connector, written out for the same reason.
PACKAGE_OF = {
    "binance-demo": "equitysi.binance-demo",
    "binance-sandbox": "equitysi.binance-demo",
    "bybit-sandbox": "equitysi.bybit-sandbox",
    "dnse-sandbox": "equitysi.dnse-sandbox",
    "okx-sandbox": "equitysi.okx-sandbox",
}


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("VT_CONNECTORS", raising=False)
    monkeypatch.setattr(registry, "_entry_points", lambda: [])
    yield
    registry.clear()


def _split(
    connector_id: str,
    *,
    sandbox: dict[str, Any] | None = None,
    live: dict[str, Any] | None = None,
) -> tuple[type[FakeConnector], type[FakeConnector]]:
    """Two halves of one id, each declaring exactly one environment.

    Only a test connector (``fake-*``) may hold both environments of one id (section 12.2).
    """
    base = {
        "id": connector_id,
        "name": "Mixed venue",
        "description": "Two halves of one id.",
    }
    sandbox_half = type(
        "SandboxHalf",
        (FakeConnector,),
        {
            **base,
            **(sandbox or {}),
            "capabilities": replace(
                FakeConnector.capabilities, environments=(Environment.SANDBOX,)
            ),
        },
    )
    live_half = type(
        "LiveHalf",
        (FakeConnector,),
        {
            **base,
            **(live or {}),
            "capabilities": replace(FakeConnector.capabilities, environments=(Environment.LIVE,)),
        },
    )
    return sandbox_half, live_half


# ---------------------------------------------------------------------- the key


def test_discover_is_keyed_by_id_and_environment() -> None:
    available = registry.discover()
    assert available[("fake", Environment.SANDBOX)] is FakeConnector
    assert available[("fake", Environment.LIVE)] is FakeConnector
    assert all(isinstance(key, tuple) and len(key) == 2 for key in available)
    assert {("fake-otp", Environment.SANDBOX), ("fake-shared", Environment.LIVE)} <= set(available)


def test_registering_the_same_class_twice_is_a_no_op() -> None:
    before = registry.discover()
    assert registry.register(FakeConnector) is FakeConnector
    assert registry.register(FakeSharedHostConnector) is FakeSharedHostConnector
    assert registry.discover() == before


def test_two_classes_on_one_key_fail_loudly() -> None:
    class Overlap(FakeConnector):
        id = "fake"

    registry.discover()
    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(Overlap)
    message = str(caught.value)
    assert "vector_trading.connectors.fake" in message, message
    assert "test_connector_registry" in message, message
    assert "SANDBOX" in message, message
    assert "Upgrade the package" in message, message
    assert caught.value.code == "CONNECTOR_CONFIG"
    # The failed registration wrote nothing: the original class still owns both keys.
    assert registry.resolve("fake", Environment.SANDBOX) is FakeConnector
    assert registry.resolve("fake", Environment.LIVE) is FakeConnector


def test_a_disjoint_environment_takes_only_its_own_key() -> None:
    sandbox_half, live_half = _split("fake-split")
    registry.register(sandbox_half)
    registry.register(live_half)
    assert registry.resolve("fake-split", Environment.SANDBOX) is sandbox_half
    assert registry.resolve("fake-split", Environment.LIVE) is live_half


# ---------------------------------------------------------------------- resolve and the fence


def test_resolve_returns_only_a_class_that_serves_the_environment() -> None:
    for environment in (Environment.SANDBOX, Environment.LIVE):
        cls = registry.resolve("fake", environment)
        assert issubclass(cls, Connector)
        assert environment in cls.capabilities.environments
    assert registry.resolve("fake-otp", Environment.LIVE) is FakeOtpConnector


def test_a_live_connector_that_is_not_installed_is_named_with_the_install_hint() -> None:
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.resolve("binance", Environment.LIVE)
    error = caught.value
    assert error.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
    assert error.exit_code == 1
    assert error.details == {
        "connector_id": "binance",
        "environment": "LIVE",
        "served": [],
        "install": LIVE_DISTRIBUTION,
    }
    assert str(error) == (
        "connector 'binance' is not installed. Install 'vector-trading-connectors' at the PC's "
        "terminal for LIVE, or use 'binance-sandbox' for a test account."
    )


@pytest.mark.parametrize(
    ("connector_id", "environment", "message"),
    [
        (
            "binance",
            Environment.SANDBOX,
            "connector 'binance' serves LIVE, not SANDBOX; for a test account use "
            "'binance-sandbox'.",
        ),
        (
            "binance-sandbox",
            Environment.LIVE,
            "connector 'binance-sandbox' serves SANDBOX, not LIVE; for a live account use "
            "'binance'.",
        ),
        (
            "ssi",
            Environment.SANDBOX,
            "connector 'ssi' serves LIVE, not SANDBOX; this venue has no sandbox connector.",
        ),
    ],
)
def test_the_wrong_environment_names_the_connector_to_use(
    connector_id: str, environment: Environment, message: str
) -> None:
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.resolve(connector_id, environment)
    assert str(caught.value) == message


def test_an_installed_live_connector_serves_live_only(monkeypatch: pytest.MonkeyPatch) -> None:
    live = type(
        "BinanceLive",
        (FakeConnector,),
        {
            "id": "binance",
            "capabilities": replace(FakeConnector.capabilities, environments=(Environment.LIVE,)),
        },
    )
    registry.register(live)
    assert registry.resolve("binance", Environment.LIVE) is live
    assert registry.default_environment("binance") is Environment.LIVE
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.resolve("binance", Environment.SANDBOX)
    assert caught.value.details["served"] == ["LIVE"]
    row = {item["id"]: item for item in registry.describe_all()}["binance"]
    assert (row["kind"], row["venue"], row["installed"], row["install"]) == (
        "live",
        "binance",
        True,
        None,
    )


def test_an_id_served_nowhere_is_not_found_not_environment_unavailable() -> None:
    with pytest.raises(ConnectorNotFound) as caught:
        registry.resolve("nowhere", Environment.LIVE)
    assert caught.value.code == "CONNECTOR_NOT_FOUND"
    assert caught.value.details["known"] == [
        "fake",
        "fake-otp",
        "fake-shared",
    ]
    with pytest.raises(ConnectorNotFound):
        registry.get("nowhere")


def test_get_resolves_the_config_environment() -> None:
    live = registry.get(
        "fake",
        ConnectorConfig(connector_id="fake", account="main", environment=Environment.LIVE),
    )
    assert live.environment is Environment.LIVE
    sandbox = registry.get(
        "fake",
        ConnectorConfig(connector_id="fake", account="main", environment=Environment.SANDBOX),
    )
    assert sandbox.environment is Environment.SANDBOX


def test_get_without_a_config_prefers_sandbox_else_the_only_environment() -> None:
    live_only = type(
        "LiveOnly",
        (FakeConnector,),
        {
            "id": "venue-x",
            "capabilities": replace(FakeConnector.capabilities, environments=(Environment.LIVE,)),
        },
    )
    registry.register(live_only)
    assert registry.get("fake").environment is Environment.SANDBOX
    assert registry.get("venue-x").environment is Environment.LIVE


def test_a_live_config_never_gets_a_sandbox_class() -> None:
    sandbox_half, _ = _split("fake-guard")
    registry.register(sandbox_half)
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.get(
            "fake-guard",
            ConnectorConfig(
                connector_id="fake-guard", account="main", environment=Environment.LIVE
            ),
        )
    assert caught.value.details["served"] == ["SANDBOX"]


# ---------------------------------------------------------------------- the id rule


def _venue_class(connector_id: str, *environments: Environment) -> type[FakeConnector]:
    return type(
        "VenueClass",
        (FakeConnector,),
        {
            "id": connector_id,
            "__module__": "some_package.venue",
            "capabilities": replace(FakeConnector.capabilities, environments=environments),
        },
    )


@pytest.mark.parametrize(
    ("connector_id", "environments"),
    [
        ("venue-x", (Environment.SANDBOX,)),
        ("venue-x-sandbox", (Environment.LIVE,)),
        ("venue-x", (Environment.SANDBOX, Environment.LIVE)),
        ("venue-x-sandbox", (Environment.SANDBOX, Environment.LIVE)),
    ],
)
def test_registration_refuses_an_id_that_does_not_say_its_one_environment(
    connector_id: str, environments: tuple[Environment, ...]
) -> None:
    before = registry.discover()
    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(_venue_class(connector_id, *environments))
    assert "some_package.venue" in str(caught.value)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert registry.discover() == before


def test_a_fake_name_alone_is_not_a_test_connector() -> None:
    """The exemption needs the fakes' own base, which opens no network."""

    class Imposter(Connector):  # type: ignore[misc]
        id = "fake-imposter"
        name = "Imposter"
        version = "1"
        description = "Not a fake."
        fields = FakeConnector.fields
        auth_steps = FakeConnector.auth_steps
        capabilities = FakeConnector.capabilities

    Imposter.__abstractmethods__ = frozenset()
    with pytest.raises(ConnectorConfigError, match="declares 2 environments"):
        registry.register(Imposter)


@pytest.mark.parametrize(
    ("connector_id", "environment"),
    [("venue-x-sandbox", Environment.SANDBOX), ("venue-x", Environment.LIVE)],
)
def test_registration_accepts_an_id_that_says_its_environment(
    connector_id: str, environment: Environment
) -> None:
    cls = _venue_class(connector_id, environment)
    registry.register(cls)
    assert registry.resolve(connector_id, environment) is cls


# ---------------------------------------------------------------------- accounts before the split


def test_legacy_sandbox_is_a_fixed_table_of_the_four_venues_core_had() -> None:
    assert dict(registry.LEGACY_SANDBOX) == {
        venue: f"{venue}-sandbox" for venue in ("binance", "bybit", "dnse", "okx")
    }
    with pytest.raises(TypeError):
        registry.LEGACY_SANDBOX["ssi"] = "ssi-sandbox"  # type: ignore[index]


@pytest.mark.parametrize("venue", ["binance", "bybit", "dnse", "okx"])
def test_only_a_stored_sandbox_document_follows_the_alias(
    venue: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(ConnectorEnvironmentUnavailable) as missing:
        registry.resolve_account(venue, Environment.SANDBOX)
    assert missing.value.details["install"] == PACKAGE_OF[f"{venue}-sandbox"]
    install_official(monkeypatch, tmp_path, f"{venue}-sandbox")
    sandbox = registry.resolve(f"{venue}-sandbox", Environment.SANDBOX)
    old = registry.resolve_account(venue, Environment.SANDBOX)
    assert old.id == venue
    assert issubclass(old, sandbox)
    assert old.__module__ == sandbox.__module__
    assert old.hosts == sandbox.hosts
    assert old.capabilities == sandbox.capabilities
    assert registry.resolve_account(venue, Environment.SANDBOX) is old
    with pytest.raises(ConnectorEnvironmentUnavailable):
        registry.resolve(venue, Environment.SANDBOX)
    with pytest.raises(ConnectorEnvironmentUnavailable):
        registry.resolve_account(venue, Environment.LIVE)


@pytest.mark.parametrize(
    ("connector_id", "environment", "error"),
    [
        ("ssi", Environment.SANDBOX, ConnectorEnvironmentUnavailable),
        ("binance-sandbox", Environment.LIVE, ConnectorEnvironmentUnavailable),
        ("nowhere", Environment.SANDBOX, ConnectorNotFound),
    ],
)
def test_the_alias_serves_nothing_else(
    connector_id: str, environment: Environment, error: type[Exception]
) -> None:
    with pytest.raises(error):
        registry.resolve_account(connector_id, environment)


def test_fill_rules_follow_the_venue_and_nothing_else() -> None:
    for venue in ("binance", "bybit", "dnse", "okx"):
        assert registry.fill_venue(f"{venue}-sandbox") == venue
        assert registry.fill_venue(venue) == venue
    assert registry.fill_venue("dnse-lightspeed-api-v2-sandbox") == "dnse"
    assert registry.fill_venue("dnse-lightspeed-api-v2") == "dnse-lightspeed-api-v2"
    for other in ("fake", "ssi", "ssi-sandbox", "nowhere-sandbox", "okx-sandbox-sandbox"):
        assert registry.fill_venue(other) == other


# ---------------------------------------------------------------------- halves


def test_describe_all_lists_the_three_fakes_and_the_live_connectors_to_install() -> None:
    rows = registry.describe_all()
    assert [row["id"] for row in rows] == [
        "binance",
        "bybit",
        "dnse",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
        "ssi",
    ]
    assert len({tuple(sorted(item)) for item in rows}) == 1, "every row has the same keys"
    assert len({tuple(sorted(item["capabilities"])) for item in rows}) == 1
    absent = {item["id"]: item for item in rows}["binance"]
    assert (absent["kind"], absent["venue"], absent["installed"]) == ("live", "binance", False)
    assert absent["install"] == LIVE_DISTRIBUTION
    assert absent["name"] == "Binance Spot"
    assert absent["halves"] == [] and absent["fields"] == []
    assert absent["capabilities"]["environments"] == ["LIVE"]
    row = {item["id"]: item for item in rows}["fake"]
    assert [half["environment"] for half in row["halves"]] == ["SANDBOX", "LIVE"]
    assert [half["side"] for half in row["halves"]] == ["core", "core"]
    assert row["halves"][0] == {
        "environment": "SANDBOX",
        "side": "core",
        "module": "vector_trading.connectors.fake",
        "version": FakeConnector.version,
    }
    assert row["capabilities"]["environments"] == ["SANDBOX", "LIVE"]
    assert (row["kind"], row["venue"], row["installed"], row["install"]) == (
        "test",
        "fake",
        True,
        None,
    )
    json.dumps(rows, allow_nan=False)


def test_a_disjoint_half_is_external_and_extends_the_union() -> None:
    sandbox_half, live_half = _split(
        "fake-mixed", sandbox={"__module__": "core_side.half"}, live={"__module__": "live_pkg.half"}
    )
    registry.register(sandbox_half)
    registry.register(live_half)
    row = {item["id"]: item for item in registry.describe_all()}["fake-mixed"]
    assert [half["environment"] for half in row["halves"]] == ["SANDBOX", "LIVE"]
    assert [half["side"] for half in row["halves"]] == ["external", "external"]
    assert [half["module"] for half in row["halves"]] == ["core_side.half", "live_pkg.half"]
    assert row["capabilities"]["environments"] == ["SANDBOX", "LIVE"]


def test_halves_that_disagree_are_a_config_error_naming_both_modules() -> None:
    sandbox_half, live_half = _split(
        "fake-disagree",
        sandbox={"__module__": "sandbox_pkg.half"},
        live={"__module__": "live_pkg.half", "name": "A different name"},
    )
    registry.register(sandbox_half)
    registry.register(live_half)
    with pytest.raises(ConnectorConfigError) as caught:
        registry.describe_all()
    message = str(caught.value)
    assert "'name'" in message, message
    assert "sandbox_pkg.half" in message, message
    assert "live_pkg.half" in message, message


# ---------------------------------------------------------------------- contract revision


def test_a_class_above_the_core_revision_names_the_package_and_both_numbers() -> None:
    class Newer(FakeConnector):
        id = "fake-newer"
        contract_revision: ClassVar[int] = CONTRACT_REVISION + 1

    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(Newer)
    message = str(caught.value)
    assert "test_connector_registry" in message, message
    assert str(CONTRACT_REVISION + 1) in message, message
    assert str(CONTRACT_REVISION) in message, message
    assert "Upgrade the package" in message, message


def test_a_class_below_the_minimum_revision_is_too_old() -> None:
    class Older(FakeConnector):
        id = "fake-older"
        contract_revision: ClassVar[int] = MIN_CONTRACT_REVISION - 1

    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(Older)
    assert "too old" in str(caught.value)
    assert "Upgrade vector-trading" in str(caught.value)


def test_a_non_integer_revision_is_refused() -> None:
    class Texty(FakeConnector):
        id = "fake-texty"
        contract_revision = "2"  # type: ignore[assignment]

    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(Texty)
    assert "contract_revision" in str(caught.value)


def test_revision_two_registers_and_an_omitted_revision_is_one() -> None:
    class Current(FakeConnector):
        id = "fake-current"
        contract_revision: ClassVar[int] = CONTRACT_REVISION

    registry.register(Current)
    assert registry.resolve("fake-current", Environment.SANDBOX) is Current
    assert FakeConnector.contract_revision == 1
    assert Connector.contract_revision == 1


# ---------------------------------------------------------------------- KNOWN_LIVE is data


def test_known_live_is_data_and_the_install_hint_imports_nothing() -> None:
    tree = ast.parse(VENUES.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            roots.update(alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.partition(".")[0])
    assert roots <= {"__future__", "vector_trading"}, (
        f"{VENUES} imports {sorted(roots - {'__future__', 'vector_trading'})}; the half table "
        "must be data, so the install hint names a distribution that is not installed"
    )
    assignment = next(
        node
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "KNOWN_LIVE"
    )
    assert isinstance(assignment.value, ast.Dict), "KNOWN_LIVE must be a literal dict"

    before = {name for name in sys.modules if name.split(".")[0] == "vector_trading_connectors"}
    error = ConnectorEnvironmentUnavailable("binance", "LIVE", served=["SANDBOX"])
    after = {name for name in sys.modules if name.split(".")[0] == "vector_trading_connectors"}
    assert before == after, "the lookup must not import the distribution"
    assert error.details["install"] == LIVE_DISTRIBUTION
    assert venues.install_for("nowhere", Environment.LIVE) is None
    assert venues.install_for("ssi", Environment.SANDBOX) is None
    assert venues.install_for("ssi", Environment.LIVE) == LIVE_DISTRIBUTION
    if importlib.util.find_spec("vector_trading_connectors") is None:
        assert LIVE_DISTRIBUTION in str(error)
    for connector_id, package in PACKAGE_OF.items():
        assert venues.install_for(connector_id, Environment.SANDBOX) == package
        assert venues.install_for(connector_id, Environment.LIVE) is None


def test_known_live_names_only_published_distributions() -> None:
    """Every install hint names a distribution this project publishes (the bug this catches)."""
    assert sorted(venues.KNOWN_LIVE) == ["binance", "bybit", "dnse", "okx", "ssi"]
    for connector_id, distribution in venues.KNOWN_LIVE.items():
        assert not connector_id.endswith("-sandbox"), connector_id
        assert distribution in PUBLISHED_DISTRIBUTIONS, (
            f"KNOWN_LIVE['{connector_id}'] names '{distribution}', which is not a distribution "
            f"this project publishes ({', '.join(sorted(PUBLISHED_DISTRIBUTIONS))}); the "
            "install hint would send a user to a package that does not exist"
        )
    assert venues.KNOWN_LIVE["ssi"] == LIVE_DISTRIBUTION


# ---------------------------------------------------------------------- doctor names the half


def test_doctor_names_the_module_that_serves_each_environment(tmp_path: Path) -> None:
    """Spec 34 section 2.2: the doctor reports which module answered, per environment."""
    service = ConnectorService(tmp_path)
    fields = {"api_key": "public-key-1", "api_secret": "MARKER-doctor"}
    service.add_account("fake:sandbox", environment=Environment.SANDBOX, fields=fields)
    service.add_account("fake:live", environment=Environment.LIVE, fields=fields)

    async def run() -> dict[str, list[dict[str, Any]]]:
        try:
            return {
                "SANDBOX": await service.doctor("fake:sandbox"),
                "LIVE": await service.doctor("fake:live"),
            }
        finally:
            await service.aclose()

    for environment, checks in asyncio.run(run()).items():
        half = {item["name"]: item for item in checks}["half"]
        assert half == {
            "name": "half",
            "ok": True,
            "detail": f"vector_trading.connectors.fake serves {environment}",
            "fix": "",
        }


# ------------------------------------------------------------------------------ installed plugins


def _base(connector_id: str) -> str:
    """A fake with the one environment that the id names."""
    demo = connector_id.endswith("-sandbox") or connector_id == "binance-demo"
    return "order_double:" + ("DemoVenue" if demo else "LiveVenue")


def _install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *packages: tuple[str, str, str]
) -> list[InstalledPackage]:
    """Serve these ``(package, connector id, code before the class)`` as installed plugins."""
    found = [
        InstalledPackage(tmp_path / f"site{n}", name, connector_id, _base(connector_id), body)
        for n, (name, connector_id, body) in enumerate(packages)
    ]
    for package in found:
        monkeypatch.syspath_prepend(str(package.site))
    entries = [package.entry() for package in found]
    monkeypatch.setattr(registry, "_entry_points", lambda: entries)
    return found


def _served() -> dict[str, str]:
    """Each connector id that is not core's, and the module that serves it."""
    return {
        key[0]: cls.__module__
        for key, cls in registry.discover().items()
        if not cls.__module__.startswith("vector_trading.")
    }


def _lost() -> dict[str, str]:
    registry.discover()
    return {item.package: item.error for item in registry.broken()}


@pytest.mark.parametrize(
    "body",
    ["raise ImportError('no wire')", "raise SystemExit(3)", "raise RuntimeError('at import')"],
)
def test_a_plugin_that_cannot_load_is_listed_and_the_others_serve(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str
) -> None:
    one, _, three = _install(
        monkeypatch,
        tmp_path,
        ("a.one", "one", ""),
        ("a.two", "two", body),
        ("a.three", "three", ""),
    )
    assert _served() == {"one": one.module, "three": three.module}
    assert list(_lost()) == ["a.two"]
    rows = {row["id"]: row for row in registry.describe_all()}
    assert {"one", "three", "fake"} <= set(rows) and "two" not in rows
    lost = rows["a.two:two"]
    assert (lost["installed"], lost["install"]) == (False, "a.two")
    assert lost["error"].startswith(("ImportError", "SystemExit", "RuntimeError"))
    assert set(lost) == {*rows["ssi"], "error"}
    with pytest.raises(ConnectorNotFound):
        registry.default_environment("two")


def test_two_packages_on_one_id_serve_neither(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, _, other = _install(
        monkeypatch, tmp_path, ("a.one", "shared", ""), ("b.one", "shared", ""), ("c.x", "x", "")
    )
    assert _served() == {"x": other.module}
    lost = _lost()
    assert "'b.one'" in lost["a.one"] and "'a.one'" in lost["b.one"]


@pytest.mark.parametrize("connector_id", ["dnse-sandbox", "binance", "ssi", "fake"])
def test_an_id_of_the_order_table_belongs_to_the_package_of_its_row(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, connector_id: str
) -> None:
    before = {key: cls for key, cls in registry.discover().items() if key[0] == connector_id}
    _install(monkeypatch, tmp_path, ("someone.else", connector_id, ""))
    assert _served() == {}
    assert f"the connector id '{connector_id}' belongs to" in _lost()["someone.else"]
    after = {key: cls for key, cls in registry.discover().items() if key[0] == connector_id}
    assert after == before


@pytest.mark.parametrize("connector_id", sorted(PACKAGE_OF))
def test_an_id_of_the_table_is_served_by_the_package_of_its_row_or_by_nobody(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, connector_id: str
) -> None:
    key = (connector_id, Environment.SANDBOX)
    assert key not in registry.discover()
    with pytest.raises(ConnectorEnvironmentUnavailable) as missing:
        registry.resolve(*key)
    assert missing.value.details["install"] == PACKAGE_OF[connector_id]
    assert PACKAGE_OF[connector_id] in str(missing.value)
    assert registry.default_environment(connector_id) is Environment.SANDBOX

    package = install_official(monkeypatch, tmp_path, connector_id)[connector_id]
    assert registry.discover()[key].__module__ == package.module
    assert registry.discover()[key].__module__ == package.module  # and again
    assert registry.broken() == []
    monkeypatch.setattr(registry, "_entry_points", lambda: [])
    assert key not in registry.discover()


@pytest.mark.parametrize(
    ("version", "served"),
    [("0.1.0", False), ("0.1.2", False), ("0.0.9", False), ("0.2.0", True), ("0.10.0", True),
     ("1.0.0", True)],
)  # fmt: skip
def test_the_live_package_from_before_the_plugins_is_named_with_its_update(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str, served: bool
) -> None:
    """It imports venue code that core no longer has: it is never imported, and the other plugins
    load."""
    body = "" if served else "raise SystemExit('imported')"
    live, other = _install(
        monkeypatch, tmp_path, (LIVE_DISTRIBUTION, "binance", body), ("a.one", "one", "")
    )
    text = (live.info / "METADATA").read_text(encoding="utf-8")
    (live.info / "METADATA").write_text(
        text.replace("Version: 1.0.0", f"Version: {version}"), encoding="utf-8"
    )
    entries = [live.entry(), other.entry()]
    monkeypatch.setattr(registry, "_entry_points", lambda: entries)
    if served:
        assert _served() == {"binance": live.module, "one": other.module}
        assert _lost() == {}
        return
    assert _served() == {"one": other.module}
    assert _lost() == {
        LIVE_DISTRIBUTION: f"{LIVE_DISTRIBUTION} {version} needs 0.2.0 or later with this vth. "
        "Run: vth plugins update equitysi/connectors"
    }
    rows = {row["id"]: row for row in registry.describe_all()}
    assert (rows["binance"]["installed"], rows["binance"]["install"]) == (False, LIVE_DISTRIBUTION)


def test_a_plugin_serves_only_what_its_entry_point_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A class the module registers by itself while it is imported is not served."""
    body = (
        "from vector_trading.connectors import registry\n"
        "from order_double import LiveVenue as _Venue\n"
        "registry.register(type('Extra', (_Venue,), {'id': 'extra'}))\n"
    )
    (package,) = _install(monkeypatch, tmp_path, ("a.one", "one", body))
    assert _served() == {"one": package.module}


# --------------------------------------------------------------- ``VT_CONNECTORS`` and the table


def _setting(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, body: str) -> None:
    """``VT_CONNECTORS`` names ``Venue`` of a module of this test."""
    (tmp_path / f"{name}.py").write_text(body, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("VT_CONNECTORS", f"{name}:Venue")


def _venue_text(connector_id: str) -> str:
    module, _, base = _base(connector_id).partition(":")
    return (
        f"from {module} import {base} as _Venue\n"
        f"Venue = type('Venue', (_Venue,), {{'id': '{connector_id}', '__module__': __name__}})\n"
    )


def test_the_setting_registers_a_class_with_an_id_of_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _setting(monkeypatch, tmp_path, "setting_own_id", _venue_text("my-venue"))
    assert _served() == {"my-venue": "setting_own_id"}


@pytest.mark.parametrize("installed", [False, True])
@pytest.mark.parametrize(
    "connector_id", [name for name, row in ORDER_ROWS.items() if row.package is not None]
)
def test_the_setting_registers_no_id_of_the_order_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, connector_id: str, installed: bool
) -> None:
    package = str(ORDER_ROWS[connector_id].package)
    plugins = _install(monkeypatch, tmp_path, *([(package, connector_id, "")] * installed))
    name = "setting_" + connector_id.replace("-", "_")
    _setting(monkeypatch, tmp_path, name, _venue_text(connector_id))
    for _ in range(2):
        with pytest.raises(ConnectorConfigError) as caught:
            registry.discover()
        assert f"'{connector_id}'" in str(caught.value)
        assert f"only the package '{package}' serves it. Install that package" in str(caught.value)
    monkeypatch.delenv("VT_CONNECTORS")
    served = [(connector_id, plugin.module) for plugin in plugins]
    assert list(_served().items()) == served


def test_the_setting_registers_no_id_that_the_core_serves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_CONNECTORS", "vector_trading.connectors.fake:FakeConnector")
    with pytest.raises(ConnectorConfigError, match="'fake' is in the order table: vector-trading"):
        registry.discover()


@pytest.mark.parametrize("fails", ["", "raise RuntimeError('stop')\n"])
def test_a_module_of_the_setting_that_registers_a_table_id_by_itself_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fails: str
) -> None:
    body = (
        _venue_text("my-venue") + "from vector_trading.connectors import registry\n"
        "registry.register(type('Extra', (Venue,), {'id': 'okx'}))\n" + fails
    )
    _setting(monkeypatch, tmp_path, f"setting_extra_{len(fails)}", body)
    with pytest.raises(ConnectorConfigError):
        registry.discover()
    monkeypatch.delenv("VT_CONNECTORS")
    assert _served() == {}
