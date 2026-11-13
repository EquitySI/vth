"""Performance and risk metrics computation for equity curves and trades."""

__all__ = ["compute_metrics"]


def compute_metrics(
    equity_curve: object,
    trades: list[object] | None = None,
) -> dict[str, float | None]:
    """Compute standard financial metrics (Sharpe, drawdown, CAGR, win rate)."""
    raise NotImplementedError("compute_metrics is not yet implemented")
