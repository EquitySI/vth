"""The alpha registry: ``@register_alpha``, discovery and import checks (Spec 11).

An alpha is a function ``alpha(df, **params) -> Series`` in a Python file. Registration records
its parameters (name, type, default) read from the signature, so the UI can build a form without
per-alpha code. Loading a file first checks its source statically (Spec 11 section 4: only
``vector_trading``, ``math``, ``typing`` and ``__future__`` imports, no banned calls, no ``_``
attributes), then executes it in a fresh module; the previous registration of that
file is replaced only when the new one loads. :func:`fresh` loads a registered alpha again from
the source it was loaded from, for a run that must not see values kept by an earlier one.
"""

from __future__ import annotations

import ast
import contextvars
import hashlib
import importlib
import inspect
import re
import sys
import threading
import types
import typing
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vector_trading import ta
from vector_trading.errors import (
    AlphaError,
    AlphaImportError,
    AlphaNotFoundError,
    ConfigError,
    DuplicateAlphaError,
)
from vector_trading.host import recipe as recipe_mod

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: The only modules an alpha may import (Spec 11 section 4), by their top-level name.
ALLOWED_IMPORTS = frozenset({"vector_trading", "math", "typing", "__future__"})

#: Builtins an alpha may not call or use as a value (Spec 11 section 4; ``locals`` gives the same
#: as ``globals``, and ``vars`` reads an object's ``__dict__``).
BANNED_CALLS = frozenset(
    {"eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars"}
)

#: Builtins refused on a module (Spec 11 section 4 names ``getattr``; the others read or change a
#: module's attributes the same way), as a value, or with a name that is not a literal text
#: without a leading ``_``.
MODULE_CALLS = frozenset({"getattr", "setattr", "delattr", "hasattr"})

#: Members of the allowed modules that evaluate text as code (string annotations).
EVAL_MEMBERS = ("get_type_hints", "ForwardRef", "evaluate_forward_ref")

#: Module-level names that hand out the builtins or the import machinery.
BANNED_NAMES = frozenset({"__builtins__", "__loader__", "__spec__"})


@dataclass(frozen=True)
class ParamSpec:
    """One alpha parameter, as the form needs it."""

    name: str
    type: str  # "int" | "float" | "bool" | "str" | "choice"
    default: Any
    choices: tuple[Any, ...] | None = None


@dataclass
class AlphaSpec:
    """A registered alpha."""

    name: str
    description: str
    fn: Callable[..., Any]
    params: list[ParamSpec]
    file: str | None = None
    source_hash: str | None = None
    module: str | None = None
    data: dict[str, Any] | None = None  # the data recipe (host/recipe.py)
    lookback: int | None = None  # declared lookback in bars (Spec 06 section 4.3)
    tags: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)
    # The source text the alpha was loaded from; None for an alpha registered by an import.
    _source: str | None = field(default=None, repr=False, compare=False)
    # True when the source was loaded with the import check off (--unsafe-imports).
    _unsafe: bool = field(default=False, repr=False, compare=False)

    @property
    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.params}

    def bind(self, **overrides: Any) -> Callable[[Any], Any]:
        """``alpha(df)`` with the defaults and ``overrides``; text values (from the CLI) are
        converted by the declared type (Spec 11 section 2)."""
        by_name = {p.name: p for p in self.params}
        unknown = sorted(set(overrides) - set(by_name))
        if unknown:
            valid = ", ".join(sorted(by_name)) or "none"
            raise AlphaError(
                f"alpha '{self.name}' has no parameter {', '.join(map(repr, unknown))}. "
                f"Valid parameters: {valid}."
            )
        values = self.defaults
        for key, raw in overrides.items():
            values[key] = _convert(by_name[key], raw)
        fn = self.fn

        def bound(df: Any) -> Any:
            return fn(df, **values)

        return bound

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "file": self.file,
            "source_hash": self.source_hash,
            "data": self.data,
            "lookback": self.lookback,
            "tags": list(self.tags),
            "params": [
                {"name": p.name, "type": p.type, "default": p.default, "choices": p.choices}
                for p in self.params
            ],
        }


_TRUE = frozenset({"true", "1", "yes", "on"})
_FALSE = frozenset({"false", "0", "no", "off"})


def _convert(param: ParamSpec, raw: Any) -> Any:
    """``raw`` as the declared type of ``param``; ``ConfigError`` when it does not convert."""
    kind = param.type
    try:
        if kind == "choice":
            for choice in param.choices or ():
                if raw == choice or (isinstance(raw, str) and raw == str(choice)):
                    return choice
        elif isinstance(raw, str):
            text = raw.strip()
            if kind == "int":
                return int(text)
            if kind == "float":
                return float(text)
            if kind == "bool" and text.lower() in _TRUE | _FALSE:
                return text.lower() in _TRUE
            if kind == "str":
                return raw
        elif isinstance(raw, bool):
            if kind == "bool":
                return raw
        elif kind == "int" and isinstance(raw, int):
            return raw
        elif kind == "float" and isinstance(raw, int | float):
            return float(raw)
    except ValueError:
        pass
    allowed = f" One of: {', '.join(map(str, param.choices or ()))}." if kind == "choice" else ""
    raise ConfigError(f"parameter '{param.name}' expects {kind}, got {raw!r}.{allowed}")


ALPHAS: dict[str, AlphaSpec] = {}
_COLLECT: contextvars.ContextVar[list[AlphaSpec] | None] = contextvars.ContextVar(
    "alpha_collector", default=None
)


def _param_type(annotation: Any, default: Any) -> tuple[str, tuple[Any, ...] | None]:
    if typing.get_origin(annotation) is typing.Literal:
        return "choice", typing.get_args(annotation)
    if annotation in (int, "int"):
        return "int", None
    if annotation in (float, "float"):
        return "float", None
    if annotation in (bool, "bool"):
        return "bool", None
    if annotation in (str, "str"):
        return "str", None
    if isinstance(default, bool):
        return "bool", None
    if isinstance(default, int):
        return "int", None
    if isinstance(default, float):
        return "float", None
    if isinstance(default, str):
        return "str", None
    raise AlphaError(
        f"has unsupported type {annotation!r}. Use int, float, bool, str or "
        "Literal[...] with a default so the parameter form can be built."
    )


def params_of(fn: Callable[..., Any]) -> list[ParamSpec]:
    """Parameters of an alpha function (everything after ``df``), from its signature."""
    parameters = list(inspect.signature(fn).parameters.values())
    if not parameters:
        raise ConfigError(
            f"alpha '{fn.__name__}' must take the DataFrame as its first parameter. "
            "Write: def alpha(df, ...)."
        )
    out: list[ParamSpec] = []
    for p in parameters[1:]:
        if p.default is inspect.Parameter.empty:
            raise AlphaError(
                f"alpha parameter '{p.name}' has no default. Give every parameter after df a "
                f"default, for example {p.name}: int = 20."
            )
        try:
            kind, choices = _param_type(p.annotation, p.default)
        except AlphaError as exc:
            raise AlphaError(f"alpha parameter '{p.name}' {exc}") from None
        out.append(ParamSpec(p.name, kind, p.default, choices))
    return out


def _declared_lookback(lookback: Any) -> int | None:
    if lookback is None:
        return None
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback < 1:
        raise ConfigError(
            f"lookback must be a whole number of bars of at least 1, got {lookback!r}. "
            "Write for example lookback=400."
        )
    return lookback


def _tags(tags: Any) -> tuple[str, ...]:
    if not isinstance(tags, tuple | list) or not all(isinstance(t, str) and t for t in tags):
        raise ConfigError(
            f"tags must be a tuple of non-empty strings, got {tags!r}. "
            'Write for example tags=("momentum",).'
        )
    return tuple(tags)


def register_alpha(
    name: str | None = None,
    description: str = "",
    *,
    data: dict[str, Any] | None = None,
    lookback: int | None = None,
    tags: Sequence[str] = (),
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register ``alpha(df, **params) -> Series`` under ``name`` (default: the function name).
    ``data`` is the optional data recipe the alpha's ``df`` is built from (``host/recipe.py``).
    ``lookback`` is the number of past bars the author promises the alpha needs (``pbt check``
    measures it, Spec 06 section 4.3); ``tags`` are free labels."""
    recipe = recipe_mod.validate(data) if data is not None else None
    declared = _declared_lookback(lookback)
    labels = _tags(tags)

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        alpha_name = name or fn.__name__
        if not NAME_RE.match(alpha_name):
            raise ConfigError(
                f"alpha name '{alpha_name}' is invalid. Use lower-case letters, digits and "
                "underscores, starting with a letter."
            )
        spec = AlphaSpec(
            name=alpha_name,
            description=description or (inspect.getdoc(fn) or "").split("\n")[0],
            fn=fn,
            params=params_of(fn),
            module=getattr(fn, "__module__", None),
            data=recipe,
            lookback=declared,
            tags=labels,
        )
        collector = _COLLECT.get()
        if collector is not None:
            collector.append(spec)
        else:
            here = _code_file(fn)
            known = ALPHAS.get(alpha_name)
            if known is not None and (known.file or _code_file(known.fn)) != here:
                raise DuplicateAlphaError(
                    f"alpha '{alpha_name}' is registered in {known.file or _code_file(known.fn)} "
                    f"and again in {here}. Rename one of them."
                )
            ALPHAS[alpha_name] = spec
        return fn

    return decorator


def _code_file(fn: Callable[..., Any]) -> str:
    code = getattr(fn, "__code__", None)
    return str(code.co_filename) if code is not None else "<unknown>"


def get_alpha(name: str) -> AlphaSpec:
    """The registered alpha ``name``."""
    try:
        return ALPHAS[name]
    except KeyError:
        known = ", ".join(sorted(ALPHAS)) or "none"
        raise AlphaNotFoundError(
            f"alpha '{name}' is not registered. Registered alphas: {known}."
        ) from None


def list_alphas() -> list[AlphaSpec]:
    """Every registered alpha, sorted by name."""
    return [ALPHAS[n] for n in sorted(ALPHAS)]


@dataclass(frozen=True)
class ImportProblem:
    """One thing the import check refuses, where it is and the lint code it reports as."""

    line: int
    column: int
    end_line: int
    end_column: int
    code: str  # "banned-import" | "banned-call" | "private-access" | "module-access"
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
    """``owner.name`` read without running code, or a submodule of a package; None when
    absent."""
    try:
        return inspect.getattr_static(owner, name)
    except AttributeError:
        pass
    if isinstance(owner, types.ModuleType):
        return _resolve(f"{owner.__name__}.{name}")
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
    """The name of ``value`` when it is a module outside the allowed list, else None."""
    if isinstance(value, types.ModuleType):
        name = value.__name__
        if name.split(".")[0] not in ALLOWED_IMPORTS:
            return name
    return None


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
                self._member_problem(
                    node, _member(owner, alias.name), f"{node.module}.{alias.name}"
                )

    def _star(self, node: ast.ImportFrom, owner: Any) -> None:
        for name in _star_names(owner):
            if self._member_problem(node, _member(owner, name), f"{node.module}.{name}"):
                return

    def _member_problem(self, node: ast.AST, value: Any, path: str) -> bool:
        """Report ``value`` (reached as ``path``) when it is a module outside the list or a
        member that evaluates text; True when reported."""
        reached = _outside(value)
        if reached:
            self._reached(node, reached, path)
            return True
        if _evaluates(value):
            self.add(
                node, "banned-call",
                f"'{path}' is not allowed in an alpha: it evaluates text as code, as eval() does.",
            )  # fmt: skip
            return True
        return False

    def _reached(self, node: ast.AST, module: str, path: str) -> None:
        self.add(
            node, "module-access",
            f"'{path}' is the module '{module}', which is not allowed in an alpha: import only "
            "vector_trading, math, typing or __future__.",
        )  # fmt: skip

    def check_name(self, node: ast.Name, parents: dict[ast.AST, ast.AST]) -> None:
        name = node.id
        if not isinstance(node.ctx, ast.Load):
            return
        if name in BANNED_NAMES:
            self.add(node, "private-access", f"'{name}' is not allowed in an alpha.")
            return
        if name not in BANNED_CALLS and name not in MODULE_CALLS:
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
        if not (
            isinstance(attr, ast.Constant)
            and isinstance(attr.value, str)
            and not attr.value.startswith("_")
        ):
            self.add(
                node, "banned-call",
                f"{name}() in an alpha needs the attribute name as literal text that does not "
                "start with _.",
            )  # fmt: skip

    def attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            self.add(
                node, "private-access",
                f"attribute '{node.attr}' is not allowed in an alpha: names starting with _ are "
                "not part of the alpha API.",
            )  # fmt: skip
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
            if self._member_problem(node, _member(owner, node.attr), ast.unparse(node)):
                return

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
                self.attribute(node)
                self.module_value(node, parents)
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


def source_hash(source: str) -> str:
    """A short stable hash of alpha source, recorded with every run."""
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


@contextmanager
def _collecting() -> Iterator[list[AlphaSpec]]:
    found: list[AlphaSpec] = []
    token = _COLLECT.set(found)
    try:
        yield found
    finally:
        _COLLECT.reset(token)


#: Set once by the CLI when a person typed ``--unsafe-imports`` (``commands/common.py``); until
#: then ``unsafe_imports=True`` is refused, so alpha code cannot turn the check off itself.
_unsafe_granted = False


def _grant_unsafe_imports() -> None:
    global _unsafe_granted
    _unsafe_granted = True


def load_source(
    source: str, filename: str = "<editor>", *, unsafe_imports: bool = False
) -> list[AlphaSpec]:
    """Execute alpha ``source`` in a fresh module and return what it registers, **without**
    changing the global registry (used to run unsaved editor text and to validate a save).
    The import check runs first unless ``unsafe_imports`` (``--unsafe-imports``) is True, which
    this process accepts only after the CLI granted it (:func:`_grant_unsafe_imports`)."""
    if unsafe_imports and not _unsafe_granted:
        raise AlphaImportError(
            f"{filename}: the import check is turned off only by --unsafe-imports (or "
            "VT_UNSAFE_IMPORTS=1) on a command a person types on their own terminal."
        )
    if not unsafe_imports:
        check_imports(source, filename)
    module = types.ModuleType(f"_alpha_{source_hash(source)}")
    module.__file__ = filename
    code = compile(source, filename, "exec")
    sys.modules[module.__name__] = module
    try:
        with _collecting() as found:
            try:
                exec(code, module.__dict__)  # noqa: S102 - the user's own alpha code (Spec 26, D-56)
            except (AlphaError, ConfigError):
                raise
            except Exception as exc:
                raise AlphaImportError(
                    f"{filename}: importing the alpha failed with {type(exc).__name__}: {exc}. "
                    "Fix the error and save again."
                ) from exc
    finally:
        sys.modules.pop(module.__name__, None)
    names = [spec.name for spec in found]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise DuplicateAlphaError(
            f"alpha '{twice[0]}' is registered twice in {filename}. Rename one of them."
        )
    digest = source_hash(source)
    for spec in found:
        spec.file = filename if filename != "<editor>" else None
        spec.source_hash = digest
        spec._source = source
        spec._unsafe = unsafe_imports
    return found


_FRESH = threading.RLock()


def _custom() -> dict[str, Callable[..., Any]]:
    """``ta.CUSTOM``, the custom operator registry (the ``ta`` stub does not list it)."""
    return typing.cast(dict[str, Callable[..., Any]], vars(ta)["CUSTOM"])


def _own_operators(module: str | None) -> dict[str, Callable[..., Any]]:
    """The custom operators whose function was defined in the alpha module ``module``."""
    if module is None:
        return {}
    return {n: f for n, f in _custom().items() if getattr(f, "__module__", None) == module}


def _forget_operators(names: Sequence[str]) -> None:
    for name in names:
        _custom().pop(name, None)
        vars(ta).pop(name, None)
        if name in ta.__all__:
            ta.__all__.remove(name)


def _restore_operators(operators: dict[str, Callable[..., Any]]) -> None:
    for name, fn in operators.items():
        if name not in _custom():
            _custom()[name] = fn
            vars(ta)[name] = fn
            ta.__all__.append(name)


def fresh(spec: AlphaSpec) -> AlphaSpec:
    """``spec`` loaded again by :func:`load_source` from the source text it was loaded from
    (never from the file on disk), in a new module, with the import check as it was loaded
    (on, unless the spec was loaded with ``unsafe_imports``). No value an earlier run kept in
    the module, a function attribute, a closure or a custom operator defined in that module
    reaches a run of the returned spec. The custom operators defined in the module are
    registered again from the new module; the alpha registry is not changed. An alpha registered
    by an import, not loaded from source, is returned as it is."""
    source = spec._source
    if source is None:
        return spec
    filename = spec.file or "<editor>"
    with _FRESH:
        own = _own_operators(spec.module)
        _forget_operators(list(own))
        try:
            found = load_source(source, filename, unsafe_imports=spec._unsafe)
        except Exception:
            _restore_operators(own)
            raise
    for again in found:
        if again.name == spec.name:
            return again
    raise AlphaImportError(
        f"{filename}: loading the alpha again registered no alpha '{spec.name}'. An alpha must "
        "register the same alphas every time its file is loaded."
    )


def load_file(path: Path | str, *, unsafe_imports: bool = False) -> list[AlphaSpec]:
    """Load an alpha file and register its alphas, replacing that file's earlier registration.
    On any error the previous registration stays."""
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    found = load_source(source, filename=str(path), unsafe_imports=unsafe_imports)
    names = [s.name for s in found]
    for other, spec in ALPHAS.items():
        if other in names and spec.file != str(path):
            first = spec.file or _code_file(spec.fn)
            raise DuplicateAlphaError(
                f"alpha '{other}' is registered in {first} and again in {path}. Rename one of them."
            )
    for stale in [n for n, s in ALPHAS.items() if s.file == str(path)]:
        ALPHAS.pop(stale)
    for spec in found:
        ALPHAS[spec.name] = spec
    return found


def discover_alphas(directory: Path | str, *, unsafe_imports: bool = False) -> dict[str, str]:
    """Load every ``*.py`` file in ``directory``; returns ``{file name: error text}`` for the
    files that failed (the others are registered)."""
    errors: dict[str, str] = {}
    for path in sorted(Path(directory).glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            load_file(path, unsafe_imports=unsafe_imports)
        except Exception as exc:
            errors[path.name] = str(exc)
    return errors


def clear() -> None:
    """Forget every registered alpha (test fixtures)."""
    ALPHAS.clear()
