"""Alpha strategy registration and parameter reflection engine."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AlphaMetadata:
    name: str
    description: str
    fn: Callable
    default_params: dict[str, Any] = field(default_factory=dict)
    param_types: dict[str, Any] = field(default_factory=dict)


ALPHAS: dict[str, AlphaMetadata] = {}


def register_alpha(name: str, description: str = ""):
    """Decorator to register an alpha strategy.

    Inspects parameter names, types, and defaults directly from the function signature (DRY).
    """

    def decorator(fn: Callable) -> Callable:
        sig = inspect.signature(fn)
        default_params: dict[str, Any] = {}
        param_types: dict[str, Any] = {}

        for param_name, param in sig.parameters.items():
            if param_name == "df":
                continue
            if param.default is not inspect.Parameter.empty:
                default_params[param_name] = param.default
            if param.annotation is not inspect.Parameter.empty:
                param_types[param_name] = param.annotation
            else:
                param_types[param_name] = Any

        meta = AlphaMetadata(
            name=name,
            description=description,
            fn=fn,
            default_params=default_params,
            param_types=param_types,
        )
        ALPHAS[name] = meta
        return fn

    return decorator


def get_alpha(name: str) -> AlphaMetadata:
    """Retrieve registered alpha metadata by name."""
    if name not in ALPHAS:
        raise KeyError(f"Alpha '{name}' not found. Registered alphas: {list(ALPHAS.keys())}")
    return ALPHAS[name]


def list_alphas() -> list[dict[str, Any]]:
    """List all registered alphas with their metadata."""
    return [
        {
            "name": meta.name,
            "description": meta.description,
            "default_params": meta.default_params,
            "param_types": {k: getattr(v, "__name__", str(v)) for k, v in meta.param_types.items()},
        }
        for meta in ALPHAS.values()
    ]
