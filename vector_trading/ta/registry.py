"""Operator Registry, Metadata Decorators, and Vector Execution Helpers."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from vector_trading.core.series import Series


class ConfigError(Exception):
    """Raised when an operator registration or configuration is invalid."""

    pass


@dataclass
class OperatorMetadata:
    """Metadata describing a built-in technical analysis operator."""

    name: str
    fn: Callable[..., Any]
    kind: str  # "ts", "cs", "tf", "cdl", "util"
    memory: str  # "finite", "decaying", "cumulative"
    tier: int = 1
    outputs: tuple[str, ...] = ("out",)
    forward: bool = False
    doc: str | None = None
    params: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "memory": self.memory,
            "tier": self.tier,
            "outputs": list(self.outputs),
            "forward": self.forward,
            "params": self.params,
            "doc": self.doc or "",
        }


OPERATORS: dict[str, OperatorMetadata] = {}
CUSTOM_TA: dict[str, Callable[..., Any]] = {}


def ta_op(
    kind: str,
    memory: str,
    tier: int = 1,
    outputs: tuple[str, ...] = ("out",),
    forward: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator registering an operator with its catalog metadata."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        name = fn.__name__
        sig = inspect.signature(fn)
        params = [p.name for p in sig.parameters.values()]
        meta = OperatorMetadata(
            name=name,
            fn=fn,
            kind=kind,
            memory=memory,
            tier=tier,
            outputs=outputs,
            forward=forward,
            doc=fn.__doc__,
            params=params,
        )
        OPERATORS[name] = meta
        return fn

    return decorator


def register_ta(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator to register a custom technical indicator function."""
    valid_prefixes = ("ts_", "cs_", "tf_", "cdl_")
    if not any(name.startswith(p) for p in valid_prefixes):
        raise ConfigError(
            f"Custom TA indicator name '{name}' must start with one of {valid_prefixes}"
        )
    if name in OPERATORS:
        raise ConfigError(f"Cannot overwrite built-in operator '{name}'")
    if name in CUSTOM_TA:
        raise ConfigError(f"Duplicate custom TA operator registration: '{name}'")

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        CUSTOM_TA[name] = fn
        return fn

    return decorator


def list_operators(tier: int | None = None) -> list[dict[str, Any]]:
    """Return catalog metadata for all registered operators, optionally filtered by tier."""
    ops = list(OPERATORS.values())
    if tier is not None:
        ops = [o for o in ops if o.tier == tier]
    return [o.to_dict() for o in ops]


def _ensure_series(
    data: Series | pl.Series | Sequence[Any] | float | int,
    name: str | None = None,
    parent: Any | None = None,
) -> Series:
    """Ensure data is wrapped in a Series."""
    if isinstance(data, Series):
        return data
    return Series(data, name=name, parent=parent)


def _to_raw_list(data: Any) -> list[Any]:
    """Convert Series or sequence into a Python list of floats/values."""
    if isinstance(data, (Series, pl.Series)):
        return data.to_list()
    elif isinstance(data, (list, tuple)):
        return list(data)
    else:
        return [data]


def _apply_ts_kernel(
    kernel: Callable[..., Any],
    *series_args: Any,
    output_names: Sequence[str] = ("out",),
    **kwargs: Any,
) -> Series | tuple[Series, ...]:
    """Execute a 1D time-series kernel function per symbol over a Series or panel.

    If the series belongs to a multi-symbol panel DataFrame, the kernel is executed
    per symbol (sorted by datetime), and the outputs are reconstructed to match 1:1
    with the parent panel rows.
    """
    first_series: Series | None = None
    for arg in series_args:
        if isinstance(arg, Series):
            first_series = arg
            break

    if first_series is None:
        raise TypeError("At least one input argument must be a Series")

    parent = first_series.parent
    has_panel = (
        parent is not None and "symbol" in parent.columns and parent._df["symbol"].n_unique() > 1
    )

    if not has_panel:
        # Single symbol or standalone Series
        raw_args = [_to_raw_list(a) if isinstance(a, Series) else a for a in series_args]
        res = kernel(*raw_args, **kwargs)
        if isinstance(res, tuple):
            return tuple(
                Series(
                    r,
                    name=output_names[i] if i < len(output_names) else f"out_{i}",
                    parent=parent,
                )
                for i, r in enumerate(res)
            )
        return Series(res, name=output_names[0], parent=parent)

    # Multi-symbol panel: group by symbol
    df = parent._df
    n_rows = df.height
    symbols = df["symbol"].to_list()

    # Map each symbol to its row indices
    sym_map: dict[str, list[int]] = {}
    for idx, sym in enumerate(symbols):
        sym_map.setdefault(sym, []).append(idx)

    # Prepare raw arrays for each Series argument
    full_args_raw = [_to_raw_list(a) if isinstance(a, Series) else a for a in series_args]

    # Pre-allocate output arrays
    num_outputs = len(output_names)
    out_arrays: list[list[Any]] = [[None] * n_rows for _ in range(num_outputs)]
    single_output = False

    for _sym, indices in sym_map.items():
        # Slice inputs for this symbol
        sliced_args = []
        for a in full_args_raw:
            if isinstance(a, list):
                sliced_args.append([a[i] for i in indices])
            else:
                sliced_args.append(a)

        res = kernel(*sliced_args, **kwargs)

        if isinstance(res, tuple):
            for out_idx, sub_res in enumerate(res):
                for row_pos, val in zip(indices, sub_res, strict=False):
                    out_arrays[out_idx][row_pos] = val
        else:
            single_output = True
            for row_pos, val in zip(indices, res, strict=False):
                out_arrays[0][row_pos] = val

    if single_output or (num_outputs == 1 and not isinstance(res, tuple)):
        return Series(out_arrays[0], name=output_names[0], parent=parent)

    return tuple(
        Series(out_arrays[i], name=output_names[i], parent=parent) for i in range(num_outputs)
    )
