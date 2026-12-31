"""The check of the source of a harness plugin (Spec 29 section 10).

A plugin declares and translates; it starts no process and opens no socket, no file and no thread,
and it reads no environment and no clock. So it needs few modules, and ``ALLOWED`` names them: the
contract, its own package, and the parts of the standard library that only calculate. The files
are read before any of them is imported.

It is a review gate, as ``lint_algo`` is for an execution algorithm, and not isolation: an empty
list means that no line was found that does what a plugin must not do.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path, PurePosixPath
from typing import Final

__all__ = ["ALLOWED", "CONTRACT", "lint_harness", "own_package", "source_problem"]

CONTRACT: Final = "vector_trading.services.chat.harness_contract"
#: What a plugin may import, beside the contract and its own package. ``pathlib`` is there for the
#: pure paths only.
ALLOWED: Final = frozenset(
    {
        "__future__", "abc", "base64", "bisect", "collections", "collections.abc", "copy",
        "dataclasses", "datetime", "decimal", "enum", "functools", "hashlib", "html",
        "itertools", "json", "math", "operator", "posixpath", "re", "shlex", "string",
        "textwrap", "types", "typing", "unicodedata", "urllib.parse",
    }
)  # fmt: skip
_PURE_PATHS: Final = frozenset({"PurePath", "PurePosixPath", "PureWindowsPath"})
_CALLS: Final = frozenset(
    {
        "__import__", "breakpoint", "compile", "delattr", "eval", "exec", "getattr", "globals",
        "input", "locals", "open", "print", "setattr", "vars",
    }
)  # fmt: skip
#: Names that lead out of what was imported, such as ``json.codecs.open`` or ``typing.sys``.
_WAYS_OUT: Final = frozenset(
    {
        "__builtins__", "__class__", "__dict__", "__globals__", "__loader__", "__spec__",
        "__subclasses__", "builtins", "codecs", "environ", "importlib", "io", "os", "socket",
        "subprocess", "sys", "threading",
    }
)  # fmt: skip
_CLOCK: Final = frozenset({"now", "today", "utcnow"})
_IMPORTABLE: Final = (".py", ".pyc", ".so", ".pyd")


def own_package(value: str) -> str:
    """The package of an entry point's value: ``vth.community_x.y`` of ``vth.community_x.y:A``."""
    parts = value.partition(":")[0].split(".")
    return ".".join(parts[:3] if parts[0] == "vth" else parts[:1])


def _within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def _imports(node: ast.Import | ast.ImportFrom, own: str) -> Iterator[str]:
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name not in ALLOWED and not _within(alias.name, own):
                yield f"imports {alias.name}"
        return
    module = node.module or ""
    if node.level:
        if node.level > 1:
            yield "imports from above its own folder"
        return
    names = {alias.name for alias in node.names}
    if "*" in names:
        yield f"imports everything of {module}"
    elif module == "pathlib":
        yield from (f"imports pathlib.{name}" for name in sorted(names - _PURE_PATHS))
    elif module == CONTRACT or module in ALLOWED or _within(module, own):
        yield from (f"imports {module}.{name}" for name in sorted(names & _WAYS_OUT))
    elif not all(f"{module}.{name}" in ALLOWED | {CONTRACT} for name in names):
        yield f"imports {module}"


def _reasons(node: ast.AST, own: str) -> Iterator[str]:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        yield from _imports(node, own)
    elif isinstance(node, ast.Name):
        if node.id in _CALLS or node.id in _WAYS_OUT:
            yield f"uses {node.id}"
    elif isinstance(node, ast.Attribute):
        if node.attr in _WAYS_OUT:
            yield f"reads .{node.attr}"
        elif node.attr in _CLOCK:
            yield f"reads a clock (.{node.attr})"


def lint_harness(path: Path, own: str) -> list[str]:
    """Every finding in one source file of the package ``own``, as ``path:line: reason``."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, ValueError, SyntaxError, RecursionError) as error:
        line = getattr(error, "lineno", None) or 0
        return [f"{path}:{line}: cannot be read or parsed ({type(error).__name__})"]
    found = {
        (getattr(node, "lineno", 0), reason)
        for node in ast.walk(tree)
        for reason in _reasons(node, own)
    }
    return [f"{path}:{line}: {reason}" for line, reason in sorted(found)]


def _code(folder: Path) -> list[Path]:
    """What Python can import below ``folder``, but for the byte code of its own cache."""
    return sorted(
        path
        for path in folder.rglob("*")
        if path.name.endswith(_IMPORTABLE) and path.parent.name != "__pycache__"
    )


def _outside(dist: metadata.Distribution, own: str) -> str | None:
    """The first file of an installed package that is not below its own folder, or ``None``."""
    home = PurePosixPath(*own.split("."))
    for item in dist.files or ():
        path = PurePosixPath(str(item))
        if path.parts and path.parts[0].endswith((".dist-info", ".egg-info")):
            continue
        if path.is_relative_to(home) or path == home.with_suffix(".py"):
            continue
        if path.name.endswith((*_IMPORTABLE, ".pth")) or ".." in path.parts:
            # An editable install puts only a finder of its own beside the packages.
            if path.name.startswith(("__editable__", "_editable_", "_virtualenv")):
                continue
            return path.name
    return None


def source_problem(entry: metadata.EntryPoint) -> str | None:
    """Why the code behind an entry point may not run, or ``None``. Nothing of it is imported but
    the names above its package."""
    own = own_package(entry.value)
    if entry.dist is not None and (stray := _outside(entry.dist, own)) is not None:
        return f"it installs {stray}, which is not in its own package"
    try:
        spec = find_spec(own)
    except (ImportError, ValueError, AttributeError) as error:
        return f"its package cannot be found ({type(error).__name__})"
    if spec is None or (spec.origin is None and not spec.submodule_search_locations):
        return "its package cannot be found"
    folders = [Path(folder) for folder in spec.submodule_search_locations or ()]
    files = [file for folder in folders for file in _code(folder)]
    if not folders and spec.origin is not None:
        files = [Path(spec.origin)]
    for file in files:
        if file.suffix != ".py":
            return f"its file {file.name} is no Python source, so nobody can read it"
        found = lint_harness(file, own)
        if found:
            reason = found[0].removeprefix(f"{file.parent}/")
            more = f" (and {len(found) - 1} more)" if len(found) > 1 else ""
            return f"its source does what a harness plugin must not: {reason}{more}"
    return None if files else "it has no Python source"
