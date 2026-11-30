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

import builtins
import contextvars
import hashlib
import inspect
import io
import itertools
import math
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
from vector_trading.fence import alpha_on_stack
from vector_trading.host import recipe as recipe_mod
from vector_trading.host.import_check import _ALPHA_MODULE
from vector_trading.host.import_check import check_imports as check_imports

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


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
            _alpha_code_ran()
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


#: Counts runs of alpha code: :func:`load_source` before it executes a source (except the loads
#: of :func:`rediscover`), and every call of an alpha function through ``evaluate`` or
#: :meth:`AlphaSpec.bind`. ``next`` on it is atomic, so a thread reads and counts in one step.
_RAN = itertools.count()
#: True while :func:`rediscover` loads a file: that load is not counted (the alpha code it calls
#: is).
_LISTING_LOAD: contextvars.ContextVar[bool] = contextvars.ContextVar("listing_load", default=False)


def _alpha_code_ran() -> int:
    """Count a run of alpha code; returns the new count."""
    return next(_RAN)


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
    ``lookback`` is the number of past bars the author promises the alpha needs (``vth check``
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


def _alpha_on_stack() -> bool:
    """True when a frame of alpha code (a module :func:`load_source` made) is on the stack."""
    return alpha_on_stack()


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
    if unsafe_imports and _alpha_on_stack():
        raise AlphaImportError(
            f"{filename}: alpha code cannot load source with the import check off."
        )
    if not unsafe_imports:
        check_imports(source, filename)
    module = types.ModuleType(f"{_ALPHA_MODULE}{source_hash(source)}")
    module.__file__ = filename
    code = compile(source, filename, "exec")
    sys.modules[module.__name__] = module
    digest = source_hash(source)
    before = dict(_custom())
    if _STALE and not before:  # a fixture cleared both registries: a fresh start
        _forget_loads()
    LOADED[digest] = (filename, source, unsafe_imports)  # before it runs: a failed load ran too
    if not _LISTING_LOAD.get():
        _alpha_code_ran()
    listing = _LISTING_LOAD.set(False)  # alpha code this load calls counts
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
        _LISTING_LOAD.reset(listing)
        sys.modules.pop(module.__name__, None)
        _record_operators(before, module.__dict__, digest)
    names = [spec.name for spec in found]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise DuplicateAlphaError(
            f"alpha '{twice[0]}' is registered twice in {filename}. Rename one of them."
        )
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


#: Every source text this process loaded, by digest: ``(file name, text, unsafe_imports)``. Kept
#: in memory only, so the reuse identity can check what each load could reach (Spec 12 5.2).
LOADED: dict[str, tuple[str, str, bool]] = {}
#: Each custom operator object a checked load created: ``id -> (object, digest of that source)``.
_MADE: dict[int, tuple[Callable[..., Any], str]] = {}
#: The digests each custom operator name was created from in this process.
_NAMES: dict[str, set[str]] = {}
#: Set by ``clear`` while an operator is still registered: the records go at the next fresh load.
_STALE: list[bool] = []


def _forget_loads() -> None:
    LOADED.clear()
    _MADE.clear()
    _NAMES.clear()
    _STALE.clear()


def _record_operators(before: dict[str, Any], scope: dict[str, Any], digest: str) -> None:
    """Record the operators a load registered: only a plain function whose globals are the
    module that ran this source counts as made by it; anything else stays unrecorded, so its
    source cannot be identified. Reads no attribute a user class can intercept."""
    for name, fn in _custom().items():
        if before.get(name) is fn or id(fn) in _MADE:
            continue
        if type(fn) is types.FunctionType and fn.__globals__ is scope:
            _MADE[id(fn)] = (fn, digest)
            _NAMES.setdefault(name, set()).add(digest)


def operator_sources() -> tuple[list[tuple[str, str | None, set[str]]], dict[str, Any]]:
    """``(operators, loaded)``: every custom operator name of this process (with an operator
    name on ``ta`` that is no registered operator) as ``(name, digest or None, the digests that
    name was created from)``, sorted by name, and :data:`LOADED`. ``None`` is an operator no
    checked load created. Under the lock of :func:`fresh`, so a reload is never seen halfway."""
    with _FRESH:
        custom = _custom()
        builtin = vars(ta)["_SPECS"]
        stray = {
            n: f for n, f in vars(ta).items()
            if n.startswith(("ts_", "cs_", "tf_", "cdl_")) and n not in builtin
            and custom.get(n) is not f
        }  # fmt: skip
        rows: list[tuple[str, str | None, set[str]]] = []
        for name in sorted({*custom, *stray}):
            fn = stray.get(name, custom.get(name))
            made = _MADE.get(id(fn))
            known = made[1] if made is not None and made[0] is fn and name not in stray else None
            rows.append((name, known, set(_NAMES.get(name, ()))))
        return rows, dict(LOADED)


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
    return _register(path, path.read_text(encoding="utf-8"), unsafe_imports)


def _register(path: Path, source: str, unsafe_imports: bool) -> list[AlphaSpec]:
    """The body of :func:`load_file` once the file is read."""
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


@dataclass
class _Listing:
    """One directory's last full discovery by :func:`rediscover`."""

    files: tuple[tuple[str, bytes], ...]  # (file name, exact bytes), sorted by name
    inputs: tuple[Any, ...]  # :func:`_load_inputs` after the run
    count: int  # the count of :data:`_RAN` after the run, or after the last reuse
    result: tuple[Any, ...]  # :func:`_listing_result` of the run
    errors: dict[str, str]
    settled: bool  # the run before gave the same result from the same inputs


_LISTINGS: dict[str, _Listing] = {}
_LISTING_LOCK = threading.Lock()


def _alpha_files(directory: Path) -> list[Path]:
    """The files :func:`discover_alphas` loads, in its order."""
    return [p for p in sorted(directory.glob("*.py")) if not p.name.startswith("_")]


def _read_all(paths: list[Path]) -> tuple[tuple[str, bytes], ...] | None:
    """``(name, bytes)`` of each file; None when one cannot be read."""
    try:
        return tuple((p.name, p.read_bytes()) for p in paths)
    except OSError:
        return None


def _identities(namespace: dict[str, Any]) -> tuple[tuple[str, int], ...]:
    return tuple((name, id(value)) for name, value in namespace.items())


def _load_inputs() -> tuple[Any, ...]:
    """Everything besides the file bytes that a checked load reads or a listing shows, by
    identity: the import check (its function here, its rules and the alpha surface), the module
    objects it resolves names against and the builtins alpha code runs with, ``ta`` with its
    custom operators and ``__all__``, the registered alphas and the load records. A value
    rebound anywhere in them changes this tuple. When the check comes to read another value
    (run-time configuration, say), that value belongs here."""
    from vector_trading.host import import_check, surface

    package = sys.modules["vector_trading"]
    return (
        id(check_imports),
        _identities(vars(import_check)),
        _identities(vars(surface)),
        _identities(vars(package)),
        _identities(vars(ta)),
        _identities(_custom()),
        tuple(ta.__all__),
        _identities(vars(math)),
        _identities(vars(typing)),
        _identities(vars(builtins)),
        _identities(ALPHAS),
        tuple(LOADED),
        bool(_STALE),
    )


def _listing_result(errors: dict[str, str]) -> tuple[Any, ...]:
    """What a listing shows after a discovery, by value: the errors, the registered alphas and
    ``ta.__all__``."""
    alphas = tuple((name, spec.file, repr(spec.to_dict())) for name, spec in ALPHAS.items())
    return (tuple(errors.items()), alphas, tuple(ta.__all__))


def _decoded(data: bytes) -> str:
    """``data`` as :meth:`Path.read_text` decodes a file holding it (universal newlines)."""
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()


def rediscover(directory: Path | str) -> dict[str, str]:
    """:func:`discover_alphas` with the import check on, for the alpha listing; the same
    result, but a settled listing is reused instead of loading the files again.

    A full discovery is kept when no other alpha code ran while it did (:data:`_RAN`) and no
    custom operator is registered: an operator outlives its load and later loads may call it
    and see what earlier ones left in it. It settles when the discovery before it read the same
    bytes, nothing changed in between (:func:`_load_inputs`, :data:`_RAN`) and both gave the same
    :func:`_listing_result`. A settled listing is reused while the files hold the same bytes,
    :func:`_load_inputs` is unchanged and no alpha code ran. Every byte that is reused was
    checked with the same rules, check and module objects, so checking it again could only give
    the same answer. Called from alpha code, it is :func:`discover_alphas` and keeps nothing."""
    if _alpha_on_stack():
        return discover_alphas(directory)
    folder = Path(directory)
    key = str(folder.resolve())
    with _LISTING_LOCK:
        paths = _alpha_files(folder)
        files = _read_all(paths)
        last = _LISTINGS.pop(key, None)
        start = _alpha_code_ran()
        inputs = _load_inputs()
        same = (
            last is not None
            and files is not None
            and last.files == files
            and last.count + 1 == start
            and last.inputs == inputs
        )
        if same and last is not None and last.settled:
            last.count = start
            _LISTINGS[key] = last
            return dict(last.errors)
        errors: dict[str, str] = {}
        token = _LISTING_LOAD.set(True)
        try:
            if files is None:
                errors = discover_alphas(folder)
            else:
                for path, (_, data) in zip(paths, files, strict=True):
                    try:
                        _register(path, _decoded(data), False)
                    except Exception as exc:
                        errors[path.name] = str(exc)
        finally:
            _LISTING_LOAD.reset(token)
        end = _alpha_code_ran()
        if files is None or end != start + 1 or _custom():
            return errors
        result = _listing_result(errors)
        settled = same and last is not None and last.result == result
        _LISTINGS[key] = _Listing(files, _load_inputs(), end, result, dict(errors), settled)
        return errors


def clear() -> None:
    """Forget every registered alpha (test fixtures). The loads recorded stay while a custom
    operator they made is registered, and go at the next load that starts with none."""
    ALPHAS.clear()
    _LISTINGS.clear()
    if _custom():
        _STALE[:] = [True]
    else:
        _forget_loads()
