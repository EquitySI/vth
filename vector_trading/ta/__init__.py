"""Technical analysis operators (Spec 05): ``ta.ts_ema(df["close"], span=20)``.

Every built-in operator is **Rust on Polars**; this module only gives each one a Python
signature, defaults and docstring, built at import time from the Rust registry
(``_core.ta.operator_specs``). The list of names (``__all__``) is therefore never hand-written.
Custom operators are added with :func:`register_ta` and compose ``Series`` methods and other
operators (Spec 05 section 8).
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from vector_trading import _core, module_proof
from vector_trading.errors import ConfigError

Series = _core.Series

_PREFIXES = ("ts_", "cs_", "tf_", "cdl_")
_SPECS: dict[str, dict[str, Any]] = {s["name"]: s for s in _core.ta.list_operators()}
CUSTOM: dict[str, Callable[..., Any]] = {}
__all__: list[str] = []


def _signature(spec: dict[str, Any]) -> inspect.Signature:
    """Inputs, then parameters in registry order. A required parameter is positional while no
    optional one precedes it (``ta.ref(x, "SYM")``, ``ta.cs_top_n(x, 5)``); after an optional
    one it is keyword-only, so ``ta.ts_realized_vol(x, 20, periods_per_year=365)`` keeps its
    meaning."""
    positional: list[inspect.Parameter] = [
        inspect.Parameter(name, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation="Series")
        for name in spec["inputs"]
    ]
    keyword_only: list[inspect.Parameter] = []
    for p in spec["params"]:
        leading = all(q.default is inspect.Parameter.empty for q in positional)
        if p["required"] and leading:
            positional.append(
                inspect.Parameter(
                    p["name"], inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=p["type"]
                )
            )
        elif p["required"]:
            keyword_only.append(
                inspect.Parameter(p["name"], inspect.Parameter.KEYWORD_ONLY, annotation=p["type"])
            )
        else:
            positional.append(
                inspect.Parameter(
                    p["name"],
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=p["default"],
                    annotation=p["type"],
                )
            )
    return inspect.Signature(positional + keyword_only, return_annotation="Series")


def _broadcast(cond: Any, value: Any) -> Any:
    """A scalar as a Series aligned with ``cond`` (``if_else`` accepts scalars)."""
    if isinstance(value, Series):
        return value
    return (cond * 0.0) + float(value)


def _build(spec: dict[str, Any]) -> Callable[..., Any]:
    name = spec["name"]
    signature = _signature(spec)
    input_names: list[str] = list(spec["inputs"])
    outputs = spec["outputs"]

    def operator(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind(*args, **kwargs)
        arguments = dict(bound.arguments)
        if name == "if_else":
            arguments["a"] = _broadcast(arguments["cond"], arguments["a"])
            arguments["b"] = _broadcast(arguments["cond"], arguments["b"])
        if name == "session_start" and hasattr(arguments["df_or_dt"], "columns"):
            arguments["df_or_dt"] = arguments["df_or_dt"]["close"]
        inputs = [arguments.pop(i) for i in input_names]
        result = _core.ta.call(name, inputs, arguments)
        return result[0] if len(outputs) == 1 else tuple(result)

    operator.__name__ = operator.__qualname__ = name
    operator.__module__ = __name__
    operator.__signature__ = signature  # type: ignore[attr-defined]
    returns = ", ".join(outputs)
    doc = spec.get("doc") or spec.get("summary") or name
    operator.__doc__ = (
        f"{doc}\n\nKind: {spec['kind']}, memory: {spec['memory']}, tier: {spec['tier']}.\n"
        f"Returns: {returns}."
    )
    return operator


for _name in sorted(_SPECS):
    if "inputs" in _SPECS[_name]:
        globals()[_name] = _build(_SPECS[_name])
        __all__.append(_name)


def list_operators(tier: int | None = None) -> list[dict[str, Any]]:
    """Metadata of every operator (built-in and custom): name, kind, memory, tier, outputs,
    inputs, parameters, documentation."""
    rows = [dict(s) for s in _SPECS.values() if tier in (None, s["tier"])]
    if tier in (None, 0):
        for name, fn in sorted(CUSTOM.items()):
            parameters = [
                {"name": p.name, "type": "Any", "required": p.default is p.empty, "default": None}
                for p in inspect.signature(fn).parameters.values()
            ]
            rows.append(
                {
                    "name": name,
                    "kind": name.split("_", 1)[0],
                    "memory": "finite",
                    "tier": 0,
                    "outputs": [name],
                    "forward": False,
                    "inputs": [],
                    "params": parameters,
                    "summary": (inspect.getdoc(fn) or "").split("\n")[0],
                    "doc": inspect.getdoc(fn) or "",
                    "custom": True,
                }
            )
    return rows


def register_ta(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a custom operator written with ``Series`` methods and other operators."""
    if not name.startswith(_PREFIXES):
        raise ConfigError(
            f"custom operator name '{name}' must start with one of {_PREFIXES}. "
            "Rename it, for example 'ts_" + name.split("_")[-1] + "'."
        )
    if name in _SPECS or name in CUSTOM:
        raise ConfigError(
            f"operator '{name}' already exists. Built-in operators cannot be replaced; "
            "pick another name."
        )

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        CUSTOM[name] = fn
        globals()[name] = fn
        __all__.append(name)
        module_proof.record(fn)
        return fn

    return decorator


def clear_custom() -> None:
    """Remove every custom operator (test fixtures call this between tests)."""
    for name in list(CUSTOM):
        CUSTOM.pop(name)
        globals().pop(name, None)
        if name in __all__:
            __all__.remove(name)
