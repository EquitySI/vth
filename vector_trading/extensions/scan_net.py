"""``HC-NET`` of a dataset package (Spec 41 section 17): its code imports no HTTP client and no
WebSocket client of its own. It reads the network through ``self.http`` and ``open_socket``, which
reach only the hosts its class names. Split from ``scan.py`` for its length, and pure like it.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from typing import Final

from vector_trading.extensions.rules import Finding

__all__ = ["dotted", "net_findings"]

_HTTP_MODULES: Final = frozenset({"requests", "urllib.request", "httpx", "aiohttp", "urllib3"})
_SOCKET_MODULES: Final = frozenset({"websockets", "websocket"})
_TYPING_MODULES = frozenset({"typing", "typing_extensions"})
#: Names that can set a global or an attribute whose name the code computes.
_NAME_SETTERS = frozenset(
    {"globals", "vars", "locals", "setattr", "delattr", "exec", "eval", "compile", "__import__",
     "__builtins__", "builtins"}
)  # fmt: skip
_DUNDER_SETTERS = frozenset({"__dict__", "__setattr__", "__delattr__"})


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return ""


def _bound_names(tree: ast.AST) -> Iterator[tuple[str, bool]]:
    """Every name the file binds, with whether the binding is ``from typing import
    TYPE_CHECKING`` or ``import typing`` (``typing_extensions`` too), with no ``as``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            yield node.id, False
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield node.name, False
        elif isinstance(node, ast.Global | ast.Nonlocal):
            yield from ((name, False) for name in node.names)
        elif isinstance(node, ast.arg):
            yield node.arg, False
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            yield node.name, False
        elif isinstance(node, ast.MatchMapping) and node.rest:
            yield node.rest, False
        elif isinstance(node, ast.ImportFrom):
            typing = node.module in _TYPING_MODULES and not node.level
            for alias in node.names:
                plain = typing and alias.name == "TYPE_CHECKING" and alias.asname is None
                yield alias.asname or alias.name, plain
        elif isinstance(node, ast.Import):
            for alias in node.names:
                plain = alias.name in _TYPING_MODULES and alias.asname is None
                yield alias.asname or alias.name.partition(".")[0], plain


def _can_set_names(tree: ast.AST) -> bool:
    """Whether the file can set a global or an attribute by a name it computes: it refers to
    ``globals``, ``vars``, ``locals``, ``setattr``, ``delattr``, ``exec``, ``eval``, ``compile``,
    ``__import__`` or the builtins, reads or writes ``__dict__``, ``__setattr__`` or
    ``__delattr__``, or names ``TYPE_CHECKING`` in a string, a dict key or a keyword argument, or
    sets an attribute ``TYPE_CHECKING``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in _NAME_SETTERS:
            return True
        if isinstance(node, ast.Attribute):
            if node.attr in _NAME_SETTERS or node.attr in _DUNDER_SETTERS:
                return True
            if node.attr == "TYPE_CHECKING" and not isinstance(node.ctx, ast.Load):
                return True
        if isinstance(node, ast.Constant) and node.value == "TYPE_CHECKING":
            return True
        if isinstance(node, ast.keyword) and node.arg == "TYPE_CHECKING":
            return True
        if isinstance(node, ast.Import | ast.ImportFrom):
            modules = (
                [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]
            )
            if "builtins" in modules:
                return True
    return False


def _type_checking_imports(tree: ast.AST) -> set[int]:
    """The ids of the import nodes only a type checker runs: in the body (never the ``else``) of
    ``if TYPE_CHECKING:`` (imported by ``from typing import TYPE_CHECKING``) or ``if
    typing.TYPE_CHECKING:`` (``import typing``). Nothing is skipped when the file binds the name
    or the module any other way, or when it can set a name it computes (``_can_set_names``): then
    the condition could be true when the code runs. A heuristic, like every ``HC-*`` rule: it
    catches the honest stub import, not a determined author."""
    if _can_set_names(tree):
        return set()
    plain: dict[str, bool] = {}
    for name, allowed in _bound_names(tree):
        plain[name] = plain.get(name, True) and allowed
    tests = {"TYPE_CHECKING"} if plain.get("TYPE_CHECKING") else set()
    tests.update(f"{m}.TYPE_CHECKING" for m in _TYPING_MODULES if plain.get(m))
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and dotted(node.test) in tests:
            for branch in node.body:
                found.update(
                    id(inner)
                    for inner in ast.walk(branch)
                    if isinstance(inner, ast.Import | ast.ImportFrom)
                )
    return found


def net_findings(path: str, tree: ast.AST) -> list[Finding]:
    """The ``HC-NET`` findings of one file of the package. An import that only a type checker runs
    is not one (``_type_checking_imports``)."""
    out: list[Finding] = []
    typing_only = _type_checking_imports(tree)
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        if id(node) in typing_only:
            continue
        for module in modules:
            top = module.partition(".")[0]
            if module in _HTTP_MODULES or top in _HTTP_MODULES:
                instead = "read the network through self.http"
            elif top in _SOCKET_MODULES:
                instead = "open a WebSocket with open_socket(self, url)"
            else:
                continue
            line = getattr(node, "lineno", 0)
            out.append(Finding(path, line, "HC-NET", f"imports {module}; {instead}."))
    return out
