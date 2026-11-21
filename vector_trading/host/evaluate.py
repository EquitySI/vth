"""Running an alpha: parameter checks, the alpha-evaluation guard and output validation."""

from __future__ import annotations

from typing import Any

from vector_trading import _core
from vector_trading.errors import AlphaOutputError, ConfigError
from vector_trading.host.registry import AlphaSpec


def resolve_params(spec: AlphaSpec, given: dict[str, Any] | None) -> dict[str, Any]:
    """The alpha's defaults updated with ``given``; unknown names and wrong types are rejected
    with the list of valid names."""
    given = dict(given or {})
    known = {p.name: p for p in spec.params}
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise ConfigError(
            f"alpha '{spec.name}' has no parameter {', '.join(repr(u) for u in unknown)}. "
            f"Its parameters are: {', '.join(known) or 'none'}."
        )
    out = spec.defaults
    for name, value in given.items():
        p = known[name]
        if p.type == "int" and not isinstance(value, bool) and isinstance(value, (int, float)):
            if float(value) != int(value):
                raise ConfigError(f"parameter '{name}' must be a whole number, got {value}.")
            value = int(value)
        elif p.type == "float" and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = float(value)
        elif p.type == "bool" and not isinstance(value, bool):
            raise ConfigError(f"parameter '{name}' must be true or false, got {value!r}.")
        elif p.type == "str" and not isinstance(value, str):
            raise ConfigError(f"parameter '{name}' must be text, got {value!r}.")
        elif p.type == "choice" and value not in (p.choices or ()):
            raise ConfigError(f"parameter '{name}' must be one of {list(p.choices or ())}.")
        elif p.type in ("int", "float") and not isinstance(value, (int, float)):
            raise ConfigError(f"parameter '{name}' must be a number, got {value!r}.")
        out[name] = value
    return out


def evaluate(spec: AlphaSpec, df: Any, params: dict[str, Any] | None = None) -> Any:
    """Run the alpha on ``df`` and return one weight per row as a ``Series``."""
    resolved = resolve_params(spec, params)
    with _core._alpha_eval():
        result = spec.fn(df, **resolved)
    if not isinstance(result, _core.Series):
        raise AlphaOutputError(
            f"alpha '{spec.name}' returned {type(result).__name__}, not a Series. Return a "
            "Series built from df, for example: "
            "return (df['close'] > ta.ts_sma(df['close'], 20)) * 1.0."
        )
    if result.dtype == "Boolean":
        result = result * 1.0
    if result.dtype not in ("Float64", "Int64"):
        raise AlphaOutputError(
            f"alpha '{spec.name}' returned a {result.dtype} Series. Return numbers (weights); "
            "multiply a boolean condition by 1.0."
        )
    return result
