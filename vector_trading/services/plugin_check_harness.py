"""The check of a chat harness package in the check child (Spec 37 section 3): what the loader asks
of it, that no other package serves its name, and that its class asks for no more than the manifest
a person read says (``PKG-HAR-R3``).

No program is started. The modules of the chat are loaded by their name only: the contract of a
connector follows the imports of this folder (Spec 34 behaviour 27), and no venue has a part in the
chat.
"""

from __future__ import annotations

from collections.abc import Iterable
from importlib import import_module, metadata
from typing import Any

from vector_trading.errors import ConfigError

__all__ = ["harness_provides", "stated"]


def stated(dist: metadata.Distribution) -> dict[str, Any]:
    """``[tool.vth.harness]`` of the installed package, from the ``pyproject.toml`` it ships."""
    from vector_trading.extensions.manifest import parse_package_manifest
    from vector_trading.services.sources import shipped_pyproject

    text = shipped_pyproject(dist)
    if text is None:
        raise ConfigError(
            "it does not ship its pyproject.toml, so nobody can see what it may do; add "
            'license-files = ["LICENSE", "pyproject.toml"] to [project]'
        )
    manifest = parse_package_manifest(text)
    if manifest.harness is None:
        raise ConfigError(f"its pyproject.toml says that it is a {manifest.kind}")
    return manifest.harness.to_dict()


def harness_provides(
    dist: metadata.Distribution, entries: Iterable[metadata.EntryPoint]
) -> list[str]:
    """The harness names of ``dist``; an error says why it cannot serve one of them."""
    from vector_trading.extensions import ids
    from vector_trading.extensions.logic.harness import not_stated

    registry: Any = import_module("vector_trading.services.chat.harness_registry")
    asked = import_module("vector_trading.extensions.logic.harness_child").asked
    own = ids.pip_key(str(dist.name))
    _may, refused = registry.decide(registry.offers())
    for problem in refused:
        if ids.pip_key(problem.package) == own:
            raise ConfigError(str(problem))
    table = stated(dist)
    names = []
    for entry in entries:
        cls = registry.read_class(registry.Offer(entry.name, str(dist.name), entry))
        if isinstance(cls, str):
            raise ConfigError(f"the harness '{entry.name}': {cls}")
        more = not_stated(asked(cls), table)
        if more:
            raise ConfigError(
                f"the harness '{entry.name}' asks for {', '.join(more)}, which its manifest does "
                "not say"
            )
        names.append(entry.name)
    return sorted(names)
