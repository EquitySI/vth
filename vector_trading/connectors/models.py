"""The frozen connector vocabulary: enums, descriptor and order dataclasses of Spec 33.

Money and quantity fields are always ``Decimal`` in Python and ``str`` in JSON; a ``float`` is
rejected at construction, so a serializer can never hide a rounding bug. Datetimes are aware UTC
and are written as ISO-8601 with ``Z``. Every model is a frozen value object with ``to_dict()``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, TypeVar

from vector_trading.connectors.errors import ConnectorConfigError, ConstraintViolation

__all__ = [
    "SECRET_MASK",
    "AccountChanged",
    "AccountSnapshot",
    "AuthKind",
    "AuthStep",
    "Capabilities",
    "Check",
    "ConnectorConfig",
    "Constraints",
    "Environment",
    "FieldKind",
    "FieldSpec",
    "Fill",
    "FillsPage",
    "Instrument",
    "OrderAck",
    "OrderRequest",
    "OrderState",
    "OrderStatus",
    "OrderType",
    "OrdersChanged",
    "Position",
    "Quote",
    "QuoteChanged",
    "RulesChanged",
    "Side",
    "StreamAnswer",
    "StreamEvent",
    "StreamFault",
    "TimeInForce",
    "TradingRules",
]

#: The only value ever written for a secret config field.
SECRET_MASK = "***"  # noqa: S105 - a mask, not a credential

_UTC = UTC
_CONNECTOR_ID = re.compile(r"^[a-z0-9-]+$")
_ACCOUNT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class FieldKind(StrEnum):
    """How a client renders one credential input."""

    TEXT = "text"
    PASSWORD = "password"  # noqa: S105 - a field kind
    SECRET = "secret"  # noqa: S105 - a field kind
    OTP = "otp"
    SELECT = "select"


class AuthKind(StrEnum):
    """Where a step sits in the declarative authentication plan."""

    CREDENTIALS = "credentials"
    CHALLENGE = "challenge"
    COMPLETE = "complete"


class Environment(StrEnum):
    """Which venue environment an account talks to."""

    SANDBOX = "SANDBOX"
    LIVE = "LIVE"


class Side(StrEnum):
    """Order side."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    """Order type."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"


class TimeInForce(StrEnum):
    """Order time in force."""

    DAY = "DAY"
    IOC = "IOC"
    FOK = "FOK"
    GTC = "GTC"


class OrderStatus(StrEnum):
    """Normalized order status; ``UNKNOWN`` is legal and never guessed into another state."""

    PENDING = "PENDING"
    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


def _decimal(name: str, value: Decimal | None, *, optional: bool = False) -> Decimal | None:
    """Return ``value`` after rejecting every non-Decimal and every ``float``."""
    if value is None:
        if optional:
            return None
        raise TypeError(f"{name} is required: pass a Decimal, never None.")
    if isinstance(value, (bool, float)) or not isinstance(value, Decimal):
        raise TypeError(
            f"{name} must be Decimal, got {type(value).__name__}. "
            f"Use Decimal('1.25'); floats are rejected in money and quantity fields."
        )
    return value


def _datetime(name: str, value: datetime | None, *, optional: bool = False) -> datetime | None:
    """Return ``value`` as UTC after rejecting naive or non-UTC datetimes."""
    if value is None:
        if optional:
            return None
        raise TypeError(f"{name} is required: pass an aware UTC datetime.")
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be datetime, got {type(value).__name__}.")
    offset = value.utcoffset()
    if value.tzinfo is None or offset is None or offset != timedelta(0):
        raise ValueError(f"{name} must be timezone-aware UTC, got {value!r}.")
    return value.astimezone(_UTC)


def _iso_z(value: datetime | None) -> str | None:
    """Write a datetime as ``2026-03-02T07:45:00Z``; None stays None."""
    if value is None:
        return None
    return value.astimezone(_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(value: Decimal | None) -> str | None:
    """Write a Decimal as its exact string; JSON never sees a float."""
    return None if value is None else str(value)


def _text(name: str, value: str) -> str:
    """Return a non-empty string field."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}.")
    return value


E = TypeVar("E", bound=StrEnum)


def _enum_value(enum_type: type[E], name: str, value: E | str) -> E:
    """Coerce a member or its string value to ``enum_type``."""
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(value)
    except ValueError:
        allowed = ", ".join(member.value for member in enum_type)
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}.") from None


@dataclass(frozen=True)
class FieldSpec:
    """One credential input of an authentication step; rendering is the client's problem."""

    name: str
    label: str
    kind: FieldKind
    required: bool = True
    secret: bool = False
    pattern: str | None = None
    help: str = ""
    placeholder: str = ""
    default: str | None = None
    options: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _FIELD_NAME.match(self.name):
            raise ValueError(f"field name '{self.name}' must match [a-z][a-z0-9_]*.")
        _text("label", self.label)
        kind = _enum_value(FieldKind, "kind", self.kind)
        options = tuple(self.options)
        if kind is FieldKind.SELECT and not options:
            raise ValueError(f"select field '{self.name}' needs a non-empty options tuple.")
        if kind is not FieldKind.SELECT and options:
            raise ValueError(f"field '{self.name}' of kind {kind.value} cannot carry options.")
        if any(not isinstance(option, str) or not option for option in options):
            raise ValueError(f"field '{self.name}' options must be non-empty strings.")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "options", options)
        # Password, secret and OTP values are always sensitive, whatever the author passed.
        object.__setattr__(
            self,
            "secret",
            bool(self.secret) or kind in (FieldKind.PASSWORD, FieldKind.SECRET, FieldKind.OTP),
        )

    def to_dict(self) -> dict[str, Any]:
        """The descriptor a CLI, API or UI renders; never a field value."""
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind.value,
            "required": self.required,
            "secret": self.secret,
            "pattern": self.pattern,
            "help": self.help,
            "placeholder": self.placeholder,
            "default": self.default,
            "options": list(self.options),
        }


@dataclass(frozen=True)
class AuthStep:
    """One descriptor of an authentication step; dynamic state is returned by ``auth()``."""

    id: str
    kind: AuthKind
    title: str
    description: str = ""
    fields: tuple[FieldSpec, ...] = ()
    expires_at: datetime | None = None
    hint: str | None = None

    def __post_init__(self) -> None:
        _text("id", self.id)
        _text("title", self.title)
        kind = _enum_value(AuthKind, "kind", self.kind)
        fields = tuple(self.fields)
        if kind is not AuthKind.COMPLETE and not fields:
            raise ValueError(
                f"auth step '{self.id}' of kind {kind.value} needs at least one field."
            )
        if any(not isinstance(item, FieldSpec) for item in fields):
            raise TypeError(f"auth step '{self.id}' fields must be FieldSpec instances.")
        names = [item.name for item in fields]
        if len(names) != len(set(names)):
            raise ValueError(f"auth step '{self.id}' repeats a field name.")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "fields", fields)
        object.__setattr__(
            self, "expires_at", _datetime("expires_at", self.expires_at, optional=True)
        )

    def to_dict(self) -> dict[str, Any]:
        """The step descriptor; ``expires_at`` is null for a static plan step."""
        return {
            "id": self.id,
            "kind": self.kind.value,
            "title": self.title,
            "description": self.description,
            "fields": [item.to_dict() for item in self.fields],
            "expires_at": _iso_z(self.expires_at),
            "hint": self.hint,
        }


@dataclass(frozen=True)
class Capabilities:
    """What a connector can do; clients use it instead of guessing from the connector id.

    ``supports_orders`` can only take a right away: ``False`` makes the core refuse every submit,
    cancel and enable, and ``True`` gives nothing (Spec 33 section 14.11).
    """

    markets: tuple[str, ...]
    order_types: tuple[OrderType, ...]
    tifs: tuple[TimeInForce, ...]
    environments: tuple[Environment, ...]
    supports_cancel: bool = True
    supports_partial_fill: bool = False
    supports_stream: bool = False
    supports_quote: bool = False
    instrument_source: str = "static"
    notes: str = ""
    supports_orders: bool = True

    def __post_init__(self) -> None:
        for name in ("markets", "order_types", "tifs", "environments"):
            if not getattr(self, name):
                raise ValueError(f"capabilities.{name} must not be empty.")
        object.__setattr__(self, "markets", tuple(self.markets))
        object.__setattr__(
            self,
            "order_types",
            tuple(_enum_value(OrderType, "order type", item) for item in self.order_types),
        )
        object.__setattr__(
            self,
            "tifs",
            tuple(_enum_value(TimeInForce, "time in force", item) for item in self.tifs),
        )
        object.__setattr__(
            self,
            "environments",
            tuple(_enum_value(Environment, "environment", item) for item in self.environments),
        )
        _text("instrument_source", self.instrument_source)

    def to_dict(self) -> dict[str, Any]:
        """A JSON document with enum values as strings.

        ``supports_orders`` is written only when it is false.
        """
        document: dict[str, Any] = {
            "markets": list(self.markets),
            "order_types": [item.value for item in self.order_types],
            "tifs": [item.value for item in self.tifs],
            "environments": [item.value for item in self.environments],
            "supports_cancel": self.supports_cancel,
            "supports_partial_fill": self.supports_partial_fill,
            "supports_stream": self.supports_stream,
            "supports_quote": self.supports_quote,
            "instrument_source": self.instrument_source,
            "notes": self.notes,
        }
        if not self.supports_orders:
            document["supports_orders"] = False
        return document


@dataclass(frozen=True)
class Instrument:
    """One tradable symbol with the normalized constraints of Spec 33 section 6."""

    symbol: str
    base: str
    quote: str
    kind: str
    market: str
    tick_size: Decimal
    step_size: Decimal
    min_qty: Decimal
    max_qty: Decimal
    min_notional: Decimal

    def __post_init__(self) -> None:
        for name in ("symbol", "base", "quote", "kind", "market"):
            _text(name, getattr(self, name))
        for name in ("tick_size", "step_size", "min_qty", "max_qty", "min_notional"):
            value = _decimal(name, getattr(self, name))
            assert value is not None  # noqa: S101 - set by the definition above
            if value < 0:
                raise ValueError(f"{name} must be >= 0 for {self.symbol}, got {value}.")
            object.__setattr__(self, name, value)
        if self.step_size <= 0:
            raise ValueError(f"step_size must be > 0 for {self.symbol}.")
        if self.tick_size <= 0:
            raise ValueError(f"tick_size must be > 0 for {self.symbol}.")

    def to_dict(self) -> dict[str, Any]:
        """The instrument document; every money field is a string."""
        return {
            "symbol": self.symbol,
            "base": self.base,
            "quote": self.quote,
            "kind": self.kind,
            "market": self.market,
            "tick_size": _money(self.tick_size),
            "step_size": _money(self.step_size),
            "min_qty": _money(self.min_qty),
            "max_qty": _money(self.max_qty),
            "min_notional": _money(self.min_notional),
        }


@dataclass(frozen=True)
class Constraints:
    """The subset of ``Instrument`` that local order checks need; ``ok`` returns problems."""

    symbol: str
    tick_size: Decimal
    step_size: Decimal
    min_qty: Decimal
    max_qty: Decimal
    min_notional: Decimal

    def __post_init__(self) -> None:
        _text("symbol", self.symbol)
        for name in ("tick_size", "step_size", "min_qty", "max_qty", "min_notional"):
            value = _decimal(name, getattr(self, name))
            assert value is not None  # noqa: S101
            object.__setattr__(self, name, value)

    @classmethod
    def from_instrument(cls, instrument: Instrument) -> Constraints:
        """Project an instrument onto its constraints."""
        return cls(
            symbol=instrument.symbol,
            tick_size=instrument.tick_size,
            step_size=instrument.step_size,
            min_qty=instrument.min_qty,
            max_qty=instrument.max_qty,
            min_notional=instrument.min_notional,
        )

    def to_dict(self) -> dict[str, Any]:
        """The constraints document; every money field is a string."""
        return {
            "symbol": self.symbol,
            "tick_size": _money(self.tick_size),
            "step_size": _money(self.step_size),
            "min_qty": _money(self.min_qty),
            "max_qty": _money(self.max_qty),
            "min_notional": _money(self.min_notional),
        }

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Constraints:
        """Project an instrument document (as ``ConnectorService.instruments`` returns it).

        The one derivation of ``Constraints`` from JSON, shared by ``services/live.py`` and the
        execution source. It raises ``ValueError`` for a missing or malformed field; a caller
        that owns the user-facing message adds it, and a float can never slip through because
        every field is parsed from its decimal string.
        """
        return cls(
            symbol=str(document["symbol"]),
            tick_size=Decimal(str(document["tick_size"])),
            step_size=Decimal(str(document["step_size"])),
            min_qty=Decimal(str(document["min_qty"])),
            max_qty=Decimal(str(document["max_qty"])),
            min_notional=Decimal(str(document["min_notional"])),
        )

    def not_applicable(
        self, request: OrderRequest, market_price: Decimal | None = None
    ) -> tuple[str, ...]:
        """Checks that cannot be decided locally; empty when every applicable check ran.

        A ``MARKET`` order has no limit price. Without a positive reference price its notional
        cannot be compared with ``min_notional``, so the check is skipped and named here rather
        than counted as satisfied.
        """
        if (
            request.type is OrderType.MARKET
            and self.min_notional > 0
            and (market_price is None or market_price <= 0)
        ):
            return ("min_notional",)
        return ()

    def ok(
        self, request: OrderRequest, market_price: Decimal | None = None
    ) -> list[ConstraintViolation]:
        """Return every violated constraint; an empty list means the request is locally valid.

        A check in ``not_applicable`` is skipped, not passed: the empty list alone does not mean
        every normalized rule was decided for a ``MARKET`` order without a reference price.
        """
        not_applicable = self.not_applicable(request, market_price)
        problems: list[ConstraintViolation] = []

        def problem(field_name: str, message: str) -> None:
            problems.append(
                ConstraintViolation(
                    f"{self.symbol}: {message}",
                    field=field_name,
                    problems=[{"field": field_name, "message": message}],
                )
            )

        if request.symbol != self.symbol:
            problem("symbol", f"the order is for '{request.symbol}', not '{self.symbol}'.")
        qty = request.qty
        if qty <= 0:
            problem("qty", f"qty {qty} must be > 0.")
        elif self.step_size > 0 and qty % self.step_size != 0:
            problem("qty", f"qty {qty} is not a multiple of step_size {self.step_size}.")
        if self.min_qty > 0 and qty < self.min_qty:
            problem("qty", f"qty {qty} is below min_qty {self.min_qty}.")
        if self.max_qty > 0 and qty > self.max_qty:
            problem("qty", f"qty {qty} is above max_qty {self.max_qty}.")

        price: Decimal | None = None
        if request.type is OrderType.LIMIT:
            if request.limit_price is None:
                problem("limit_price", "a LIMIT order needs a limit_price.")
            else:
                price = request.limit_price
                if price <= 0:
                    problem("limit_price", f"limit_price {price} must be > 0.")
                elif price % self.tick_size != 0:
                    problem(
                        "limit_price",
                        f"limit_price {price} is not a multiple of tick_size {self.tick_size}.",
                    )
        elif request.limit_price is not None:
            problem("limit_price", "limit_price must be null for a MARKET order.")

        reference = market_price if request.type is OrderType.MARKET else price
        if (
            "min_notional" not in not_applicable
            and self.min_notional > 0
            and reference is not None
            and reference > 0
        ):
            notional = qty * reference
            if notional < self.min_notional:
                problem(
                    "qty",
                    f"notional {notional} is below min_notional {self.min_notional}.",
                )
        return problems


@dataclass(frozen=True)
class Quote:
    """One touch of a symbol (Spec 35 C20): bid, ask, sizes and the reading time.

    Prices and sizes are ``Decimal``; a float is refused. ``at`` is aware UTC. A venue that
    cannot prove its touch leaves ``Capabilities.supports_quote`` false and returns ``None``
    from ``Connector.quote``. The model does not force ``bid < ask``: an inverted touch is a
    venue fault the executor refuses (``EXEC_NO_QUOTE``), not a construction error that would
    lose the evidence.
    """

    symbol: str
    bid: Decimal
    ask: Decimal
    bid_size: Decimal
    ask_size: Decimal
    at: datetime

    def __post_init__(self) -> None:
        _text("symbol", self.symbol)
        for name in ("bid", "ask", "bid_size", "ask_size"):
            value = _decimal(name, getattr(self, name))
            assert value is not None  # noqa: S101 - required above
            object.__setattr__(self, name, value)
        object.__setattr__(self, "at", _datetime("at", self.at))

    def to_dict(self) -> dict[str, Any]:
        """The quote document with money as strings and ``Z`` datetimes."""
        return {
            "symbol": self.symbol,
            "bid": _money(self.bid),
            "ask": _money(self.ask),
            "bid_size": _money(self.bid_size),
            "ask_size": _money(self.ask_size),
            "at": _iso_z(self.at),
        }


@dataclass(frozen=True)
class Position:
    """One position in an account snapshot.

    ``market_price`` and ``market_value`` are ``None`` when the venue has no mark for the base
    asset: the honest "unknown", never ``0`` and never a float. ``AccountSnapshot.equity`` stays
    required, so a venue that cannot value the whole account must say so with a warning.
    """

    symbol: str
    qty: Decimal
    avg_price: Decimal
    market_price: Decimal | None
    market_value: Decimal | None

    def __post_init__(self) -> None:
        for name in ("symbol", "qty", "avg_price", "market_price", "market_value"):
            value = getattr(self, name)
            if name == "symbol":
                _text(name, value)
            else:
                object.__setattr__(
                    self,
                    name,
                    _decimal(name, value, optional=name in ("market_price", "market_value")),
                )

    def to_dict(self) -> dict[str, Any]:
        """The position document with money as strings; an unknown mark is JSON null."""
        return {
            "symbol": self.symbol,
            "qty": _money(self.qty),
            "avg_price": _money(self.avg_price),
            "market_price": _money(self.market_price),
            "market_value": _money(self.market_value),
        }


@dataclass(frozen=True)
class AccountSnapshot:
    """Cash, equity and positions at one instant; the account is ``<connector>:<account>``."""

    account_id: str
    environment: Environment
    currency: str
    cash: Decimal
    equity: Decimal
    buying_power: Decimal
    positions: tuple[Position, ...]
    at: datetime

    def __post_init__(self) -> None:
        _text("account_id", self.account_id)
        _text("currency", self.currency)
        object.__setattr__(
            self, "environment", _enum_value(Environment, "environment", self.environment)
        )
        for name in ("cash", "equity", "buying_power"):
            object.__setattr__(self, name, _decimal(name, getattr(self, name)))
        positions = tuple(self.positions)
        if any(not isinstance(item, Position) for item in positions):
            raise TypeError("positions must contain Position instances.")
        object.__setattr__(self, "positions", positions)
        object.__setattr__(self, "at", _datetime("at", self.at))

    def to_dict(self) -> dict[str, Any]:
        """The snapshot document."""
        return {
            "account_id": self.account_id,
            "environment": self.environment.value,
            "currency": self.currency,
            "cash": _money(self.cash),
            "equity": _money(self.equity),
            "buying_power": _money(self.buying_power),
            "positions": [position.to_dict() for position in self.positions],
            "at": _iso_z(self.at),
        }


@dataclass(frozen=True)
class OrderRequest:
    """A normalized order intent; ``client_order_id`` is mandatory (D9)."""

    client_order_id: str
    symbol: str
    side: Side
    type: OrderType
    qty: Decimal
    limit_price: Decimal | None = None
    tif: TimeInForce = TimeInForce.DAY
    reduce_only: bool = False
    note: str = ""

    def __post_init__(self) -> None:
        _text("client_order_id", self.client_order_id)
        _text("symbol", self.symbol)
        object.__setattr__(self, "side", _enum_value(Side, "side", self.side))
        object.__setattr__(self, "type", _enum_value(OrderType, "type", self.type))
        object.__setattr__(self, "tif", _enum_value(TimeInForce, "tif", self.tif))
        object.__setattr__(self, "qty", _decimal("qty", self.qty))
        object.__setattr__(
            self, "limit_price", _decimal("limit_price", self.limit_price, optional=True)
        )

    def content_key(self) -> tuple[Any, ...]:
        """Everything except the id; two intents with one id must have equal content keys."""
        return (
            self.symbol,
            self.side,
            self.type,
            self.qty,
            self.limit_price,
            self.tif,
            self.reduce_only,
            self.note,
        )

    def to_dict(self) -> dict[str, Any]:
        """The request document; money is a string and the id is always present."""
        return {
            "client_order_id": self.client_order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "type": self.type.value,
            "qty": _money(self.qty),
            "limit_price": _money(self.limit_price),
            "tif": self.tif.value,
            "reduce_only": self.reduce_only,
            "note": self.note,
        }


@dataclass(frozen=True)
class OrderAck:
    """The venue's acknowledgement; ``duplicate`` is true when the id was already accepted (D9)."""

    client_order_id: str
    venue_order_id: str | None
    status: OrderStatus
    submitted_at: datetime
    warnings: tuple[str, ...] = ()
    duplicate: bool = False

    def __post_init__(self) -> None:
        _text("client_order_id", self.client_order_id)
        object.__setattr__(self, "status", _enum_value(OrderStatus, "status", self.status))
        object.__setattr__(self, "submitted_at", _datetime("submitted_at", self.submitted_at))
        object.__setattr__(self, "warnings", tuple(self.warnings))

    def to_dict(self) -> dict[str, Any]:
        """The acknowledgement document."""
        return {
            "client_order_id": self.client_order_id,
            "venue_order_id": self.venue_order_id,
            "status": self.status.value,
            "submitted_at": _iso_z(self.submitted_at),
            "warnings": list(self.warnings),
            "duplicate": self.duplicate,
        }


@dataclass(frozen=True)
class OrderState:
    """The reconciled state of one order; ``UNKNOWN`` is legal and never silently advanced."""

    client_order_id: str
    venue_order_id: str | None
    symbol: str
    side: Side
    type: OrderType
    qty: Decimal
    filled_qty: Decimal
    avg_fill_price: Decimal | None
    limit_price: Decimal | None
    status: OrderStatus
    updated_at: datetime
    reject_reason: str | None = None

    def __post_init__(self) -> None:
        _text("client_order_id", self.client_order_id)
        _text("symbol", self.symbol)
        object.__setattr__(self, "side", _enum_value(Side, "side", self.side))
        object.__setattr__(self, "type", _enum_value(OrderType, "type", self.type))
        object.__setattr__(self, "status", _enum_value(OrderStatus, "status", self.status))
        for name in ("qty", "filled_qty"):
            object.__setattr__(self, name, _decimal(name, getattr(self, name)))
        for name in ("avg_fill_price", "limit_price"):
            object.__setattr__(self, name, _decimal(name, getattr(self, name), optional=True))
        object.__setattr__(self, "updated_at", _datetime("updated_at", self.updated_at))

    def to_dict(self) -> dict[str, Any]:
        """The order-state document."""
        return {
            "client_order_id": self.client_order_id,
            "venue_order_id": self.venue_order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "type": self.type.value,
            "qty": _money(self.qty),
            "filled_qty": _money(self.filled_qty),
            "avg_fill_price": _money(self.avg_fill_price),
            "limit_price": _money(self.limit_price),
            "status": self.status.value,
            "updated_at": _iso_z(self.updated_at),
            "reject_reason": self.reject_reason,
        }


@dataclass(frozen=True)
class Fill:
    """One execution report."""

    fill_id: str
    client_order_id: str
    symbol: str
    side: Side
    qty: Decimal
    price: Decimal
    fee: Decimal
    fee_currency: str
    at: datetime

    def __post_init__(self) -> None:
        for name in ("fill_id", "client_order_id", "symbol", "fee_currency"):
            _text(name, getattr(self, name))
        object.__setattr__(self, "side", _enum_value(Side, "side", self.side))
        for name in ("qty", "price", "fee"):
            object.__setattr__(self, name, _decimal(name, getattr(self, name)))
        object.__setattr__(self, "at", _datetime("at", self.at))

    def to_dict(self) -> dict[str, Any]:
        """The fill document with money as strings."""
        return {
            "fill_id": self.fill_id,
            "client_order_id": self.client_order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "qty": _money(self.qty),
            "price": _money(self.price),
            "fee": _money(self.fee),
            "fee_currency": self.fee_currency,
            "at": _iso_z(self.at),
        }


@dataclass(frozen=True)
class FillsPage:
    """One page of fills; ``cursor`` is the resume token (Spec 33 section 5.4).

    ``fills_since(cursor)`` returns the fills strictly after ``cursor``. A page with fills carries
    the position after its last fill; a page with no fills echoes the input cursor. A cursor
    never goes backwards. ``None`` means "from the oldest fill" and is echoed when there is none.
    """

    fills: tuple[Fill, ...]
    cursor: str | None

    def __post_init__(self) -> None:
        fills = tuple(self.fills)
        if any(not isinstance(item, Fill) for item in fills):
            raise TypeError("fills must contain Fill instances.")
        object.__setattr__(self, "fills", fills)

    def to_dict(self) -> dict[str, Any]:
        """The page document."""
        return {
            "fills": [fill.to_dict() for fill in self.fills],
            "cursor": self.cursor,
        }


@dataclass(frozen=True)
class OrdersChanged:
    """Something about the account's orders changed: read the open orders and the fills."""


@dataclass(frozen=True)
class AccountChanged:
    """Something about the cash or the positions changed: read the account."""


@dataclass(frozen=True)
class QuoteChanged:
    """A touch to show; it never values an order."""

    quote: Quote


@dataclass(frozen=True)
class TradingRules:
    """What the exchange allows for one symbol now: its price band, and whether it is halted."""

    symbol: str
    floor: Decimal | None = None
    ceiling: Decimal | None = None
    halted: bool = False

    def __post_init__(self) -> None:
        _text("symbol", self.symbol)
        for name in ("floor", "ceiling"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _decimal(name, getattr(self, name)))
        if not isinstance(self.halted, bool):
            raise TypeError("halted must be a bool.")

    def to_dict(self) -> dict[str, Any]:
        """The rules document with money as strings."""
        return {
            "symbol": self.symbol,
            "floor": _money(self.floor),
            "ceiling": _money(self.ceiling),
            "halted": self.halted,
        }


@dataclass(frozen=True)
class RulesChanged:
    """The trading rules of a symbol, to show; they never check an order."""

    rules: TradingRules


#: What a message of a stream may say happened (``connectors.stream``). None of them has a field
#: for a fill or a filled quantity: an event starts a read, or is shown.
StreamEvent = OrdersChanged | AccountChanged | QuoteChanged | RulesChanged


class StreamFault(StrEnum):
    """What a message says went wrong. The venue's own words stay in the connector."""

    #: The venue refuses the sign-in: the stream stops until the person signs in again.
    SIGN_IN_REFUSED = "sign_in_refused"
    #: Any other error of the venue: counted like a message that cannot be read.
    VENUE_ERROR = "venue_error"


@dataclass(frozen=True)
class StreamAnswer:
    """What one message means. An empty answer is a message that needs nothing."""

    signed_in: bool = False
    reply: tuple[str, ...] = ()
    events: tuple[StreamEvent, ...] = ()
    fault: StreamFault | None = None

    def __post_init__(self) -> None:
        reply, events = tuple(self.reply), tuple(self.events)
        if any(not isinstance(text, str) for text in reply):
            raise TypeError("reply must contain strings.")
        if any(not isinstance(event, StreamEvent) for event in events):
            raise TypeError("events must contain the four events of the stream.")
        object.__setattr__(self, "reply", reply)
        object.__setattr__(self, "events", events)


@dataclass(frozen=True)
class Check:
    """One ``doctor()`` result; ``fix`` says what the user should do when ``ok`` is false."""

    name: str
    ok: bool
    detail: str
    fix: str = ""

    def __post_init__(self) -> None:
        _text("name", self.name)
        _text("detail", self.detail)

    def to_dict(self) -> dict[str, Any]:
        """The check document used by ``vt.connectors.doctor.v1``."""
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "fix": self.fix}


@dataclass(frozen=True, repr=False)
class ConnectorConfig:
    """Everything needed to build one connector account; secret field values never serialize."""

    connector_id: str
    account: str
    environment: Environment
    fields: dict[str, str] = field(default_factory=dict)
    options: dict[str, str] = field(default_factory=dict)
    base_url: str | None = None

    def __post_init__(self) -> None:
        if not _CONNECTOR_ID.match(self.connector_id):
            raise ConnectorConfigError(
                f"connector id '{self.connector_id}' must match [a-z0-9-]+. "
                "Use the id shown by 'vth connectors list'."
            )
        if not _ACCOUNT_ID.match(self.account) or ":" in self.account:
            raise ConnectorConfigError(
                f"account name '{self.account}' must match [A-Za-z0-9_.-]+ without ':'. "
                "Use a short name such as 'main'."
            )
        object.__setattr__(
            self, "environment", _enum_value(Environment, "environment", self.environment)
        )
        fields = dict(self.fields)
        if any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in fields.items()
        ):
            raise TypeError("fields must map str names to str values.")
        options = dict(self.options)
        if any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in options.items()
        ):
            raise TypeError("options must map str names to str values.")
        object.__setattr__(self, "fields", fields)
        object.__setattr__(self, "options", options)
        if self.base_url is not None:
            _text("base_url", self.base_url)
            if not self.base_url.startswith(("http://", "https://")):
                raise ConnectorConfigError(
                    f"base_url '{self.base_url}' must start with http:// or https://. "
                    "Leave it null to use the connector default."
                )

    def to_dict(self) -> dict[str, Any]:
        """The config document; every field value is masked, never a secret."""
        return {
            "connector_id": self.connector_id,
            "account": self.account,
            "environment": self.environment.value,
            "fields": {name: SECRET_MASK for name in self.fields},
            "options": dict(self.options),
            "base_url": self.base_url,
        }

    def __repr__(self) -> str:
        names = ",".join(sorted(self.fields))
        return (
            f"ConnectorConfig(connector_id={self.connector_id!r}, account={self.account!r}, "
            f"environment={self.environment.value}, fields=[{names}] (values redacted), "
            f"base_url={self.base_url!r})"
        )
