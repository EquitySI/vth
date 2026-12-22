"""The Binance spot wire mapping: signing, parsing, statuses, errors and the fills cursor.

Binance sends every price, quantity and balance as a JSON string. The connector parses the body
with ``parse_float=Decimal``, so even a bare JSON number reaches ``dec()`` as a ``Decimal`` and
never as a ``float``. Nothing here decides whether an order is allowed (core, C7); it only maps.

This module is pure: no ``httpx``, no clock, no disk, no randomness. It is the **only**
definition of ``sign``, every ``parse_*``, ``map_status``, ``map_error``, the fills cursor and the
host and marker data (Spec 34, section 6, behaviour 27). The sandbox half and the external live
half import it; neither may copy a line of it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from vector_trading.connectors.errors import (
    AccountHalted,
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
    Quote,
    Side,
    TimeInForce,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "STATUS_MAP",
    "dec",
    "map_status",
    "ms_to_dt",
    "parse_fill",
    "parse_instrument",
    "parse_order_state",
    "parse_quote",
    "plain",
    "venue_client_order_id",
]

#: Binance order status word -> normalized status. A word not listed here is ``UNKNOWN``.
#: ``PENDING_CANCEL`` is documented as unused; it is ambiguous, so it stays ``UNKNOWN``.
STATUS_MAP: dict[str, OrderStatus] = {
    "NEW": OrderStatus.NEW,
    "PENDING_NEW": OrderStatus.PENDING,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
    "FILLED": OrderStatus.FILLED,
    "CANCELED": OrderStatus.CANCELED,
    "PENDING_CANCEL": OrderStatus.UNKNOWN,
    "REJECTED": OrderStatus.REJECTED,
    "EXPIRED": OrderStatus.EXPIRED,
    "EXPIRED_IN_MATCH": OrderStatus.EXPIRED,
}

#: Core ``TimeInForce`` -> Binance ``timeInForce``. Spot has no day order: ``DAY`` is sent as
#: ``GTC`` and the ack carries a warning (see NOTES.md).
TIF_MAP: dict[TimeInForce, str] = {
    TimeInForce.GTC: "GTC",
    TimeInForce.IOC: "IOC",
    TimeInForce.FOK: "FOK",
    TimeInForce.DAY: "GTC",
}

_ID_AS_IS = re.compile(r"^[A-Za-z0-9_-]{1,36}$")
_DIGEST_LENGTH = 32


def venue_client_order_id(client_order_id: str) -> str:
    """Deterministic ``newClientOrderId`` for a core ``client_order_id``.

    An id that already fits ``[A-Za-z0-9_-]{1,36}`` is sent as is. Any other id becomes the first
    32 characters of the unpadded base32 of its SHA-256, so a retry after a crash derives the same
    value and Binance sees the same order.
    """
    if _ID_AS_IS.fullmatch(client_order_id):
        return client_order_id
    digest = hashlib.sha256(client_order_id.encode("utf-8")).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")[:_DIGEST_LENGTH]


def dec(value: Any, name: str = "value") -> Decimal:
    """A ``Decimal`` from a venue string, int or ``Decimal``; a ``float`` is refused."""
    if isinstance(value, Decimal):
        return value
    if value is None or isinstance(value, (bool, float)):
        raise ValueError(f"{name}: expected a decimal string, got {type(value).__name__}")
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{name}: not a decimal") from exc


def plain(value: Decimal) -> str:
    """A ``Decimal`` as a plain decimal string for a request (never an exponent)."""
    return format(value.normalize(), "f")


def ms_to_dt(millis: Any) -> datetime:
    """Binance epoch milliseconds -> aware UTC datetime."""
    whole = int(millis)
    return datetime.fromtimestamp(whole // 1000, UTC) + timedelta(milliseconds=whole % 1000)


def map_status(raw: object) -> OrderStatus:
    """Normalize a Binance order status; anything unlisted is ``UNKNOWN``, never guessed."""
    return STATUS_MAP.get(str(raw), OrderStatus.UNKNOWN)


def _filters(symbol: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(item.get("filterType")): item for item in symbol.get("filters", [])}


def parse_instrument(symbol: Mapping[str, Any]) -> Instrument | None:
    """One ``exchangeInfo`` symbol as an ``Instrument``; ``None`` when it cannot be normalized.

    Only ``TRADING`` symbols are kept. ``tickSize`` or ``stepSize`` of 0 means the venue disabled
    that rule, and a core instrument needs both greater than 0, so such a symbol is skipped.
    ``min_notional`` is ``NOTIONAL.minNotional``, else ``MIN_NOTIONAL.minNotional``, else 0.
    """
    if symbol.get("status") != "TRADING" or symbol.get("isSpotTradingAllowed") is False:
        return None
    filters = _filters(symbol)
    price = filters.get("PRICE_FILTER")
    lot = filters.get("LOT_SIZE")
    if price is None or lot is None:
        return None
    tick = dec(price.get("tickSize"), "tickSize")
    step = dec(lot.get("stepSize"), "stepSize")
    if tick <= 0 or step <= 0:
        return None
    notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL")
    min_notional = dec(notional.get("minNotional"), "minNotional") if notional else Decimal(0)
    return Instrument(
        symbol=str(symbol["symbol"]),
        base=str(symbol["baseAsset"]),
        quote=str(symbol["quoteAsset"]),
        kind="spot",
        market="spot",
        tick_size=tick,
        step_size=step,
        min_qty=dec(lot.get("minQty"), "minQty"),
        max_qty=dec(lot.get("maxQty"), "maxQty"),
        min_notional=min_notional,
    )


def parse_quote(row: Mapping[str, Any], *, at: datetime) -> Quote | None:
    """One ``ticker/bookTicker`` object as a ``Quote``, or ``None`` when it has no book.

    ``bookTicker`` carries no timestamp, so ``at`` (the caller's snapshot reading) is the only
    honest instant and becomes ``Quote.at`` (Spec 35 C20). A missing or empty side means the
    venue published no book and is ``None``; a published zero or inverted price is returned
    unchanged because the executor refuses it (``EXEC_NO_QUOTE``), never this parser.
    """
    fields = ("bidPrice", "askPrice", "bidQty", "askQty")
    symbol = row.get("symbol")
    if not isinstance(symbol, str) or not symbol:
        return None
    if any(row.get(name) in (None, "") for name in fields):
        return None
    try:
        bid = dec(row["bidPrice"], "bidPrice")
        ask = dec(row["askPrice"], "askPrice")
        bid_size = dec(row["bidQty"], "bidQty")
        ask_size = dec(row["askQty"], "askQty")
    except ValueError:
        return None
    return Quote(
        symbol=symbol,
        bid=bid,
        ask=ask,
        bid_size=bid_size,
        ask_size=ask_size,
        at=at,
    )


def parse_order_state(
    payload: Mapping[str, Any], resolve_id: Callable[[str], str] | None = None
) -> OrderState:
    """One order object (``openOrders`` or ``order``) as an ``OrderState``.

    ``resolve_id`` maps the venue ``clientOrderId`` back to the core ``client_order_id`` when the
    session knows it; otherwise the venue id is reported as is.
    """
    venue_cid = str(payload["clientOrderId"])
    quantity = dec(payload["origQty"], "origQty")
    executed = dec(payload["executedQty"], "executedQty")
    quote_spent = dec(payload.get("cummulativeQuoteQty", "0"), "cummulativeQuoteQty")
    average = quote_spent / executed if executed > 0 and quote_spent >= 0 else None
    raw_type = str(payload.get("type", ""))
    price = dec(payload.get("price", "0"), "price")
    limit_like = "LIMIT" in raw_type
    return OrderState(
        client_order_id=resolve_id(venue_cid) if resolve_id else venue_cid,
        venue_order_id=str(payload["orderId"]),
        symbol=str(payload["symbol"]),
        side=Side(str(payload["side"])),
        type=OrderType.LIMIT if limit_like else OrderType.MARKET,
        qty=quantity,
        filled_qty=executed,
        avg_fill_price=average,
        limit_price=price if limit_like and price > 0 else None,
        status=map_status(payload.get("status")),
        updated_at=ms_to_dt(payload.get("updateTime", payload.get("transactTime", 0))),
    )


def parse_fill(trade: Mapping[str, Any], client_order_id: str) -> Fill:
    """One ``myTrades`` row as a ``Fill``. The fill id is ``<symbol>:<trade id>`` (unique)."""
    symbol = str(trade["symbol"])
    return Fill(
        fill_id=f"{symbol}:{trade['id']}",
        client_order_id=client_order_id,
        symbol=symbol,
        side=Side.BUY if trade["isBuyer"] else Side.SELL,
        qty=dec(trade["qty"], "qty"),
        price=dec(trade["price"], "price"),
        fee=dec(trade["commission"], "commission"),
        fee_currency=str(trade["commissionAsset"]),
        at=ms_to_dt(trade["time"]),
    )


#: Every host the venue has, keyed by environment (C9/C14). The spot testnet is a distinct host,
#: so a marker is not needed; a half never narrows this table.
HOSTS: dict[Environment, tuple[str, ...]] = {
    Environment.SANDBOX: ("testnet.binance.vision",),
    Environment.LIVE: (
        "api.binance.com",
        "api-gcp.binance.com",
        "api1.binance.com",
        "api2.binance.com",
        "api3.binance.com",
        "api4.binance.com",
    ),
}

#: The host table of Demo Trading (``binance-demo``): a test system apart from the spot testnet,
#: with its own host and keys, so neither connector's requests can reach the other's host.
DEMO_HOSTS: dict[Environment, tuple[str, ...]] = {
    Environment.SANDBOX: ("demo-api.binance.com",),
    Environment.LIVE: HOSTS[Environment.LIVE],
}

#: No marker: Binance separates the testnet from production by host (C13).
MARKERS: dict[str, str] = {}

_CURSOR_KEY_LABEL = "binance-fills-cursor-v1"
_CURSOR = re.compile(
    r"^bn1:(?P<payload>[A-Z0-9]{1,20}=[0-9]{1,18}(?:,[A-Z0-9]{1,20}=[0-9]{1,18})*)"
    r":(?P<mac>[0-9a-f]{64})$"
)


def to_ms(moment: datetime) -> int:
    """An aware UTC datetime as epoch milliseconds, without a float."""
    return int(moment.timestamp() * 1000)


def sign(secret: str, query: str) -> str:
    """``HMAC-SHA256(secret, query)`` as lower-case hex, the Binance signature."""
    return hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()


def _cursor_key(secret: str, account: str) -> bytes:
    """Per-account MAC key derived from the API secret; never part of the cursor."""
    material = f"{_CURSOR_KEY_LABEL}:{account}".encode()
    return hmac.new(secret.encode(), material, hashlib.sha256).digest()


def _cursor_mac(secret: str, account: str, payload: str) -> str:
    return hmac.new(_cursor_key(secret, account), payload.encode(), hashlib.sha256).hexdigest()


def fills_cursor(secret: str, account: str, positions: Mapping[str, int]) -> str:
    """The resume token after the last trade id of every polled symbol.

    ``myTrades`` needs a symbol, so the position is per symbol. The trailing MAC binds the
    payload to the account and its API secret, so a cursor from another account is refused
    rather than silently resuming at the wrong place.
    """
    payload = ",".join(f"{symbol}={last}" for symbol, last in sorted(positions.items()))
    return f"bn1:{payload}:{_cursor_mac(secret, account, payload)}"


def parse_fills_cursor(secret: str, account: str, cursor: str) -> dict[str, int]:
    """Parse a cursor this connector issued for ``account``; anything else is a config error."""
    match = _CURSOR.fullmatch(cursor)
    if match is None:
        raise ConnectorConfigError(
            "the cursor was not issued by this connector. Use the cursor of a previous "
            "fills_since page, or None to start at the oldest fill.",
            field="cursor",
        )
    payload = match.group("payload")
    if not hmac.compare_digest(match.group("mac"), _cursor_mac(secret, account, payload)):
        raise ConnectorConfigError(
            "the cursor was not issued for this account and api_secret (bad MAC). "
            "Use the cursor of a previous fills_since page, or None to start at the oldest "
            "fill.",
            field="cursor",
        )
    pairs = (item.split("=") for item in payload.split(","))
    return {symbol: int(last) for symbol, last in pairs}


__all__ += [
    "DEFAULT_BAN_SECONDS",
    "DEFAULT_RATE_LIMIT_SECONDS",
    "DEMO_HOSTS",
    "HOSTS",
    "MARKERS",
    "Context",
    "is_duplicate_order",
    "map_error",
]

#: Used when a 429 carries no ``Retry-After``; the venue asks for a back-off, not a number.
DEFAULT_RATE_LIMIT_SECONDS = 60.0
#: Used when a 418 (IP ban) carries no ``Retry-After``; the shortest documented ban is 2 minutes.
DEFAULT_BAN_SECONDS = 120.0

#: ``-2010`` messages that mean the venue disabled trading on the account.
_TRADING_DISABLED = frozenset(
    {
        "This action is disabled on this account.",
        "This account may not place or cancel orders.",
    }
)
_DUPLICATE_MESSAGE = "Duplicate order sent."

#: Codes that say an order write may or may not have reached the matching engine.
_UNKNOWN_EXECUTION = frozenset({-1000, -1001, -1006, -1007, -1008})
#: Key, signature and permission codes.
_AUTH_CODES = frozenset({-1002, -1022, -2014, -2015})
#: Cancel/query codes that mean "no such open order".
_ORDER_GONE = frozenset({-2011, -2013, -2026})


class Context(StrEnum):
    """What the failing request was for."""

    READ = "read"
    AUTH = "auth"
    SUBMIT = "submit"
    CANCEL = "cancel"
    QUERY = "query"


def is_duplicate_order(code: int | None, message: str | None) -> bool:
    """Whether a ``-2010`` says the ``newClientOrderId`` is already in use."""
    return code == -2010 and message == _DUPLICATE_MESSAGE


def _auth_failed(code: int) -> AuthFailed:
    if code == -1022:
        return AuthFailed(
            "Binance rejected the request signature (-1022). Check the api_secret field, "
            "then authenticate again."
        )
    if code == -2014:
        return AuthFailed(
            "Binance rejected the api_key format (-2014). Paste the whole API key and retry."
        )
    if code == -2015:
        return AuthFailed(
            "Binance rejected the API key (-2015): the key, its IP allowlist or its permissions "
            "do not allow this call. Demo Trading keys and Spot Testnet keys are different, and "
            "neither is a live key: 'binance-demo' takes a key made at "
            "https://demo.binance.com/en/my/settings/api-management, 'binance-sandbox' one made "
            "at https://testnet.binance.vision. Then add this machine's IP to the key's "
            "allowlist, and enable reading (and Spot trading to place orders)."
        )
    return AuthFailed(
        f"Binance rejected the API key ({code}): the key, its IP allowlist or its permissions "
        "do not allow this call. Check the key exists for this environment, add this machine's "
        "IP to the key's allowlist, and enable reading (and Spot trading to place orders)."
    )


def map_error(
    status: int,
    code: int | None,
    message: str | None,
    retry_after: float | None,
    context: Context,
) -> ConnectorError:
    """Translate one Binance failure into a core error.

    ``status`` is the HTTP status, ``code`` and ``message`` come from the JSON body (``None`` when
    there is none) and ``retry_after`` from the ``Retry-After`` header. ``message`` is only
    compared with known strings; it is never copied into the result.
    """
    write = context in (Context.SUBMIT, Context.CANCEL)
    tag = "" if code is None else f" ({code})"

    if status in (418, 429) or code == -1003:
        banned = status == 418
        fallback = DEFAULT_BAN_SECONDS if banned else DEFAULT_RATE_LIMIT_SECONDS
        wait = retry_after if retry_after and retry_after > 0 else fallback
        reason = "banned this IP for sending too many requests" if banned else "rate limited us"
        return RateLimited(
            f"Binance {reason} (-1003). Wait {wait:g} seconds before the next request.",
            retry_after=wait,
        )
    if code == -1021:
        return ConnectorConfigError(
            "Binance rejected the request timestamp (-1021): this machine's clock differs from "
            "Binance's. Sync the system clock (NTP) and retry; the connector corrects for a "
            "measured offset but the offset it measured is stale or the network delay is above "
            "recv_window_ms.",
            details={"venue_code": "-1021"},
        )
    if code in _AUTH_CODES or status in (401,):
        return _auth_failed(code if code is not None else -2015)
    if code in _ORDER_GONE and context in (Context.CANCEL, Context.QUERY):
        return UnknownOrderState(
            f"Binance has no open order with that id{tag}: it is filled, canceled, expired or "
            "never reached the venue. Reconcile with open_orders and fills_since."
        )
    if status >= 500 or code in _UNKNOWN_EXECUTION:
        if write:
            return UnknownOrderState(
                f"Binance did not confirm the order request (HTTP {status}{tag}); it may have "
                "executed. Do not resend with a new id: reconcile with open_orders and "
                "fills_since."
            )
        return VenueUnavailable(
            f"Binance is unavailable (HTTP {status}{tag}). Retry later.",
            retry_after=retry_after if retry_after and retry_after > 0 else None,
        )
    if status == 403:
        return VenueUnavailable(
            "Binance blocked the request (HTTP 403, web application firewall). Slow down and "
            "retry later; avoid unusual characters in ids.",
            retry_after=retry_after
            if retry_after and retry_after > 0
            else DEFAULT_RATE_LIMIT_SECONDS,
        )
    if context is Context.SUBMIT:
        if code == -2010 and message in _TRADING_DISABLED:
            return AccountHalted(
                "Binance reports trading is disabled on this account (-2010). Contact Binance "
                "support; no order was placed.",
                reason="venue_trading_disabled",
            )
        return OrderRejected(
            f"Binance rejected the order{tag}. See details.venue_code; fix the order and use a "
            "new client_order_id.",
            venue_code=None if code is None else str(code),
            retryable=False,
        )
    if context is Context.CANCEL:
        return OrderRejected(
            f"Binance rejected the cancel{tag}. The order may already be closed.",
            venue_code=None if code is None else str(code),
            retryable=False,
        )
    if code == -1121:
        return ConnectorConfigError(
            "Binance does not know that symbol (-1121). Use a symbol from instruments().",
            field="symbol",
            details={"venue_code": "-1121"},
        )
    return ConnectorConfigError(
        f"Binance refused the request (HTTP {status}{tag}). This is a request problem, not an "
        "outage: check the environment, symbol and options.",
        details={"venue_code": "" if code is None else str(code)},
    )
