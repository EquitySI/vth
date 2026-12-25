"""The DNSE OpenAPI wire mapping: signing, parsing, statuses, errors and the fills cursor.

DNSE sends numbers as JSON numbers. ``loads`` parses every fraction straight into ``Decimal``
(never through ``float``) and every integer as ``int``; ``dec`` turns either into ``Decimal``.
Venue identifiers (order ids, sub-account ids, codes) stay strings.

This module is pure: no ``httpx``, no clock, no disk, no randomness, and the **only** definition
of ``sign``, every ``parse_*``, ``map_error``, the fills cursor and the host data (Spec 34,
section 6, behaviour 27).

Units (NOTES.md "Field mapping"): trading endpoints (orders, executions, ppse, balances,
positions) speak VND; market-data endpoints (``/price/{symbol}/secdef`` and
``/price/{symbol}/quotes/latest``) speak thousands of VND, so a market-data price is multiplied by
``MARKET_DATA_PRICE_SCALE``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any
from urllib.parse import quote

from vector_trading.connectors.errors import (
    AuthFailed,
    ConnectorConfigError,
    ConnectorError,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    Environment,
    Fill,
    Instrument,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    Side,
)
from vector_trading.connectors.reconcile_text import RECONCILE_WITH

__all__ = [
    "ALGORITHM",
    "DATE_HEADER",
    "HOSTS",
    "LOT_SIZE",
    "MARKERS",
    "MARKETS",
    "MARKET_DATA_PRICE_SCALE",
    "ORDER_STATUSES",
    "PRODUCTION_HOST",
    "SANDBOX_HOST",
    "TICK_SIZE",
    "Band",
    "OrderFill",
    "TradingSession",
    "dec",
    "fill_id",
    "fills_cursor",
    "instrument",
    "is_open",
    "loads",
    "map_status",
    "order_fill",
    "order_side",
    "order_state",
    "parse_cursor",
    "parse_fills",
    "parse_quote",
    "parse_time",
    "position",
    "position_rows",
    "sign",
    "unlisted",
]

#: ``marketId`` of the three cash-equity exchanges -> the normalized market name.
MARKETS: dict[str, str] = {"STO": "hose", "STX": "hnx", "UPX": "upcom"}

#: Round lot on the G1 (round-lot) board of all three exchanges.
LOT_SIZE = Decimal("100")

#: The coarsest price step of every HOSE tier (10 / 50 / 100 VND) and the HNX/UPCoM step
#: (100 VND). A multiple of it is valid at any price, so the local check never passes an
#: off-tick price; finer HOSE prices below 50,000 VND are refused locally (NOTES.md).
TICK_SIZE = Decimal("100")

#: HOSE caps one order at 500,000 shares. HNX/UPCoM caps are not in the pinned source, so they
#: carry 0 ("no local cap") and the venue enforces its own.
MAX_QTY: dict[str, Decimal] = {
    "hose": Decimal("500000"),
    "hnx": Decimal("0"),
    "upcom": Decimal("0"),
}

#: secdef prices are quoted in thousands of VND; orders are in VND.
MARKET_DATA_PRICE_SCALE = Decimal("1000")

#: DNSE ``orderStatus`` words of NORMAL orders -> the normalized status. Anything else is UNKNOWN.
#: ``PendingReplace`` and ``PendingCancel`` stay UNKNOWN: the order may still fill, so it stays
#: visible in ``open_orders`` for reconciliation instead of being guessed.
ORDER_STATUSES: dict[str, OrderStatus] = {
    "Pending": OrderStatus.PENDING,
    "PendingNew": OrderStatus.PENDING,
    "New": OrderStatus.NEW,
    "PartiallyFilled": OrderStatus.PARTIALLY_FILLED,
    "Filled": OrderStatus.FILLED,
    "Canceled": OrderStatus.CANCELED,
    "Cancelled": OrderStatus.CANCELED,
    "Rejected": OrderStatus.REJECTED,
    "Expired": OrderStatus.EXPIRED,
    "DoneForDay": OrderStatus.EXPIRED,
    "PendingReplace": OrderStatus.UNKNOWN,
    "PendingCancel": OrderStatus.UNKNOWN,
}

_OPEN = (
    OrderStatus.PENDING,
    OrderStatus.NEW,
    OrderStatus.PARTIALLY_FILLED,
    OrderStatus.UNKNOWN,
)
_SIDES = {"NB": Side.BUY, "NS": Side.SELL}
#: ``orderType`` words with a normalized limit/market meaning. ``ATO``/``ATC`` (session
#: auctions) and anything else have no core equivalent: they keep LIMIT as the safe normalized
#: value and put the raw word in ``reject_reason`` instead of being silently treated as a
#: venue-known limit order.
_LIMIT_ORDER_TYPES = {"LO", "PLO"}
_MARKET_ORDER_TYPES = {"MOK", "MAK", "MTL"}


def loads(text: str | bytes) -> Any:
    """Decode a DNSE body; fractions become ``Decimal``, never ``float``."""
    return json.loads(text, parse_float=Decimal)


def dec(value: Any, name: str) -> Decimal:
    """A venue number as a finite ``Decimal``: from ``int``, ``Decimal`` or a numeric string.

    Anything else, NaN and Infinity included, is a ``ValueError`` that names the field and never
    its value.
    """
    number: Decimal | None = None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int) and not isinstance(value, bool):
        number = Decimal(value)
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            number = None
    if number is None or not number.is_finite():
        raise ValueError(f"DNSE field '{name}' is not a number.")
    return number


def parse_time(value: Any) -> datetime:
    """``2026-03-24T03:15:22.226297778Z`` (nanoseconds allowed) as aware UTC."""
    if not isinstance(value, str) or not value:
        raise ValueError("DNSE timestamp is missing.")
    text = value.strip().replace("Z", "+00:00")
    head, sep, tail = text.partition(".")
    if sep:
        # The fraction starts with digits; the zone follows it (+00:00, +07:00 or empty).
        match = re.match(r"(\d+)(.*)", tail)
        if match is not None:
            digits, zone = match.groups()
            text = f"{head}.{digits[:6].ljust(6, '0')}{zone}"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("DNSE timestamp is not a time.") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def order_side(raw: Any) -> Side:
    """``NB``/``NS`` -> BUY/SELL."""
    side = _SIDES.get(str(raw))
    if side is None:
        raise ValueError("DNSE order side is neither NB nor NS.")
    return side


def is_open(status: OrderStatus) -> bool:
    """Whether ``open_orders`` must return an order in this status."""
    return status in _OPEN


def map_status(raw: object) -> OrderStatus:
    """Normalize a DNSE ``orderStatus``; anything unlisted is ``UNKNOWN``, never guessed."""
    return ORDER_STATUSES.get(str(raw), OrderStatus.UNKNOWN)


@dataclass(frozen=True)
class Band:
    """The day's price band of one symbol from ``secdef``, in VND."""

    symbol: str
    floor: Decimal
    ceiling: Decimal
    reference: Decimal
    halted: bool

    @classmethod
    def from_secdef(cls, symbol: str, payload: Any) -> Band | None:
        """The round-lot (G1) row of a secdef response; ``None`` when there is none."""
        rows = payload if isinstance(payload, list) else [payload]
        for row in rows:
            if not isinstance(row, dict) or row.get("symbol") != symbol:
                continue
            if row.get("boardId") not in (None, "G1"):
                continue
            halted = row.get("securityStatus") == "HALT" or (
                row.get("symbolTradingSanctionStatusCode") in ("SUS", "DTL")
            )
            floor, ceiling, reference = (
                row.get("floorPrice"),
                row.get("ceilingPrice"),
                row.get("basicPrice"),
            )
            if floor is None or ceiling is None or reference is None:
                return None
            return cls(
                symbol=symbol,
                floor=dec(floor, "floorPrice") * MARKET_DATA_PRICE_SCALE,
                ceiling=dec(ceiling, "ceilingPrice") * MARKET_DATA_PRICE_SCALE,
                reference=dec(reference, "basicPrice") * MARKET_DATA_PRICE_SCALE,
                halted=halted,
            )
        return None

    def contains(self, price: Decimal) -> bool:
        """Whether ``price`` lies inside ``[floor, ceiling]``."""
        return self.floor <= price <= self.ceiling


class TradingSession:
    """The minted ``tradingToken`` and its expiry. The value never reaches a repr or a log."""

    __slots__ = ("_token", "expires_at")

    def __init__(self, token: str, expires_at: datetime) -> None:
        self._token = token
        self.expires_at = expires_at

    def live(self, now: datetime) -> bool:
        """Whether the token is still inside its 8 h window."""
        return now < self.expires_at

    def header(self) -> dict[str, str]:
        """The ``trading-token`` header of a trading request."""
        return {"trading-token": self._token}

    def holds(self, text: str) -> bool:
        """Whether ``text`` contains the token or is a fragment of it.

        Used to keep venue messages and codes secret-free; a partial token is still a leak.
        """
        if not self._token or not text:
            return False
        return self._token in text or (len(text) >= 8 and text in self._token)

    def export(self) -> str:
        """The token itself, for the encrypted account document only (Spec 33 D7)."""
        return self._token

    def __repr__(self) -> str:
        return f"TradingSession(token=<redacted>, expires_at={self.expires_at.isoformat()})"

    __str__ = __repr__


def instrument(row: Any) -> Instrument | None:
    """One ``/market/instruments`` row; ``None`` unless it is a stock on HOSE, HNX or UPCoM."""
    if not isinstance(row, dict):
        return None
    market = MARKETS.get(str(row.get("marketId")))
    symbol = row.get("symbol")
    if market is None or row.get("securityGroupId") != "ST" or not isinstance(symbol, str):
        return None
    if not symbol.strip():
        return None
    return Instrument(
        symbol=symbol,
        base=symbol,
        quote="VND",
        kind="stock",
        market=market,
        tick_size=TICK_SIZE,
        step_size=LOT_SIZE,
        min_qty=LOT_SIZE,
        max_qty=MAX_QTY[market],
        min_notional=Decimal("0"),
    )


def unlisted(symbol: str, tick: Decimal, lot: Decimal) -> Instrument:
    """A stock the sandbox does not list: the profile's ``tick`` and ``lot``, exchange unknown.

    ``max_qty`` 0 is "no local cap": the cap of an exchange cannot be applied without knowing it.
    """
    return Instrument(
        symbol=symbol,
        base=symbol,
        quote="VND",
        kind="stock",
        market="unknown",
        tick_size=tick,
        step_size=lot,
        min_qty=lot,
        max_qty=Decimal("0"),
        min_notional=Decimal("0"),
    )


#: The names DNSE lists positions under: ``positions`` in the pinned document, ``deals`` in the
#: sandbox's answers.
_POSITION_NAMES = ("positions", "deals")


def position_rows(payload: Any) -> list[Any]:
    """The rows of a ``/positions`` answer, listed as ``positions`` or as ``deals``.

    An answer with neither name, with a name that holds no list, or with rows under both is a
    ``ValueError``: an unread holding is never shown as no holding.
    """
    found = (
        {name: payload[name] for name in _POSITION_NAMES if name in payload}
        if isinstance(payload, dict)
        else {}
    )
    if not found:
        raise ValueError("the answer lists neither 'positions' nor 'deals'.")
    for name, rows in found.items():
        if not isinstance(rows, list):
            raise ValueError(f"'{name}' is not a list.")
    filled = [rows for rows in found.values() if rows]
    if len(filled) > 1:
        raise ValueError("the answer has rows under both 'positions' and 'deals'.")
    return filled[0] if filled else []


def position(row: Any) -> Position | None:
    """One STOCK position with the venue's mark; closed or empty positions are ``None``.

    A row that is not an object, or an open one without a symbol, a quantity or a cost price, is a
    ``ValueError``: no number is guessed.
    """
    if not isinstance(row, dict):
        raise ValueError("a position row is not an object.")
    if row.get("status") == "CLOSED" or row.get("marketType") not in (None, "STOCK"):
        return None
    symbol = row.get("symbol")
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("DNSE field 'symbol' is missing.")
    qty = dec(row.get("openQuantity"), "openQuantity")
    if qty < 0:
        raise ValueError("DNSE field 'openQuantity' is negative.")
    if qty == 0:
        return None
    if row.get("side") == "NS":
        qty = -qty
    cost = dec(row.get("costPrice"), "costPrice")
    if cost < 0:
        raise ValueError("DNSE field 'costPrice' is negative.")
    raw_mark = row.get("marketPrice")
    mark: Decimal | None = None
    if raw_mark is not None:
        mark = dec(raw_mark, "marketPrice")
        if mark <= 0:
            mark = None
    return Position(
        symbol=symbol,
        qty=qty,
        avg_price=cost,
        market_price=mark,
        market_value=None if mark is None else qty * mark,
    )


#: DNSE market-data timestamps (``quotes/latest``, ``secdef``) are GMT+7 without an offset.
_VENUE_ZONE = timezone(timedelta(hours=7))


def _quote_time(value: Any) -> datetime | None:
    """``2026-05-27 09:49:01.001`` (GMT+7) as aware UTC, or ``None`` when it is unusable."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_VENUE_ZONE)
    return parsed.astimezone(UTC)


def _best_level(levels: Any, *, highest: bool) -> tuple[Decimal, Decimal] | None:
    """The best price of one depth side and the quantity at that level.

    The venue's array order is not trusted: a bid side's best price is its highest and an offer
    side's is its lowest. A malformed level makes the whole side unusable (``None``) rather than
    letting a skipped level hide the true best.
    """
    if not isinstance(levels, list) or not levels:
        return None
    best: tuple[Decimal, Decimal] | None = None
    for row in levels:
        if not isinstance(row, dict):
            return None
        try:
            price = dec(row.get("price"), "price")
            quantity = dec(row.get("quantity"), "quantity")
        except ValueError:
            return None
        if best is None or (price > best[0] if highest else price < best[0]):
            best = (price, quantity)
    return best


def parse_quote(symbol: str, payload: Any, *, at: datetime) -> Quote | None:
    """One G1 ``quotes/latest`` depth row as a ``Quote``, or ``None`` when it has no book.

    ``bid`` and ``offer`` are price levels; the touch is the highest bid and the lowest offer
    with the quantity at that level. Prices are thousands of VND like every DNSE market-data
    price and are scaled to VND here; ``time`` is GMT+7 and becomes ``Quote.at``, with ``at``
    only the fallback for a row without one. Nothing is repaired: an inverted or non-positive
    touch is returned as the venue reported it and refused by the executor.
    """
    rows = payload.get("quotes") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    row = next(
        (
            item
            for item in rows
            if isinstance(item, dict)
            and item.get("symbol") == symbol
            and item.get("boardId") in (None, "G1")
        ),
        None,
    )
    if row is None:
        return None
    bid = _best_level(row.get("bid"), highest=True)
    ask = _best_level(row.get("offer"), highest=False)
    if bid is None or ask is None:
        return None
    return Quote(
        symbol=symbol,
        bid=bid[0] * MARKET_DATA_PRICE_SCALE,
        ask=ask[0] * MARKET_DATA_PRICE_SCALE,
        bid_size=bid[1],
        ask_size=ask[1],
        at=_quote_time(row.get("time")) or at,
    )


def order_state(
    row: dict[str, Any],
    client_order_id: str,
    clean: Callable[[Any], str | None] | None = None,
) -> OrderState:
    """One NORMAL STOCK order from the order book, detail or cancel response.

    The core ``OrderType`` has no ``UNKNOWN`` member. An unrecognised DNSE ``orderType`` is
    normalized to ``LIMIT`` (the safest value: its price is kept and it is never assumed to
    have filled) and the raw word is written to ``reject_reason`` so the order stays visibly
    unresolved in ``open_orders`` instead of being silently relabelled. ``clean`` is the
    connector's secret scrubber: the final ``reject_reason`` (error text plus any raw type word)
    passes through it so no venue string reaches an error or a log unsanitized.
    """
    status = map_status(row.get("orderStatus"))
    average = dec(row.get("averagePrice", 0), "averagePrice")
    filled = dec(row.get("fillQuantity", 0), "fillQuantity")
    raw_type = str(row.get("orderType"))
    unknown_type: str | None = None
    if raw_type in _LIMIT_ORDER_TYPES:
        order_type = OrderType.LIMIT
    elif raw_type in _MARKET_ORDER_TYPES:
        order_type = OrderType.MARKET
    else:
        order_type = OrderType.LIMIT
        unknown_type = raw_type
    error = row.get("error")
    reason = str(error) if status is OrderStatus.REJECTED and error else None
    if unknown_type is not None:
        note = f"unrecognised DNSE orderType '{unknown_type}'"
        reason = note if reason is None else f"{note}; {reason}"
    if clean is not None:
        reason = clean(reason)
    return OrderState(
        client_order_id=client_order_id,
        venue_order_id=str(row.get("id")),
        symbol=str(row.get("symbol")),
        side=order_side(row.get("side")),
        type=order_type,
        qty=dec(row.get("quantity"), "quantity"),
        filled_qty=filled,
        avg_fill_price=average if filled > 0 and average > 0 else None,
        limit_price=dec(row["price"], "price") if order_type is OrderType.LIMIT else None,
        status=status,
        updated_at=parse_time(row.get("modifiedDate") or row.get("createdDate")),
        reject_reason=reason,
    )


def fill_id(venue_order_id: str, cumulative: Decimal) -> str:
    """A fill is identified by its order and the cumulative quantity it brought the order to."""
    return f"{venue_order_id}-{cumulative.normalize():f}"


def parse_fills(payload: dict[str, Any], client_order_id: str) -> list[Fill]:
    """The fills of one ``/executions/{orderId}`` answer: every report that added quantity."""
    venue_order_id = str(payload.get("id"))
    reports = payload.get("reports") or []
    fills: dict[str, Fill] = {}
    for report in reports:
        if not isinstance(report, dict):
            continue
        last = dec(report.get("lastQuantity", 0), "lastQuantity")
        if last <= 0:
            continue
        cumulative = dec(report.get("fillQuantity", 0), "fillQuantity")
        price = dec(report.get("lastPrice", 0), "lastPrice")
        rate = dec(report.get("feeRate", payload.get("feeRate", 0)), "feeRate")
        identifier = fill_id(venue_order_id, cumulative)
        fills[identifier] = Fill(
            fill_id=identifier,
            client_order_id=client_order_id,
            symbol=str(payload.get("symbol")),
            side=order_side(payload.get("side")),
            qty=last,
            price=price,
            fee=last * price * rate,
            fee_currency="VND",
            at=parse_time(report.get("modifiedDate") or report.get("createdDate")),
        )
    return list(fills.values())


@dataclass(frozen=True)
class OrderFill(Fill):
    """A fill taken from the order itself, for a venue that lists no executions.

    ``price`` and ``fee`` are ``None`` when the order carries no average price. The document marks
    it with ``source: "order"``; a fill from an execution report has no such key.
    """

    price: Decimal | None  # type: ignore[assignment]
    fee: Decimal | None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        price, fee = self.price, self.fee
        for name in ("price", "fee"):  # the base class takes no unknown amount
            if getattr(self, name) is None:
                object.__setattr__(self, name, Decimal("0"))
        super().__post_init__()
        object.__setattr__(self, "price", price)
        object.__setattr__(self, "fee", fee)

    def to_dict(self) -> dict[str, Any]:
        """The fill document plus ``source``; an unknown price and its fee are ``null``."""
        return {**super().to_dict(), "source": "order"}


def order_fill(
    detail: dict[str, Any], venue_order_id: str, client_order_id: str
) -> OrderFill | None:
    """The one fill of a finished order, from its detail; ``None`` while the order can still trade.

    The detail carries only totals, so a fill per partial step would count the same shares twice:
    the order is reported once, when it is final, with everything it filled at its average price.
    A detail of another order, more filled than ordered, or a value that is not a number is a
    ``ValueError``.
    """
    if str(detail.get("id")) != venue_order_id:
        raise ValueError("the order detail is of another order.")
    filled = dec(detail.get("fillQuantity"), "fillQuantity")
    ordered = dec(detail.get("quantity"), "quantity")
    if filled < 0 or filled > ordered:
        raise ValueError("DNSE field 'fillQuantity' is outside the order quantity.")
    status = map_status(detail.get("orderStatus"))
    if is_open(status) or filled == 0:
        return None
    if status is OrderStatus.FILLED and filled != ordered:
        return None  # the totals have not caught up with the status yet
    raw_price = detail.get("averagePrice")
    average = Decimal("0") if raw_price is None else dec(raw_price, "averagePrice")
    if average < 0:
        raise ValueError("DNSE field 'averagePrice' is negative.")
    rate = dec(detail.get("feeRate", 0), "feeRate")
    price = average if average > 0 else None
    return OrderFill(
        fill_id=fill_id(venue_order_id, filled),
        client_order_id=client_order_id,
        symbol=str(detail.get("symbol")),
        side=order_side(detail.get("side")),
        qty=filled,
        price=price,
        fee=None if price is None else filled * price * rate,
        fee_currency="VND",
        at=parse_time(detail.get("modifiedDate") or detail.get("createdDate")),
    )


__all__ += [
    "OTP_NOT_REGISTERED",
    "QUOTA_USED_UP",
    "Context",
    "is_otp_not_registered",
    "is_rate_limited",
    "map_error",
    "retry_after",
]

#: The venue code DNSE uses for "otpType is not registered for this account".
OTP_NOT_REGISTERED = "OA-100"
#: The code of HTTP 403 when the day's quota of an endpoint is used up (NOTES.md, "Rate limits").
QUOTA_USED_UP = "OA-401"
_SYSTEM_ERROR = "OA-009"


class Context(Enum):
    """What the failing request was doing; the same HTTP status means different things."""

    SIGNED_READ = "signed_read"
    CREDENTIALS = "credentials"
    SEND_OTP = "send_otp"
    TRADING_TOKEN = "trading_token"  # noqa: S105 - a context name
    SUBMIT = "submit"
    CANCEL = "cancel"


def retry_after(headers: Any, now: datetime) -> float:
    """Seconds to wait: ``Retry-After``, else ``X-Ratelimit-Reset`` (epoch seconds), else 1."""
    raw = headers.get("retry-after")
    if raw:
        try:
            return max(float(raw), 1.0)
        except ValueError:
            pass
    reset = headers.get("x-ratelimit-reset")
    if reset:
        try:
            return max(float(reset) - now.timestamp(), 1.0)
        except ValueError:
            pass
    return 1.0


def is_otp_not_registered(code: str | None, message: str | None) -> bool:
    """Whether the venue said the chosen OTP method is not registered on the account."""
    return code == OTP_NOT_REGISTERED or "not registered" in (message or "")


def is_rate_limited(status: int, code: str | None) -> bool:
    """Whether DNSE refused a request for its limits, and not for the key or the trading token.

    HTTP 429, or HTTP 403 with ``OA-401``. A 401 with that code, and a 403 with another code or
    none, stay a refused key.
    """
    return status == 429 or (status == 403 and code == QUOTA_USED_UP)


def _rate_limited(*, status: int, context: Context, where: str, retry: float) -> RateLimited:
    """The rate-limit error; for an order or a cancel it says that vth does not send it again."""
    text = f"DNSE rate limit reached for {where}"
    wait: float | None = retry
    if status == 429:
        text += " (HTTP 429)."
    else:
        text += (
            f": the daily quota of this request is used up (HTTP 403, {QUOTA_USED_UP}). "
            "The API key is not refused."
        )
        if retry <= 1.0:  # no usable header: DNSE does not publish when the day's count ends
            wait = None
    pause = "Wait until DNSE's 24 hours are over" if wait is None else f"Wait {wait:.0f} s"
    if context is Context.SUBMIT:
        text += (
            f" vth does not send the order again by itself. {pause}, then reconcile at DNSE "
            f"{RECONCILE_WITH}"
        )
    elif context is Context.CANCEL:
        text += (
            f" vth does not send the cancel again by itself. {pause}, then look at open_orders "
            "and cancel again if the order is still open."
        )
    else:
        text += f" {pause} and retry."
    return RateLimited(text, retry_after=wait)


def map_error(
    *,
    status: int,
    code: str | None,
    venue_message: str | None,
    context: Context,
    account: str,
    retry: float,
) -> ConnectorError:
    """The core error for one failed DNSE response; ``account`` is ``<connector>:<name>``."""
    details: dict[str, Any] = {}
    if venue_message:
        details["venue_message"] = venue_message
    where = f"account '{account}'"
    if is_rate_limited(status, code):
        return _rate_limited(status=status, context=context, where=where, retry=retry)
    if status >= 500 or code == _SYSTEM_ERROR:
        unavailable = f"DNSE is unavailable for {where} (HTTP {status}, {code or 'no code'})"
        if context in (Context.SUBMIT, Context.CANCEL):
            unavailable += f"; the outcome is unknown. Reconcile at DNSE {RECONCILE_WITH}"
        else:
            unavailable += ". Retry later."
        return VenueUnavailable(unavailable, retry_after=retry)
    if context is Context.TRADING_TOKEN:
        if is_otp_not_registered(code, venue_message):
            return AuthFailed(
                f"DNSE refused the OTP method for {where}: otpType is not registered for this "
                "account. Choose the method registered in the DNSE app (email_otp or smart_otp), "
                "or register it there first.",
                details={"venue_code": code or "", "field": "otp_type"},
            )
        return AuthFailed(
            f"DNSE rejected the one-time code for {where} ({code or f'HTTP {status}'}). "
            "Request a new code and submit the step again.",
            details={"venue_code": code or ""},
        )
    if status in (401, 403):
        return AuthFailed(
            f"DNSE refused the API key or request signature for {where} (HTTP {status}). "
            "Check the API key and secret of this environment and the machine clock.",
            details={"venue_code": code or ""},
        )
    if context is Context.SEND_OTP:
        return AuthFailed(
            f"DNSE did not send the email OTP for {where} ({code or f'HTTP {status}'}). "
            "Email OTP works only when the account's second factor is Email OTP; otherwise "
            "choose smart_otp and enter the code from the DNSE app.",
            details={"venue_code": code or ""},
        )
    if context is Context.SUBMIT:
        return OrderRejected(
            f"DNSE rejected the order for {where} ({code or f'HTTP {status}'}). "
            "Check the order against the venue rules and the buying power.",
            venue_code=code or f"HTTP-{status}",
            retryable=False,
            details=details,
        )
    if context is Context.CANCEL:
        refused = UnknownOrderState(
            f"DNSE refused the cancel for {where} ({code or f'HTTP {status}'}). "
            "Reconcile with open_orders and fills_since."
        )
        refused.details.update(details)
        return refused
    if status == 404:
        return ConnectorConfigError(
            f"DNSE does not know the requested resource for {where} (HTTP 404). "
            "Check the symbol or sub-account.",
            details={"venue_code": code or "", **details},
        )
    return ConnectorConfigError(
        f"DNSE refused the request for {where} ({code or f'HTTP {status}'}). "
        "Check the account options and the symbol.",
        details={"venue_code": code or "", **details},
    )


#: DNSE runs its sandbox and production on different hosts, so no marker is needed (C13).
#: Source: https://developers.dnse.com.vn/docs/guide/sandbox/ (NOTES.md, "Base URLs").
SANDBOX_HOST = "sb-openapi.dnse.com.vn"
PRODUCTION_HOST = "openapi.dnse.com.vn"
HOSTS: dict[Environment, tuple[str, ...]] = {
    Environment.SANDBOX: (SANDBOX_HOST,),
    Environment.LIVE: (PRODUCTION_HOST,),
}

#: No marker: the two environments have distinct hosts (C13).
MARKERS: dict[str, str] = {}

DATE_HEADER = "X-Aux-Date"
ALGORITHM = "hmac-sha256"
_CURSOR = re.compile(r"^dnse1\|(?P<at>[0-9T:.\-]+Z)\|(?P<fill>[0-9A-Za-z_.]+-[0-9.]+)$")


def sign(secret: str, method: str, path: str, date_value: str, nonce: str) -> str:
    """The URL-quoted base64 HMAC-SHA256 of DNSE's signing string (NOTES.md, "Signing").

    ``path`` is the URL path without the query string.
    """
    message = (
        f"(request-target): {method.lower()} {path}\n"
        f"{DATE_HEADER.lower()}: {date_value}\n"
        f"nonce: {nonce}"
    )
    digest = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
    return quote(base64.b64encode(digest).decode(), safe="")


def fill_key(fill: Fill) -> tuple[str, str]:
    """The ordering key of one fill: its timestamp text, then its fill id."""
    stamp = fill.at.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return (stamp, fill.fill_id)


def fills_cursor(fill: Fill) -> str:
    """The resume token after ``fill``: ``dnse1|<at>|<fill id>``."""
    stamp, identifier = fill_key(fill)
    return f"dnse1|{stamp}|{identifier}"


def parse_cursor(cursor: str) -> tuple[str, str]:
    """Parse a cursor this connector issued; anything else is ``CONNECTOR_CONFIG``."""
    match = _CURSOR.match(cursor)
    if match is None:
        raise ConnectorConfigError(
            "fills cursor is not one the DNSE connector issued. "
            "Pass the cursor of the previous page, or none to start.",
            field="cursor",
        )
    return match["at"], match["fill"]
