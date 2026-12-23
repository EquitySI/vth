"""External execution algorithms: discovery, the seam checks and ``lint_algo`` (Spec 35 §12).

An installed package declares the entry point group ``vector_trading.execution``. Its value is an
``ExecutionAlgo`` instance, a class (created with no arguments) or a zero-argument callable that
returns those or a list, tuple or set of them. Every failure is ``ExecutionPluginError``
(``EXEC_PLUGIN``) naming the package and the exception class or the offending line, never a
traceback and never the exception's own text, which a package controls.

A package is linted on its own distribution's files only (``_own_files``), so packages that share
the ``vth`` namespace do not break each other. What it reaches in that namespace beyond its own
files is refused (``_foreign``), and so is a package whose files cannot be listed.

``lint_algo`` is a review gate, not isolation: in-process code can still reach anything through a
dynamic import, ``getattr``, ``exec`` or a C extension. Nothing here is a sandbox.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
import io
import os
import pkgutil
import re
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from importlib import metadata
from importlib.machinery import SOURCE_SUFFIXES, ModuleSpec
from pathlib import Path
from typing import Any

from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION, ExecutionAlgo
from vector_trading.services.execution.errors import ExecutionParam, ExecutionPluginError
from vector_trading.services.execution.models import Slice

__all__ = [
    "ENTRY_POINT_GROUP",
    "algo_package",
    "check_external_plan",
    "discover_algos",
    "lint_algo",
]

ENTRY_POINT_GROUP = "vector_trading.execution"
BUILTIN_PACKAGE = "builtin"

#: Modules an algorithm may not import, with every submodule (Spec 35 section 12).
FORBIDDEN_IMPORTS = ("vector_trading.connectors", "httpx", "socket", "time", "random")
#: Attribute names that read a hidden clock (``datetime.now`` however it was imported).
CLOCK_ATTRIBUTES = frozenset({"now", "utcnow", "today"})
#: The option kinds of ``options_schema`` (Spec 35 section 3).
OPTION_KINDS = frozenset({"int", "decimal", "str", "enum"})
#: More algorithms than this from one entry point is refused rather than iterated.
MAX_ALGOS_PER_ENTRY_POINT = 64

_NAME = re.compile(r"[a-z0-9-]+")
_OPTION = re.compile(r"[a-z0-9_]+")
_SAFE = re.compile(r"[^A-Za-z0-9._:+-]")
_METHODS = ("validate", "plan", "decide")

#: ``algo name -> package`` of the newest successful discovery; read by ``algo_package``.
_packages: dict[str, str] = {}


def _clean(text: str, limit: int = 100) -> str:
    """A package-controlled name made safe for a message: no control characters, bounded."""
    return _SAFE.sub("?", text)[:limit] or "?"


def _class_name(error: BaseException) -> str:
    """The exception's class name, read from the type without calling package code."""
    try:
        name = type.__dict__["__qualname__"].__get__(type(error))
    except Exception:
        return "Exception"
    return _clean(name) if isinstance(name, str) else "Exception"


def _error(package: str, algo: str | None, reason: str, message: str) -> ExecutionPluginError:
    details: dict[str, Any] = {"package": package, "reason": reason}
    if algo is not None:
        details["algo"] = algo
    return ExecutionPluginError(message, details=details)


def _raised(
    package: str, algo: str | None, step: str, error: BaseException
) -> ExecutionPluginError:
    named = _class_name(error)
    suffix = ""
    if isinstance(error, ImportError) and isinstance(error.name, str):
        suffix = f" (module '{_clean(error.name)}')"
    target = f" algorithm '{algo}'" if algo is not None else ""
    return _error(
        package,
        algo,
        step,
        f"execution algorithm package '{package}'{target} raised {named}{suffix} during {step}. "
        "Fix or uninstall the package; no order was sent.",
    )


# ---------------------------------------------------------------------- lint


def _package_of(path: Path) -> list[str]:
    """The dotted package a file belongs to, from the ``__init__.py`` files above it."""
    parts: list[str] = []
    folder = path.parent
    while (folder / "__init__.py").is_file():
        parts.insert(0, folder.name)
        if folder.parent == folder:
            break
        folder = folder.parent
    return parts


def _forbidden(module: str) -> str | None:
    for prefix in FORBIDDEN_IMPORTS:
        if module == prefix or module.startswith(prefix + "."):
            return prefix
    return None


def _from_base(node: ast.ImportFrom, package: list[str]) -> str | None:
    """The absolute module a from-import names, or ``None`` when it cannot be resolved."""
    if node.level == 0:
        return node.module or ""
    if node.level - 1 >= len(package):
        return None
    base = package[: len(package) - (node.level - 1)]
    if node.module:
        base = [*base, node.module]
    return ".".join(base)


def _dynamic_target(node: ast.Call) -> str | None:
    """The constant module name of ``__import__("x")`` or ``import_module("x")``."""
    func = node.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
    if name not in {"__import__", "import_module"} or not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def lint_algo(path: str | Path) -> list[str]:
    """Every Spec 35 section 12 finding in one source file, as ``path:line: reason``.

    Refused: an import of ``vector_trading.connectors``, ``httpx``, ``socket``, ``time`` or
    ``random`` or of a submodule (a from-import is also checked as its joined target, and a
    relative one is resolved from the ``__init__.py`` files above the file), a constant
    ``__import__``/``import_module`` of one, and any use of an attribute named ``now``,
    ``utcnow`` or ``today``. An empty list means the file passed this review gate, not that the
    code is isolated.
    """
    file = Path(path)
    try:
        source = file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(file))
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as error:
        line = getattr(error, "lineno", None) or 0
        return [f"{file}:{line}: cannot be read or parsed ({_class_name(error)})"]
    package = _package_of(file)
    found: list[str] = []

    def refuse(node: ast.AST, module: str) -> None:
        found.append(f"{file}:{getattr(node, 'lineno', 0)}: imports {module}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _forbidden(alias.name):
                    refuse(node, alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(node, package)
            if base is None:
                found.append(
                    f"{file}:{node.lineno}: relative import beyond its package cannot be checked"
                )
                continue
            if base and _forbidden(base):
                refuse(node, base)
                continue
            for alias in node.names:
                target = f"{base}.{alias.name}" if base else alias.name
                if _forbidden(target):
                    refuse(node, target)
        elif isinstance(node, ast.Call):
            dynamic = _dynamic_target(node)
            if dynamic is not None and _forbidden(dynamic):
                refuse(node, dynamic)
        elif isinstance(node, ast.Attribute) and node.attr in CLOCK_ATTRIBUTES:
            found.append(
                f"{file}:{node.lineno}: reads a clock (.{node.attr}); datetime.now is banned"
            )
    return sorted(set(found), key=_finding_order)


def _finding_order(finding: str) -> tuple[str, int, str]:
    head, _, reason = finding.partition(": ")
    file, _, line = head.rpartition(":")
    return (file, int(line) if line.isdigit() else 0, reason)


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


def _foreign(name: str, own: _Own) -> bool:
    """Whether a dotted name below the entry point's top-level package leaves the distribution:
    a module or a parent package on the way is another's file, or the name ends in (or is missing
    from) a namespace that other distributions share. A name outside that package is not judged
    here, and one that is missing from the distribution's own package only fails to import."""
    parts = name.split(".")
    if parts[0] != own.top:
        return False
    folders: Iterable[str] = sys.path
    inside = False
    for index in range(len(parts)):
        spec = _find(".".join(parts[: index + 1]), folders)
        if spec is None:
            break
        if spec.origin is not None:
            if _real(spec.origin) not in own.files:
                return True
            inside = True
        if spec.submodule_search_locations is None:
            break  # a module: what follows is an attribute
        folders = spec.submodule_search_locations
    return not inside


def _dotted(node: ast.expr) -> str | None:
    """``a.b.c`` of a name or an attribute chain on a name, else ``None``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.insert(0, node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or isinstance(node.ctx, ast.Store):
        return None
    return ".".join([node.id, *parts])


def _module_names(tree: ast.AST, package: list[str]) -> Iterator[tuple[int, str]]:
    """``(line, dotted name)`` of every import in a source file, and of every name or attribute
    chain: ``import vth.a`` also gives the code ``vth.b``, once anything imported it."""
    inner: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(node, package)
            if base:
                yield from ((node.lineno, f"{base}.{alias.name}") for alias in node.names)
        elif isinstance(node, ast.Call):
            dynamic = _dynamic_target(node)
            if dynamic is not None:
                yield node.lineno, dynamic
        elif isinstance(node, ast.Attribute | ast.Name):
            if isinstance(node, ast.Attribute):
                inner.add(id(node.value))  # ast.walk reaches a chain from its outer end
            dotted = _dotted(node) if id(node) not in inner else None
            if dotted is not None:
                yield node.lineno, dotted


def _foreign_names(file: Path, own: _Own) -> list[str]:
    """Every ``_foreign`` name of a source file that ``lint_algo`` could parse, as findings."""
    tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
    folder = file.parent
    package = list(folder.relative_to(own.root).parts) if folder.is_relative_to(own.root) else []
    found = {
        f"{file}:{line}: uses {_clean(name)}, which is not a file of this package"
        for line, name in _module_names(tree, package)
        if _foreign(name, own)
    }
    return sorted(found, key=_finding_order)


def _lint_files(
    package: str, algo: str | None, files: Iterable[Path], own: _Own | None = None
) -> None:
    """Refuse the first file with a finding; with ``own``, a ``_foreign`` name is one too."""
    for file in files:
        findings = lint_algo(file)
        if not findings and own is not None:
            findings = _foreign_names(file, own)
        if findings:
            raise _error(
                package,
                algo,
                "lint",
                f"execution algorithm package '{package}' failed lint_algo: {findings[0]}"
                + (f" (and {len(findings) - 1} more)" if len(findings) > 1 else "")
                + ". No order was sent.",
            )


def _source_files(algo: object) -> list[Path] | None:
    """The files of the algorithm's class and methods, or ``None`` when a method has no source."""
    targets: list[Any] = [getattr(algo, method) for method in _METHODS]
    planner = getattr(algo, "plan_with_history", None)
    if planner is not None:
        targets.append(planner)
    files: set[Path] = set()
    for target in targets:
        try:
            name = inspect.getsourcefile(inspect.unwrap(target))
        except (TypeError, OSError, ValueError):
            return None
        if not isinstance(name, str) or not name.endswith(".py"):
            return None
        files.add(Path(name))
    with contextlib.suppress(TypeError, OSError):
        defining = inspect.getsourcefile(type(algo))
        if isinstance(defining, str) and defining.endswith(".py"):
            files.add(Path(defining))
    return sorted(files)


# ---------------------------------------------------------------------- discovery


def _entry_points() -> list[metadata.EntryPoint]:
    """The installed entry points of ``vector_trading.execution``, in name order."""
    return sorted(
        metadata.entry_points(group=ENTRY_POINT_GROUP), key=lambda item: (item.name, item.value)
    )


def _entry_package(entry: metadata.EntryPoint) -> str:
    """The entry point's distribution name, or its module name when it has none."""
    dist = getattr(entry, "dist", None)
    name = getattr(dist, "name", None)
    if isinstance(name, str) and name:
        return _clean(name)
    module = entry.value.partition(":")[0].strip()
    return _clean(module or entry.name)


def _looks_like_algo(value: object) -> bool:
    return not isinstance(value, type) and all(hasattr(value, name) for name in _METHODS)


def _instantiate(cls: type) -> object:
    return cls()


def _expand(value: object, package: str) -> list[object]:
    """The algorithms one entry point value stands for (an instance, a class or a callable)."""
    if isinstance(value, type):
        return [_instantiate(value)]
    if _looks_like_algo(value):
        return [value]
    if not callable(value):
        raise _error(
            package,
            None,
            "shape",
            f"execution algorithm package '{package}' declares a "
            f"{_clean(type(value).__name__)}, not an algorithm, a class or a callable.",
        )
    result = value()
    if isinstance(result, type):
        return [_instantiate(result)]
    if _looks_like_algo(result):
        return [result]
    if type(result) not in (list, tuple, set, frozenset):
        raise _error(
            package,
            None,
            "shape",
            f"execution algorithm package '{package}' returned a "
            f"{_clean(type(result).__name__)}; expected an algorithm, a class or a list of them.",
        )
    items = list(result)
    if len(items) > MAX_ALGOS_PER_ENTRY_POINT:
        raise _error(
            package,
            None,
            "shape",
            f"execution algorithm package '{package}' returned {len(items)} algorithms; "
            f"at most {MAX_ALGOS_PER_ENTRY_POINT} per entry point.",
        )
    found: list[object] = []
    for item in items:
        if isinstance(item, type):
            found.append(_instantiate(item))
        elif _looks_like_algo(item):
            found.append(item)
        else:
            raise _error(
                package,
                None,
                "shape",
                f"execution algorithm package '{package}' returned a "
                f"{_clean(type(item).__name__)} among its algorithms.",
            )
    return found


def _check_algo(algo: object, package: str, reserved: Mapping[str, object]) -> str:
    """Apply every section 12 check to one algorithm and return its name."""
    name = getattr(algo, "name", None)
    if type(name) is not str or not _NAME.fullmatch(name):
        shown = f"'{_clean(name)}'" if type(name) is str else _clean(type(name).__name__)
        raise _error(
            package,
            None,
            "name",
            f"execution algorithm package '{package}' declares the name {shown}; a name is "
            "lowercase letters, digits and hyphens ([a-z0-9-]+).",
        )
    if name in reserved:
        raise _error(
            package,
            name,
            "reserved",
            f"execution algorithm package '{package}' declares '{name}', a built-in name; "
            "the five built-in names are reserved.",
        )
    version = getattr(algo, "version", None)
    if type(version) is not str or not version.strip():
        raise _error(
            package,
            name,
            "version",
            f"execution algorithm package '{package}' algorithm '{name}' declares no "
            "non-empty string version.",
        )
    revision = getattr(algo, "contract_revision", None)
    if type(revision) is not int or revision != EXEC_CONTRACT_REVISION:
        shown = str(revision) if type(revision) is int else _clean(type(revision).__name__)
        raise _error(
            package,
            name,
            "contract_revision",
            f"execution algorithm package '{package}' algorithm '{name}' declares "
            f"contract_revision {shown}; this core implements {EXEC_CONTRACT_REVISION}.",
        )
    schema = getattr(algo, "options_schema", None)
    if not isinstance(schema, Mapping):
        raise _error(
            package,
            name,
            "options_schema",
            f"execution algorithm package '{package}' algorithm '{name}' declares an "
            "options_schema that is not a mapping.",
        )
    for key, kind in list(schema.items()):
        if type(key) is not str or not _OPTION.fullmatch(key):
            shown = f"'{_clean(key)}'" if type(key) is str else _clean(type(key).__name__)
            raise _error(
                package,
                name,
                "options_schema",
                f"execution algorithm package '{package}' algorithm '{name}' declares the "
                f"option {shown}; an option name is [a-z0-9_]+.",
            )
        if type(kind) is not str or kind not in OPTION_KINDS:
            raise _error(
                package,
                name,
                "options_schema",
                f"execution algorithm package '{package}' algorithm '{name}' declares option "
                f"'{key}' of an unknown kind; use int, decimal, str or enum.",
            )
    for method in _METHODS:
        if not callable(getattr(algo, method, None)):
            raise _error(
                package,
                name,
                "method",
                f"execution algorithm package '{package}' algorithm '{name}' has no callable "
                f"{method}.",
            )
    planner = getattr(algo, "plan_with_history", None)
    if planner is not None and not callable(planner):
        raise _error(
            package,
            name,
            "method",
            f"execution algorithm package '{package}' algorithm '{name}' declares a "
            "plan_with_history that is not callable.",
        )
    return name


def _load_entry(entry: metadata.EntryPoint, package: str) -> list[object]:
    """Lint the files of the entry point's distribution without importing one, then load and
    expand it. A module that is not one of those files is refused."""
    try:
        module = entry.module
        top = module.partition(".")[0]
        own = _own_files(entry.dist, package, top)
        if _find(top, sys.path) is None:
            raise ModuleNotFoundError(f"No module named {top!r}", name=top)
        foreign = _foreign(module, own)
    except ExecutionPluginError:
        raise
    except (Exception, SystemExit) as error:
        raise _raised(package, None, "import", error) from None
    if foreign:
        raise _error(
            package,
            None,
            "lint",
            f"execution algorithm package '{package}' names the module '{_clean(module)}', which "
            "is not among the files it installed (an editable install records none of them), so "
            "lint_algo cannot check it. Install it without editable mode; no order was sent.",
        )
    _lint_files(package, None, own.sources, own)
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink):
            value = entry.load()
    except (Exception, SystemExit) as error:
        raise _raised(package, None, "import", error) from None
    try:
        with contextlib.redirect_stdout(sink):
            return _expand(value, package)
    except ExecutionPluginError:
        raise
    except (Exception, SystemExit) as error:
        raise _raised(package, None, "load", error) from None


def discover_algos() -> dict[str, ExecutionAlgo]:
    """Every installed external algorithm, checked, sorted by name (Spec 35 section 12).

    Any broken package refuses the whole discovery with ``EXEC_PLUGIN``: an order never runs
    beside a package that failed the seam. A built-in run never calls this.
    """
    from vector_trading.services.execution.algos import BUILTIN_ALGOS

    found: dict[str, object] = {}
    owners: dict[str, str] = {}
    linted: set[Path] = set()
    for entry in _entry_points():
        package = _entry_package(entry)
        for algo in _load_entry(entry, package):
            try:
                name = _check_algo(algo, package, BUILTIN_ALGOS)
            except ExecutionPluginError:
                raise
            except (Exception, SystemExit) as error:
                raise _raised(package, None, "load", error) from None
            if name in found:
                raise _error(
                    package,
                    name,
                    "collision",
                    f"execution algorithm '{name}' is declared by both package "
                    f"'{owners[name]}' and package '{package}'; uninstall one of them.",
                )
            sources = _source_files(algo)
            if sources is None:
                raise _error(
                    package,
                    name,
                    "lint",
                    f"execution algorithm package '{package}' algorithm '{name}' has no Python "
                    "source to check with lint_algo.",
                )
            fresh = [item for item in sources if item not in linted]
            _lint_files(package, name, fresh)
            linted.update(fresh)
            found[name] = algo
            owners[name] = package
    ordered = sorted(found)
    _packages.clear()
    _packages.update({name: owners[name] for name in ordered})
    return {name: found[name] for name in ordered}  # type: ignore[misc]


def algo_package(name: str) -> str:
    """``"builtin"`` for a built-in, else the package that declared the discovered algorithm."""
    from vector_trading.services.execution.algos import BUILTIN_ALGOS

    if name in BUILTIN_ALGOS:
        return BUILTIN_PACKAGE
    package = _packages.get(name)
    if package is None:
        discover_algos()
        package = _packages.get(name, "unknown")
    return package


def check_external_plan(
    package: str,
    parent: Any,
    slices: object,
    validate: Callable[[Any, tuple[Slice, ...], str], None],
) -> tuple[Slice, ...]:
    """An external algorithm's plan: a tuple of ``Slice`` that ``validate`` accepts, else
    ``EXEC_PLUGIN`` naming the package (Spec 35 section 4)."""
    algo = str(parent.algo)
    if type(slices) is not tuple or any(type(item) is not Slice for item in slices):
        raise _error(
            package,
            algo,
            "plan",
            f"execution algorithm package '{package}' algorithm '{algo}' planned a "
            f"{_clean(type(slices).__name__)}, not a tuple of Slice. No order was sent.",
        )
    try:
        validate(parent, slices, algo)
    except ExecutionParam as error:
        raise _error(
            package,
            algo,
            "plan",
            f"execution algorithm package '{package}': {error} No order was sent.",
        ) from None
    return slices
