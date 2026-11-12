"""Core domain types for VectorTrading."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    LIMIT_PASSIVE = "LIMIT_PASSIVE"
    ATO = "ATO"  # Vietnam Market Opening Auction
    ATC = "ATC"  # Vietnam Market Closing Auction


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class Order:
    client_id: str
    symbol: str
    side: OrderSide
    qty: int
    order_type: OrderType
    price: Optional[float] = None
    created_at: Optional[datetime] = None


@dataclass(frozen=True)
class Fill:
    fill_id: str
    client_id: str
    symbol: str
    side: OrderSide
    qty: int
    price: float
    fee: float = 0.0
    tax: float = 0.0
    timestamp: Optional[datetime] = None


@dataclass
class Position:
    symbol: str
    quantity: int = 0
    avg_price: float = 0.0
    market_price: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0


@dataclass
class AccountBalance:
    total_equity: float
    cash: float
    settled_cash: float
    margin_used: float = 0.0
    margin_available: float = 0.0


@dataclass
class ShareLot:
    symbol: str
    quantity: int
    purchase_time: datetime
    settled_time: datetime
    cost_basis: float
