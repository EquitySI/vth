"""The OKX v5 spot wire mapping: signing, parsing, statuses, errors and the fills cursor.

OKX sends every price, quantity, balance and fee as a JSON string. The connector parses the body
with ``parse_float=Decimal``, so even a bare JSON number reaches :func:`dec` as a ``Decimal`` and
never as a ``float``. Nothing here decides whether an order is allowed (core, C7); it only maps.

This module is pure: no ``httpx``, no clock, no disk, no randomness, and the **only** definition
of ``sign``, every ``parse_*``, ``map_status``, ``map_error``, the fills cursor and the host and
marker data (Spec 34, section 6, behaviour 27).

The pinned document is ``https://www.okx.com/docs-v5/en/`` (2026-11-24). Two venue quirks are
recorded here because they change a normalized field:

- ``maxMktSz`` is denominated in *USDT* for SPOT, not in the base currency, so it cannot become
  ``Instrument.max_qty`` (a base quantity). ``maxLmtSz`` is the base-denominated maximum.
- OKX publishes no per-instrument minimum notional. ``min_notional`` is therefore 0; the venue
  still rejects a too-small order with 51020/50122 at execution time.
"""

from __future__ import annotations

import base64
import calendar
import hashlib
import hmac
import re
from dataclasses import dataclass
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
    Position,
    Quote,
    Side,
    TimeInForce,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "CURSOR_RE",
    "STATUS_MAP",
    "TIF_ORD_TYPE",
    "BalanceBook",
    "auth_payload",
    "dec",
    "fills_cursor",
    "iso_millis",
    "map_status",
    "ms_to_dt",
    "parse_balance",
    "parse_cursor",
    "parse_fill",
    "parse_instrument",
    "parse_order_state",
    "parse_quote",
    "plain",
    "sign",
    "venue_client_order_id",
]

#: OKX order state -> normalized status. Any word not listed here is ``UNKNOWN``; it is never
#: guessed into FILLED. ``mmp_canceled`` is a documented terminal cancellation.
STATUS_MAP: dict[str, OrderStatus] = {
    "live": OrderStatus.NEW,
    "partially_filled": OrderStatus.PARTIALLY_FILLED,
    "filled": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELED,
    "mmp_canceled": OrderStatus.CANCELED,
}

#: Core time in force -> OKX ``ordType`` for a LIMIT order. OKX has no day order: DAY is sent as
#: GTC and the acknowledgement carries a warning.
TIF_ORD_TYPE: dict[TimeInForce, str] = {
    TimeInForce.GTC: "limit",
    TimeInForce.DAY: "limit",
    TimeInForce.IOC: "ioc",
    TimeInForce.FOK: "fok",
}

#: ``ordType`` words that are limit-shaped and therefore carry ``px``.
LIMIT_ORD_TYPES = frozenset({"limit", "ioc", "fok", "post_only"})

#: OKX ``clOrdId``: 1..32 case-sensitive alphanumerics.
_ID_AS_IS = re.compile(r"^[A-Za-z0-9]{1,32}$")
_DIGEST_LENGTH = 32

#: A resume token this connector issued: ``okx1:<ts millis>:<billId>``.
CURSOR_RE = re.compile(r"^okx1:(\d{1,20}):(\d{1,20})$")

#: OKX reports cash in these currencies; their balances are the account's spendable cash.
STABLE_CURRENCIES = frozenset({"USD", "USDT", "USDC"})


def dec(value: Any, name: str = "value") -> Decimal:
    """A ``Decimal`` from a venue string, int or ``Decimal``; a ``float`` is refused."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (bool, float)) or value is None:
        raise ValueError(f"{name}: expected a decimal string, got {type(value).__name__}")
    try:
        return Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"{name}: not a decimal") from exc


def plain(value: Decimal) -> str:
    """A ``Decimal`` as a plain decimal string for a request (never an exponent)."""
    return format(value.normalize(), "f")


def ms_to_dt(millis: Any) -> datetime:
    """OKX epoch milliseconds -> aware UTC datetime."""
    whole = int(millis)
    return datetime.fromtimestamp(whole // 1000, UTC) + timedelta(milliseconds=whole % 1000)


def dt_to_ms(moment: datetime) -> int:
    """Aware UTC datetime -> epoch milliseconds without a float."""
    utc = moment.astimezone(UTC)
    return calendar.timegm(utc.utctimetuple()) * 1000 + utc.microsecond // 1000


def iso_millis(moment: datetime) -> str:
    """OKX ``OK-ACCESS-TIMESTAMP``: ISO 8601 UTC with millisecond precision."""
    utc = moment.astimezone(UTC)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


def auth_payload(timestamp: str, method: str, request_path: str, body: str) -> str:
    """The exact pre-hash string of OKX REST authentication."""
    return f"{timestamp}{method.upper()}{request_path}{body}"


def sign(secret: str, payload: str) -> str:
    """``base64(HMAC-SHA256(secret, payload))`` as OKX expects it."""
    digest = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def venue_client_order_id(client_order_id: str) -> str:
    """Deterministic OKX ``clOrdId`` for a core ``client_order_id``.

    An id that already fits ``[A-Za-z0-9]{1,32}`` is sent as is. Any other id becomes the first
    32 characters of the unpadded base32 of its SHA-256, so a retry after a crash derives the
    same value and OKX sees the same order.
    """
    if _ID_AS_IS.fullmatch(client_order_id):
        return client_order_id
    digest = hashlib.sha256(client_order_id.encode("utf-8")).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")[:_DIGEST_LENGTH]


def map_status(raw: object) -> OrderStatus:
    """Normalize an OKX order state; anything unlisted is ``UNKNOWN``, never guessed."""
    return STATUS_MAP.get(str(raw), OrderStatus.UNKNOWN)


def parse_instrument(row: Mapping[str, Any]) -> Instrument | None:
    """One ``public/instruments`` row as an ``Instrument``; ``None`` when unusable.

    Only ``SPOT`` rows in the ``live`` state are kept. ``suspend``, ``preopen``, ``post_only``,
    ``rebase``, ``test`` and ``settling`` cannot take the market and limit orders this connector
    sends. A zero ``tickSz`` or ``lotSz`` cannot be represented by the core model, so such a row
    is skipped. ``maxLmtSz`` is the base-denominated maximum; ``maxMktSz`` is USDT-denominated for
    SPOT and is deliberately not used. ``min_notional`` is 0 because OKX publishes no
    per-instrument minimum notional.
    """
    if str(row.get("instType")) != "SPOT" or str(row.get("state")) != "live":
        return None
    symbol = str(row.get("instId") or "")
    base = str(row.get("baseCcy") or "")
    quote = str(row.get("quoteCcy") or "")
    if not symbol or not base or not quote:
        return None
    try:
        tick = dec(row.get("tickSz"), "tickSz")
        step = dec(row.get("lotSz"), "lotSz")
        min_qty = dec(row.get("minSz"), "minSz")
    except ValueError:
        return None
    if tick <= 0 or step <= 0 or min_qty < 0:
        return None
    max_qty = Decimal(0)
    raw_max = row.get("maxLmtSz")
    if raw_max not in (None, ""):
        try:
            max_qty = dec(raw_max, "maxLmtSz")
        except ValueError:
            max_qty = Decimal(0)
    if max_qty < 0 or (max_qty > 0 and max_qty < min_qty):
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
        min_notional=Decimal(0),
    )


def parse_quote(row: Mapping[str, Any], *, at: datetime) -> Quote | None:
    """One ``market/ticker`` row as a ``Quote``, or ``None`` when it publishes no book.

    ``bidPx``/``bidSz``/``askPx``/``askSz`` are level one. ``ts`` is the venue's own millisecond
    stamp and becomes ``Quote.at`` so the executor can refuse a stale touch (C20); ``at`` is used
    only when the row carries no usable ``ts``. An empty side means the venue published no book
    and is ``None``; a published zero or inverted price is returned unchanged and refused by the
    executor, never repaired here.
    """
    symbol = row.get("instId")
    if not isinstance(symbol, str) or not symbol:
        return None
    fields = ("bidPx", "askPx", "bidSz", "askSz")
    if any(not isinstance(row.get(name), str) or row.get(name) == "" for name in fields):
        return None
    try:
        bid = dec(row["bidPx"], "bidPx")
        ask = dec(row["askPx"], "askPx")
        bid_size = dec(row["bidSz"], "bidSz")
        ask_size = dec(row["askSz"], "askSz")
    except ValueError:
        return None
    stamp = at
    if row.get("ts") not in (None, ""):
        try:
            stamp = ms_to_dt(row["ts"])
        except (TypeError, ValueError):
            stamp = at
    return Quote(
        symbol=symbol,
        bid=bid,
        ask=ask,
        bid_size=bid_size,
        ask_size=ask_size,
        at=stamp,
    )


def parse_order_state(
    row: Mapping[str, Any], resolve_id: Callable[[str], str] | None = None
) -> OrderState:
    """One ``trade/order`` or ``trade/orders-pending`` row as an ``OrderState``.

    ``resolve_id`` maps the venue ``clOrdId`` back to the core ``client_order_id`` when the
    session knows it; otherwise the venue id is reported as is. A row with no ``clOrdId`` reports
    its ``ordId``, because the core model requires a non-empty client id.
    """
    venue_cid = str(row.get("clOrdId") or "")
    ord_id = str(row.get("ordId") or "")
    core_id = resolve_id(venue_cid) if resolve_id and venue_cid else venue_cid
    if not core_id:
        core_id = ord_id
    if not core_id:
        raise ValueError("an OKX order row needs clOrdId or ordId")
    raw_type = str(row.get("ordType") or "")
    raw_px = row.get("px")
    price: Decimal | None = None
    if raw_px not in (None, ""):
        price = dec(raw_px, "px")
    if raw_type == "market":
        order_type = OrderType.MARKET
    elif raw_type in LIMIT_ORD_TYPES:
        order_type = OrderType.LIMIT
    else:
        # An unknown non-market ordType with a price is limit-shaped; without one it is market.
        order_type = OrderType.LIMIT if price is not None and price > 0 else OrderType.MARKET
    filled = dec(row.get("accFillSz") or "0", "accFillSz")
    raw_avg = row.get("avgPx")
    average: Decimal | None = None
    if raw_avg not in (None, ""):
        parsed = dec(raw_avg, "avgPx")
        if parsed > 0:
            average = parsed
    reason = str(row.get("cancelSourceReason") or "") or None
    return OrderState(
        client_order_id=core_id,
        venue_order_id=ord_id or None,
        symbol=str(row.get("instId") or ""),
        side=Side(str(row.get("side") or "").upper()),
        type=order_type,
        qty=dec(row.get("sz") or "0", "sz"),
        filled_qty=filled,
        avg_fill_price=average,
        limit_price=price if order_type is OrderType.LIMIT and price is not None else None,
        status=map_status(row.get("state")),
        updated_at=ms_to_dt(row.get("uTime") or row.get("cTime") or 0),
        reject_reason=reason,
    )


def parse_fill(row: Mapping[str, Any], client_order_id: str) -> Fill:
    """One ``trade/fills-history`` row as a ``Fill``.

    The fill id is ``<instId>:<billId>``. OKX reports a fee as a negative number for a charge;
    the core model carries a cost, so the absolute value is used.
    """
    symbol = str(row.get("instId") or "")
    bill_id = str(row.get("billId") or "")
    if not symbol or not bill_id:
        raise ValueError("an OKX fill row needs instId and billId")
    fee = dec(row.get("fee") or "0", "fee")
    if fee < 0:
        fee = -fee
    return Fill(
        fill_id=f"{symbol}:{bill_id}",
        client_order_id=client_order_id,
        symbol=symbol,
        side=Side(str(row.get("side") or "").upper()),
        qty=dec(row.get("fillSz"), "fillSz"),
        price=dec(row.get("fillPx"), "fillPx"),
        fee=fee,
        fee_currency=str(row.get("feeCcy") or ""),
        at=ms_to_dt(row.get("fillTime") or row.get("ts") or 0),
    )


def parse_cursor(cursor: str) -> tuple[int, int]:
    """Parse a cursor this connector issued: ``(ts, billId)``.

    A cursor the venue did not issue is ``CONNECTOR_CONFIG`` with ``field: "cursor"``.
    """
    match = CURSOR_RE.fullmatch(cursor)
    if match is None:
        raise ConnectorConfigError(
            "the cursor was not issued by this connector. Use the cursor of a previous "
            "fills_since page, or None to start at the oldest fill.",
            field="cursor",
        )
    return int(match.group(1)), int(match.group(2))


def fills_cursor(ts: int, bill_id: int) -> str:
    """The resume token after the fill at ``(ts, billId)``."""
    return f"okx1:{ts}:{bill_id}"


@dataclass(frozen=True)
class BalanceBook:
    """The normalized view of one ``account/balance`` row."""

    currency: str
    cash: Decimal
    equity: Decimal
    buying_power: Decimal
    positions: tuple[Position, ...]
    at: datetime
    warnings: tuple[str, ...]


def parse_balance(row: Mapping[str, Any], now: datetime) -> BalanceBook:
    """One balance row normalized to cash, equity, buying power and per-currency positions.

    OKX's account is multi-currency and ``totalEq`` is denominated in USD, so ``currency`` is
    ``"USD"`` and ``equity`` is the venue's own ``totalEq`` (never recomputed). ``cash`` and
    ``buying_power`` are the stablecoin ``cashBal`` and ``availBal`` sums, because that is what
    can be spent on a spot order. A non-stable currency with no ``eqUsd``/``disEq`` value keeps
    its quantity and serializes ``market_price``/``market_value`` as null, named in ``warnings``;
    neither is invented as 0. OKX exposes no reliable spot cost basis; ``openAvgPx`` is used when
    present. With no mark and no cost basis, the core-required ``avg_price`` is 0 and a warning
    says so; ``equity`` stays a ``Decimal``.
    """
    warnings: list[str] = []
    stable_cash = Decimal(0)
    stable_available = Decimal(0)
    positions: list[Position] = []
    details = row.get("details")
    if not isinstance(details, list):
        details = []
    for item in details:
        if not isinstance(item, dict):
            continue
        ccy = str(item.get("ccy") or "")
        if not ccy:
            continue
        cash = _optional_dec(item.get("cashBal"), "cashBal")
        available = _optional_dec(item.get("availBal"), "availBal")
        equity = _optional_dec(item.get("eq"), "eq")
        if cash == 0 and available == 0 and equity == 0:
            continue
        if ccy in STABLE_CURRENCIES:
            stable_cash += cash
            stable_available += available
            continue
        quantity = cash if cash > 0 else equity
        if quantity <= 0:
            continue
        cost = _optional_dec(item.get("openAvgPx"), "openAvgPx")
        usd = _optional_dec(item.get("eqUsd"), "eqUsd")
        if usd <= 0:
            usd = _optional_dec(item.get("disEq"), "disEq")
        if usd <= 0:
            warnings.append(f"no USD mark for {ccy}: market_price and market_value are null")
            if cost <= 0:
                warnings.append(f"no cost basis for {ccy}: avg_price is 0, not a market value")
            positions.append(
                Position(
                    symbol=ccy,
                    qty=quantity,
                    avg_price=cost,
                    market_price=None,
                    market_value=None,
                )
            )
            continue
        mark = usd / quantity
        positions.append(
            Position(
                symbol=ccy,
                qty=quantity,
                avg_price=cost if cost > 0 else mark,
                market_price=mark,
                market_value=usd,
            )
        )
    total = _optional_dec(row.get("totalEq"), "totalEq")
    if total <= 0 and (stable_cash or positions):
        valued = sum(
            (item.market_value for item in positions if item.market_value is not None),
            Decimal(0),
        )
        total = stable_cash + valued
        warnings.append(
            "totalEq was empty: equity is the sum of valued balances; unmarked positions "
            "contribute nothing"
        )
    at_ms = row.get("uTime")
    at = ms_to_dt(at_ms) if at_ms not in (None, "") else now
    return BalanceBook(
        currency="USD",
        cash=stable_cash,
        equity=total,
        buying_power=stable_available,
        positions=tuple(sorted(positions, key=lambda item: item.symbol)),
        at=at,
        warnings=tuple(warnings),
    )


def _optional_dec(value: Any, name: str) -> Decimal:
    """A venue field that may be missing or empty; both mean zero."""
    if value is None or value == "":
        return Decimal(0)
    return dec(value, name)


#: Both environments use the documented OKX REST host; the marker selects demo trading (C13).
HOSTS: dict[Environment, tuple[str, ...]] = {
    Environment.SANDBOX: ("openapi.okx.com",),
    Environment.LIVE: ("openapi.okx.com",),
}

#: The marker that makes a SANDBOX request on the shared host distinct (C13).
MARKERS: dict[str, str] = {"x-simulated-trading": "1"}


__all__ += [
    "DEFAULT_RATE_LIMIT_SECONDS",
    "HOSTS",
    "IP_ALLOWLIST_CODES",
    "MARKERS",
    "Context",
    "is_duplicate_order",
    "map_error",
]

#: OKX rate-limit windows are two seconds; a 429 without ``Retry-After`` waits one window.
DEFAULT_RATE_LIMIT_SECONDS = 2.0

#: 50011 rate limit, 50013 busy, 50040 too frequent, 50061 order rate limit, liquidation throttles.
_RATE_LIMIT = frozenset({"50011", "50013", "50040", "50061", "51113", "51115"})

#: A client order id already used. 50071 is the generic "already exists" wording, checked for a
#: submit only; 51016 is the documented order-id code.
_DUPLICATE = frozenset({"51016", "50071"})

#: Timestamp / clock codes.
_CLOCK = frozenset({"50102", "50112"})

#: The API key belongs to the other environment (demo key on LIVE or live key on SANDBOX).
_WRONG_ENVIRONMENT = frozenset({"50101"})

#: Passphrase-specific refusal.
_PASSPHRASE = frozenset({"50105"})

#: IP allowlist refusal.
_IP_ALLOWLIST = frozenset({"50035", "50110", "50121"})
#: The same codes, public so ``doctor()`` can name the exact refusal.
IP_ALLOWLIST_CODES = _IP_ALLOWLIST

#: Key, signature and permission refusals (passphrase and IP handled first).
_AUTH = frozenset(
    {
        "50030",
        "50100",
        "50103",
        "50104",
        "50106",
        "50107",
        "50111",
        "50113",
        "50114",
        "50119",
        "50120",
        "50123",
    }
)

#: Cancel/query codes that mean "no such open order"; an already-gone order is ORDER_UNKNOWN.
_ORDER_GONE = frozenset({"51063", "51400", "51401", "51402", "51403", "51405", "51503", "51603"})

#: Account-level restrictions: the key works, but the venue will not trade this account.
_HALTED = frozenset({"50007", "50009", "50012", "50027", "50029", "51024"})

#: Codes that say an order write may or may not have reached the matching engine.
_UNKNOWN_EXECUTION = frozenset({"50004", "50026", "51054"})

#: The instrument cannot trade right now (not listed, suspended, blocked, questionnaire).
_INSTRUMENT_CLOSED = frozenset({"50033", "51021", "51022", "54101"})

#: Venue-side order constraints that the core model cannot see (minimum amount, lot, price band).
_ORDER_CONSTRAINT = frozenset(
    {"51000", "51004", "51006", "51009", "51101", "51116", "51120", "51121", "51020", "50122"}
)

#: Unknown instId / instrument type.
_SYMBOL = frozenset({"51001", "51015", "51026"})

#: A demo-only limitation, or a feature that demo trading refuses.
_DEMO_ONLY = frozenset({"50053"})
_DEMO_UNSUPPORTED = frozenset({"50038"})


class Context(StrEnum):
    """What the failing request was for."""

    READ = "read"
    AUTH = "auth"
    SUBMIT = "submit"
    CANCEL = "cancel"
    QUERY = "query"


def _write(context: Context) -> bool:
    return context in (Context.SUBMIT, Context.CANCEL)


def is_duplicate_order(code: str | None) -> bool:
    """Whether a submit's ``sCode``/``code`` says the ``clOrdId`` already exists."""
    return code is not None and str(code) in _DUPLICATE


def _auth_error(code: str) -> AuthFailed:
    details = {"venue_code": code}
    if code in _PASSPHRASE:
        return AuthFailed(
            "OKX rejected the passphrase (50105). Check the passphrase field of the API key; it "
            "is not the secret key. Recreate the key if the passphrase is lost.",
            details=details,
        )
    if code in _IP_ALLOWLIST:
        return AuthFailed(
            f"OKX rejected this machine's IP ({code}). Add the machine's public IP to the API "
            "key's IP allowlist in the OKX API management page, then authenticate again.",
            details=details,
        )
    if code in _WRONG_ENVIRONMENT:
        return AuthFailed(
            "OKX rejected the key for this environment (50101). A SANDBOX account needs a key "
            "created in Demo Trading; a LIVE account needs a live key.",
            details=details,
        )
    if code in {"50120", "50123"}:
        return AuthFailed(
            f"OKX reports the API key lacks permission ({code}). Enable Read, and Trade to place "
            "orders, on the key, then authenticate again.",
            details=details,
        )
    return AuthFailed(
        f"OKX rejected the API key or its signature ({code}). Check that api_key, api_secret and "
        "passphrase belong to the same key, that the key has Read permission, and that this "
        "machine's IP is allowlisted.",
        details=details,
    )


def map_error(
    status: int,
    code: str | None,
    message: str | None,
    retry_after: float | None,
    context: Context,
) -> ConnectorError:
    """Translate one OKX failure into a core error.

    ``status`` is the HTTP status, ``code`` is the top-level ``code`` or the order ``sCode``,
    ``message`` is the venue's own text (never copied into the result) and ``retry_after`` comes
    from the ``Retry-After`` header.
    """
    del message  # the venue's text can echo a request value; it is never copied
    tag = f" ({code})" if code else f" (HTTP {status})"
    wait = retry_after if retry_after is not None and retry_after > 0 else None

    if status == 429 or (code is not None and code in _RATE_LIMIT):
        return RateLimited(
            f"OKX rate limited the request{tag}. Wait {wait or DEFAULT_RATE_LIMIT_SECONDS:g} "
            "seconds before the next request.",
            retry_after=wait or DEFAULT_RATE_LIMIT_SECONDS,
        )
    if code is not None and code in _CLOCK:
        return ConnectorConfigError(
            f"OKX rejected the request timestamp{tag}: this machine's clock differs from OKX's, "
            "or the timestamp header was malformed. Sync the system clock (NTP) and retry; the "
            "connector corrects for a measured offset but the offset is stale.",
            details={"venue_code": code},
        )
    if code is not None and (
        code in _PASSPHRASE or code in _IP_ALLOWLIST or code in _WRONG_ENVIRONMENT
    ):
        return _auth_error(code)
    if code is not None and code in _AUTH:
        return _auth_error(code)
    if code is not None and code in _ORDER_GONE and context in (Context.CANCEL, Context.QUERY):
        return UnknownOrderState(
            f"OKX has no open order with that id{tag}: it is filled, canceled, expired or never "
            "reached the venue. Reconcile with open_orders and fills_since."
        )
    if status >= 500 or (code is not None and code in _UNKNOWN_EXECUTION):
        if _write(context):
            return UnknownOrderState(
                f"OKX did not confirm the order request{tag}; it may have executed. Do not "
                "resend with a new id: reconcile with open_orders and fills_since."
            )
        return VenueUnavailable(f"OKX is unavailable{tag}. Retry later.", retry_after=wait)
    if status == 403 and code is None:
        return VenueUnavailable(
            "OKX blocked the request at its gateway (HTTP 403). Slow down and retry later.",
            retry_after=wait or DEFAULT_RATE_LIMIT_SECONDS,
        )
    if code is not None and code in _HALTED:
        return AccountHalted(
            f"OKX reports the account cannot trade{tag}. Check the account status and message "
            "from OKX support; no order was placed.",
            reason="venue_trading_restricted",
        )
    if context is Context.SUBMIT:
        if code is not None and code.startswith("51008"):
            return OrderRejected(
                f"OKX rejected the order: insufficient balance{tag}. Transfer or deposit the "
                "quote currency, then submit again.",
                venue_code=code,
                retryable=False,
            )
        if code is not None and code in _INSTRUMENT_CLOSED:
            return OrderRejected(
                f"OKX rejected the order because the instrument is not open for trading{tag}. "
                "Choose a live instrument from instruments().",
                venue_code=code,
                retryable=False,
            )
        if code is not None and code in _ORDER_CONSTRAINT:
            return OrderRejected(
                f"OKX rejected the order because it violates a venue order rule{tag}. Check sz, "
                "px and the instrument's minSz/lotSz/tickSz; OKX publishes no minimum notional, "
                "so that check is venue-side.",
                venue_code=code,
                retryable=False,
            )
        return OrderRejected(
            f"OKX rejected the order{tag}. See details.venue_code; fix the order and use a new "
            "client_order_id.",
            venue_code=code,
            retryable=False,
        )
    if context is Context.CANCEL:
        return OrderRejected(
            f"OKX rejected the cancel{tag}. The order may already be closed.",
            venue_code=code,
            retryable=False,
        )
    if code is not None and code in _SYMBOL:
        return ConnectorConfigError(
            f"OKX does not know that instrument{tag}. Use a symbol from instruments().",
            field="symbol",
            details={"venue_code": code},
        )
    if code is not None and code in _DEMO_UNSUPPORTED:
        return ConnectorConfigError(
            f"this OKX feature is unavailable in demo trading{tag}. Use a LIVE account for it.",
            details={"venue_code": code},
        )
    if code is not None and code in _DEMO_ONLY:
        return ConnectorConfigError(
            f"this OKX feature is only available in demo trading{tag}. Use a SANDBOX account.",
            details={"venue_code": code},
        )
    if status == 404:
        return ConnectorConfigError(
            "OKX answered HTTP 404 for this endpoint. Check the base_url and the connector "
            "version.",
            details={"venue_code": "" if code is None else code},
        )
    return ConnectorConfigError(
        f"OKX refused the request{tag}. This is a request problem, not an outage: check the "
        "environment, instrument and options.",
        details={"venue_code": "" if code is None else code},
    )
