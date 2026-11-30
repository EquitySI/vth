"""The alpha surface of Spec 11 section 4.1: the names of ``vector_trading`` an alpha may use.

The import check (``import_check.py``) asks these rules for every import and every attribute
read on a ``vector_trading`` module, and for every name a source binds.
"""

from __future__ import annotations

import ast
import importlib

#: The names of ``vector_trading`` an alpha may use (Spec 11 section 4.1). Every other name of
#: the package (the services, the command runner, the store, the connectors, the registry) is
#: refused, as are all its other submodules.
ALPHA_SURFACE = frozenset(
    {"DataFrame", "Series", "get_alpha", "register_alpha", "register_ta", "ta"}
)

#: The names of ``vector_trading.ta`` an alpha may use besides its operators (Spec 11 section
#: 4.1). ``ta.CUSTOM`` is allowed only as ``"ts_x" (not) in ta.CUSTOM``, the guard before
#: ``register_ta``.
TA_SURFACE = frozenset({"Series", "register_ta"})

#: Operator names start with one of these (built-in ones are also in ``ta.__all__``).
OPERATOR_PREFIXES = ("ts_", "cs_", "tf_", "cdl_")

#: The modules an alpha may import under ``vector_trading``.
SURFACE_MODULES = frozenset({"vector_trading", "vector_trading.ta"})


def is_operator(name: str) -> bool:
    """True when ``name`` is a ``ta`` operator name (built-in, or custom by its prefix)."""
    if name.startswith(OPERATOR_PREFIXES):
        return True
    ta = importlib.import_module("vector_trading.ta")
    return name in getattr(ta, "__all__", ())


def surface_problem(module: str, name: str) -> str | None:
    """Why ``module.name`` is outside the alpha surface (Spec 11 section 4.1), or None."""
    if module == "vector_trading" and name not in ALPHA_SURFACE:
        return (
            f"'vector_trading.{name}' is not allowed in an alpha: of vector_trading an alpha "
            f"may use only {', '.join(sorted(ALPHA_SURFACE))}."
        )
    if module == "vector_trading.ta" and name not in TA_SURFACE and not is_operator(name):
        return (
            f"'vector_trading.ta.{name}' is not allowed in an alpha: of ta an alpha may use "
            "only its operators, Series and register_ta."
        )
    return None


def module_problem(module: str) -> str | None:
    """Why importing ``module`` (under ``vector_trading``) leaves the alpha surface, or None."""
    if module.split(".")[0] != "vector_trading" or module in SURFACE_MODULES:
        return None
    return (
        f"import of '{module}' is not allowed in an alpha: of vector_trading an alpha may "
        "import only vector_trading and vector_trading.ta (vth --unsafe-imports turns this "
        "check off)."
    )


def custom_guard(node: ast.AST, parent: ast.AST | None) -> bool:
    """``"ts_x" (not) in ta.CUSTOM``: the guard before ``register_ta``, which refuses a name."""
    if not isinstance(parent, ast.Compare) or parent.comparators != [node]:
        return False
    word = isinstance(parent.left, ast.Constant) and isinstance(parent.left.value, str)
    return word and all(isinstance(o, ast.In | ast.NotIn) for o in parent.ops)


def bound_names(node: ast.AST) -> list[str]:
    """The names a node binds other than through an ``ast.Name`` store (definitions,
    arguments, ``as`` targets, ``global`` and patterns)."""
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    if isinstance(node, ast.arg):
        return [node.arg]
    if isinstance(node, ast.alias):
        return [node.asname] if node.asname else []
    if isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar):
        return [node.name] if node.name else []
    if isinstance(node, ast.MatchMapping):
        return [node.rest] if node.rest else []
    if isinstance(node, ast.Global | ast.Nonlocal):
        return list(node.names)
    return []


def dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")
