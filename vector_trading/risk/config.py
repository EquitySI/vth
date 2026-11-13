"""Risk management parameters and configuration dataclass."""

from dataclasses import dataclass

__all__ = ["RiskConfig"]


@dataclass(frozen=True)
class RiskConfig:
    """Risk configuration specifying position limits, stops, and drawdowns."""

    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    trailing_stop_pct: float | None = None
    max_portfolio_dd_pct: float | None = None
    max_asset_weight: float | None = None
    max_sector_weight: float | None = None
    gross_leverage_limit: float = 1.0

    def to_dict(self) -> dict[str, object]:
        """Convert configuration to a JSON-safe dictionary with stable key order."""
        raise NotImplementedError("RiskConfig.to_dict is not yet implemented")

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "RiskConfig":
        """Instantiate RiskConfig from dictionary."""
        raise NotImplementedError("RiskConfig.from_dict is not yet implemented")
