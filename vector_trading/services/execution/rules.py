"""The hard rules of an execution profile (Spec 44 section 10): the names only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from vector_trading.connectors.models import Constraints, Quote, Side

__all__ = ["Fill", "Work", "WorkOrder"]


@dataclass(frozen=True)
class Fill:
    at: datetime
    qty: Decimal


@dataclass(frozen=True)
class WorkOrder:
    client_order_id: str
    sent_at: datetime
    qty: Decimal
    price: Decimal
    value_price: Decimal | None
    state: str
    filled: Decimal = Decimal(0)
    fills: tuple[Fill, ...] = ()


@dataclass(frozen=True)
class Work:
    at: datetime
    side: Side
    qty: Decimal
    limit_price: Decimal | None
    constraints: Constraints
    quote: Quote | None
    orders: tuple[WorkOrder, ...] = ()
