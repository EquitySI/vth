"""Connector discovery: built-ins, installed entry points and the ``VT_CONNECTORS`` test hook.

The registry is the only place that names a connector id. A connector is keyed by
``(id, Environment)`` (Spec 34, C15). A venue connector serves exactly one environment and its id
says which (section 12.2): ``<venue>-sandbox`` serves ``SANDBOX`` and ``<venue>`` serves ``LIVE``.
Each one is a plugin; core ships the fakes only, and only they serve both. The registry
validates a plugin class once, reports a broken plugin as ``ConnectorConfigError`` with the
package name, and keeps the list and descriptor documents deterministic (Spec 33, section 7).
``discovery`` loads the installed plugins, each alone.

An account document written before the split names the venue id with ``SANDBOX``. Only
``resolve_account``, the resolution of a stored document, follows ``LEGACY_SANDBOX`` for it
(section 12.4); ``resolve``, which adds and opens by id, never does.
"""

from __future__ import annotations

import importlib
import importlib.metadata as metadata
import inspect
import logging
import os
import re
import threading
from typing import Any

from vector_trading.connectors import discovery, install_proof
from vector_trading.connectors.base import CONTRACT_REVISION, MIN_CONTRACT_REVISION, Connector
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorError,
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
from vector_trading.connectors.venues import KNOWN_LIVE, install_for, split
from vector_trading.connectors.venues.split import LEGACY_SANDBOX, SANDBOX_SUFFIX

__all__ = [
    "LEGACY_SANDBOX",
    "SANDBOX_SUFFIX",
    "broken",
    "classes_of",
    "clear",
    "default_environment",
    "describe_all",
    "discover",
    "fill_venue",
    "get",
    "is_legacy_account",
    "register",
    "register_all",
    "resolve",
    "resolve_account",
    "resolve_in",
    "served_by",
]

#: Entry-point group every installed connector package declares.
ENTRY_POINT_GROUP = "vector_trading.connectors"

#: Environment variable used by tests and agents: ``module:Class,module:Class``.
ENV_VAR = "VT_CONNECTORS"

_ID = re.compile(r"^[a-z0-9-]+$")
#: The versions of the live connector package that import venue code core no longer has.
_OLD_LIVE = re.compile(r"0\.[01](?!\d)")
_REGISTRY: dict[tuple[str, Environment], type[Connector]] = {}
#: The classes in ``_REGISTRY`` that an installed plugin gave.
_FROM_PLUGINS: set[type[Connector]] = set()
_BROKEN: list[discovery.Broken] = []
#: One ``discover()`` at a time: it takes a class out before it puts another in its place.
_LOCK = threading.RLock()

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
    split.validate(cls)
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


def classes_of(obj: Any) -> list[type[Connector]]:
    """The checked classes an entry point or ``VT_CONNECTORS`` item resolved to (C1).

    ``obj`` is a ``Connector`` class, a zero-argument callable returning classes (a class
    collection or one class), or a list/tuple/set of classes. Nothing is registered.
    """
    if not isinstance(obj, type) and callable(obj):
        try:
            obj = obj()
        except ConnectorConfigError:
            raise
        except Exception as exc:
            raise ConnectorConfigError(
                f"connector factory {getattr(obj, '__qualname__', obj)!r} raised "
                f"{type(exc).__name__}: {exc}. Fix the factory or remove the package."
            ) from exc
    found = [obj] if isinstance(obj, type) else obj
    if not isinstance(found, (list, tuple, set, frozenset)):
        raise ConnectorConfigError(
            f"registered object {obj!r} is not a Connector class, a zero-argument callable or a "
            "collection of Connector classes."
        )
    for cls in found:
        _validate(cls)
    return list(found)


def register_all(obj: Any) -> list[type[Connector]]:
    """Register the classes of ``obj`` (``classes_of``) and return them."""
    return [register(cls) for cls in classes_of(obj)]


def _builtins() -> tuple[type[Connector], ...]:
    """The classes core ships: the fakes. Every venue connector is a plugin."""
    from vector_trading.connectors import fake

    return (fake.FakeConnector, fake.FakeOtpConnector, fake.FakeSharedHostConnector)


def _entry_points() -> list[metadata.EntryPoint]:
    """The installed entry points of the connector group, in name order."""
    return sorted(metadata.entry_points(group=ENTRY_POINT_GROUP), key=lambda item: item.name)


def _too_old(entry: metadata.EntryPoint) -> discovery.Broken | None:
    """The live connector package before 0.2.0, which needs the venue code core had: it is named
    with its update and never imported, so none of its connectors is served."""
    dist = getattr(entry, "dist", None)
    name = getattr(dist, "name", None)
    if not isinstance(name, str) or install_proof.package_name(name) not in KNOWN_LIVE.values():
        return None
    version = str(getattr(dist, "version", ""))
    if _OLD_LIVE.match(version) is None:
        return None
    return discovery.Broken(
        name,
        entry.name,
        f"{name} {version} needs 0.2.0 or later with this vth. "
        "Run: vth plugins update equitysi/connectors",
    )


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

    The installed plugins (``discovery``), the fakes, then ``VT_CONNECTORS``. A plugin that cannot
    be loaded, or that claims an id it may not serve, is left out and kept in ``broken()``; every
    other connector loads. Two classes on one key are a ``ConnectorConfigError``, and so is a bad
    ``VT_CONNECTORS`` entry. The call is idempotent.
    """
    with _LOCK:
        found = [(entry, _too_old(entry)) for entry in _entry_points()]
        current = [entry for entry, old in found if old is None]
        plugins, broken = discovery.load(current, classes_of, _REGISTRY)
        _place(plugins, broken)
        _BROKEN[:] = [old for _, old in found if old is not None] + broken
        _load_env_connectors()
        return dict(_REGISTRY)


def _place(plugins: list[discovery.Plugin], broken: list[discovery.Broken]) -> None:
    """Register the plugins, without those that are gone, and the fakes."""
    served = {cls for plugin in plugins for cls in plugin.classes}
    for key, cls in list(_REGISTRY.items()):
        if cls in _FROM_PLUGINS and cls not in served:
            del _REGISTRY[key]
    for plugin in plugins:
        placed: list[type[Connector]] = []
        try:
            for cls in plugin.classes:
                register(cls)
                placed.append(cls)
        except ConnectorConfigError as exc:
            for key, cls in list(_REGISTRY.items()):
                if cls in placed:
                    del _REGISTRY[key]
            broken.append(discovery.Broken(plugin.package, plugin.entry, str(exc)))
            continue
        _FROM_PLUGINS.update(plugin.classes)
    for cls in _builtins():
        register(cls)


def broken() -> list[discovery.Broken]:
    """The installed plugins that the last ``discover()`` could not load, each with its error."""
    with _LOCK:
        return list(_BROKEN)


def clear() -> None:
    """Drop every registration; for tests and module reloads only."""
    with _LOCK:
        _REGISTRY.clear()
        _FROM_PLUGINS.clear()
        _BROKEN.clear()


def _known_ids(available: dict[tuple[str, Environment], type[Connector]]) -> list[str]:
    return sorted({connector_id for connector_id, _ in available})


def served_by(
    connector_id: str, available: dict[tuple[str, Environment], type[Connector]]
) -> list[Environment]:
    """The environments ``connector_id`` has a class for in ``available``, SANDBOX first."""
    return sorted(
        (environment for known, environment in available if known == connector_id),
        key=_rank,
    )


def _rank(environment: Environment) -> int:
    return _ENVIRONMENT_RANK.get(environment, len(_ENVIRONMENT_RANK))


def _refusal(
    connector_id: str,
    environment: Environment,
    available: dict[tuple[str, Environment], type[Connector]],
) -> ConnectorError:
    """The error for a key with no class: the named environment error, else not found.

    A venue's live id, and an id whose package the order table names, is known even when that
    package is not installed, so it is never reported as an unknown connector.
    """
    served = [item.value for item in served_by(connector_id, available)]
    installed = bool(served)
    if not installed:
        shipped = [item for item in _ENVIRONMENT_RANK if install_for(connector_id, item)]
        if not shipped:
            return ConnectorNotFound(connector_id, _known_ids(available))
        served = [item.value for item in shipped if item is not environment]
    error = ConnectorEnvironmentUnavailable(connector_id, environment.value, served=served)
    advice = split.advice(connector_id, environment, installed)
    plugin = error.details["install"]
    if advice is None and plugin is not None and not installed:
        advice = f"connector '{connector_id}' is not installed. Install the plugin '{plugin}'."
    if advice is not None:
        error.args = (advice,)
    return error


def resolve_in(
    available: dict[tuple[str, Environment], type[Connector]],
    connector_id: str,
    environment: Environment,
) -> type[Connector]:
    """``resolve`` over a given class map; no alias."""
    cls = available.get((connector_id, environment))
    if cls is None:
        raise _refusal(connector_id, environment, available)
    return cls


def resolve(connector_id: str, environment: Environment) -> type[Connector]:
    """The class serving ``(connector_id, environment)`` (Spec 34, C15).

    A missing key raises ``ConnectorEnvironmentUnavailable`` when the id is a venue's or is
    served in another environment, and ``ConnectorNotFound`` listing the known ids otherwise.
    The returned class always advertises ``environment``. A new account is resolved here, so it
    can never use the alias of ``resolve_account``.
    """
    return resolve_in(discover(), connector_id, environment)


def is_legacy_account(connector_id: str, environment: Environment) -> bool:
    """Whether a stored account is one made before the split (Spec 34, section 12.4)."""
    return environment is Environment.SANDBOX and connector_id in LEGACY_SANDBOX


def resolve_account(
    connector_id: str,
    environment: Environment,
    available: dict[tuple[str, Environment], type[Connector]] | None = None,
) -> type[Connector]:
    """The class of a **stored account document**; the one place the alias applies.

    A document written before the split (a venue id with ``SANDBOX``) resolves to the venue's
    sandbox connector under its old id (``LEGACY_SANDBOX``), and without its plugin to the error
    that names it. Everything else resolves as ``resolve`` does.
    """
    if available is None:
        available = discover()
    key = (connector_id, environment)
    if key not in available and is_legacy_account(connector_id, environment):
        sandbox = resolve_in(available, LEGACY_SANDBOX[connector_id], environment)
        return split.legacy_class(sandbox, connector_id)
    return resolve_in(available, connector_id, environment)


def default_environment(
    connector_id: str,
    available: dict[tuple[str, Environment], type[Connector]] | None = None,
) -> Environment:
    """The environment a connector id gives its accounts (Spec 34, section 12.2).

    A venue connector has one. A fake serves both and gives ``SANDBOX``. An id of a package that
    is not installed gives the one of that package. An unknown id is ``ConnectorNotFound``.
    """
    if available is None:
        available = discover()
    served = served_by(connector_id, available)
    if served:
        return served[0]
    for environment in _ENVIRONMENT_RANK:
        if install_for(connector_id, environment) is not None:
            return environment
    raise ConnectorNotFound(connector_id, _known_ids(available))


def fill_venue(connector_id: str) -> str:
    """The id whose fill-claim rules an account follows: a sandbox connector's venue,
    else ``connector_id`` unchanged. Read from ``split.VENUE_OF``, never cut from the id."""
    if connector_id == "dnse-lightspeed-api-v2-sandbox":  # a plugin on the dnse demo host
        return "dnse"
    return split.VENUE_OF.get(connector_id, connector_id)


def get(connector_id: str, config: ConnectorConfig | None = None) -> Connector:
    """Build the connector with ``connector_id`` for ``config``.

    With a config the class is ``resolve(config.connector_id, config.environment)``, so a
    ``LIVE`` document never gets a sandbox class. With no config, the call is introspection
    only: it resolves the id's ``default_environment``. An unknown id raises
    ``ConnectorNotFound`` listing the known ids.
    """
    if config is None:
        config = ConnectorConfig(
            connector_id=connector_id,
            account="default",
            environment=default_environment(connector_id),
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
    kind, venue = split.kind_and_venue(descriptor)
    document.update(kind=kind, venue=venue, installed=True, install=None)
    return document


def describe_all() -> list[dict[str, Any]]:
    """Every connector id as one JSON-ready row, sorted, with its ``halves`` (section 2.2).

    Each row also says ``kind`` (``sandbox``, ``live`` or ``test``), ``venue``, ``installed``
    and ``install`` (section 12.3). A venue's live connector is listed even when its package is
    not installed. A plugin that could not be loaded has a row of its own with its ``error``; its
    id is ``<package>:<entry point>``, which is no connector id. No value of an account appears.
    """
    available = discover()
    grouped: dict[str, list[tuple[Environment, type[Connector]]]] = {}
    for (connector_id, environment), cls in available.items():
        grouped.setdefault(connector_id, []).append((environment, cls))
    rows = [
        _describe(connector_id, sorted(halves, key=lambda item: _rank(item[0])))
        for connector_id, halves in grouped.items()
    ]
    rows.extend(split.not_installed(venue) for venue in KNOWN_LIVE if venue not in grouped)
    rows.extend(discovery.broken_row(item) for item in broken())
    return sorted(rows, key=lambda row: str(row["id"]))
