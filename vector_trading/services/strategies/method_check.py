"""The check of a combine method written as code (``strategies method-check``). Check only:
the source is parsed with ``ast`` and read, never imported, compiled to a code object or run.
Running a code method needs a sandbox and decision D-124, neither of which exists, so the
answer has no weights (``members`` is empty, ``sum`` and ``rerun`` are null, ``ran`` is
false).

The rules are those of an alpha (``host/import_check.py``: the allowed imports, the banned
calls and the private attributes) plus the shape of a method: a function ``method`` registered
with ``@register_method``, taking ``returns`` and ``previous`` first and a default for every
other parameter, of a type the form can draw. A source that calls ``get_alpha`` or reads past
its training window is refused.
"""

from __future__ import annotations

import ast
import re
from typing import Any

from vector_trading.host.import_check import import_problems
from vector_trading.host.registry import source_hash

#: The first two parameters of every method, in this order.
FIRST = ("returns", "previous")
#: The registration a method needs above it.
REGISTER = "register_method"
#: Annotations the form can draw, and the type each one is.
TYPES = {"int": "int", "float": "float", "bool": "bool", "str": "str"}
#: Names that read past the training window.
AHEAD_NAMES = frozenset({"future", "holdout", "test_returns"})
#: Calls whose value differs between two runs of the same code.
UNSTABLE_CALLS = frozenset({"hash", "id"})
#: The most characters a source may have: a method is one short function.
MAX_SOURCE = 200_000

FIXES = {
    "syntax": "Fix the syntax at this line.",
    "banned-import": "Remove the import. A method may import vector_trading, math and typing.",
    "banned-call": "Remove the call. A method only reads returns and previous.",
    "private-access": "Use the public attribute, or compute the value from returns.",
    "module-access": "Read only returns and previous.",
    "dunder-binding": "Rename it: names with two underscores on each side belong to the host.",
    "no_method": "Name the function method and give it returns and previous first.",
    "no_register": "Add @register_method(name, description) above def method.",
    "signature": "Write def method(returns, previous, ...).",
    "param_default": "Give the parameter a default, such as cap: float = 0.2.",
    "param_type": "Give the parameter one of int, float, bool, str or a Literal of texts.",
    "no_return": "Return the weights: a mapping of each member to a weight.",
    "get_alpha": "Take the numbers from returns. Combine alphas on the Candidates step.",
    "look_ahead": "Use only the days of returns as they are given.",
    "not_reproducible": "Remove hash() and id(): a version must give the same weights again.",
    "too_long": "Keep a method to one short function.",
}


def _clean(source: str) -> str:
    """The text as a file reads: no byte order mark, ``\\n`` line ends."""
    return source.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")


def _problem(node: Any, severity: str, code: str, message: str) -> dict[str, Any]:
    line = int(getattr(node, "lineno", 1) or 1)
    column = int(getattr(node, "col_offset", 0) or 0) + 1
    return {
        "severity": severity,
        "code": code,
        "message": message,
        "line": line,
        "column": column,
        "fix": FIXES.get(code, ""),
    }


def _decorated(fn: ast.FunctionDef) -> bool:
    for deco in fn.decorator_list:
        target = deco.func if isinstance(deco, ast.Call) else deco
        name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
        if name == REGISTER:
            return True
    return False


def _literal(annotation: ast.expr) -> list[str] | None:
    """The texts of ``Literal["a", "b"]`` (or ``typing.Literal``), else None."""
    if not isinstance(annotation, ast.Subscript):
        return None
    head = annotation.value
    name = head.id if isinstance(head, ast.Name) else getattr(head, "attr", None)
    if name != "Literal":
        return None
    items = annotation.slice.elts if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
    texts = [i.value for i in items if isinstance(i, ast.Constant) and isinstance(i.value, str)]
    return texts if len(texts) == len(items) else None


def _type_of(annotation: ast.expr | None, default: ast.expr | None) -> tuple[str | None, list[str]]:
    """The form type of a parameter and its choices, or ``(None, [])`` when it has none."""
    if annotation is not None:
        choices = _literal(annotation)
        if choices is not None:
            return "choice", choices
        if isinstance(annotation, ast.Name) and annotation.id in TYPES:
            return TYPES[annotation.id], []
        if isinstance(annotation, ast.Constant) and annotation.value in TYPES:
            return TYPES[str(annotation.value)], []  # a string annotation, as with __future__
        return None, []
    if isinstance(default, ast.Constant):
        value = default.value
        for kind, name in ((bool, "bool"), (int, "int"), (float, "float"), (str, "str")):
            if isinstance(value, kind):
                return name, []
    return None, []


def _text(default: ast.expr | None) -> str:
    """A default as written: a text without its quotes, anything else as its source."""
    if default is None:
        return ""
    if isinstance(default, ast.Constant) and isinstance(default.value, str):
        return default.value
    return ast.unparse(default)


def _params(fn: ast.FunctionDef, problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The parameters after ``returns`` and ``previous``, each with its type and default."""
    args = [*fn.args.posonlyargs, *fn.args.args]
    if [a.arg for a in args[:2]] != list(FIRST):
        problems.append(
            _problem(fn, "error", "signature", "The method must take returns and previous first.")
        )
    defaults: list[ast.expr | None] = [None] * (len(args) - len(fn.args.defaults))
    defaults += list(fn.args.defaults)
    pairs = list(zip(args, defaults, strict=True))[2:]
    pairs += list(zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True))
    out = []
    for arg, default in pairs:
        kind, choices = _type_of(arg.annotation, default)
        if default is None:
            problems.append(
                _problem(
                    arg,
                    "error",
                    "param_default",
                    f"The parameter {arg.arg} has no default: a method reads its parameters "
                    "from the signature, and each needs one.",
                )
            )
        elif kind is None:
            problems.append(
                _problem(
                    arg,
                    "error",
                    "param_type",
                    f"The parameter {arg.arg} has a type the page cannot draw: a parameter is "
                    "an int, a float, a bool, a str or a Literal.",
                )
            )
        out.append(
            {"name": arg.arg, "type": kind or "str", "default": _text(default), "choices": choices}
        )
    for extra in (fn.args.vararg, fn.args.kwarg):
        if extra is not None:
            problems.append(
                _problem(
                    extra,
                    "error",
                    "param_type",
                    f"*{extra.arg} cannot be drawn as a field: name each parameter.",
                )
            )
    return out


def _reads(tree: ast.AST, problems: list[dict[str, Any]]) -> None:
    """``get_alpha``, a look past the training window and a value that differs between runs."""
    for node in ast.walk(tree):
        name = node.id if isinstance(node, ast.Name) else None
        attr = node.attr if isinstance(node, ast.Attribute) else None
        if "get_alpha" in (name, attr):
            problems.append(
                _problem(
                    node,
                    "error",
                    "get_alpha",
                    "get_alpha is not allowed inside a method: a version could not pin the "
                    "source of an alpha it calls.",
                )
            )
        elif name in AHEAD_NAMES or attr in AHEAD_NAMES or attr == "lead":
            problems.append(
                _problem(
                    node,
                    "error",
                    "look_ahead",
                    f"This reads data beyond the training window ({name or attr}): returns "
                    "holds the training days only.",
                )
            )
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "shift" and node.args:
                first = node.args[0]
                if isinstance(first, ast.UnaryOp) and isinstance(first.op, ast.USub):
                    problems.append(
                        _problem(
                            node,
                            "error",
                            "look_ahead",
                            "A shift by a negative number reads days after the one decided.",
                        )
                    )
            if isinstance(func, ast.Name) and func.id in UNSTABLE_CALLS:
                problems.append(
                    _problem(
                        node,
                        "warning",
                        "not_reproducible",
                        f"{func.id}() differs between two runs of the same code: a version "
                        "must give the same weights again.",
                    )
                )


def _shape(tree: ast.Module, problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The checks of the ``method`` function itself; its parameters."""
    found = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == "method"
    ]
    if not found or isinstance(found[0], ast.AsyncFunctionDef):
        problems.append(
            _problem(
                found[0] if found else None,
                "error",
                "no_method",
                "No function named method: the check needs def method(returns, previous, ...).",
            )
        )
        return []
    fn = found[0]
    if not _decorated(fn):
        problems.append(
            _problem(
                fn,
                "error",
                "no_register",
                "The function is not registered: @register_method(name, description) is "
                "missing above it.",
            )
        )
    if not any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(fn)):
        problems.append(_problem(fn, "error", "no_return", "The method never returns weights."))
    return _params(fn, problems)


def _surface(tree: ast.Module) -> list[dict[str, Any]]:
    """The import check of an alpha. ``register_method`` is not an alpha name, so its import
    from ``vector_trading`` is not a problem here."""
    out = []
    for problem in import_problems(tree):
        if problem.message.startswith(f"'vector_trading.{REGISTER}' is not allowed"):
            continue
        # The alpha's words, said of a method; no switch turns the check off for one.
        message = re.sub(r" \(vth --unsafe-imports[^)]*\)", "", problem.message)
        out.append(
            {
                "severity": "error",
                "code": problem.code,
                "message": message.replace("in an alpha", "in a method"),
                "line": problem.line,
                "column": problem.column + 1,
                "fix": FIXES.get(problem.code, ""),
            }
        )
    return out


def check(source: str) -> dict[str, Any]:
    """The check of ``source``: its problems and parameters. Nothing of it runs."""
    text = _clean(source)
    problems: list[dict[str, Any]] = []
    params: list[dict[str, Any]] = []
    if len(text) > MAX_SOURCE:
        problems.append(
            _problem(
                None, "error", "too_long", f"The source is longer than {MAX_SOURCE} characters."
            )
        )
    else:
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            spot = ast.Pass(lineno=exc.lineno or 1, col_offset=max((exc.offset or 1) - 1, 0))
            problems.append(_problem(spot, "error", "syntax", f"Syntax error: {exc.msg}."))
        else:
            problems.extend(_surface(tree))
            params = _shape(tree, problems)
            _reads(tree, problems)
    unique = {(p["line"], p["column"], p["code"]): p for p in problems}
    ordered = sorted(unique.values(), key=lambda p: (p["line"], p["column"], p["code"]))
    ok = not any(p["severity"] == "error" for p in ordered)
    return {
        "ok": ok,
        "ran": False,
        "problems": ordered,
        "params": params,
        "members": [],
        "sum": None,
        "rerun": None,
        "hash": source_hash(text) if ok else None,
    }
