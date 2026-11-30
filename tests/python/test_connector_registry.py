"""The registry keyed by ``(id, Environment)``, the environment fence, the contract revision.

Spec 34 sections 2.1, 4, 5 and 8: one class per environment, two classes on one key fail
loudly, a missing half is the named error with the distribution to install, ``describe_all()``
grows ``halves``, and the sealed ``KNOWN_HALVES`` table is data that imports nothing.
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

from vector_trading.connectors import registry, venues
from vector_trading.connectors.base import CONTRACT_REVISION, MIN_CONTRACT_REVISION, Connector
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
#: ``KNOWN_HALVES``: a table value that names a package nobody publishes must fail here, not at
#: ``pip install``.
LIVE_DISTRIBUTION = "vector-trading-connectors"

#: Every distribution this project publishes: this repository's wheel (the core sandbox halves)
#: and the connector wheel (the live halves). Literal on purpose, for the same reason.
PUBLISHED_DISTRIBUTIONS = frozenset({"vector-trading", "vector-trading-connectors"})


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
    """Two halves of one id, each declaring exactly one environment."""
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
    sandbox_half, live_half = _split("split")
    registry.register(sandbox_half)
    registry.register(live_half)
    assert registry.resolve("split", Environment.SANDBOX) is sandbox_half
    assert registry.resolve("split", Environment.LIVE) is live_half


# ---------------------------------------------------------------------- resolve and the fence


def test_resolve_returns_only_a_class_that_serves_the_environment() -> None:
    for environment in (Environment.SANDBOX, Environment.LIVE):
        cls = registry.resolve("fake", environment)
        assert issubclass(cls, Connector)
        assert environment in cls.capabilities.environments
    assert registry.resolve("fake-otp", Environment.LIVE) is FakeOtpConnector


def test_missing_environment_is_the_named_error_with_the_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The real ``binance`` key is core's sandbox half; this test models a lone fake half under
    # the same id, so the built-in halves must not be loaded behind it.
    monkeypatch.setattr(registry, "_load_builtins", lambda: None)
    sandbox_only = type(
        "BinanceSandbox",
        (FakeConnector,),
        {
            "id": "binance",
            "capabilities": replace(
                FakeConnector.capabilities, environments=(Environment.SANDBOX,)
            ),
        },
    )
    registry.register(sandbox_only)
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.resolve("binance", Environment.LIVE)
    error = caught.value
    assert error.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
    assert error.exit_code == 1
    assert error.details == {
        "connector_id": "binance",
        "environment": "LIVE",
        "served": ["SANDBOX"],
        "install": LIVE_DISTRIBUTION,
    }
    assert "has no LIVE half" in str(error)
    assert "SANDBOX" in str(error)
    assert LIVE_DISTRIBUTION in str(error)
    assert registry.resolve("binance", Environment.SANDBOX) is sandbox_only


def test_an_id_served_nowhere_is_not_found_not_environment_unavailable() -> None:
    with pytest.raises(ConnectorNotFound) as caught:
        registry.resolve("nowhere", Environment.LIVE)
    assert caught.value.code == "CONNECTOR_NOT_FOUND"
    assert caught.value.details["known"] == [
        "binance",
        "bybit",
        "dnse",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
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
            "id": "live-only",
            "capabilities": replace(FakeConnector.capabilities, environments=(Environment.LIVE,)),
        },
    )
    registry.register(live_only)
    assert registry.get("fake").environment is Environment.SANDBOX
    assert registry.get("live-only").environment is Environment.LIVE


def test_a_live_config_never_gets_a_sandbox_class() -> None:
    sandbox_half, _ = _split("guard")
    registry.register(sandbox_half)
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.get(
            "guard",
            ConnectorConfig(connector_id="guard", account="main", environment=Environment.LIVE),
        )
    assert caught.value.details["served"] == ["SANDBOX"]


# ---------------------------------------------------------------------- halves


def test_describe_all_keeps_the_three_fakes_and_adds_core_halves() -> None:
    rows = registry.describe_all()
    assert [row["id"] for row in rows] == [
        "binance",
        "bybit",
        "dnse",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
    ]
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
    json.dumps(rows, allow_nan=False)


def test_a_disjoint_half_is_external_and_extends_the_union() -> None:
    sandbox_half, live_half = _split(
        "mixed", sandbox={"__module__": "core_side.half"}, live={"__module__": "live_pkg.half"}
    )
    registry.register(sandbox_half)
    registry.register(live_half)
    row = {item["id"]: item for item in registry.describe_all()}["mixed"]
    assert [half["environment"] for half in row["halves"]] == ["SANDBOX", "LIVE"]
    assert [half["side"] for half in row["halves"]] == ["external", "external"]
    assert [half["module"] for half in row["halves"]] == ["core_side.half", "live_pkg.half"]
    assert row["capabilities"]["environments"] == ["SANDBOX", "LIVE"]


def test_halves_that_disagree_are_a_config_error_naming_both_modules() -> None:
    sandbox_half, live_half = _split(
        "disagree",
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
        id = "newer"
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
        id = "older"
        contract_revision: ClassVar[int] = MIN_CONTRACT_REVISION - 1

    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(Older)
    assert "too old" in str(caught.value)
    assert "Upgrade vector-trading" in str(caught.value)


def test_a_non_integer_revision_is_refused() -> None:
    class Texty(FakeConnector):
        id = "texty"
        contract_revision = "2"  # type: ignore[assignment]

    with pytest.raises(ConnectorConfigError) as caught:
        registry.register(Texty)
    assert "contract_revision" in str(caught.value)


def test_revision_two_registers_and_an_omitted_revision_is_one() -> None:
    class Current(FakeConnector):
        id = "current"
        contract_revision: ClassVar[int] = CONTRACT_REVISION

    registry.register(Current)
    assert registry.resolve("current", Environment.SANDBOX) is Current
    assert FakeConnector.contract_revision == 1
    assert Connector.contract_revision == 1


# ---------------------------------------------------------------------- KNOWN_HALVES is data


def test_known_halves_is_data_and_the_install_hint_imports_nothing() -> None:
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
        and node.target.id == "KNOWN_HALVES"
    )
    assert isinstance(assignment.value, ast.Dict), "KNOWN_HALVES must be a literal dict"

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


def test_known_halves_names_only_published_distributions() -> None:
    """Every install hint names a distribution this project publishes (the bug this catches)."""
    assert venues.KNOWN_HALVES, "the half table is empty"
    for connector_id, halves in venues.KNOWN_HALVES.items():
        assert halves, connector_id
        for environment, distribution in halves.items():
            assert distribution in PUBLISHED_DISTRIBUTIONS, (
                f"KNOWN_HALVES['{connector_id}'][{environment.value}] names '{distribution}', "
                "which is not a distribution this project publishes "
                f"({', '.join(sorted(PUBLISHED_DISTRIBUTIONS))}); the install hint would send a "
                "user to a package that does not exist"
            )
    assert venues.KNOWN_HALVES["binance"][Environment.LIVE] == LIVE_DISTRIBUTION
    assert venues.KNOWN_HALVES["ssi"] == {Environment.LIVE: LIVE_DISTRIBUTION}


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
