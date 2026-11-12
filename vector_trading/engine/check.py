"""Prefix causality test and lookback measurement verification."""

from dataclasses import dataclass

__all__ = ["CheckReport", "check_alpha"]


@dataclass(frozen=True)
class CheckReport:
    """Report detailing prefix test causality verification and effective lookback."""

    passed: bool
    effective_lookback: int
    details: dict[str, object]


def check_alpha(data: object, alpha: object, **kwargs: object) -> CheckReport:
    """Perform causality checks (prefix test and lookback measurement) on an alpha."""
    raise NotImplementedError("check_alpha is not yet implemented")
