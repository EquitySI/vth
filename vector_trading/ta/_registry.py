"""Operator metadata and registration decorators for technical analysis."""

from collections.abc import Callable
from dataclasses import dataclass

__all__ = ["OperatorMeta", "get_ta_operator", "list_ta_operators", "register_ta", "ta_op"]


@dataclass(frozen=True)
class OperatorMeta:
    """Metadata describing a technical analysis operator."""

    name: str
    tier: int
    description: str
    formula: str | None = None
    memory_class: str | None = None


def ta_op(
    name: str | None = None,
    tier: int = 1,
    description: str = "",
) -> Callable[[Callable[..., object]], Callable[..., object]]:
    """Decorator to mark a built-in technical analysis operator."""
    raise NotImplementedError("ta_op is not yet implemented")


def register_ta(
    name: str | None = None,
    description: str = "",
) -> Callable[[Callable[..., object]], Callable[..., object]]:
    """Decorator to register a custom technical analysis operator."""
    raise NotImplementedError("register_ta is not yet implemented")


def get_ta_operator(name: str) -> OperatorMeta:
    """Retrieve metadata for a registered technical analysis operator."""
    raise NotImplementedError("get_ta_operator is not yet implemented")


def list_ta_operators() -> list[OperatorMeta]:
    """List metadata for all registered technical analysis operators."""
    raise NotImplementedError("list_ta_operators is not yet implemented")
