"""The error classes of Spec 03 section 9, created in Rust and re-exported here."""

from typing import TypeVar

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

_E = TypeVar("_E", bound=Exception)


def unknown_id(error: _E) -> _E:
    """Mark ``error`` as "nothing has the id you named" and return it. The HTTP API answers a
    marked error with 404 instead of 422 (Spec 26 section 7); its class, its text and the code
    the CLI gives it stay the same."""
    error.unknown_id = True  # type: ignore[attr-defined]
    return error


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
    "unknown_id",
]
