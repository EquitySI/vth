"""Backtest execution result container and serialization."""

from dataclasses import dataclass
from pathlib import Path

__all__ = ["BacktestResult"]


@dataclass(frozen=True)
class BacktestResult:
    """Immutable result of a completed backtest simulation."""

    equity_curve: object
    positions: object
    trades: list[object]
    metrics: dict[str, float | None]
    config: object

    def to_parquet(self, path: str | Path) -> None:
        """Serialize equity curve and positions to a Parquet file."""
        raise NotImplementedError("BacktestResult.to_parquet is not yet implemented")
