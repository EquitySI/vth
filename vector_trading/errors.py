"""Exception hierarchy and error types for VectorTrading."""

__all__ = [
    "AlphaError",
    "AlphaImportError",
    "AlphaNotFoundError",
    "AlphaOutputError",
    "BannedMethodError",
    "CancelledError",
    "ConfigError",
    "DataError",
    "DuplicateAlphaError",
    "LookaheadBiasError",
    "PaperError",
    "ProfileValidationError",
    "StoreError",
    "VectorTradingError",
]


class VectorTradingError(Exception):
    """Base exception for all VectorTrading errors."""


class ConfigError(VectorTradingError):
    """Bad flag, bad configuration file, or incompatible options."""


class ProfileValidationError(ConfigError):
    """Market profile validation failed with specific field errors."""

    def __init__(self, message: str, problems: list[str] | None = None) -> None:
        super().__init__(message)
        self.problems: list[str] = problems if problems is not None else []


class DataError(VectorTradingError):
    """Missing data file, schema violation, or empty panel."""


class AlphaError(VectorTradingError):
    """Base error for alpha strategy issues."""


class AlphaNotFoundError(AlphaError):
    """Requested alpha is not registered or found."""


class DuplicateAlphaError(AlphaError):
    """Alpha with this name is already registered."""


class AlphaImportError(AlphaError):
    """Strategy file failed AST-based import check or syntax error."""


class AlphaOutputError(AlphaError):
    """Alpha returned invalid shape, unaligned Series, or infinite values."""


class BannedMethodError(AlphaError):
    """Blocked DataFrame or Series method was called during alpha evaluation."""


class LookaheadBiasError(VectorTradingError):
    """Phase guard tripped or prefix causality check failed."""


class StoreError(VectorTradingError):
    """Database read/write error or unknown run ID."""


class CancelledError(VectorTradingError):
    """Operation was cancelled by user signal or cancel token."""


class PaperError(VectorTradingError):
    """Paper trading, live feed, or broker execution error."""
