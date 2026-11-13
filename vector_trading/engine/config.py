"""Backtest execution configuration parameters."""

from dataclasses import dataclass

__all__ = ["BacktestConfig"]


@dataclass(frozen=True)
class BacktestConfig:
    """Configuration options for backtest simulation runs."""

    initial_cash: float = 100_000.0
    fill_at: str = "next_open"
    benchmark_symbol: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Convert configuration to a JSON-safe dictionary with stable key order."""
        raise NotImplementedError("BacktestConfig.to_dict is not yet implemented")

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "BacktestConfig":
        """Instantiate BacktestConfig from dictionary."""
        raise NotImplementedError("BacktestConfig.from_dict is not yet implemented")
