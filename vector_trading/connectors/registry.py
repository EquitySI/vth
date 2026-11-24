"""Connector discovery: built-ins, installed entry points and the ``VT_CONNECTORS`` test hook.

The registry is the only place that names a connector id. It validates a plugin class once,
reports a broken plugin as ``ConnectorConfigError`` with the package name, and keeps the list and
descriptor documents deterministic (Spec 33, section 7).
"""

from __future__ import annotations

import importlib
import importlib.metadata as metadata
import inspect
import logging
import os
import re
from typing import Any

from vector_trading.connectors.base import Connector
from vector_trading.connectors.errors import ConnectorConfigError, ConnectorNotFound
from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Capabilities,
    ConnectorConfig,
    FieldSpec,
)

__all__ = ["clear", "describe_all", "discover", "get", "register", "register_all"]

#: Entry-point group every installed connector package declares.
ENTRY_POINT_GROUP = "vector_trading.connectors"

#: Environment variable used by tests and agents: ``module:Class,module:Class``.
ENV_VAR = "VT_CONNECTORS"

_ID = re.compile(r"^[a-z0-9-]+$")
_REGISTRY: dict[str, type[Connector]] = {}

logger = logging.getLogger(__name__)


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


def register(cls: type[Connector]) -> type[Connector]:
    """Register one connector class; the decorator form is ``@register``.

    Re-registering the same class is allowed (module reload and repeated ``discover()``). A
    different class that claims an existing id is a configuration error, never a silent shadow.
    """
    _validate(cls)
    existing = _REGISTRY.get(cls.id)
    if existing is not None and existing is not cls:
        raise ConnectorConfigError(
            f"connector id '{cls.id}' is already registered by "
            f"{existing.__module__}.{existing.__qualname__}; "
            f"{cls.__module__}.{cls.__qualname__} cannot take it. "
            "Rename the connector id or remove one package."
        )
    _REGISTRY[cls.id] = cls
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
    """Register the built-in fake connectors (idempotent, also after ``clear()``)."""
    from vector_trading.connectors import fake

    register(fake.FakeConnector)
    register(fake.FakeOtpConnector)
    register(fake.FakeSharedHostConnector)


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


def discover() -> dict[str, type[Connector]]:
    """Return every connector id mapped to its class.

    The order is deterministic only after sorting; callers that emit documents sort ids. A
    broken entry point raises ``ConnectorConfigError`` naming its package, never ``ImportError``.
    """
    _load_builtins()
    _load_entry_points()
    _load_env_connectors()
    return dict(_REGISTRY)


def clear() -> None:
    """Drop every registration; for tests and module reloads only."""
    _REGISTRY.clear()


def get(connector_id: str, config: ConnectorConfig | None = None) -> Connector:
    """Build the connector with ``connector_id`` for ``config``.

    With no config, a sandbox ``default`` account is built for introspection. An unknown id
    raises ``ConnectorNotFound`` listing the known ids.
    """
    available = discover()
    cls = available.get(connector_id)
    if cls is None:
        raise ConnectorNotFound(connector_id, tuple(available))
    if config is None:
        config = ConnectorConfig(
            connector_id=connector_id,
            account="default",
            environment=cls.capabilities.environments[0],
            fields={},
            options={},
            base_url=None,
        )
    if config.connector_id != connector_id:
        raise ConnectorConfigError(
            f"config is for connector '{config.connector_id}', not '{connector_id}'. "
            "Open the connector with the id in its config."
        )
    return cls(config)


def describe_all() -> list[dict[str, Any]]:
    """Every connector descriptor as JSON-ready dicts, sorted by id; drives ``connectors list``."""
    available = discover()
    return [available[connector_id].describe_class() for connector_id in sorted(available)]
