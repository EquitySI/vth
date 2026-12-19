"""Running an alpha: parameter checks, the alpha-evaluation guard and output validation."""

from __future__ import annotations

import contextlib
import sys
import threading
import traceback
from collections.abc import Iterator
from typing import Any, TextIO, cast

from vector_trading import _core
from vector_trading.errors import (
    AlphaError,
    AlphaOutputError,
    ConfigError,
    InternalError,
    VectorTradingError,
)
from vector_trading.host.registry import AlphaSpec, _alpha_code_ran


def resolve_params(spec: AlphaSpec, given: dict[str, Any] | None) -> dict[str, Any]:
    """The alpha's defaults updated with ``given``; unknown names and wrong types are rejected
    with the list of valid names."""
    given = dict(given or {})
    known = {p.name: p for p in spec.params}
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise AlphaError(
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
    """Run the alpha on ``df`` and return one weight per row as a ``Series``.

    An exception raised by alpha code becomes ``AlphaError`` with the traceback in
    ``details["traceback"]``; library errors pass through unchanged (Spec 25 section 7).
    """
    resolved = resolve_params(spec, params)
    with _prints_to_stderr(), _core._alpha_eval():
        try:
            _alpha_code_ran()
            result = spec.fn(df, **resolved)
        except (VectorTradingError, InternalError):
            raise
        except Exception as exc:
            raise _alpha_raised(spec.name, exc) from exc
    if not isinstance(result, _core.Series):
        raise AlphaOutputError(
            f"alpha '{spec.name}' returned {type(result).__name__}, not a Series. Return a "
            "Series built from df, for example: "
            "return (df['close'] > ta.ts_sma(df['close'], 20)) * 1.0."
        )
    _check_rows(spec.name, df, result)
    if result.dtype == "Boolean":
        result = result * 1.0
    if result.dtype not in ("Float64", "Int64"):
        raise AlphaOutputError(
            f"alpha '{spec.name}' returned a {result.dtype} Series. Return numbers (weights); "
            "multiply a boolean condition by 1.0."
        )
    return result


class _AlphaStdout:
    """``sys.stdout`` while an alpha runs: a thread that is evaluating an alpha writes to
    ``sys.stderr``, every other thread to the stdout this replaced. ``--json`` and ``--ndjson``
    stay one stream even when sweep threads evaluate while the main thread writes events."""

    def __init__(self, base: Any) -> None:
        self.base = base

    def _target(self) -> Any:
        return sys.stderr if getattr(_EVALUATING, "depth", 0) else self.base

    def write(self, text: str) -> int:
        written: int = self._target().write(text)
        return written

    def flush(self) -> None:
        self._target().flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target(), name)


_EVALUATING = threading.local()
_SWAP_LOCK = threading.Lock()
_swap: dict[str, Any] = {"users": 0, "proxy": None}


@contextlib.contextmanager
def _prints_to_stderr() -> Iterator[None]:
    """What the alpha prints goes to stderr; stdout carries only the command's result."""
    with _SWAP_LOCK:
        if _swap["users"] == 0 and sys.stdout is not None and sys.stderr is not None:
            _swap["proxy"] = _AlphaStdout(sys.stdout)
            sys.stdout = cast(TextIO, _swap["proxy"])
        _swap["users"] += 1
    _EVALUATING.depth = getattr(_EVALUATING, "depth", 0) + 1
    try:
        yield
    finally:
        _EVALUATING.depth -= 1
        with _SWAP_LOCK:
            _swap["users"] -= 1
            proxy: _AlphaStdout | None = _swap["proxy"]
            if _swap["users"] == 0 and proxy is not None:
                base = proxy.base
                if sys.stdout is proxy:
                    sys.stdout = base
                _swap["proxy"] = None


def _alpha_raised(name: str, exc: Exception) -> AlphaError:
    error = AlphaError(f"alpha '{name}' raised {type(exc).__name__}: {exc}")
    error.details = {"traceback": "".join(traceback.format_exception(exc))}
    return error


def _check_rows(name: str, df: Any, result: Any) -> None:
    """The result has the rows of ``df``: same length and the same parent (Spec 03 section 3)."""
    if len(result) != len(df):
        raise AlphaOutputError(
            f"alpha '{name}' returned {len(result)} rows, but df has {len(df)}. Return a Series "
            "built from df, with the same rows in the same order."
        )
    probe = df[df.columns[0]].isna()
    try:
        result.isna() | probe
    except AlphaError as exc:
        raise AlphaOutputError(
            f"alpha '{name}' returned a Series of another DataFrame. Return a Series built from "
            "the df passed to the alpha."
        ) from exc
