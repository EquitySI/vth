"""Remote mode service package: device store, pairing, token authentication, and scopes."""

from __future__ import annotations

from vector_trading.services.remote.audit import AuditLogger
from vector_trading.services.remote.errors import (
    ForbiddenCommandError,
    PairCodeInvalidError,
    PairRateLimitedError,
    RemoteError,
    UnauthorizedError,
)
from vector_trading.services.remote.pairing import (
    PAIR_RATE_LIMITER,
    PairResult,
    RateLimiter,
    format_code,
    generate_code,
    generate_pair_code,
    normalize_code,
    pair,
)
from vector_trading.services.remote.scopes import (
    MOBILE_COMMANDS,
    check,
)
from vector_trading.services.remote.store import (
    DeviceRow,
    PairCodeRow,
    RemoteStore,
)

__all__ = [
    "MOBILE_COMMANDS",
    "PAIR_RATE_LIMITER",
    "AuditLogger",
    "DeviceRow",
    "ForbiddenCommandError",
    "PairCodeInvalidError",
    "PairCodeRow",
    "PairRateLimitedError",
    "PairResult",
    "RateLimiter",
    "RemoteError",
    "RemoteStore",
    "UnauthorizedError",
    "check",
    "format_code",
    "generate_code",
    "generate_pair_code",
    "normalize_code",
    "pair",
]
