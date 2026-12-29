"""The frozen execution models of Spec 35 section 3.

Money, quantities and weights are ``Decimal``; a float at construction is ``TypeError``.
Datetimes are aware UTC and every ``to_dict()`` writes money as strings and datetimes as
``YYYY-MM-DDTHH:MM:SSZ``. No model owns a clock, a connector or a service.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any, TypeVar

from vector_trading.connectors.models import (
    Constraints,
    OrderStatus,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.services.execution.errors import ExecutionParam

__all__ = [
    "Bar",
    "Child",
    "ChildState",
    "Constraints",
    "Decision",
    "Finish",
    "History",
    "OrderType",
    "ParentOrder",
    "ParentState",
    "PriceRule",
    "Refuse",
    "Send",
    "Side",
    "Slice",
    "Snapshot",
    "TimeInForce",
    "Wait",
    "Window",
    "iso_z",
]

_UTC = UTC
_PARENT_ID = re.compile(r"^[a-z0-9-]{1,32}$")
_ALGO_NAME = re.compile(r"^[a-z0-9-]+$")

#: One closed bar of ``Snapshot.history``: ``(bar end, close, volume)``, all ``Decimal``.
Bar = tuple[datetime, Decimal, Decimal]
#: The closed bars of one snapshot or one plan-time profile, oldest first.
History = tuple[Bar, ...]


def _decimal(name: str, value: Decimal | None, *, optional: bool = False) -> Decimal | None:
    """Return ``value`` after rejecting every non-Decimal and every ``float``."""
    if value is None:
        if optional:
            return None
        raise TypeError(f"{name} is required: pass a Decimal, never None.")
    if isinstance(value, (bool, float)) or not isinstance(value, Decimal):
        raise TypeError(
            f"{name} must be Decimal, got {type(value).__name__}. "
            "Use Decimal('1.25'); floats are rejected in money and quantity fields."
        )
    if not value.is_finite():
        raise ValueError(f"{name} must be finite, got {value!r}.")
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


def iso_z(value: datetime) -> str:
    """Write an aware datetime as ``2026-03-02T07:45:00Z``."""
    moment = _datetime("value", value)
    assert moment is not None  # noqa: S101 - required above
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(value: Decimal | None) -> str | None:
    """Exact decimal text; JSON never sees a float."""
    return None if value is None else str(value)


def _text(name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}.")
    return value


T = TypeVar("T", bound=StrEnum)


def _enum(enum_type: type[T], name: str, value: T | str) -> T:
    """Coerce a member or its string value to ``enum_type``."""
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(value)
    except ValueError:
        allowed = ", ".join(member.value for member in enum_type)
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}.") from None


def _json_value(name: str, value: Any) -> Any:
    """Refuse anything a JSON document cannot carry unchanged; floats included."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        raise TypeError(f"{name} must not be a float; pass a decimal string or an int.")
    if isinstance(value, Mapping):
        return {_json_key(name, key): _json_value(name, item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(name, item) for item in value]
    raise TypeError(f"{name} must be JSON-native, got {type(value).__name__}.")


def _json_key(name: str, key: Any) -> str:
    if not isinstance(key, str):
        raise TypeError(f"{name} keys must be strings, got {type(key).__name__}.")
    return key


class PriceRule(StrEnum):
    """How a slice resolves its price (Spec 35 section 3)."""

    MARKET = "market"
    LIMIT = "limit"
    TOUCH_JOIN = "touch-join"
    TOUCH_TAKE = "touch-take"
    TOUCH_CLAMPED = "touch-clamped"


@dataclass(frozen=True)
class Window:
    """``[start, end)``, aware UTC, ``end`` after ``start``; an optional positive slice interval.

    ``market`` and ``limit`` take one slice at ``start`` and do not use the interval; the grid
    algorithms require it, and ``require_interval`` is the one named refusal when it is absent.
    """

    start: datetime
    end: datetime
    interval: timedelta | None = None

    def __post_init__(self) -> None:
        start = _datetime("window.start", self.start)
        end = _datetime("window.end", self.end)
        assert start is not None  # noqa: S101 - required above
        assert end is not None  # noqa: S101 - required above
        if self.interval is not None:
            if not isinstance(self.interval, timedelta):
                raise TypeError(
                    f"window.interval must be timedelta, got {type(self.interval).__name__}."
                )
            if self.interval <= timedelta(0):
                raise ValueError(f"window.interval must be > 0, got {self.interval!r}.")
            if self.interval % timedelta(seconds=1):
                raise ValueError(f"window.interval must be whole seconds, got {self.interval!r}.")
        if end <= start:
            raise ValueError(f"window.end {end!r} must be after window.start {start!r}.")
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)

    def require_interval(self, algo: str) -> timedelta:
        """The slice interval, or ``EXEC_PARAM`` naming ``--interval`` for a grid algorithm."""
        if self.interval is None:
            raise ExecutionParam(
                f"algorithm '{algo}' needs --interval.",
                details={"field": "interval", "value": None},
            )
        return self.interval

    @property
    def slices(self) -> int:
        """``floor((end - start) / interval)``: the grid size of Spec 35 section 8.

        A window without an interval cannot be sliced; keep the named refusal instead of
        dividing by ``None``.
        """
        if self.interval is None:
            raise ExecutionParam(
                "this window has no interval, so it cannot be sliced; pass --interval.",
                details={"field": "interval", "value": None},
            )
        return int((self.end - self.start) // self.interval)

    def to_dict(self) -> dict[str, Any]:
        """The window document; ``interval`` is whole seconds or ``None`` for a one-shot parent."""
        return {
            "start": iso_z(self.start),
            "end": iso_z(self.end),
            "interval": None if self.interval is None else int(self.interval.total_seconds()),
        }


@dataclass(frozen=True)
class ParentOrder:
    """One parent order: the unit an executor advances and a report describes."""

    parent_id: str
    account: str
    symbol: str
    side: Side
    qty: Decimal
    limit_price: Decimal | None
    window: Window
    algo: str
    options: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.parent_id, str) or not _PARENT_ID.fullmatch(self.parent_id):
            raise ValueError(f"parent_id must match [a-z0-9-]{{1,32}}, got {self.parent_id!r}.")
        account = _text("account", self.account)
        connector, separator, name = account.partition(":")
        if not separator or not connector or not name:
            raise ValueError(f"account must be <connector>:<account>, got {account!r}.")
        object.__setattr__(self, "account", account)
        object.__setattr__(self, "symbol", _text("symbol", self.symbol))
        object.__setattr__(self, "side", _enum(Side, "side", self.side))
        qty = _decimal("qty", self.qty)
        assert qty is not None  # noqa: S101
        if qty <= 0:
            raise ValueError(f"qty must be > 0, got {qty}.")
        object.__setattr__(self, "qty", qty)
        limit_price = _decimal("limit_price", self.limit_price, optional=True)
        if limit_price is not None and limit_price <= 0:
            raise ValueError(f"limit_price must be > 0, got {limit_price}.")
        object.__setattr__(self, "limit_price", limit_price)
        if not isinstance(self.window, Window):
            raise TypeError("window must be a Window.")
        if not isinstance(self.algo, str) or not _ALGO_NAME.fullmatch(self.algo):
            raise ValueError(f"algo must match [a-z0-9-]+, got {self.algo!r}.")
        if not isinstance(self.options, Mapping):
            raise TypeError("options must be a mapping.")
        object.__setattr__(self, "options", MappingProxyType(_json_value("options", self.options)))

    def to_dict(self) -> dict[str, Any]:
        """The parent document; money as strings and datetimes ending in ``Z``."""
        return {
            "parent_id": self.parent_id,
            "account": self.account,
            "symbol": self.symbol,
            "side": self.side.value,
            "qty": str(self.qty),
            "limit_price": _money(self.limit_price),
            "window": self.window.to_dict(),
            "algo": self.algo,
            "options": dict(self.options),
        }


@dataclass(frozen=True)
class Slice:
    """One planned piece of a parent; the whole set is persisted before the first send."""

    index: int
    due_at: datetime
    qty: Decimal
    price_rule: PriceRule
    price: Decimal | None
    weight: Decimal | None = None

    def __post_init__(self) -> None:
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise ValueError(f"slice.index must be an int >= 0, got {self.index!r}.")
        due = _datetime("slice.due_at", self.due_at)
        assert due is not None  # noqa: S101
        object.__setattr__(self, "due_at", due)
        qty = _decimal("slice.qty", self.qty)
        assert qty is not None  # noqa: S101
        if qty <= 0:
            raise ValueError(f"slice.qty must be > 0, got {qty}.")
        object.__setattr__(self, "qty", qty)
        object.__setattr__(self, "price_rule", _enum(PriceRule, "price_rule", self.price_rule))
        object.__setattr__(self, "price", _decimal("slice.price", self.price, optional=True))
        object.__setattr__(self, "weight", _decimal("slice.weight", self.weight, optional=True))

    def to_dict(self) -> dict[str, Any]:
        """The slice row of the plan journal; money and weight as strings."""
        return {
            "index": self.index,
            "due_at": iso_z(self.due_at),
            "qty": str(self.qty),
            "price_rule": self.price_rule.value,
            "price": _money(self.price),
            "weight": _money(self.weight),
        }


@dataclass(frozen=True)
class Child:
    """A resolved slice: exactly what becomes an ``OrderRequest``."""

    index: int
    qty: Decimal
    price: Decimal | None
    order_type: OrderType
    tif: TimeInForce

    def __post_init__(self) -> None:
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise ValueError(f"child.index must be an int >= 0, got {self.index!r}.")
        qty = _decimal("child.qty", self.qty)
        assert qty is not None  # noqa: S101
        object.__setattr__(self, "qty", qty)
        price = _decimal("child.price", self.price, optional=True)
        order_type = _enum(OrderType, "order_type", self.order_type)
        if order_type is OrderType.LIMIT and price is None:
            raise ValueError("a LIMIT child needs a price.")
        if order_type is OrderType.MARKET and price is not None:
            raise ValueError("a MARKET child must have no price.")
        object.__setattr__(self, "price", price)
        object.__setattr__(self, "order_type", order_type)
        object.__setattr__(self, "tif", _enum(TimeInForce, "tif", self.tif))

    def to_dict(self) -> dict[str, Any]:
        """The child document."""
        return {
            "index": self.index,
            "qty": str(self.qty),
            "price": _money(self.price),
            "order_type": self.order_type.value,
            "tif": self.tif.value,
        }


@dataclass(frozen=True)
class ChildState:
    """The service's reconciled state of one attempted child; never an estimate."""

    index: int
    client_order_id: str
    qty: Decimal
    price: Decimal | None
    status: OrderStatus
    filled_qty: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise ValueError(f"state.index must be an int >= 0, got {self.index!r}.")
        object.__setattr__(self, "client_order_id", _text("client_order_id", self.client_order_id))
        for name in ("qty", "filled_qty"):
            value = _decimal(name, getattr(self, name))
            assert value is not None  # noqa: S101
            object.__setattr__(self, name, value)
        object.__setattr__(self, "price", _decimal("price", self.price, optional=True))
        object.__setattr__(self, "status", _enum(OrderStatus, "status", self.status))

    def to_dict(self) -> dict[str, Any]:
        """The child-state document."""
        return {
            "index": self.index,
            "client_order_id": self.client_order_id,
            "qty": str(self.qty),
            "price": _money(self.price),
            "status": self.status.value,
            "filled_qty": str(self.filled_qty),
        }


@dataclass(frozen=True)
class ParentState:
    """Everything ``decide`` may know about the parent's progress; no connector is in it."""

    parent: ParentOrder
    attempt: int
    children: tuple[ChildState, ...]
    filled_qty: Decimal
    remaining_qty: Decimal
    next_index: int

    def __post_init__(self) -> None:
        if not isinstance(self.parent, ParentOrder):
            raise TypeError("state.parent must be a ParentOrder.")
        if isinstance(self.attempt, bool) or not isinstance(self.attempt, int) or self.attempt < 1:
            raise ValueError(f"state.attempt must be an int >= 1, got {self.attempt!r}.")
        children = tuple(self.children)
        if any(not isinstance(item, ChildState) for item in children):
            raise TypeError("state.children must contain ChildState instances.")
        object.__setattr__(self, "children", children)
        for name in ("filled_qty", "remaining_qty"):
            value = _decimal(name, getattr(self, name))
            assert value is not None  # noqa: S101
            object.__setattr__(self, name, value)
        if (
            isinstance(self.next_index, bool)
            or not isinstance(self.next_index, int)
            or self.next_index < 0
        ):
            raise ValueError(f"state.next_index must be an int >= 0, got {self.next_index!r}.")

    def to_dict(self) -> dict[str, Any]:
        """The state document."""
        return {
            "parent": self.parent.to_dict(),
            "attempt": self.attempt,
            "children": [item.to_dict() for item in self.children],
            "filled_qty": str(self.filled_qty),
            "remaining_qty": str(self.remaining_qty),
            "next_index": self.next_index,
        }


@dataclass(frozen=True)
class Snapshot:
    """The immutable input of one decision: clock, constraints, touch, bars, reference price.

    A quote strictly after ``at`` is refused by the model (the source must never hand the
    algorithm a future reading); history must be strictly ordered and strictly before ``at``.
    A quote exactly at ``at`` is the same reading and is kept: the injected clock is shared by
    the runtime and the service, so equality is the normal case on the fake.
    """

    at: datetime
    constraints: Constraints
    quote: Quote | None
    history: tuple[Bar, ...]
    reference_price: Decimal | None

    def __post_init__(self) -> None:
        at = _datetime("snapshot.at", self.at)
        assert at is not None  # noqa: S101
        object.__setattr__(self, "at", at)
        if not isinstance(self.constraints, Constraints):
            raise TypeError("snapshot.constraints must be Constraints.")
        if self.quote is not None:
            if not isinstance(self.quote, Quote):
                raise TypeError("snapshot.quote must be a Quote or None.")
            if self.quote.at > at:
                raise ValueError(
                    f"snapshot.quote.at {self.quote.at!r} is after the snapshot at {at!r}."
                )
        bars: list[Bar] = []
        previous: datetime | None = None
        for item in tuple(self.history):
            if not isinstance(item, tuple) or len(item) != 3:
                raise TypeError("snapshot.history items must be (at, close, volume) tuples.")
            bar_at = _datetime("history.at", item[0])
            assert bar_at is not None  # noqa: S101
            close = _decimal("history.close", item[1])
            volume = _decimal("history.volume", item[2])
            assert close is not None  # noqa: S101
            assert volume is not None  # noqa: S101
            if bar_at >= at:
                raise ValueError(f"snapshot.history bar {bar_at!r} is not before {at!r}.")
            if previous is not None and bar_at <= previous:
                raise ValueError("snapshot.history must be strictly ordered by bar end.")
            previous = bar_at
            bars.append((bar_at, close, volume))
        object.__setattr__(self, "history", tuple(bars))
        reference = _decimal("reference_price", self.reference_price, optional=True)
        if reference is not None and reference <= 0:
            raise ValueError(f"reference_price must be > 0, got {reference}.")
        object.__setattr__(self, "reference_price", reference)

    def to_dict(self) -> dict[str, Any]:
        """The snapshot document; bars are ``[at, close, volume]`` with strings for money."""
        return {
            "at": iso_z(self.at),
            "constraints": self.constraints.to_dict(),
            "quote": None if self.quote is None else self.quote.to_dict(),
            "history": [
                [iso_z(bar_at), str(close), str(volume)] for bar_at, close, volume in self.history
            ],
            "reference_price": _money(self.reference_price),
        }


@dataclass(frozen=True)
class Send:
    """The next unsent slice, resolved."""

    child: Child

    def __post_init__(self) -> None:
        if not isinstance(self.child, Child):
            raise TypeError("Send.child must be a Child.")

    def to_dict(self) -> dict[str, Any]:
        """The decision document."""
        return {"decision": "send", "child": self.child.to_dict()}


@dataclass(frozen=True)
class Wait:
    """Wait until ``until``; it must be after the snapshot's ``at`` or it cannot progress."""

    until: datetime

    def __post_init__(self) -> None:
        until = _datetime("wait.until", self.until)
        assert until is not None  # noqa: S101
        object.__setattr__(self, "until", until)

    def to_dict(self) -> dict[str, Any]:
        """The decision document."""
        return {"decision": "wait", "until": iso_z(self.until)}


@dataclass(frozen=True)
class Finish:
    """The sending phase is over; the runtime reconciles and decides the terminal state."""

    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "reason", _text("finish.reason", self.reason))

    def to_dict(self) -> dict[str, Any]:
        """The decision document."""
        return {"decision": "finish", "reason": self.reason}


@dataclass(frozen=True)
class Refuse:
    """Stop before any submit; ``code`` is an ``EXEC_*`` code and names the reason."""

    code: str
    message: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text("refuse.code", self.code))
        object.__setattr__(self, "message", _text("refuse.message", self.message))

    def to_dict(self) -> dict[str, Any]:
        """The decision document."""
        return {"decision": "refuse", "code": self.code, "message": self.message}


#: The closed union of Spec 35 section 3: exactly four values, no connector handle in any.
Decision = Send | Wait | Finish | Refuse
