"""Static diagnostics for alpha source (Spec 26 section 8.4). Cheap, ``ast`` only: the source is
never run. The import errors are the load-time check's own (``host/import_check.py``)."""

from __future__ import annotations

import ast
import difflib
import inspect
from typing import Any

from vector_trading import _core, ta
from vector_trading.host.import_check import import_problems

Diagnostic = dict[str, Any]


def _d(
    node: ast.AST | None, severity: str, code: str, message: str, fix: str | None = None
) -> Diagnostic:
    line = getattr(node, "lineno", 1)
    col = getattr(node, "col_offset", 0)
    return {
        "line": line,
        "column": col,
        "end_line": getattr(node, "end_lineno", line) or line,
        "end_column": getattr(node, "end_col_offset", col + 1) or col + 1,
        "severity": severity,
        "code": code,
        "message": message,
        "fix": fix,
    }


def _is_register_alpha(deco: ast.expr) -> bool:
    target = deco.func if isinstance(deco, ast.Call) else deco
    return (isinstance(target, ast.Name) and target.id == "register_alpha") or (
        isinstance(target, ast.Attribute) and target.attr == "register_alpha"
    )


def _registered_operators(tree: ast.AST) -> set[str]:
    """The names of the ``@register_ta("name")`` decorators in the file, read from the text:
    the operators the file adds to ``ta`` when it loads."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for deco in node.decorator_list:
            if not isinstance(deco, ast.Call):
                continue
            named = isinstance(deco.func, ast.Name) and deco.func.id == "register_ta"
            given = [*deco.args[:1], *(k.value for k in deco.keywords if k.arg == "name")]
            for value in given if named else ():
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    names.add(value.value)
    return names


def lint(source: str) -> list[Diagnostic]:
    """Diagnostics for ``source``, cheapest first: syntax, imports, registration, names, patterns."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        spot: ast.stmt = ast.Pass(lineno=exc.lineno or 1, col_offset=(exc.offset or 1) - 1)
        spot.end_lineno = exc.end_lineno or spot.lineno
        spot.end_col_offset = (exc.end_offset or spot.col_offset + 2) - 1
        return [_d(spot, "error", "syntax", f"syntax error: {exc.msg}")]
    out: list[Diagnostic] = []
    operators = {s["name"]: s for s in ta.list_operators()}
    own = _registered_operators(tree)
    blocked = _core.ta.blocked_methods()

    # The load-time import check (Spec 11 section 4), one diagnostic per problem it finds.
    for problem in import_problems(tree):
        out.append(
            {
                "line": problem.line,
                "column": problem.column,
                "end_line": problem.end_line,
                "end_column": problem.end_column,
                "severity": "error",
                "code": problem.code,
                "message": problem.message,
                "fix": None,
            }
        )

    alphas = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and any(_is_register_alpha(d) for d in n.decorator_list)
    ]
    if not alphas:
        out.append(
            _d(
                None,
                "warning",
                "no-alpha",
                "no @register_alpha function found; this file registers nothing.",
            )
        )
    if len(alphas) > 1:
        out.append(_d(alphas[1], "warning", "many-alphas", "one alpha per file is the convention."))
    for fn in alphas:
        args = fn.args.args
        if not args or args[0].arg != "df":
            out.append(
                _d(
                    fn,
                    "error",
                    "first-param",
                    "the first parameter of an alpha must be named 'df'.",
                )
            )
        defaults = fn.args.defaults
        for arg in args[1 : len(args) - len(defaults)]:
            out.append(
                _d(
                    arg,
                    "error",
                    "param-default",
                    f"parameter '{arg.arg}' needs a default so the parameter form can be built.",
                )
            )
        if not any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(fn)):
            out.append(
                _d(
                    fn,
                    "warning",
                    "no-return",
                    "the alpha never returns a value; return a Series of weights.",
                )
            )
        used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        for arg in args[1:]:
            if arg.arg not in used:
                out.append(_d(arg, "hint", "unused-param", f"parameter '{arg.arg}' is never used."))

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "ta"
        ):
            spec = operators.get(node.attr)
            if spec is None and node.attr not in own:
                close = [n for n in sorted(operators) if n.startswith(node.attr)][
                    :3
                ] or difflib.get_close_matches(node.attr, list(operators), n=3, cutoff=0.6)
                hint = f" Did you mean {', '.join(close)}?" if close else ""
                out.append(
                    _d(
                        node,
                        "error",
                        "unknown-operator",
                        f"unknown ta operator '{node.attr}'.{hint}",
                        close[0] if close else None,
                    )
                )
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "ta"
        ):
            spec = operators.get(node.func.attr)
            if spec is None or "params" not in spec:
                continue
            names = {p["name"] for p in spec["params"]}
            for kw in node.keywords:
                if kw.arg and kw.arg not in names:
                    out.append(
                        _d(
                            kw,
                            "error",
                            "unknown-parameter",
                            f"ta.{spec['name']}() has no parameter '{kw.arg}'. Parameters: {', '.join(sorted(names)) or 'none'}.",
                        )
                    )
            given = {kw.arg for kw in node.keywords}
            for p in spec["params"]:
                if p["required"] and p["name"] not in given:
                    out.append(
                        _d(
                            node,
                            "error",
                            "missing-keyword",
                            f"ta.{spec['name']}() needs the keyword '{p['name']}='.",
                        )
                    )
            if len(node.args) > len(spec["inputs"]) + len(
                [p for p in spec["params"] if not p["required"]]
            ):
                out.append(
                    _d(
                        node,
                        "error",
                        "too-many-args",
                        f"ta.{spec['name']}() takes {len(spec['inputs'])} input Series.",
                    )
                )
        if isinstance(node, ast.Attribute) and node.attr in (
            "values",
            "to_numpy",
            "to_pandas",
            "iloc",
            "loc",
        ):
            advice = blocked.get(node.attr, "This access is not part of the alpha API.")
            out.append(
                _d(
                    node,
                    "warning",
                    "blocked-access",
                    f".{node.attr} is blocked inside an alpha. {advice}",
                )
            )
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("mean", "sum", "std", "var", "median", "max", "min")
            and isinstance(node.func.value, ast.Subscript)
        ):
            out.append(
                _d(
                    node,
                    "warning",
                    "whole-column",
                    f".{node.func.attr}() over a whole column uses future bars. {blocked.get(node.func.attr, '')}",
                )
            )
    # keep the signature import used for documentation of intent
    _ = inspect
    return sorted(out, key=lambda d: (d["line"], d["column"]))
