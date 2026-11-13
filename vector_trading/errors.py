"""The error classes of Spec 03 section 9, created in Rust and re-exported here."""

from vector_trading._core import errors as _errors

AlphaError = _errors.AlphaError
AlphaImportError = _errors.AlphaImportError
AlphaNotFoundError = _errors.AlphaNotFoundError
AlphaOutputError = _errors.AlphaOutputError
BannedMethodError = _errors.BannedMethodError
CancelledError = _errors.CancelledError
ConfigError = _errors.ConfigError
DataError = _errors.DataError
DuplicateAlphaError = _errors.DuplicateAlphaError
InternalError = _errors.InternalError
LookaheadBiasError = _errors.LookaheadBiasError
PaperError = _errors.PaperError
ProfileValidationError = _errors.ProfileValidationError
StoreError = _errors.StoreError
VectorTradingError = _errors.VectorTradingError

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
    "InternalError",
    "LookaheadBiasError",
    "PaperError",
    "ProfileValidationError",
    "StoreError",
    "VectorTradingError",
]
