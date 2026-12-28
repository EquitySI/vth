"""Loading the installed connector plugins, one by one (Spec 33 section 7).

Each entry point of the connector group is loaded alone. One that raises, names something that is
not a connector, or claims an id it may not serve is a ``Broken`` with its error, and the others
load. An id with a row in ``demo_guard.ORDER_ROWS`` belongs to the package of its row; an id
without a row belongs to the one package that claims it, and to none when two do. ``registry``
decides what is served from what is returned here.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable, Iterable, MutableMapping, Sequence
from dataclasses import dataclass
from importlib import metadata
from typing import TYPE_CHECKING, Any

from vector_trading.connectors import demo_guard, install_proof
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import Environment
from vector_trading.connectors.venues import split

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector

__all__ = ["Broken", "Plugin", "broken_row", "load", "named_object", "refuse_table_ids"]

logger = logging.getLogger(__name__)

_ERROR_LIMIT = 500


@dataclass(frozen=True)
class Plugin:
    """One entry point that loaded, and its connector classes."""

    package: str
    entry: str
    classes: tuple[type[Connector], ...]


@dataclass(frozen=True)
class Broken:
    """One entry point that serves nothing, and why."""

    package: str
    entry: str
    error: str


def _package(entry: metadata.EntryPoint) -> str:
    """A human package name for an entry point, falling back to its module path."""
    name = getattr(getattr(entry, "dist", None), "name", None)
    if isinstance(name, str) and name:
        return name
    return entry.value.partition(":")[0].strip() or entry.name


def _same(left: str, right: str) -> bool:
    return install_proof.package_name(left) == install_proof.package_name(right)


def _claim_problem(plugin: Plugin, others: Sequence[Plugin]) -> str | None:
    """Why ``plugin`` may not serve one of its ids, or ``None``."""
    names = {cls.id: cls.__name__ for cls in plugin.classes}
    for connector_id in sorted(names):
        row = demo_guard.ORDER_ROWS.get(connector_id)
        if row is not None and (row.package is None or not _same(row.package, plugin.package)):
            owner = "vector-trading itself" if row.package is None else f"'{row.package}'"
            return (
                f"the connector id '{connector_id}' belongs to {owner}, and the package "
                f"'{plugin.package}' serves it too ({names[connector_id]})"
            )
        for other in others:
            if any(cls.id == connector_id and cls not in plugin.classes for cls in other.classes):
                return (
                    f"the connector id '{connector_id}' is also claimed by the package "
                    f"'{other.package}', so neither serves it. Remove one of them"
                )
    return None


def named_object(setting: str, entry: str) -> Callable[[], Any]:
    """The import of a ``module:Class`` entry of ``setting``, to be run by the caller."""
    module_name, separator, class_name = (part.strip() for part in entry.partition(":"))
    if not separator or not module_name or not class_name:
        raise ConnectorConfigError(
            f"{setting} entry '{entry}' must be module:Class. "
            "Use a dotted module path and a class name."
        )

    def run() -> Any:
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise ConnectorConfigError(
                f"it cannot import module '{module_name}': {exc}. "
                "Fix the module path or remove the entry."
            ) from exc
        found = getattr(module, class_name, None)
        if found is None:
            raise ConnectorConfigError(
                f"it names class '{class_name}' which module '{module_name}' does not define. "
                "Fix the entry or remove it."
            )
        return found

    return run


def refuse_table_ids(ids: Iterable[str]) -> None:
    """``ConnectorConfigError`` for an id of the order table: only an installed package, or the core
    for a fake, may serve one."""
    for connector_id in sorted(ids):
        row = demo_guard.ORDER_ROWS.get(connector_id)
        if row is None:
            continue
        if row.package is None:
            fix = "vector-trading itself serves it"
        else:
            fix = f"only the package '{row.package}' serves it. Install that package"
        raise ConnectorConfigError(
            f"the connector id '{connector_id}' is in the order table: {fix}, or give the class "
            "an id of its own."
        )


def load(
    entries: Sequence[metadata.EntryPoint],
    classes_of: Callable[[Any], list[type[Connector]]],
    registry: MutableMapping[tuple[str, Environment], type[Connector]],
) -> tuple[list[Plugin], list[Broken]]:
    """Load every entry point; the plugins that may serve, and the ones that cannot.

    A module may register its class while it is imported (``@register``). ``registry`` is empty
    during each load and as it was afterwards, so a plugin serves only what its entry point names.
    """
    before = dict(registry)
    loaded: list[Plugin] = []
    broken: list[Broken] = []
    for entry in entries:
        package = _package(entry)
        registry.clear()
        try:
            classes = tuple(dict.fromkeys(classes_of(entry.load())))
        except (Exception, SystemExit) as exc:
            text = " ".join(f"{type(exc).__name__}: {exc}".split())[:_ERROR_LIMIT]
            broken.append(Broken(package, entry.name, text))
            logger.warning("connector plugin %s was not loaded: %s", package, type(exc).__name__)
            continue
        finally:
            registry.clear()
            registry.update(before)
        for cls in classes:
            install_proof.record_origin(cls, getattr(entry, "dist", None))
        loaded.append(Plugin(package, entry.name, classes))
    served: list[Plugin] = []
    for plugin in loaded:
        problem = _claim_problem(plugin, [item for item in loaded if item is not plugin])
        if problem is None:
            served.append(plugin)
        else:
            broken.append(Broken(plugin.package, plugin.entry, problem))
    return served, broken


def broken_row(item: Broken) -> dict[str, Any]:
    """The ``connectors list`` row of a plugin that was not loaded: every key of a row, and
    ``error``. Its id holds a ``:``, so it can never be the id of a connector."""
    name = f"{item.package}:{item.entry}"
    row = split.not_installed(name)
    row["capabilities"]["environments"] = []
    row.update(
        name=item.package,
        description="This plugin could not be loaded, so none of its connectors is served.",
        install=item.package,
        error=item.error,
    )
    return row
