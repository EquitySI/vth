"""Pre-trade risk management controls and circuit breakers."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskConfig:
    max_drawdown_limit: float = 0.20       # 20% max peak-to-trough drop triggers circuit breaker
    max_position_pct: float = 0.25         # Max 25% NAV in a single asset
    max_leverage: float = 1.0              # Max gross leverage
    stop_loss_pct: Optional[float] = None  # Position-level trailing stop loss


class RiskFilter:
    """Pre-trade risk filtering engine."""

    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()
        self.circuit_breaker_tripped = False
        self.peak_equity = 0.0

    def check_portfolio_risk(self, current_equity: float) -> bool:
        """Check if portfolio drawdown exceeds risk limits."""
        if current_equity > self.peak_equity:
            self.peak_equity = current_equity

        if self.peak_equity > 0:
            drawdown = (self.peak_equity - current_equity) / self.peak_equity
            if drawdown >= self.config.max_drawdown_limit:
                self.circuit_breaker_tripped = True
                return False

        return True
