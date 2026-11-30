"""Pure value helpers of the Bybit wire mapping: decimals, times, venue tokens and error kinds.

Nothing here is sealed (Spec 34, section 6): ``wire.py`` defines ``sign``, every ``parse_*``,
``map_status``, ``map_error`` / ``ERROR_TABLE``, the fills cursor, ``HOSTS`` and ``MARKERS``, and
re-exports these helpers. Pure: no ``httpx``, no clock, no disk. :func:`dec` refuses a ``float``,
so no binary float reaches a money field.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from vector_trading.connectors.errors import (
    AuthFailed,
    UnknownOrderState,
)
from vector_trading.connectors.models import (
    OrderType,
    Position,
    Side,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


SYMBOL_RE = re.compile(r"[A-Z0-9]{2,40}")
COIN_RE = re.compile(r"[A-Z0-9]{1,20}")
VENUE_ID_RE = re.compile(r"[A-Za-z0-9-]{1,64}")
_TOKEN_KEEP = re.compile(r"[^A-Za-z0-9_.:-]")
_MAX_TOKEN = 64
SIDES = {"Buy": Side.BUY, "Sell": Side.SELL}
TYPES = {"Market": OrderType.MARKET, "Limit": OrderType.LIMIT}

#: Bybit reports cash in these coins; their balances are the account's spendable cash.
STABLE_COINS = frozenset({"USDT", "USDC"})


# ---------------------------------------------------------------------- numbers and times


def dec(value: Any, name: str = "value") -> Decimal:
    """A finite ``Decimal`` from a venue string, int or ``Decimal``; a ``float`` is refused."""
    if isinstance(value, (bool, float)) or value is None:
        raise ValueError(f"{name}: expected a decimal string, got {type(value).__name__}")
    if isinstance(value, Decimal):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            raise ValueError(f"{name}: empty")
        try:
            parsed = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"{name}: not a decimal") from None
    if not parsed.is_finite():
        raise ValueError(f"{name}: not finite")
    return parsed


def plain(value: Decimal) -> str:
    """A ``Decimal`` as the plain string a request carries: no exponent, no float on the way."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("a request amount must be a finite Decimal")
    text = format(value.normalize(), "f")
    return "0" if text in ("-0", "") else text


def epoch_millis(value: Any, name: str) -> int:
    """A non-negative epoch-millisecond integer from a digit string or an int."""
    if isinstance(value, bool):
        raise ValueError(f"{name}: not a timestamp")
    if isinstance(value, int):
        whole = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        whole = int(value)
    else:
        raise ValueError(f"{name}: not a timestamp")
    if whole < 0:
        raise ValueError(f"{name}: negative timestamp")
    return whole


def ms_to_dt(millis: Any, name: str = "timestamp") -> datetime:
    """Bybit epoch milliseconds -> aware UTC datetime, without a float."""
    whole = epoch_millis(millis, name)
    return datetime.fromtimestamp(whole // 1000, UTC) + timedelta(milliseconds=whole % 1000)


def dt_to_ms(moment: datetime) -> int:
    """Aware UTC datetime -> epoch milliseconds without a float."""
    utc = moment.astimezone(UTC)
    return calendar.timegm(utc.utctimetuple()) * 1000 + utc.microsecond // 1000


# ---------------------------------------------------------------------- venue strings


def safe_token(value: object, limit: int = _MAX_TOKEN) -> str:
    """A venue word reduced to ``[A-Za-z0-9_.:-]`` and bounded: the scrub for free text."""
    return _TOKEN_KEEP.sub("", str(value if value is not None else ""))[:limit]


def strict(value: object, pattern: re.Pattern[str], name: str) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ValueError(f"{name}: missing or malformed")
    return value


def optional_dec(value: Any, name: str) -> Decimal:
    """A venue field that may be missing or empty; both mean zero."""
    if value is None or value == "":
        return Decimal(0)
    return dec(value, name)


@dataclass(frozen=True)
class BalanceBook:
    """The normalized view of one UNIFIED ``wallet-balance`` row."""

    currency: str
    cash: Decimal
    equity: Decimal
    buying_power: Decimal
    positions: tuple[Position, ...]
    warnings: tuple[str, ...]


# ---------------------------------------------------------------------- errors


class Context(StrEnum):
    """What the failing request was for."""

    READ = "read"
    AUTH = "auth"
    SUBMIT = "submit"
    CANCEL = "cancel"
    QUERY = "query"


class Kind(StrEnum):
    """What a documented ``retCode`` means for this connector."""

    RATE_LIMITED = "rate_limited"
    CLOCK = "clock"
    AUTH = "auth"
    IP = "ip"
    PERMISSION = "permission"
    HALTED = "halted"
    UNAVAILABLE = "unavailable"
    DUPLICATE = "duplicate"
    ORDER_GONE = "order_gone"
    BALANCE = "balance"
    INSTRUMENT_CLOSED = "instrument_closed"
    ORDER_RULE = "order_rule"
    PARAMETER = "parameter"
    SYMBOL = "symbol"
    ACCOUNT_MODE = "account_mode"


def codes(kind: Kind, *values: int) -> dict[int, Kind]:
    return dict.fromkeys(values, kind)


#: A 429 or a rate-limit code without ``Retry-After`` waits one second (the limits are per second).
DEFAULT_RATE_LIMIT_SECONDS = 1.0

#: ``403, access too frequent`` is an IP ban the Rate Limit page lifts after at least ten minutes.
IP_BAN_SECONDS = 600.0

#: Codes that refuse this machine's IP, public so ``doctor()`` can name the refusal.
IP_ALLOWLIST_CODES = frozenset({10010})


def ret_code(body: Mapping[str, Any]) -> int | None:
    """The envelope's ``retCode`` as an int, or ``None`` when it is missing or not an integer."""
    raw = body.get("retCode")
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def is_write(context: Context) -> bool:
    return context in (Context.SUBMIT, Context.CANCEL)


def unknown_outcome(tag: str) -> UnknownOrderState:
    return UnknownOrderState(
        f"Bybit did not confirm the order request{tag}; it may have taken effect. Do not resend "
        "with a new id: reconcile with open_orders and fills_since."
    )


def auth_error(kind: Kind, code: int) -> AuthFailed:
    details = {"venue_code": str(code)}
    if kind is Kind.IP:
        return AuthFailed(
            f"Bybit refused this machine's IP ({code}). Add the machine's public IP to the API "
            "key's IP list in the Bybit API page, then authenticate again.",
            details=details,
        )
    if kind is Kind.PERMISSION:
        return AuthFailed(
            f"Bybit reports the API key lacks permission ({code}). Give the key Read and Orders "
            "(Trade) permission, then authenticate again.",
            details=details,
        )
    return AuthFailed(
        f"Bybit rejected the API key or its signature ({code}). Use a key created for this "
        "account's environment (a Demo Trading key for SANDBOX, a mainnet key for LIVE); check "
        "that api_key and api_secret belong to the same key and that the key has not expired.",
        details=details,
    )
