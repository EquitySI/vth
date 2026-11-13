"""Multi-variant strategy comparison: raw vs risk-managed vs benchmark."""

from dataclasses import dataclass

__all__ = ["ComparisonResult", "compare"]


@dataclass(frozen=True)
class ComparisonResult:
    """Comparison results across raw alpha, risk-managed, and benchmark variants."""

    raw: object
    managed: object
    benchmark: object | None


def compare(data: object, alpha: object, **kwargs: object) -> ComparisonResult:
    """Run raw, risk-managed, and benchmark backtest variants for comparison."""
    raise NotImplementedError("compare is not yet implemented")
