"""The import check of Spec 11 section 4: an alpha's source is checked before it runs.

Only ``math``, ``typing``, ``__future__`` and the alpha surface of ``vector_trading``
(:data:`ALPHA_SURFACE`, ``vector_trading.ta`` operators) may be imported; the banned calls,
``_`` attributes and ``__dunder__`` bindings are refused, and a module outside
the list reached through an allowed one counts as an import of it. :func:`import_problems` lists
every problem (the lint of ``services/lint.py``); :func:`check_imports` raises on the first
(``registry.load_source``). It is a lint, not a sandbox (D-13); ``vector_trading.fence`` is its
run-time half.
"""

from __future__ import annotations

import ast
import builtins
import importlib
import inspect
import re
import string
import types
import typing
from dataclasses import dataclass
from typing import Any

from vector_trading.errors import AlphaImportError
from vector_trading.fence import ALPHA_MODULE
from vector_trading.host import surface
from vector_trading.host.surface import ALPHA_SURFACE as ALPHA_SURFACE

#: The only modules an alpha may import (Spec 11 section 4), by their top-level name.
ALLOWED_IMPORTS = frozenset({"vector_trading", "math", "typing", "__future__"})

#: Builtins an alpha may not call or use as a value (Spec 11 section 4; ``locals`` gives the same
#: as ``globals``, and ``vars`` reads an object's ``__dict__``).
#: ``help`` and ``breakpoint`` import modules by name (pydoc, pdb).
BANNED_CALLS = frozenset(
    {
        "eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars", "help",
        "breakpoint",
    }
)  # fmt: skip

#: Builtins refused on a module (Spec 11 section 4 names ``getattr``; the others read or change a
#: module's attributes the same way), as a value, or with a name that is not a literal text
#: without a leading ``_``.
MODULE_CALLS = frozenset({"getattr", "setattr", "delattr", "hasattr"})

#: Members of the allowed modules that evaluate text as code (string annotations).
EVAL_MEMBERS = ("get_type_hints", "ForwardRef", "evaluate_forward_ref")

#: The only ``__dunder__`` names an alpha may read; the others (``__builtins__``,
#: ``__loader__``, ``__spec__``, ``__class__``, ...) hand out the builtins or internals.
ALLOWED_DUNDERS = frozenset({"__name__", "__doc__", "__file__"})

#: Attributes of frames, generators, coroutines, async generators and tracebacks: they reach a
#: running frame, whose ``f_builtins`` and ``f_globals`` hold every builtin and module global.
FRAME_ATTRS = frozenset(
    {
        "gi_frame", "gi_code", "gi_yieldfrom", "gi_suspended",
        "cr_frame", "cr_code", "cr_await", "cr_origin", "cr_suspended",
        "ag_frame", "ag_code", "ag_await",
        "f_back", "f_builtins", "f_globals", "f_locals", "f_code", "f_trace", "f_generator",
        "tb_frame", "tb_next",
    }
)  # fmt: skip

#: The name prefix of the module each alpha source runs in (``registry.load_source``).
_ALPHA_MODULE = ALPHA_MODULE

#: ``str`` methods that read attributes named in their text (``"{0.attr}"``).
FORMAT_ATTRS = frozenset({"format", "format_map"})


def _bad_attribute(name: str) -> str | None:
    """Why reading attribute ``name`` is refused, or None."""
    if name.startswith("_"):
        return (
            f"attribute '{name}' is not allowed in an alpha: names starting with _ are not "
            "part of the alpha API."
        )
    if name in FRAME_ATTRS:
        return (
            f"attribute '{name}' is not allowed in an alpha: it reaches a running frame and "
            "its builtins."
        )
    return None


def _format_attributes(text: str) -> list[str]:
    """The attribute names the format fields of ``text`` read (``"{0.a[k].b}"`` -> a, b)."""
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        return []  # the call fails at run time
    found: list[str] = []
    for _, field, spec, _ in parsed:
        if field:
            found += re.findall(r"\.([^.\[]*)", re.sub(r"\[[^\]]*\]", "[]", field))
        if spec:
            found += _format_attributes(spec)
    return found


@dataclass(frozen=True)
class ImportProblem:
    """One thing the import check refuses, where it is and the lint code it reports as."""

    line: int
    column: int
    end_line: int
    end_column: int
    # "banned-import" | "banned-call" | "private-access" | "module-access" | "dunder-binding"
    code: str
    message: str


def _resolve(module: str) -> Any:
    """The module ``module`` under an allowed top-level name, imported, or None."""
    if module.split(".")[0] not in ALLOWED_IMPORTS:
        return None
    try:
        return importlib.import_module(module)
    except ImportError:
        return None


def _member(owner: Any, name: str) -> Any:
    """``owner.name`` read without running code, a name the package imports on first use, or a
    submodule of a package; None when absent."""
    try:
        return inspect.getattr_static(owner, name)
    except AttributeError:
        pass
    if isinstance(owner, types.ModuleType):
        lazy = _lazy_member(owner, name)
        return lazy if lazy is not None else _resolve(f"{owner.__name__}.{name}")
    return None


def _lazy_member(owner: types.ModuleType, name: str) -> Any:
    """The object a name of ``owner``'s ``_LAZY`` map stands for (``vector_trading`` imports its
    names on first use), found from the map and not by reading the name, so the result is the
    same in a fresh process as after the name was read once."""
    table = vars(owner).get("_LAZY")
    found = table.get(name) if isinstance(table, dict) else None
    if not (isinstance(found, tuple) and len(found) == 2):
        return None
    module, attribute = found
    held = _resolve(str(module))
    if held is None or not attribute:
        return held
    try:
        return inspect.getattr_static(held, str(attribute))
    except AttributeError:
        return None


def _evaluates(value: Any) -> bool:
    """True when ``value`` is a ``typing`` member that evaluates text as code."""
    return any(
        value is getattr(typing, name, None) for name in EVAL_MEMBERS if hasattr(typing, name)
    )


def _star_names(owner: Any) -> list[str]:
    """The names ``from owner import *`` binds."""
    names = getattr(owner, "__all__", None)
    if names is None:
        names = [n for n in vars(owner) if not n.startswith("_")]
    return [str(n) for n in names]


def _outside(value: Any) -> str | None:
    """The module outside the allowed list that ``value`` is or comes from, else None: the
    module itself, a function or class defined there (``pathlib.Path`` re-exported by a
    ``vector_trading`` module), an instance of such a class, or a banned builtin."""
    if isinstance(value, types.ModuleType):
        name = value.__name__
    elif inspect.isclass(value) or inspect.isroutine(value):
        name = str(getattr(value, "__module__", None) or "builtins")
    else:
        name = type(value).__module__
    if name.startswith(_ALPHA_MODULE):
        return None  # defined by alpha code, which this check has read (a custom operator)
    if name == "builtins":
        banned = (getattr(builtins, n, None) for n in BANNED_CALLS | MODULE_CALLS)
        return "builtins" if any(value is b for b in banned) else None
    return name if name.split(".")[0] not in ALLOWED_IMPORTS else None


class _Checker:
    """Walk one parsed source and collect every :class:`ImportProblem`.

    Names bound by an import (and plain ``a = b`` copies of them) are followed to the real
    objects of the allowed modules, so a module outside the list reached through an allowed one
    (``typing.sys``, a ``vector_trading`` module's ``os``) is refused like an import of it. A
    module may only be read as ``module.name`` or copied with ``a = module``: passing, storing or
    returning it, or assigning to its attributes, is refused, so the names stay traceable.
    Bindings ignore scope: a name bound to a module anywhere counts everywhere.
    """

    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        self.bound: dict[str, list[Any]] = {}
        self.problems: list[ImportProblem] = []

    def add(self, node: ast.AST, code: str, message: str) -> None:
        line = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0)
        self.problems.append(
            ImportProblem(
                line, col, getattr(node, "end_lineno", line) or line,
                getattr(node, "end_col_offset", col + 1) or col + 1, code, message,
            )
        )  # fmt: skip

    def bind(self, name: str, value: Any) -> None:
        if value is not None:
            self.bound.setdefault(name, []).append(value)

    def value(self, node: ast.expr) -> list[Any]:
        """The objects an expression may be: a bound name and its attributes, else []."""
        if isinstance(node, ast.Name):
            return self.bound.get(node.id, [])
        if isinstance(node, ast.Attribute):
            out = [_member(owner, node.attr) for owner in self.value(node.value)]
            return [v for v in out if v is not None]
        return []

    def collect(self) -> None:
        nodes = list(ast.walk(self.tree))
        for node in nodes:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    target = _resolve(alias.name)
                    if alias.asname:
                        self.bind(alias.asname, target)
                    else:
                        self.bind(alias.name.split(".")[0], _resolve(alias.name.split(".")[0]))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                owner = _resolve(node.module)
                for alias in node.names:
                    if owner is None:
                        continue
                    if alias.name == "*":
                        for name in _star_names(owner):
                            self.bind(name, _member(owner, name))
                    else:
                        self.bind(alias.asname or alias.name, _member(owner, alias.name))
        changed = True
        while changed:  # plain copies (r = registry), until nothing new is bound
            changed = False
            for node in nodes:
                if isinstance(node, ast.Assign) and len(node.targets) == 1:
                    target = node.targets[0]
                    if isinstance(target, ast.Name) and not self.bound.get(target.id):
                        found = self.value(node.value)
                        if found:
                            self.bound[target.id] = found
                            changed = True

    def import_(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            self.add(
                node, "banned-import",
                "a relative import is not allowed in an alpha: import only vector_trading, "
                "math, typing or __future__.",
            )  # fmt: skip
            return
        modules = (
            [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
        )
        for module in modules:
            if module.split(".")[0] not in ALLOWED_IMPORTS:
                self.add(
                    node, "banned-import",
                    f"import of '{module}' is not allowed in an alpha: import only "
                    "vector_trading, math, typing or __future__ (vth --unsafe-imports turns "
                    "this check off).",
                )  # fmt: skip
            elif any(part.startswith("_") for part in module.split(".")[1:]):
                self.add(
                    node, "private-access",
                    f"import of '{module}' is not allowed in an alpha: names starting with _ "
                    "are not part of the alpha API.",
                )  # fmt: skip
            elif surface.module_problem(module):
                self.add(node, "module-access", str(surface.module_problem(module)))
        if isinstance(node, ast.ImportFrom) and node.module:
            owner = _resolve(node.module)
            if owner is None:
                return
            for alias in node.names:
                if alias.name == "*":
                    self._star(node, owner)
                    continue
                if alias.name.startswith("_"):
                    self.add(
                        node, "private-access",
                        f"'{alias.name}' from '{node.module}' is not allowed in an alpha: names "
                        "starting with _ are not part of the alpha API.",
                    )  # fmt: skip
                    continue
                outside = surface.surface_problem(node.module, alias.name)
                if outside:
                    self.add(node, "module-access", outside)
                    continue
                self._member_problem(
                    node, _member(owner, alias.name), f"{node.module}.{alias.name}"
                )

    def _star(self, node: ast.ImportFrom, owner: Any) -> None:
        for name in _star_names(owner):
            outside = surface.surface_problem(str(node.module), name)
            if outside:
                self.add(node, "module-access", outside)
                return
            if self._member_problem(node, _member(owner, name), f"{node.module}.{name}"):
                return

    def _member_problem(self, node: ast.AST, value: Any, path: str) -> bool:
        """Report ``value`` (reached as ``path``) when it is a member that evaluates text or a
        module outside the list; True when reported. A member that evaluates text comes first:
        from Python 3.14 ``typing.ForwardRef`` is defined in ``annotationlib``."""
        if _evaluates(value):
            self.add(
                node, "banned-call",
                f"'{path}' is not allowed in an alpha: it evaluates text as code, as eval() does.",
            )  # fmt: skip
            return True
        reached = _outside(value)
        if reached:
            self._reached(node, reached, path, isinstance(value, types.ModuleType))
            return True
        return False

    def _reached(self, node: ast.AST, module: str, path: str, is_module: bool = True) -> None:
        what = "is the module" if is_module else "comes from the module"
        self.add(
            node, "module-access",
            f"'{path}' {what} '{module}', which is not allowed in an alpha: import only "
            "vector_trading, math, typing or __future__.",
        )  # fmt: skip

    def check_name(self, node: ast.Name, parents: dict[ast.AST, ast.AST]) -> None:
        name = node.id
        if not isinstance(node.ctx, ast.Load):
            if surface.dunder(name):
                self._dunder_binding(node, name)
            return
        if name not in BANNED_CALLS and name not in MODULE_CALLS:
            if name.startswith("__") and name.endswith("__") and name not in ALLOWED_DUNDERS:
                self.add(node, "private-access", f"'{name}' is not allowed in an alpha.")
            return
        call = parents.get(node)
        if not isinstance(call, ast.Call) or call.func is not node:
            self.add(node, "banned-call", f"'{name}' is not allowed in an alpha as a value.")
            return
        if name in BANNED_CALLS:
            self.add(node, "banned-call", f"{name}() is not allowed in an alpha.")
            return
        if call.args and any(isinstance(v, types.ModuleType) for v in self.value(call.args[0])):
            self.add(
                node, "banned-call",
                f"{name}() on a module is not allowed in an alpha: use the module's names "
                "directly.",
            )  # fmt: skip
            return
        attr = call.args[1] if len(call.args) > 1 else None
        if not (isinstance(attr, ast.Constant) and isinstance(attr.value, str)):
            self.add(
                node, "banned-call",
                f"{name}() in an alpha needs the attribute name as literal text.",
            )  # fmt: skip
            return
        reason = _bad_attribute(attr.value)
        if reason is None and attr.value in FORMAT_ATTRS:
            reason = f"attribute '{attr.value}' is allowed in an alpha only on literal text."
        if reason:
            self.add(node, "private-access", f"{name}(): {reason}")
            return

    def _dunder_binding(self, node: ast.AST, name: str) -> None:
        self.add(
            node, "dunder-binding",
            f"binding '{name}' is not allowed in an alpha: __dunder__ names belong to Python "
            "and the host (a method of a class may be one).",
        )  # fmt: skip

    def attribute(self, node: ast.Attribute, parents: dict[ast.AST, ast.AST]) -> None:
        reason = _bad_attribute(node.attr)
        if reason:
            self.add(node, "private-access", reason)
            return
        if node.attr in FORMAT_ATTRS:
            self.format_call(node, parents)
            return
        owners = self.value(node.value)
        if not isinstance(node.ctx, ast.Load) and any(
            isinstance(o, types.ModuleType) for o in owners
        ):
            self.add(
                node, "module-access",
                f"changing '{ast.unparse(node)}' is not allowed in an alpha: a module's names "
                "are read only.",
            )  # fmt: skip
            return
        for owner in owners:
            module = getattr(owner, "__name__", "") if isinstance(owner, types.ModuleType) else ""
            if module == "vector_trading.ta" and node.attr == "CUSTOM":
                if surface.custom_guard(node, parents.get(node)):
                    continue
                self.add(
                    node, "module-access",
                    "ta.CUSTOM is allowed in an alpha only as \"ts_x\" not in ta.CUSTOM, the "
                    "guard before register_ta.",
                )  # fmt: skip
                return
            outside = surface.surface_problem(module, node.attr)
            if outside:
                self.add(node, "module-access", outside)
                return
        for owner in owners:
            if self._member_problem(node, _member(owner, node.attr), ast.unparse(node)):
                return

    def format_call(self, node: ast.Attribute, parents: dict[ast.AST, ast.AST]) -> None:
        """``str.format`` and ``format_map`` read the attributes their fields name: allowed only
        as a call on literal text whose fields read no refused attribute."""
        call = parents.get(node)
        text = node.value.value if isinstance(node.value, ast.Constant) else None
        if not (isinstance(text, str) and isinstance(call, ast.Call) and call.func is node):
            self.add(
                node, "private-access",
                f".{node.attr}() is allowed in an alpha only as a call on literal text, because "
                "its fields read attributes by name. Use an f-string.",
            )  # fmt: skip
            return
        for name in _format_attributes(text):
            reason = _bad_attribute(name)
            if reason:
                self.add(node, "private-access", f"format field: {reason}")
                return

    def pattern(self, node: ast.MatchClass) -> None:
        self.add(
            node, "private-access",
            "a class pattern is not allowed in an alpha: it reads attributes by name (keywords "
            "and __match_args__). Use isinstance() and plain attributes.",
        )  # fmt: skip

    def module_value(self, node: ast.Name | ast.Attribute, parents: dict[ast.AST, ast.AST]) -> None:
        """Refuse a module used other than as ``module.name`` or in ``a = module``."""
        if not isinstance(node.ctx, ast.Load):
            return
        if not any(isinstance(v, types.ModuleType) for v in self.value(node)):
            return
        parent = parents.get(node)
        if isinstance(parent, ast.Attribute) and parent.value is node:
            return
        if (
            isinstance(parent, ast.Assign)
            and parent.value is node
            and len(parent.targets) == 1
            and isinstance(parent.targets[0], ast.Name)
        ):
            return
        if (
            isinstance(parent, ast.Call)
            and isinstance(parent.func, ast.Name)
            and parent.func.id in MODULE_CALLS | BANNED_CALLS
        ):
            return  # reported as the call
        self.add(
            node, "module-access",
            f"the module '{ast.unparse(node)}' may only be read as {ast.unparse(node)}.name in "
            "an alpha, not passed, stored or returned.",
        )  # fmt: skip

    def get_alpha(self, node: ast.Name | ast.Attribute, parents: dict[ast.AST, ast.AST]) -> None:
        """``get_alpha`` only as ``get_alpha(name).bind(...)``: its spec is shared with every
        other run, so an alpha may not read or change it."""
        if not isinstance(node.ctx, ast.Load):
            return
        registered = _resolve("vector_trading.host.registry")
        target = getattr(registered, "get_alpha", None)
        if target is None or not any(v is target for v in self.value(node)):
            return
        call = parents.get(node)
        bind = parents.get(call) if call is not None else None
        outer = parents.get(bind) if bind is not None else None
        if (
            isinstance(call, ast.Call)
            and call.func is node
            and isinstance(bind, ast.Attribute)
            and bind.attr == "bind"
            and isinstance(outer, ast.Call)
            and outer.func is bind
        ):
            return
        self.add(
            node, "module-access",
            "get_alpha is allowed in an alpha only as get_alpha(name).bind(...)(df): the "
            "registered alpha is shared with every other run.",
        )  # fmt: skip

    def run(self) -> list[ImportProblem]:
        self.collect()
        parents = {
            child: parent
            for parent in ast.walk(self.tree)
            for child in ast.iter_child_nodes(parent)
        }
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                self.import_(node)
            elif isinstance(node, ast.Name):
                self.check_name(node, parents)
                self.module_value(node, parents)
            elif isinstance(node, ast.Attribute):
                self.attribute(node, parents)
                self.module_value(node, parents)
            elif isinstance(node, ast.MatchClass):
                self.pattern(node)
            elif isinstance(node, ast.keyword) and node.arg and node.arg.startswith("_"):
                self.add(
                    node, "private-access",
                    f"keyword '{node.arg}' is not allowed in an alpha: names starting with _ "
                    "are not part of the alpha API.",
                )  # fmt: skip
            in_class = isinstance(parents.get(node), ast.ClassDef)
            method = in_class and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            for name in surface.bound_names(node):
                if surface.dunder(name) and not method:
                    self._dunder_binding(node, name)
            if isinstance(node, ast.Name | ast.Attribute):
                self.get_alpha(node, parents)
        return sorted(self.problems, key=lambda p: (p.line, p.column, p.end_line, p.end_column))


def import_problems(source: str | ast.Module) -> list[ImportProblem]:
    """Every problem the import check finds in ``source`` (parsed), in source order.

    ``check_imports`` raises on the first; ``services/lint.py`` reports each one.
    Raises ``SyntaxError`` when ``source`` text does not parse.
    """
    tree = source if isinstance(source, ast.Module) else ast.parse(source)
    return _Checker(tree).run()


def check_imports(source: str, filename: str = "<alpha>") -> None:
    """Raise ``AlphaImportError`` when the source cannot be parsed or breaks the import check
    (Spec 11 section 4), naming the line of the first problem. A lint, not a sandbox (D-13)."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        raise AlphaImportError(
            f"{filename}:{exc.lineno}: syntax error: {exc.msg}. Fix the syntax and save again."
        ) from exc
    problems = import_problems(tree)
    if problems:
        first = problems[0]
        more = f" (and {len(problems) - 1} more; vth alphas lint lists them)"
        raise AlphaImportError(
            f"{filename}:{first.line}: {first.message}" + (more if len(problems) > 1 else "")
        )
