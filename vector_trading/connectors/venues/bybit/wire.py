"""The Bybit v5 spot wire mapping: hosts, signing, parsing, statuses, errors and the fills cursor.

Spec 34, section 6: this module is **sealed**. ``sign``, every ``parse_*``, ``map_status``,
``map_error`` / ``ERROR_TABLE`` and the fills-cursor rule are defined here and nowhere else; a
half that redefines one fails the contract suite's behaviour 27. ``HOSTS`` and ``MARKERS``
describe the venue, not the half that happens to be installed (C14).

Pure: no ``httpx``, no clock, no disk, no randomness. Bybit sends every price, quantity, balance
and fee as a JSON string; :func:`dec` refuses a ``float`` and the flow parses bodies with
``parse_float=Decimal``, so no binary float reaches a money field. A venue string reaches a model,
an error or a log line only through ``codec.safe_token`` or ``codec.strict`` (Spec 33 D7).
The non-sealed value helpers (decimals, times, tokens, error kinds) live in :mod:`codec`.

The pages this mapping follows are listed with the date they were read in ``NOTES.md``.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from vector_trading.connectors.errors import (
    AccountHalted,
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
)

from . import codec
from .codec import Context, Kind, dec, ms_to_dt, plain, ret_code

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "CURSOR_RE",
    "ERROR_TABLE",
    "HOSTS",
    "MARKERS",
    "ORDER_LINK_ID_RE",
    "RECV_WINDOW",
    "STATUS_MAP",
    "Context",
    "Kind",
    "auth_payload",
    "dec",
    "fill_key",
    "fills_cursor",
    "is_duplicate_order",
    "map_error",
    "map_status",
    "ms_to_dt",
    "parse_balance",
    "parse_cursor",
    "parse_fill",
    "parse_instrument",
    "parse_order_state",
    "parse_quote",
    "parse_server_ms",
    "plain",
    "ret_code",
    "sign",
]

#: Every host the venue has, keyed by environment (C14). SANDBOX is Bybit demo trading, which has
#: its own REST host, so no marker header is needed; a half never narrows this table.
HOSTS: dict[Environment, tuple[str, ...]] = {
    Environment.SANDBOX: ("api-demo.bybit.com",),
    Environment.LIVE: ("api.bybit.com",),
}

#: A distinct sandbox host carries no marker (C13).
MARKERS: dict[str, str] = {}

#: ``X-BAPI-RECV-WINDOW`` in milliseconds: the documented default, sent and signed as this text.
RECV_WINDOW = "5000"

#: Every v5 ``orderStatus`` of the enum page -> the normalized status. The match is exact: a
#: word that is not listed here, in any spelling, is ``UNKNOWN`` and is never guessed.
STATUS_MAP: dict[str, OrderStatus] = {
    "New": OrderStatus.NEW,
    "PartiallyFilled": OrderStatus.PARTIALLY_FILLED,
    "Untriggered": OrderStatus.PENDING,
    "Triggered": OrderStatus.NEW,
    "Rejected": OrderStatus.REJECTED,
    "PartiallyFilledCanceled": OrderStatus.CANCELED,
    "Filled": OrderStatus.FILLED,
    "Cancelled": OrderStatus.CANCELED,
    "Deactivated": OrderStatus.CANCELED,
}

#: ``orderLinkId``: up to 36 letters, digits, dashes and underscores (Place order page). A core
#: ``client_order_id`` outside this pattern is refused before any request; it is never rewritten.
ORDER_LINK_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,36}")

#: A resume token this connector issued: ``bybit1:<execTime ms>:<execId>``.
CURSOR_RE = re.compile(r"bybit1:([0-9]{1,15}):([A-Za-z0-9-]{1,64})")


# ---------------------------------------------------------------------- times


def parse_server_ms(body: Mapping[str, Any]) -> int:
    """The server time of a ``GET /v5/market/time`` body, in milliseconds.

    ``result.timeNano`` is used when it is a digit string, else ``result.timeSecond``; anything
    else is ``ValueError``.
    """
    result = body.get("result")
    if not isinstance(result, dict):
        raise ValueError("the time response has no result")
    nano = result.get("timeNano")
    if isinstance(nano, str) and nano.isascii() and nano.isdigit():
        return int(nano) // 1_000_000
    return codec.epoch_millis(result.get("timeSecond"), "timeSecond") * 1000


# ---------------------------------------------------------------------- signing


def auth_payload(timestamp: str, api_key: str, recv_window: str, payload: str) -> str:
    """The exact pre-sign string: timestamp, key, receive window, then the query or JSON body.

    ``payload`` is the query string exactly as sent for a GET and the JSON body exactly as sent
    for a POST (Integration Guidance, "Create A Request").
    """
    return f"{timestamp}{api_key}{recv_window}{payload}"


def sign(secret: str, payload: str) -> str:
    """Lowercase hex ``HMAC-SHA256(secret, payload)``; the one definition (Spec 34, 27)."""
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------- statuses


def map_status(raw: object) -> OrderStatus:
    """Normalize a v5 ``orderStatus``; an unlisted or non-string word is ``UNKNOWN``."""
    if not isinstance(raw, str):
        return OrderStatus.UNKNOWN
    return STATUS_MAP.get(raw, OrderStatus.UNKNOWN)


# ---------------------------------------------------------------------- instruments and touch


def parse_instrument(row: Mapping[str, Any]) -> Instrument | None:
    """One ``instruments-info?category=spot`` row as an ``Instrument``; ``None`` when unusable.

    Only ``status == "Trading"`` rows are kept. ``priceFilter.tickSize`` is the tick and
    ``lotSizeFilter.basePrecision`` the base quantity step; ``minOrderQty`` is the minimum base
    quantity and ``minOrderAmt`` the minimum quote amount. The maximum is the smallest of the
    published ``maxLimitOrderQty``, ``maxMarketOrderQty`` and ``maxOrderQty``, so the one local
    cap never admits an order the venue's own cap for that order type refuses. A row with a
    missing, malformed or non-positive tick or step is skipped, never repaired.
    """
    if row.get("status") != "Trading":
        return None
    try:
        symbol = codec.strict(row.get("symbol"), codec.SYMBOL_RE, "symbol")
        base = codec.strict(row.get("baseCoin"), codec.COIN_RE, "baseCoin")
        quote = codec.strict(row.get("quoteCoin"), codec.COIN_RE, "quoteCoin")
    except ValueError:
        return None
    lots = row.get("lotSizeFilter")
    prices = row.get("priceFilter")
    if not isinstance(lots, dict) or not isinstance(prices, dict):
        return None
    try:
        tick = dec(prices.get("tickSize"), "tickSize")
        step = dec(lots.get("basePrecision"), "basePrecision")
        min_qty = codec.optional_dec(lots.get("minOrderQty"), "minOrderQty")
        min_amount = codec.optional_dec(lots.get("minOrderAmt"), "minOrderAmt")
        caps = [
            codec.optional_dec(lots.get(name), name)
            for name in ("maxLimitOrderQty", "maxMarketOrderQty", "maxOrderQty")
        ]
    except ValueError:
        return None
    if tick <= 0 or step <= 0 or min_qty < 0 or min_amount < 0 or any(cap < 0 for cap in caps):
        return None
    published = [cap for cap in caps if cap > 0]
    max_qty = min(published) if published else Decimal(0)
    if max_qty > 0 and max_qty < min_qty:
        return None
    return Instrument(
        symbol=symbol,
        base=base,
        quote=quote,
        kind="spot",
        market="spot",
        tick_size=tick,
        step_size=step,
        min_qty=min_qty,
        max_qty=max_qty,
        min_notional=min_amount,
    )


def parse_quote(row: Mapping[str, Any], *, at: datetime) -> Quote | None:
    """One ``tickers?category=spot`` row as a ``Quote``, or ``None`` when it publishes no book.

    ``bid1Price``/``bid1Size``/``ask1Price``/``ask1Size`` are level one; ``at`` is the response
    envelope's ``time``, the venue's own stamp (the row carries none). A missing or malformed
    field is ``None``; a published zero or inverted touch is returned unchanged and refused by
    the executor, never repaired here.
    """
    try:
        symbol = codec.strict(row.get("symbol"), codec.SYMBOL_RE, "symbol")
        bid = dec(row.get("bid1Price"), "bid1Price")
        ask = dec(row.get("ask1Price"), "ask1Price")
        bid_size = dec(row.get("bid1Size"), "bid1Size")
        ask_size = dec(row.get("ask1Size"), "ask1Size")
    except ValueError:
        return None
    return Quote(symbol=symbol, bid=bid, ask=ask, bid_size=bid_size, ask_size=ask_size, at=at)


# ---------------------------------------------------------------------- orders and fills


def parse_order_state(
    row: Mapping[str, Any], resolve_id: Callable[[str], str] | None = None
) -> OrderState:
    """One ``GET /v5/order/realtime`` row as an ``OrderState``; ``ValueError`` when malformed.

    ``orderLinkId`` is the core ``client_order_id`` (it is sent unchanged); a row without one
    reports its ``orderId``. ``qty``, ``cumExecQty``, ``price`` and ``avgPrice`` are base
    quantities and quote prices. A spot market order whose ``marketUnit`` is ``quoteCoin`` (one
    this connector never sends) has a ``qty`` in the quote coin, which ``OrderState.qty`` cannot
    express: such a row reports the executed base quantity as ``qty`` and status ``UNKNOWN``.
    """
    order_id = codec.strict(row.get("orderId"), codec.VENUE_ID_RE, "orderId")
    link = row.get("orderLinkId")
    core_id = order_id
    if isinstance(link, str) and link:
        codec.strict(link, ORDER_LINK_ID_RE, "orderLinkId")
        core_id = resolve_id(link) if resolve_id is not None else link
    symbol = codec.strict(row.get("symbol"), codec.SYMBOL_RE, "symbol")
    side = codec.SIDES.get(str(row.get("side")))
    order_type = codec.TYPES.get(str(row.get("orderType")))
    if side is None or order_type is None:
        raise ValueError("side or orderType: missing or unknown")
    quantity = dec(row.get("qty"), "qty")
    filled = dec(row.get("cumExecQty"), "cumExecQty")
    status = map_status(row.get("orderStatus"))
    if order_type is OrderType.MARKET and row.get("marketUnit") == "quoteCoin":
        quantity = filled
        status = OrderStatus.UNKNOWN
    average: Decimal | None = None
    raw_average = row.get("avgPrice")
    if raw_average not in (None, ""):
        parsed = dec(raw_average, "avgPrice")
        if parsed > 0:
            average = parsed
    limit_price: Decimal | None = None
    if order_type is OrderType.LIMIT:
        limit_price = dec(row.get("price"), "price")
    updated = row.get("updatedTime")
    if updated in (None, ""):
        updated = row.get("createdTime")
    reason = codec.safe_token(row.get("rejectReason"))
    return OrderState(
        client_order_id=core_id,
        venue_order_id=order_id,
        symbol=symbol,
        side=side,
        type=order_type,
        qty=quantity,
        filled_qty=filled,
        avg_fill_price=average,
        limit_price=limit_price,
        status=status,
        updated_at=ms_to_dt(updated, "updatedTime"),
        reject_reason=None if reason in ("", "EC_NoError") else reason,
    )


def parse_fill(row: Mapping[str, Any], client_order_id: str) -> Fill:
    """One ``GET /v5/execution/list`` row as a ``Fill``; ``ValueError`` when malformed.

    The fill id is the venue's ``execId``. ``execFee`` keeps its sign: a positive value is a
    charge and a negative one a maker rebate (the core field is a cost, so a rebate is a negative
    cost). ``feeCurrency`` follows the venue's spot fee-currency rule and is copied, never
    derived; an empty one makes the row malformed.
    """
    exec_id = codec.strict(row.get("execId"), codec.VENUE_ID_RE, "execId")
    symbol = codec.strict(row.get("symbol"), codec.SYMBOL_RE, "symbol")
    side = codec.SIDES.get(str(row.get("side")))
    if side is None:
        raise ValueError("side: missing or unknown")
    return Fill(
        fill_id=exec_id,
        client_order_id=client_order_id,
        symbol=symbol,
        side=side,
        qty=dec(row.get("execQty"), "execQty"),
        price=dec(row.get("execPrice"), "execPrice"),
        fee=dec(row.get("execFee"), "execFee"),
        fee_currency=codec.strict(row.get("feeCurrency"), codec.COIN_RE, "feeCurrency"),
        at=ms_to_dt(row.get("execTime"), "execTime"),
    )


def fill_key(row: Mapping[str, Any]) -> tuple[int, str]:
    """The total order of fills: ``(execTime, execId)``; ``ValueError`` when malformed."""
    return (
        codec.epoch_millis(row.get("execTime"), "execTime"),
        codec.strict(row.get("execId"), codec.VENUE_ID_RE, "execId"),
    )


def parse_cursor(cursor: str) -> tuple[int, str]:
    """Parse a cursor this connector issued: ``(execTime, execId)``.

    A cursor the connector did not issue is ``CONNECTOR_CONFIG`` with ``field: "cursor"``, never a
    silent restart that would replay fills.
    """
    match = CURSOR_RE.fullmatch(cursor) if isinstance(cursor, str) else None
    if match is None:
        raise ConnectorConfigError(
            "the cursor was not issued by this connector. Use the cursor of a previous "
            "fills_since page, or None to start at the oldest fill Bybit returns.",
            field="cursor",
        )
    return int(match.group(1)), match.group(2)


def fills_cursor(exec_time: int, exec_id: str) -> str:
    """The resume token after the fill at ``(execTime, execId)``."""
    return f"bybit1:{exec_time}:{exec_id}"


# ---------------------------------------------------------------------- balance


def parse_balance(row: Mapping[str, Any]) -> codec.BalanceBook:
    """One UNIFIED wallet row normalized to cash, equity, buying power and positions.

    ``totalEquity`` is the venue's USD equity and is never recomputed. ``cash`` is the stablecoin
    ``walletBalance`` net of ``spotBorrow``; ``buying_power`` also subtracts ``locked`` (held by
    open spot orders) and is never below zero. Another coin is a position of its own quantity
    (``walletBalance`` net of ``spotBorrow``) marked by its ``usdValue``; a coin with no USD value
    keeps ``market_price``/``market_value`` null and is named in ``warnings``. Bybit reports no
    spot cost basis, so ``avg_price`` is the mark, or 0 with a warning when there is no mark.
    """
    warnings: list[str] = []
    cash = Decimal(0)
    available = Decimal(0)
    positions: list[Position] = []
    coins = row.get("coin")
    if not isinstance(coins, list):
        coins = []
    for item in coins:
        if not isinstance(item, dict):
            raise ValueError("a coin row is not an object")
        coin = codec.strict(item.get("coin"), codec.COIN_RE, "coin")
        wallet = codec.optional_dec(item.get("walletBalance"), "walletBalance")
        borrowed = codec.optional_dec(item.get("spotBorrow"), "spotBorrow")
        locked = codec.optional_dec(item.get("locked"), "locked")
        own = wallet - borrowed
        if coin in codec.STABLE_COINS:
            cash += own
            available += max(own - locked, Decimal(0))
            continue
        if own <= 0:
            continue
        usd = codec.optional_dec(item.get("usdValue"), "usdValue")
        if usd <= 0:
            warnings.append(f"no USD value for {coin}: market_price and market_value are null")
            warnings.append(f"no cost basis for {coin}: avg_price is 0, not a market value")
            positions.append(
                Position(
                    symbol=coin,
                    qty=own,
                    avg_price=Decimal(0),
                    market_price=None,
                    market_value=None,
                )
            )
            continue
        mark = usd / own
        positions.append(
            Position(symbol=coin, qty=own, avg_price=mark, market_price=mark, market_value=usd)
        )
    equity = dec(row.get("totalEquity"), "totalEquity")
    return codec.BalanceBook(
        currency="USD",
        cash=cash,
        equity=equity,
        buying_power=available,
        positions=tuple(sorted(positions, key=lambda item: item.symbol)),
        warnings=tuple(warnings),
    )


#: The v5 ``retCode`` values of the error page this spot connector can meet, by meaning. A code
#: that is not listed is never read as a refusal of a write: on submit and cancel it is
#: ``ORDER_UNKNOWN`` (the request may have taken effect), on a read ``VENUE_UNAVAILABLE``.
ERROR_TABLE: dict[int, Kind] = {
    **codec.codes(Kind.RATE_LIMITED, 429, 10006, 10018, 170005, 170222),
    **codec.codes(Kind.CLOCK, -1, 10002),
    **codec.codes(Kind.AUTH, -2015, 10003, 10004, 10007, 33004),
    **codec.codes(Kind.IP, 10010),
    **codec.codes(Kind.PERMISSION, 10005),
    **codec.codes(Kind.HALTED, 10008, 10009, 10024, 10027, 110066, 110124, 170219, 170241),
    **codec.codes(
        Kind.UNAVAILABLE,
        10000,
        10016,
        170001,
        170007,
        170032,
        170035,
        170146,
        170147,
        170149,
        170150,
        170191,
        170212,
        170234,
        110079,
    ),
    **codec.codes(Kind.DUPLICATE, 110072, 170141),
    **codec.codes(Kind.ORDER_GONE, 110001, 110008, 110010, 170139, 170142, 170143, 170190, 170213),
    **codec.codes(Kind.BALANCE, 110004, 110007, 110012, 170131, 170033),
    **codec.codes(Kind.INSTRUMENT_CLOSED, 110134, 170151, 170157, 170159, 170209),
    **codec.codes(
        Kind.ORDER_RULE,
        110003,
        110017,
        110020,
        110094,
        110118,
        110120,
        110121,
        170124,
        170132,
        170133,
        170134,
        170136,
        170137,
        170140,
        170148,
        170192,
        170193,
        170194,
        170197,
        170198,
        170210,
        170217,
        170218,
        170228,
        170229,
        170341,
        170371,
        170372,
        170381,
        170382,
        170810,
    ),
    **codec.codes(Kind.PARAMETER, 10001, 10017, 170105, 170115, 170116, 170117, 170130),
    **codec.codes(Kind.SYMBOL, 10029, 170121),
    **codec.codes(Kind.ACCOUNT_MODE, 10028, 100028),
}


def is_duplicate_order(code: int | None) -> bool:
    """Whether a create's ``retCode`` says the ``orderLinkId`` is already in use."""
    return code is not None and ERROR_TABLE.get(code) is Kind.DUPLICATE


def map_error(
    status: int,
    code: int | None,
    retry_after: float | None,
    context: Context,
) -> ConnectorError:
    """Translate one Bybit failure into a core error.

    ``status`` is the HTTP status and ``code`` the envelope's ``retCode`` (``None`` when the body
    carried none). The venue's ``retMsg`` is never an input: it can echo a request value, so no
    error ever contains it. On a write, only a code the error page documents as a refusal becomes
    a refusal; every other answer is ``ORDER_UNKNOWN``, because the order may exist.
    """
    tag = f" (retCode {code})" if code is not None else f" (HTTP {status})"
    wait = retry_after if retry_after is not None and retry_after > 0 else None
    kind = ERROR_TABLE.get(code) if code is not None else None

    if kind is Kind.RATE_LIMITED or (code is None and status == 429):
        pause = wait or codec.DEFAULT_RATE_LIMIT_SECONDS
        return RateLimited(
            f"Bybit rate limited the request{tag}. Wait {pause:g} seconds before the next request.",
            retry_after=pause,
        )
    if kind is None:
        if codec.is_write(context):
            return codec.unknown_outcome(tag)
        if code is None and status == 403:
            return RateLimited(
                "Bybit blocked this IP at its gateway (HTTP 403: too frequent, or a restricted "
                "region). Stop sending and wait at least ten minutes.",
                retry_after=wait or codec.IP_BAN_SECONDS,
            )
        return VenueUnavailable(
            f"Bybit refused the request with an answer this connector does not map{tag}. Retry "
            "later; if it persists, report the code.",
            retry_after=wait,
        )
    if kind is Kind.UNAVAILABLE:
        if codec.is_write(context):
            return codec.unknown_outcome(tag)
        return VenueUnavailable(f"Bybit is unavailable{tag}. Retry later.", retry_after=wait)
    if kind is Kind.CLOCK:
        return ConnectorConfigError(
            f"Bybit rejected the request timestamp{tag}: this machine's clock differs from "
            "Bybit's by more than the receive window. Sync the system clock (NTP) and retry.",
            details={"venue_code": str(code)},
        )
    if kind in (Kind.AUTH, Kind.IP, Kind.PERMISSION) and code is not None:
        return codec.auth_error(kind, code)
    if kind is Kind.HALTED:
        return AccountHalted(
            f"Bybit reports the account cannot trade{tag}. Check the account status in Bybit; "
            "no order was placed.",
            reason="venue_trading_restricted",
        )
    if kind is Kind.ACCOUNT_MODE:
        return ConnectorConfigError(
            f"Bybit refused the request for this account type{tag}. This connector reads and "
            "trades a unified trading account (UTA), in SANDBOX and LIVE alike.",
            details={"venue_code": str(code)},
        )
    if kind is Kind.ORDER_GONE and context in (Context.CANCEL, Context.QUERY):
        return UnknownOrderState(
            f"Bybit has no open order with that id{tag}: it is filled, canceled or never reached "
            "the venue. Reconcile with open_orders and fills_since."
        )
    venue_code = str(code)
    if context is Context.SUBMIT:
        if kind is Kind.BALANCE:
            return OrderRejected(
                f"Bybit rejected the order: insufficient balance{tag}. Fund the account, then "
                "submit again with a new client_order_id.",
                venue_code=venue_code,
                retryable=False,
            )
        if kind is Kind.INSTRUMENT_CLOSED:
            return OrderRejected(
                f"Bybit rejected the order because the symbol is not open for API trading{tag}. "
                "Choose a symbol from instruments().",
                venue_code=venue_code,
                retryable=False,
            )
        if kind in (Kind.ORDER_RULE, Kind.PARAMETER, Kind.SYMBOL):
            return OrderRejected(
                f"Bybit rejected the order because it breaks a venue order rule{tag}. Check qty, "
                "price and the instrument's basePrecision, tickSize and minimum amount.",
                venue_code=venue_code,
                retryable=False,
            )
        return codec.unknown_outcome(tag)
    if context is Context.CANCEL:
        if kind in (Kind.PARAMETER, Kind.SYMBOL):
            return OrderRejected(
                f"Bybit rejected the cancel request{tag}. The order may already be closed.",
                venue_code=venue_code,
                retryable=False,
            )
        return codec.unknown_outcome(tag)
    if kind is Kind.SYMBOL:
        return ConnectorConfigError(
            f"Bybit does not know that symbol{tag}. Use a symbol from instruments().",
            field="symbol",
            details={"venue_code": venue_code},
        )
    return ConnectorConfigError(
        f"Bybit refused the request{tag}. This is a request problem, not an outage: check the "
        "environment, symbol and options.",
        details={"venue_code": venue_code},
    )
