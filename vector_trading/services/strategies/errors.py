"""The three strategy errors (Spec 40 section 11.6), subclasses of ``ConfigError`` that the CLI
maps to ``STRATEGY_INVALID``, ``STRATEGY_NOT_FOUND`` and ``STRATEGY_GATE``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vector_trading._core import ConfigError
else:
    from vector_trading.errors import ConfigError


class StrategyError(ConfigError):
    """Base class: a message, and for a refused request every problem it has."""

    # The CLI passes a mapping through as it is, so each problem keeps its field (Spec 40 11.6).
    problems: list[dict[str, str]]  # type: ignore[assignment]

    def __init__(self, message: str, problems: Sequence[tuple[str, str]] = ()) -> None:
        super().__init__(message)
        self.problems = [{"field": field, "message": text} for field, text in problems]


class StrategyInvalid(StrategyError):
    """A request the fit refuses before computing."""


class StrategyNotFound(StrategyError):
    """An unknown strategy, version or fit run."""


class StrategyGate(StrategyError):
    """A confirm refused: a gate fails or the preview no longer holds."""


def invalid(problems: Sequence[tuple[str, str]]) -> StrategyInvalid:
    """The error of a request with these ``(field, message)`` problems."""
    return StrategyInvalid(" ".join(f"{f}: {m}" for f, m in problems), problems)
