"""Connector discovery: built-ins, installed entry points and the ``VT_CONNECTORS`` test hook.

The registry is the only place that names a connector id. A connector is keyed by
``(id, Environment)`` (Spec 34, C15): an id may be served by one class per environment, so the
sandbox half and the live half of one venue coexist without shadowing each other. The registry
validates a plugin class once, reports a broken plugin as ``ConnectorConfigError`` with the
package name, and keeps the list and descriptor documents deterministic (Spec 33, section 7).
"""

from __future__ import annotations

import importlib
import importlib.metadata as metadata
import inspect
import logging
import os
import re
from typing import Any

from vector_trading.connectors.base import CONTRACT_REVISION, MIN_CONTRACT_REVISION, Connector
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorNotFound,
)
from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Capabilities,
    ConnectorConfig,
    Environment,
    FieldSpec,
)

__all__ = [
    "clear",
    "describe_all",
    "discover",
    "get",
    "register",
    "register_all",
    "resolve",
]

#: Entry-point group every installed connector package declares.
ENTRY_POINT_GROUP = "vector_trading.connectors"

#: Environment variable used by tests and agents: ``module:Class,module:Class``.
ENV_VAR = "VT_CONNECTORS"

_ID = re.compile(r"^[a-z0-9-]+$")
_REGISTRY: dict[tuple[str, Environment], type[Connector]] = {}

#: The prefix of every module that ships in core; ``side`` is decided by it, not by how the
#: class was loaded, so a test half loaded through ``VT_CONNECTORS`` is ``external``.
_CORE_MODULES = "vector_trading.connectors"

#: ``halves`` is sorted SANDBOX before LIVE (Spec 34, section 2.2), not alphabetically.
_ENVIRONMENT_RANK = {Environment.SANDBOX: 0, Environment.LIVE: 1}

logger = logging.getLogger(__name__)


def _package(cls: type[Connector]) -> str:
    """The distribution-level name of a class's module, for a message a user can act on."""
    return (getattr(cls, "__module__", "") or "?").partition(".")[0]


def _side(cls: type[Connector]) -> str:
    """``core`` when the class's module lives under ``vector_trading.connectors``, else external."""
    module = getattr(cls, "__module__", "")
    if module == _CORE_MODULES or module.startswith(_CORE_MODULES + "."):
        return "core"
    return "external"


def _validate(cls: type[Connector]) -> None:
    """Reject a malformed connector class with one actionable ``ConnectorConfigError``."""
    where = getattr(cls, "__module__", "?")
    if not isinstance(cls, type) or not issubclass(cls, Connector):
        raise ConnectorConfigError(
            f"registered object {cls!r} from {where} is not a Connector subclass. "
            "Point the entry point or VT_CONNECTORS at the connector class."
        )
    if inspect.isabstract(cls):
        raise ConnectorConfigError(
            f"connector class '{cls.__name__}' from {where} is abstract. "
            "Implement every abstract method before registering it."
        )
    connector_id = getattr(cls, "id", None)
    if not isinstance(connector_id, str) or not _ID.match(connector_id):
        raise ConnectorConfigError(
            f"connector class '{cls.__name__}' from {where} has invalid id {connector_id!r}. "
            "Use lowercase [a-z0-9-]+."
        )
    for name in ("name", "version", "description"):
        value = getattr(cls, name, None)
        if not isinstance(value, str) or not value.strip():
            raise ConnectorConfigError(
                f"connector '{connector_id}' from {where} has no {name}. "
                f"Set the {name} class attribute."
            )
    fields = getattr(cls, "fields", None)
    if not isinstance(fields, tuple) or any(not isinstance(item, FieldSpec) for item in fields):
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} must define fields as a tuple of FieldSpec."
        )
    names = [item.name for item in fields]
    if len(names) != len(set(names)):
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} repeats a credential field name."
        )
    steps = getattr(cls, "auth_steps", None)
    if not isinstance(steps, tuple) or any(not isinstance(item, AuthStep) for item in steps):
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} must define auth_steps as a tuple of "
            "AuthStep."
        )
    if not steps:
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} has no auth_steps. "
            "Declare at least one credentials step."
        )
    if steps[0].kind is not AuthKind.CREDENTIALS:
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} must start auth_steps with a "
            "credentials step."
        )
    step_ids = [item.id for item in steps]
    if len(step_ids) != len(set(step_ids)):
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} repeats an auth step id."
        )
    capabilities = getattr(cls, "capabilities", None)
    if not isinstance(capabilities, Capabilities):
        raise ConnectorConfigError(
            f"connector '{connector_id}' from {where} has no Capabilities. "
            "Set the capabilities class attribute."
        )
    _validate_revision(cls, connector_id)


def _validate_revision(cls: type[Connector], connector_id: str) -> None:
    """Refuse a class written against a contract this core does not implement (C18)."""
    revision = getattr(cls, "contract_revision", 1)
    package = _package(cls)
    if not isinstance(revision, int) or isinstance(revision, bool):
        raise ConnectorConfigError(
            f"connector '{connector_id}' from package '{package}' declares "
            f"contract_revision {revision!r}. Set it to an integer; omit it for revision 1."
        )
    if revision > CONTRACT_REVISION:
        raise ConnectorConfigError(
            f"connector '{connector_id}' from package '{package}' declares contract_revision "
            f"{revision}, but this core implements {CONTRACT_REVISION}: the package was built "
            "for a newer core. Upgrade the package."
        )
    if revision < MIN_CONTRACT_REVISION:
        raise ConnectorConfigError(
            f"connector '{connector_id}' from package '{package}' declares contract_revision "
            f"{revision}, below the minimum {MIN_CONTRACT_REVISION}: the package is too old. "
            "Upgrade vector-trading."
        )


def register(cls: type[Connector]) -> type[Connector]:
    """Register one connector class; the decorator form is ``@register``.

    One key is written per entry of ``cls.capabilities.environments`` (Spec 34, C15), so a
    sandbox half and a live half of one id coexist. Re-registering the same class on a key it
    already owns is a no-op (module reload and repeated ``discover()``); a different class on
    any of those keys is a configuration error naming both modules, the key and the fix, never
    a silent shadow that would leave a dead copy inside one process.
    """
    _validate(cls)
    keys = [(cls.id, environment) for environment in cls.capabilities.environments]
    for key in keys:
        existing = _REGISTRY.get(key)
        if existing is not None and existing is not cls:
            raise ConnectorConfigError(
                f"connector '{cls.id}' for {key[1].value} is already served by "
                f"{existing.__module__}.{existing.__qualname__}; "
                f"{cls.__module__}.{cls.__qualname__} cannot take the key "
                f"('{cls.id}', {key[1].value}). Upgrade the package that still ships "
                "both environments, or remove one class."
            )
    for key in keys:
        _REGISTRY[key] = cls
    logger.debug("registered connector %s from %s", cls.id, cls.__module__)
    return cls


def register_all(obj: Any) -> list[type[Connector]]:
    """Register what an entry point or ``VT_CONNECTORS`` item resolved to (C1).

    ``obj`` is a ``Connector`` class, a zero-argument callable returning classes (a class
    collection or one class), or a list/tuple/set of classes. Returns the registered classes.
    """
    if isinstance(obj, type):
        return [register(obj)]
    if callable(obj):
        try:
            obj = obj()
        except ConnectorConfigError:
            raise
        except Exception as exc:
            raise ConnectorConfigError(
                f"connector factory {getattr(obj, '__qualname__', obj)!r} raised "
                f"{type(exc).__name__}: {exc}. Fix the factory or remove the package."
            ) from exc
        if isinstance(obj, type):
            return [register(obj)]
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [register(item) for item in obj]
    raise ConnectorConfigError(
        f"registered object {obj!r} is not a Connector class, a zero-argument callable or a "
        "collection of Connector classes."
    )


def _load_builtins() -> None:
    """Register the built-in connectors: the fakes and core's four sandbox halves.

    The venue halves are the core side of Spec 34's split; their live halves are installed
    separately and take the ``LIVE`` key. Importing them here is deliberate: ``discover()`` is
    the one place that decides what the process serves, and a core half missing from it would
    leave the id looking uninstalled.
    """
    from vector_trading.connectors import fake
    from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
    from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
    from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
    from vector_trading.connectors.venues.okx.sandbox import OkxSandbox

    register(fake.FakeConnector)
    register(fake.FakeOtpConnector)
    register(fake.FakeSharedHostConnector)
    register(BinanceSandbox)
    register(OkxSandbox)
    register(DnseSandbox)
    register(BybitSandbox)


def _entry_points() -> list[metadata.EntryPoint]:
    """The installed entry points of the connector group, in name order."""
    return sorted(metadata.entry_points(group=ENTRY_POINT_GROUP), key=lambda item: item.name)


def _entry_point_package(entry: metadata.EntryPoint) -> str:
    """A human package name for an entry point, falling back to its module path."""
    dist = getattr(entry, "dist", None)
    name = getattr(dist, "name", None)
    if isinstance(name, str) and name:
        return name
    module = entry.value.partition(":")[0].strip()
    return module or entry.name


def _load_entry_points() -> None:
    """Load every installed connector, converting any plugin failure into a config error."""
    for entry in _entry_points():
        package = _entry_point_package(entry)
        try:
            cls = entry.load()
        except ConnectorConfigError:
            raise
        except Exception as exc:
            raise ConnectorConfigError(
                f"connector entry point '{entry.name}' from package '{package}' failed to load: "
                f"{exc}. Reinstall or remove the package that provides it."
            ) from exc
        try:
            register_all(cls)
        except ConnectorConfigError as exc:
            raise ConnectorConfigError(
                f"connector entry point '{entry.name}' from package '{package}' is invalid: {exc}"
            ) from exc


def _load_env_connectors() -> None:
    """Register ``VT_CONNECTORS=module:Class,...`` entries for tests and agents."""
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        return
    for item in raw.split(","):
        entry = item.strip()
        if not entry:
            continue
        module_name, separator, class_name = entry.partition(":")
        if not separator or not module_name.strip() or not class_name.strip():
            raise ConnectorConfigError(
                f"{ENV_VAR} entry '{entry}' must be module:Class. "
                "Use a dotted module path and a class name."
            )
        module_name = module_name.strip()
        class_name = class_name.strip()
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise ConnectorConfigError(
                f"{ENV_VAR} entry '{entry}' cannot import module '{module_name}': {exc}. "
                "Fix the module path or remove the entry."
            ) from exc
        cls = getattr(module, class_name, None)
        if cls is None:
            raise ConnectorConfigError(
                f"{ENV_VAR} entry '{entry}' names class '{class_name}' which module "
                f"'{module_name}' does not define. Fix the entry or remove it."
            )
        try:
            register_all(cls)
        except ConnectorConfigError as exc:
            raise ConnectorConfigError(f"{ENV_VAR} entry '{entry}' is invalid: {exc}") from exc


def discover() -> dict[tuple[str, Environment], type[Connector]]:
    """Return every registered class keyed by ``(connector id, environment)``.

    Built-ins, then entry points of the group sorted by name, then ``VT_CONNECTORS``. Order
    fixes which module an error names first; it never picks a winner between two classes, because
    two classes on one key are a ``ConnectorConfigError``. The call is idempotent: registering a
    class again on a key it owns is a no-op. A broken entry point raises
    ``ConnectorConfigError`` naming its package, never ``ImportError``.
    """
    _load_builtins()
    _load_entry_points()
    _load_env_connectors()
    return dict(_REGISTRY)


def clear() -> None:
    """Drop every registration; for tests and module reloads only."""
    _REGISTRY.clear()


def _known_ids(available: dict[tuple[str, Environment], type[Connector]]) -> list[str]:
    return sorted({connector_id for connector_id, _ in available})


def resolve(connector_id: str, environment: Environment) -> type[Connector]:
    """The class serving ``(connector_id, environment)`` (Spec 34, C15).

    A missing key raises ``ConnectorEnvironmentUnavailable`` when the id is served in another
    environment (``details.install`` names the missing half's distribution) and
    ``ConnectorNotFound`` listing the known ids when it is served nowhere. The returned class
    always advertises ``environment`` in ``capabilities.environments``.
    """
    available = discover()
    cls = available.get((connector_id, environment))
    if cls is not None:
        return cls
    served = sorted(item.value for (known, item) in available if known == connector_id)
    if served:
        raise ConnectorEnvironmentUnavailable(connector_id, environment.value, served=served)
    raise ConnectorNotFound(connector_id, _known_ids(available))


def get(connector_id: str, config: ConnectorConfig | None = None) -> Connector:
    """Build the connector with ``connector_id`` for ``config``.

    With a config the class is ``resolve(config.connector_id, config.environment)``, so a
    ``LIVE`` document never gets the sandbox half. With no config, the call is introspection
    only: it resolves ``(id, SANDBOX)`` when that key exists, else the id's only environment. An
    unknown id raises ``ConnectorNotFound`` listing the known ids.
    """
    if config is None:
        available = discover()
        served = [environment for (known, environment) in available if known == connector_id]
        if not served:
            raise ConnectorNotFound(connector_id, _known_ids(available))
        environment = Environment.SANDBOX if Environment.SANDBOX in served else served[0]
        config = ConnectorConfig(
            connector_id=connector_id,
            account="default",
            environment=environment,
            fields={},
            options={},
            base_url=None,
        )
    if config.connector_id != connector_id:
        raise ConnectorConfigError(
            f"config is for connector '{config.connector_id}', not '{connector_id}'. "
            "Open the connector with the id in its config."
        )
    return resolve(connector_id, config.environment)(config)


def _comparable(cls: type[Connector]) -> dict[str, Any]:
    """The descriptor fields two halves of one id must share, ``environments`` excluded."""
    capabilities = cls.capabilities.to_dict()
    capabilities.pop("environments", None)
    return {
        "name": cls.name,
        "description": cls.description,
        "fields": [item.to_dict() for item in cls.fields],
        "auth_steps": [item.to_dict() for item in cls.auth_steps],
        "capabilities": capabilities,
    }


def _assert_halves_agree(connector_id: str, left: type[Connector], right: type[Connector]) -> None:
    """Refuse halves whose descriptors or capabilities disagree (Spec 34, section 2.2)."""
    if left is right:
        return
    one, other = _comparable(left), _comparable(right)
    for attribute in ("name", "description", "fields", "auth_steps", "capabilities"):
        if one[attribute] != other[attribute]:
            raise ConnectorConfigError(
                f"the halves of connector '{connector_id}' disagree on '{attribute}': "
                f"{left.__module__}.{left.__qualname__} and "
                f"{right.__module__}.{right.__qualname__} declare different values. Halves of "
                "one id must agree on name, description, fields, auth_steps and every capability "
                "except environments; align them or remove one package."
            )


def _describe(
    connector_id: str, halves: list[tuple[Environment, type[Connector]]]
) -> dict[str, Any]:
    """One id's descriptor: the core half's fields, the union of environments, its halves."""
    core = [cls for _, cls in halves if _side(cls) == "core"]
    descriptor = core[0] if core else halves[0][1]
    for _, cls in halves:
        _assert_halves_agree(connector_id, descriptor, cls)
    document = descriptor.describe_class()
    document["capabilities"]["environments"] = [environment.value for environment, _ in halves]
    document["halves"] = [
        {
            "environment": environment.value,
            "side": _side(cls),
            "module": cls.__module__,
            "version": cls.version,
        }
        for environment, cls in halves
    ]
    return document


def describe_all() -> list[dict[str, Any]]:
    """Every connector id as one JSON-ready row, sorted, with its ``halves`` (section 2.2).

    The row's descriptor fields come from the core half when the id has one, else from the
    external half; ``capabilities.environments`` is the union of the halves. ``halves`` is sorted
    SANDBOX before LIVE and says which module answered for each environment.
    """
    available = discover()
    grouped: dict[str, list[tuple[Environment, type[Connector]]]] = {}
    for (connector_id, environment), cls in available.items():
        grouped.setdefault(connector_id, []).append((environment, cls))
    return [
        _describe(
            connector_id,
            sorted(
                grouped[connector_id],
                key=lambda item: (
                    _ENVIRONMENT_RANK.get(item[0], len(_ENVIRONMENT_RANK)),
                    str(item[0]),
                ),
            ),
        )
        for connector_id in sorted(grouped)
    ]
