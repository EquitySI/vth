"""Which files an installed execution package owns, for the lint of ``plugins`` (Spec 35 §12).

Packages that share the ``vth`` namespace must not break each other, so a package is linted on the
files of its own distribution. This module reads the record of the distribution and the folders on
``sys.path``; it imports no package. What is refused is decided in ``plugins``.
"""

from __future__ import annotations

import ast
import os
import pkgutil
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from importlib.machinery import SOURCE_SUFFIXES, ModuleSpec
from pathlib import Path


@dataclass(frozen=True)
class _Own:
    """What one distribution installed, as one of its entry points sees it."""

    #: The top-level package of the entry point: ``vth``, or the package's own.
    top: str
    #: The folder the distribution is installed in.
    root: Path
    #: The real path of every file of the distribution; each source file among them is linted.
    files: frozenset[str]
    sources: tuple[Path, ...]


def _real(path: str | Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def _own_files(dist: metadata.Distribution | None, package: str, top: str) -> _Own:
    """The files of a distribution: those its installer recorded, and all below its regular
    packages (a file somebody added there runs as the package's code). A distribution that
    records no file is refused: nothing else says which files are its own."""
    from vector_trading.services.execution.plugins import _error

    listed = dist.files if dist is not None else None
    if dist is None or not listed:
        raise _error(
            package,
            None,
            "lint",
            f"execution algorithm package '{package}' has no list of installed files, so "
            "lint_algo cannot tell which files are its own. Install it again; no order was sent.",
        )
    found: set[Path] = set()
    for item in listed:
        path = Path(str(dist.locate_file(item)))
        found.add(path)
        if path.name == "__init__.py":
            found.update(below for below in path.parent.rglob("*") if below.is_file())
    # A link is a source file when its own name or the name of its target says so.
    suffixes = tuple(SOURCE_SUFFIXES)
    return _Own(
        top=top,
        root=Path(str(dist.locate_file(""))),
        files=frozenset(_real(path) for path in found),
        sources=tuple(
            sorted(
                path
                for path in found
                if path.name.endswith(suffixes) or _real(path).endswith(suffixes)
            )
        ),
    )


def _find(name: str, folders: Iterable[str]) -> ModuleSpec | None:
    """The spec of one module in ``folders``, by the rule of ``PathFinder``: the first package or
    module wins, and folders without one add up to a namespace package. Nothing is imported;
    ``PathFinder`` itself needs the parent of a nested namespace package imported first."""
    portions: list[str] = []
    for folder in folders:
        finder = pkgutil.get_importer(folder)
        spec = finder.find_spec(name) if finder is not None else None
        if spec is None:
            continue
        if spec.loader is not None:
            return spec
        portions.extend(spec.submodule_search_locations or ())
    if not portions:
        return None
    namespace = ModuleSpec(name, None, is_package=True)
    namespace.submodule_search_locations = portions
    return namespace


def _dotted(node: ast.expr) -> str | None:
    """``a.b.c`` of a name or an attribute chain on a name, else ``None``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.insert(0, node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or isinstance(node.ctx, ast.Store):
        return None
    return ".".join([node.id, *parts])
