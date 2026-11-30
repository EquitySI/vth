"""The Bybit v5 spot flow every half inherits: connect, auth, read, submit, cancel and doctor.

Spec 34, section 6: this class holds the **flow**. The mapping — ``sign``, every ``parse_*``,
``map_status``, ``map_error`` / ``ERROR_TABLE`` and the fills cursor — lives in :mod:`wire` and is
never redefined here. The connector maps, signs and translates; it does not round, cap, halt or
decide whether an order is allowed (core owns that, C7). The one local check is the core
``check_constraints`` helper before a write.

Money-path rules this flow keeps:

- A ``client_order_id`` goes to Bybit unchanged as ``orderLinkId``, in exactly one create
  request. A timeout, a lost connection, an unreadable answer or an undocumented ``retCode`` on
  a create or cancel is ``ORDER_UNKNOWN``; nothing here retries a write.
- The signature covers exactly the bytes sent: the query string is built once and sent as built,
  the JSON body is serialized once and sent as those bytes.
- Every request goes to a host of ``hosts[environment]``: the URL is checked before it is sent,
  and redirects are never followed, so a SANDBOX account can reach only ``api-demo.bybit.com``.

Secrets are inputs: the key and secret arrive in ``auth()``, live in two private attributes and
are used only to sign. They are never logged, returned or placed in an exception message, and no
URL, query string, request body or venue ``retMsg`` is logged or put in an error either.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar, cast
from urllib.parse import urlencode

import httpx

from vector_trading.connectors.base import check_constraints, hostname
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthStep,
    Check,
    ConnectorConfig,
    Constraints,
    Environment,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    Quote,
    TimeInForce,
)
from vector_trading.connectors.venues import VenueBase

from .wire import (
    ERROR_TABLE,
    HOSTS,
    IP_ALLOWLIST_CODES,
    MARKERS,
    ORDER_LINK_ID_RE,
    RECV_WINDOW,
    Context,
    Kind,
    auth_payload,
    dec,
    dt_to_ms,
    fill_key,
    fills_cursor,
    is_duplicate_order,
    map_error,
    ms_to_dt,
    parse_balance,
    parse_cursor,
    parse_fill,
    parse_instrument,
    parse_order_state,
    parse_quote,
    parse_server_ms,
    plain,
    ret_code,
    sign,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["BybitBase"]

logger = logging.getLogger(__name__)

_OPEN = {OrderStatus.PENDING, OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED, OrderStatus.UNKNOWN}
_TIMEOUT_SECONDS = 15.0
_CLOCK_REFRESH = timedelta(minutes=30)
_INSTRUMENTS_TTL = timedelta(hours=1)
_SKEW_LIMIT_MS = 5_000
_ORDER_PAGE = 50
_FILL_PAGE = 100
_MAX_ORDER_PAGES = 50
_MAX_FILL_PAGES = 100
#: ``execution/list`` serves at most seven days per query (startTime/endTime rule).
_WINDOW_MS = 7 * 24 * 60 * 60 * 1000
_MAX_WINDOWS = 120
_TIFS: dict[TimeInForce, str] = {
    TimeInForce.GTC: "GTC",
    TimeInForce.DAY: "GTC",
    TimeInForce.IOC: "IOC",
    TimeInForce.FOK: "FOK",
}
_SIDE_WORDS = {"BUY": "Buy", "SELL": "Sell"}


@dataclass(frozen=True)
class _Record:
    """What one accepted create left behind: enough to replay it and to cancel it."""

    content: tuple[Any, ...]
    ack: OrderAck
    symbol: str


class _DuplicateSent(Exception):
    """Bybit said the ``orderLinkId`` is already in use."""


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _result(body: Mapping[str, Any]) -> Mapping[str, Any]:
    value = body.get("result")
    return cast("Mapping[str, Any]", value) if isinstance(value, dict) else {}


def _rows(body: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """``result.list`` of a success body; a list item that is not an object is malformed."""
    rows = _result(body).get("list")
    if rows is None:
        return []
    if not isinstance(rows, list) or any(not isinstance(item, dict) for item in rows):
        raise VenueUnavailable("Bybit answered with a malformed list. Retry later.")
    return cast("list[Mapping[str, Any]]", rows)


def _next_cursor(body: Mapping[str, Any]) -> str | None:
    value = _result(body).get("nextPageCursor")
    return value if isinstance(value, str) and value else None


class BybitBase(VenueBase):
    """The Bybit v5 spot flow both halves inherit; never registered on its own."""

    #: C14: the complete host table and the marker data describe the venue, not this half.
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = HOSTS
    sandbox_headers: ClassVar[Mapping[str, str]] = MARKERS

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock)
        self._page_size = self._int_option("fills_page_size", _FILL_PAGE, 1, _FILL_PAGE)
        self._owns_http = False
        self._key: str | None = None
        self._secret: str | None = None
        self._offset_ms = 0
        self._synced_at: datetime | None = None
        self._instruments: dict[str, Instrument] = {}
        self._instruments_at: datetime | None = None
        self._records: dict[str, _Record] = {}
        #: Ids whose create left with no clear answer: never sent again by this instance.
        self._unsettled: set[str] = set()
        self._order_ids: dict[tuple[str, str], str] = {}
        #: Human-readable notes from the last ``account()`` (for example unpriced balances).
        self.last_account_warnings: tuple[str, ...] = ()

    def _int_option(self, name: str, default: int, low: int, high: int) -> int:
        raw = self.config.options.get(name)
        if raw is None:
            return default
        try:
            value = int(raw)
        except ValueError:
            value = low - 1
        if not low <= value <= high:
            raise ConnectorConfigError(
                f"option '{name}' must be an integer from {low} to {high}.", field=name
            )
        return value

    # ------------------------------------------------------------------ lifecycle

    def _base_url(self) -> str:
        """The resolved base URL, refused unless it is https on a host of this environment."""
        base = self.resolve_base_url(self.environment) or ""
        allowed = {item.lower() for item in self.hosts.get(self.environment, ())}
        if not base.startswith("https://") or hostname(base) not in allowed:
            raise ConnectorConfigError(
                f"a {self.environment.value} Bybit account needs an https base_url on "
                f"{', '.join(sorted(allowed)) or 'a declared host'}.",
                field="base_url",
            )
        return base

    async def connect(self) -> None:
        """Create the HTTP client (unless one was injected); no network call."""
        if self._connected:
            return
        self._base_url()
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=False)
            self._owns_http = True
        self._mark_connected()

    async def close(self) -> None:
        """Drop the session: credentials, clock and, if we created it, the HTTP client."""
        if self._owns_http and self._http is not None:
            await self._http.aclose()
            self._http = None
        self._owns_http = False
        self._key = None
        self._secret = None
        self._synced_at = None
        self._mark_disconnected()

    # ------------------------------------------------------------------ HTTP

    def _timestamp(self) -> str:
        return str(dt_to_ms(self.now()) + self._offset_ms)

    async def _send(
        self,
        method: str,
        path: str,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, Any] | None = None,
        *,
        signed: bool = False,
        context: Context = Context.READ,
        sync_clock: bool = True,
    ) -> dict[str, Any]:
        """One request. The query string and the JSON body are built once; the signature covers
        exactly those bytes, and those bytes are what is sent.

        Every request, signed or public, is built through ``request_headers()`` (C13), and the
        URL's host is checked against ``hosts[environment]`` before anything leaves.
        """
        http = self._http
        if http is None or not self._connected:
            self.require_connected()
            raise VenueUnavailable("connector is closed. Call connect() first.")
        base = self._base_url()
        query = urlencode(list((params or {}).items()))
        url = f"{base}{path}?{query}" if query else f"{base}{path}"
        if hostname(url) not in {item.lower() for item in self.hosts.get(self.environment, ())}:
            raise ConnectorConfigError(
                f"refusing to send a {self.environment.value} request outside its hosts.",
                field="base_url",
            )
        payload = (
            json.dumps(body, separators=(",", ":"), ensure_ascii=True) if body is not None else ""
        )
        extra: dict[str, str] = {"Accept": "application/json"}
        if body is not None:
            extra["Content-Type"] = "application/json"
        if signed:
            if self._key is None or self._secret is None:
                raise ConnectorConfigError(
                    "no Bybit credentials are loaded. Complete the credentials auth step first."
                )
            if sync_clock:
                await self._sync_clock()
            stamp = self._timestamp()
            signed_part = payload if method == "POST" else query
            extra["X-BAPI-API-KEY"] = self._key
            extra["X-BAPI-TIMESTAMP"] = stamp
            extra["X-BAPI-RECV-WINDOW"] = RECV_WINDOW
            extra["X-BAPI-SIGN"] = sign(
                self._secret, auth_payload(stamp, self._key, RECV_WINDOW, signed_part)
            )
        headers = self.request_headers(extra)
        try:
            response = await http.request(
                method,
                url,
                headers=headers,
                content=payload.encode("utf-8") if body is not None else None,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            kind = type(exc).__name__
            logger.warning("bybit %s %s failed: %s", method, path, kind)
            if context in (Context.SUBMIT, Context.CANCEL):
                raise UnknownOrderState(
                    f"the connection to Bybit failed ({kind}) before the order request was "
                    "confirmed; it may have taken effect. Do not resend: reconcile with "
                    "open_orders and fills_since."
                ) from None
            raise VenueUnavailable(
                f"could not reach Bybit ({kind}). Check the network and retry."
            ) from None
        logger.debug("bybit %s %s -> %s", method, path, response.status_code)
        return self._decode(response, context)

    def _decode(self, response: httpx.Response, context: Context) -> dict[str, Any]:
        """A success body, or the mapped error. Only HTTP 200 with ``retCode`` 0 is success."""
        body: dict[str, Any] | None = None
        try:
            parsed = json.loads(response.text, parse_float=Decimal)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            body = cast("dict[str, Any]", parsed)
        code = ret_code(body) if body is not None else None
        if response.status_code == 200 and code == 0 and body is not None:
            return body
        if code is not None and code != 0:
            if is_duplicate_order(code) and context is Context.SUBMIT:
                raise _DuplicateSent
            if ERROR_TABLE.get(code) is Kind.CLOCK:
                self._synced_at = None  # measure the offset again on the next signed call
            raise map_error(response.status_code, code, _retry_after(response), context)
        if response.status_code >= 400:
            raise map_error(response.status_code, None, _retry_after(response), context)
        if context in (Context.SUBMIT, Context.CANCEL):
            raise UnknownOrderState(
                "Bybit answered the order request with an unreadable or unexpected body; it may "
                "have taken effect. Reconcile with open_orders and fills_since."
            )
        raise VenueUnavailable("Bybit answered with an unreadable body. Retry later.")

    async def _sync_clock(self, *, force: bool = False) -> None:
        """Measure ``server - local`` from ``GET /v5/market/time`` every 30 minutes."""
        now = self.now()
        if not force and self._synced_at is not None and now - self._synced_at < _CLOCK_REFRESH:
            return
        sent = dt_to_ms(now)
        try:
            data = await self._send("GET", "/v5/market/time", sync_clock=False)
            received = dt_to_ms(self.now())
            server = parse_server_ms(data)
        except (VenueUnavailable, ValueError):
            if self._synced_at is not None:
                logger.warning("bybit clock sync failed; keeping the last measured offset")
                return
            raise VenueUnavailable("could not read Bybit server time. Retry later.") from None
        self._offset_ms = server - (sent + received) // 2
        self._synced_at = self.now()

    # ------------------------------------------------------------------ auth

    def _validate(self, inputs: Mapping[str, str]) -> dict[str, str]:
        step = self.auth_steps[0]
        known = {spec.name for spec in step.fields}
        for key in sorted(inputs):
            if key not in known:
                raise ConnectorConfigError(
                    f"auth step '{step.id}' has no field '{key}'. Send only: "
                    f"{', '.join(sorted(known))}.",
                    field=key,
                )
        values: dict[str, str] = {}
        for spec in step.fields:
            raw = inputs.get(spec.name)
            if not isinstance(raw, str) or not raw.strip():
                raise ConnectorConfigError(
                    f"auth step '{step.id}' needs the field '{spec.name}'.",
                    field=spec.name,
                )
            values[spec.name] = raw.strip()
        return values

    async def _wallet(self, context: Context = Context.READ) -> dict[str, Any]:
        return await self._send(
            "GET",
            "/v5/account/wallet-balance",
            {"accountType": "UNIFIED"},
            signed=True,
            context=context,
        )

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Verify the key and secret with a signed ``GET /v5/account/wallet-balance``."""
        self.require_connected()
        if self._authenticated:
            return None
        values = self._validate(inputs)
        self._key = values["api_key"]
        self._secret = values["api_secret"]
        try:
            await self._wallet(Context.AUTH)
        except ConnectorError:
            self._key = None
            self._secret = None
            raise
        self._mark_authenticated()
        logger.debug("connector %s account %s authenticated", self.id, self.config.account)
        return None

    # ------------------------------------------------------------------ instruments

    async def _instrument_map(self) -> dict[str, Instrument]:
        now = self.now()
        fresh = self._instruments_at is not None and now - self._instruments_at < _INSTRUMENTS_TTL
        if self._instruments and fresh:
            return self._instruments
        data = await self._send("GET", "/v5/market/instruments-info", {"category": "spot"})
        found: dict[str, Instrument] = {}
        skipped = 0
        for row in _rows(data):
            instrument = parse_instrument(row)
            if instrument is None:
                skipped += 1
            else:
                found[instrument.symbol] = instrument
        logger.debug("bybit instruments: %d tradable, %d skipped", len(found), skipped)
        self._instruments = found
        self._instruments_at = now
        return found

    async def instruments(self) -> list[Instrument]:
        """Every ``Trading`` spot instrument with a usable tick and step, sorted by symbol."""
        self.require_connected()
        return [item for _, item in sorted((await self._instrument_map()).items())]

    async def _instrument(self, symbol: str) -> Instrument:
        found = (await self._instrument_map()).get(symbol)
        if found is None:
            raise ConnectorConfigError(
                f"symbol '{symbol}' is not a tradable Bybit spot instrument. "
                "Use a symbol from instruments().",
                field="symbol",
            )
        return found

    async def constraints(self, symbol: str) -> Constraints:
        """The normalized constraints of one symbol (from ``instruments-info``, cached 1 h)."""
        self.require_connected()
        return Constraints.from_instrument(await self._instrument(symbol))

    # ------------------------------------------------------------------ touch

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """The top of book from ``GET /v5/market/tickers`` (Spec 35 C20).

        A public read: no key, no write. ``Quote.at`` is the response envelope's ``time``, the
        venue's stamp; ``at`` is used only when the envelope carries no usable ``time``.
        """
        self.require_connected()
        instrument = await self._instrument(symbol)
        data = await self._send(
            "GET", "/v5/market/tickers", {"category": "spot", "symbol": instrument.symbol}
        )
        try:
            stamp = ms_to_dt(data.get("time"), "time")
        except ValueError:
            stamp = at if at is not None else self.now()
        row = next((item for item in _rows(data) if item.get("symbol") == instrument.symbol), None)
        if row is None:
            return None
        return parse_quote(row, at=stamp)

    # ------------------------------------------------------------------ account

    async def account(self) -> AccountSnapshot:
        """Cash in stablecoins, one position per held coin, equity from ``totalEquity`` (USD)."""
        self.require_authenticated()
        data = await self._wallet()
        rows = _rows(data)
        row = next((item for item in rows if item.get("accountType") == "UNIFIED"), None)
        if row is None:
            raise VenueUnavailable("Bybit returned no UNIFIED wallet row. Retry later.")
        try:
            book = parse_balance(row)
            at = ms_to_dt(data.get("time"), "time")
        except ValueError:
            raise VenueUnavailable(
                "Bybit returned a malformed wallet balance. Retry later."
            ) from None
        self.last_account_warnings = book.warnings
        if book.warnings:
            logger.warning("bybit account: %d balance notes", len(book.warnings))
        return AccountSnapshot(
            account_id=f"{self.id}:{self.config.account}",
            environment=self.environment,
            currency=book.currency,
            cash=book.cash,
            equity=book.equity,
            buying_power=book.buying_power,
            positions=book.positions,
            at=at,
        )

    # ------------------------------------------------------------------ orders

    def _core_id_for_fill(self, row: Mapping[str, Any]) -> str:
        link = row.get("orderLinkId")
        if isinstance(link, str) and link and ORDER_LINK_ID_RE.fullmatch(link):
            return link
        symbol = str(row.get("symbol") or "")
        order_id = str(row.get("orderId") or "")
        return self._order_ids.get((symbol, order_id), order_id)

    @staticmethod
    def _link_id(order: OrderRequest) -> str:
        """The core id itself; one Bybit cannot take is refused before any request."""
        if ORDER_LINK_ID_RE.fullmatch(order.client_order_id) is None:
            raise ConstraintViolation(
                "Bybit takes an orderLinkId of 1 to 36 letters, digits, '-' or '_'; this "
                "client_order_id is sent unchanged, so it cannot be used here.",
                problems=[
                    {
                        "field": "client_order_id",
                        "message": "use 1 to 36 characters from A-Z, a-z, 0-9, '-' and '_'.",
                    }
                ],
            )
        return order.client_order_id

    @staticmethod
    def _same_content(order: OrderRequest, row: Mapping[str, Any]) -> bool:
        """Whether a venue row is the order this request describes, field by field."""
        if row.get("symbol") != order.symbol:
            return False
        if row.get("side") != _SIDE_WORDS[order.side.value]:
            return False
        try:
            quantity = dec(row.get("qty"), "qty")
        except ValueError:
            return False
        if quantity != order.qty:
            return False
        if order.type is OrderType.MARKET:
            return row.get("orderType") == "Market" and row.get("marketUnit") == "baseCoin"
        if row.get("orderType") != "Limit" or order.limit_price is None:
            return False
        if row.get("timeInForce") != _TIFS[order.tif]:
            return False
        try:
            price = dec(row.get("price"), "price")
        except ValueError:
            return False
        return bool(price == order.limit_price)

    def _ack_from(
        self,
        order: OrderRequest,
        row: Mapping[str, Any],
        *,
        warnings: tuple[str, ...] = (),
    ) -> OrderAck:
        """The ack of an order the venue reports; its status comes from the row, never guessed."""
        try:
            state = parse_order_state(row)
        except ValueError:
            raise UnknownOrderState(
                "Bybit reports an order under this id in a shape this connector cannot read. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=order.client_order_id,
            ) from None
        return OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=state.venue_order_id,
            status=state.status,
            submitted_at=state.updated_at,
            warnings=warnings,
            duplicate=False,
        )

    async def _find_existing(self, link: str) -> Mapping[str, Any] | None:
        """The venue's order for this ``orderLinkId``, or ``None`` when it reports none.

        ``None`` does not prove the id was never used: after a Bybit restart, closed orders are
        served only by the order history. The send journal (Spec 33 section 5.6) is what keeps
        an id from being sent twice; this read only recognizes an order the venue still shows.
        """
        data = await self._send(
            "GET",
            "/v5/order/realtime",
            {"category": "spot", "orderLinkId": link},
            signed=True,
            context=Context.QUERY,
        )
        matches = [row for row in _rows(data) if row.get("orderLinkId") == link]
        if len(matches) > 1:
            raise UnknownOrderState(
                "Bybit reports several orders under one orderLinkId. Reconcile with open_orders "
                "and fills_since.",
                client_order_id=link,
            )
        return matches[0] if matches else None

    def _check_market(self, order: OrderRequest) -> None:
        if order.type is OrderType.MARKET and order.tif is TimeInForce.FOK:
            raise ConstraintViolation(
                "a Bybit spot market order is always IOC; it cannot be fill-or-kill.",
                problems=[
                    {
                        "field": "tif",
                        "message": "use a LIMIT order with tif FOK, or a MARKET order with "
                        "tif IOC/DAY/GTC.",
                    }
                ],
            )
        if order.type is OrderType.LIMIT and order.limit_price is None:
            raise ConstraintViolation(
                "a LIMIT order needs a limit_price.",
                problems=[{"field": "limit_price", "message": "a LIMIT order needs a price."}],
            )

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Send a ``MARKET`` or ``LIMIT`` spot order, idempotent on ``client_order_id`` (D9).

        The id goes to Bybit unchanged as ``orderLinkId`` in exactly one ``POST
        /v5/order/create``. Before it, the venue is asked for that id: an order it still shows is
        returned as a duplicate (same content) or refused as ``ORDER_DUPLICATE`` (different
        content). Any unclear answer to the create is ``ORDER_UNKNOWN``; it is never repeated.
        """
        self.require_authenticated()
        record = self._records.get(order.client_order_id)
        if record is not None:
            if record.content != order.content_key():
                raise DuplicateOrder(
                    f"client_order_id '{order.client_order_id}' was already used for a different "
                    "order. Choose a new id for a new intent.",
                    client_order_id=order.client_order_id,
                )
            return replace(record.ack, duplicate=True)
        if order.client_order_id in self._unsettled:
            raise UnknownOrderState(
                f"client_order_id '{order.client_order_id}' was sent once and Bybit's answer was "
                "unclear; it is not sent again. Reconcile with open_orders and fills_since.",
                client_order_id=order.client_order_id,
            )
        if order.reduce_only:
            raise ConstraintViolation(
                "reduce_only is not available on Bybit spot.",
                problems=[{"field": "reduce_only", "message": "Bybit spot has no reduce-only."}],
            )
        link = self._link_id(order)
        self._check_market(order)
        instrument = await self._instrument(order.symbol)
        check_constraints(instrument, order)
        existing = await self._find_existing(link)
        duplicate = existing is not None
        if existing is not None:
            ack = self._reconcile(order, existing)
        else:
            try:
                ack = await self._create(order, link)
            except UnknownOrderState as exc:
                self._unsettled.add(order.client_order_id)
                exc.details.setdefault("client_order_id", order.client_order_id)
                raise
            except _DuplicateSent:
                self._unsettled.add(order.client_order_id)
                existing = await self._find_existing(link)
                if existing is None:
                    raise UnknownOrderState(
                        "Bybit says the orderLinkId is in use but shows no such order. "
                        "Reconcile with open_orders and fills_since before sending this intent "
                        "under a new id.",
                        client_order_id=order.client_order_id,
                    ) from None
                ack = self._reconcile(order, existing)
                self._unsettled.discard(order.client_order_id)
                duplicate = True
        self._records[order.client_order_id] = _Record(order.content_key(), ack, order.symbol)
        if ack.venue_order_id:
            self._order_ids[(order.symbol, ack.venue_order_id)] = order.client_order_id
        return replace(ack, duplicate=duplicate)

    def _reconcile(self, order: OrderRequest, row: Mapping[str, Any]) -> OrderAck:
        if not self._same_content(order, row):
            raise DuplicateOrder(
                f"client_order_id '{order.client_order_id}' already exists at Bybit with "
                "different content. Choose a new id for a new intent.",
                client_order_id=order.client_order_id,
            )
        return self._ack_from(order, row)

    @staticmethod
    def _create_body(order: OrderRequest, link: str) -> dict[str, Any]:
        """The exact ``POST /v5/order/create`` body; every amount is a string from a Decimal.

        A spot market order carries ``marketUnit: "baseCoin"`` on both sides: Bybit reads a
        market Buy's ``qty`` in the quote coin by default, and the core ``qty`` is always a base
        quantity. ``timeInForce`` is ``IOC`` for a market order (Bybit always uses IOC for one).
        """
        body: dict[str, Any] = {
            "category": "spot",
            "symbol": order.symbol,
            "side": _SIDE_WORDS[order.side.value],
            "orderType": "Market" if order.type is OrderType.MARKET else "Limit",
            "qty": plain(order.qty),
        }
        if order.type is OrderType.MARKET:
            body["marketUnit"] = "baseCoin"
            body["timeInForce"] = "IOC"
        else:
            if order.limit_price is None:
                raise ConstraintViolation(
                    "a LIMIT order needs a limit_price.",
                    problems=[{"field": "limit_price", "message": "a LIMIT order needs a price."}],
                )
            body["price"] = plain(order.limit_price)
            body["timeInForce"] = _TIFS[order.tif]
        body["orderLinkId"] = link
        body["isLeverage"] = 0
        body["orderFilter"] = "Order"
        return body

    async def _create(self, order: OrderRequest, link: str) -> OrderAck:
        warnings: list[str] = []
        if order.type is OrderType.LIMIT and order.tif is TimeInForce.DAY:
            warnings.append("tif DAY sent as GTC: Bybit spot has no day order")
        data = await self._send(
            "POST",
            "/v5/order/create",
            body=self._create_body(order, link),
            signed=True,
            context=Context.SUBMIT,
        )
        result = _result(data)
        order_id = result.get("orderId")
        if not isinstance(order_id, str) or not order_id or result.get("orderLinkId") != link:
            raise UnknownOrderState(
                "Bybit accepted the order request but did not echo the order and its "
                "orderLinkId; it may exist. Reconcile with open_orders and fills_since.",
                client_order_id=order.client_order_id,
            )
        try:
            submitted = ms_to_dt(data.get("time"), "time")
        except ValueError:
            submitted = self.now()
        # The create is acknowledged asynchronously (Place order page): the order is accepted,
        # not yet confirmed working, so the status is PENDING until open_orders says more.
        return OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=order_id,
            status=OrderStatus.PENDING,
            submitted_at=submitted,
            warnings=tuple(warnings),
            duplicate=False,
        )

    async def cancel(self, client_order_id: str) -> None:
        """Cancel an open order; a closed, canceled or never-sent id is ``ORDER_UNKNOWN``."""
        self.require_authenticated()
        record = self._records.get(client_order_id)
        if record is not None:
            symbol = record.symbol
        else:
            match = next(
                (
                    row
                    for row in await self._open_rows()
                    if row.get("orderLinkId") == client_order_id
                ),
                None,
            )
            if match is None:
                raise UnknownOrderState(
                    "no open Bybit order has that client_order_id. It is closed or was never "
                    "sent; reconcile with open_orders and fills_since.",
                    client_order_id=client_order_id,
                )
            symbol = str(match.get("symbol") or "")
        try:
            data = await self._send(
                "POST",
                "/v5/order/cancel",
                body={"category": "spot", "symbol": symbol, "orderLinkId": client_order_id},
                signed=True,
                context=Context.CANCEL,
            )
        except UnknownOrderState as exc:
            exc.details.setdefault("client_order_id", client_order_id)
            raise
        if _result(data).get("orderLinkId") != client_order_id:
            raise UnknownOrderState(
                "Bybit did not confirm the cancel for this id; check open_orders before retrying.",
                client_order_id=client_order_id,
            )

    async def _open_rows(self) -> list[Mapping[str, Any]]:
        rows: list[Mapping[str, Any]] = []
        cursor: str | None = None
        for _ in range(_MAX_ORDER_PAGES):
            params = {"category": "spot", "openOnly": "0", "limit": str(_ORDER_PAGE)}
            if cursor is not None:
                params["cursor"] = cursor
            data = await self._send("GET", "/v5/order/realtime", params, signed=True)
            page = _rows(data)
            rows.extend(page)
            next_cursor = _next_cursor(data)
            if not page or next_cursor is None or next_cursor == cursor:
                break
            cursor = next_cursor
        else:
            raise VenueUnavailable(
                "Bybit returned more open orders than this connector pages in one call. Cancel "
                "some orders, then retry."
            )
        return rows

    @staticmethod
    def _order_sort_key(state: OrderState) -> tuple[datetime, str, str]:
        return (state.updated_at, state.venue_order_id or "", state.client_order_id)

    async def open_orders(self) -> list[OrderState]:
        """Orders still open at Bybit, in a deterministic order.

        A row this connector cannot read stops the call (``VENUE_UNAVAILABLE``) rather than
        hiding an order; a status word it does not know maps to ``UNKNOWN`` and stays visible.
        """
        self.require_authenticated()
        states: list[OrderState] = []
        for row in await self._open_rows():
            try:
                state = parse_order_state(row)
            except ValueError:
                raise VenueUnavailable(
                    "Bybit returned an open order this connector cannot read; nothing is "
                    "hidden, so the call stops. Retry later or report the order."
                ) from None
            if state.status in _OPEN:
                states.append(state)
                if state.venue_order_id:
                    self._order_ids[(state.symbol, state.venue_order_id)] = state.client_order_id
        return sorted(states, key=self._order_sort_key)

    # ------------------------------------------------------------------ fills

    async def _window(self, start: int | None, end: int | None) -> list[Mapping[str, Any]]:
        """Every execution of one query window, walked with ``nextPageCursor``."""
        rows: list[Mapping[str, Any]] = []
        cursor: str | None = None
        for _ in range(_MAX_FILL_PAGES):
            params = {"category": "spot", "limit": str(_FILL_PAGE)}
            if start is not None and end is not None:
                params["startTime"] = str(start)
                params["endTime"] = str(end)
            if cursor is not None:
                params["cursor"] = cursor
            data = await self._send("GET", "/v5/execution/list", params, signed=True)
            page = _rows(data)
            rows.extend(page)
            next_cursor = _next_cursor(data)
            if not page or next_cursor is None or next_cursor == cursor:
                return rows
            cursor = next_cursor
        raise VenueUnavailable(
            "Bybit execution history is larger than this connector pages in one call. "
            "Reconcile with a cursor from a recent fills_since page."
        )

    @staticmethod
    def _keyed(rows: list[Mapping[str, Any]]) -> list[tuple[tuple[int, str], Mapping[str, Any]]]:
        keyed: dict[tuple[int, str], Mapping[str, Any]] = {}
        for row in rows:
            try:
                keyed[fill_key(row)] = row
            except ValueError:
                raise VenueUnavailable(
                    "Bybit returned an execution this connector cannot read; no fill is skipped, "
                    "so the call stops. Retry later or report the execution."
                ) from None
        return sorted(keyed.items())

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills strictly after ``cursor``, oldest first, at most ``fills_page_size`` per page.

        ``execution/list`` is newest first, pages with ``nextPageCursor`` and answers at most
        seven days per query. With no cursor the venue's default window (the last seven days) is
        read. With a cursor at ``execTime`` T, seven-day windows from T are read forward until one
        holds a fill after the cursor or a window reaches the venue's clock. The cursor is
        ``bybit1:<execTime>:<execId>``, the position after the last returned fill; a page with no
        fills echoes the input cursor.
        """
        self.require_authenticated()
        last = parse_cursor(cursor) if cursor is not None else None
        if last is None:
            keyed = self._keyed(await self._window(None, None))
        else:
            keyed = []
            now = dt_to_ms(self.now()) + self._offset_ms
            start = last[0]
            for _ in range(_MAX_WINDOWS):
                end = start + _WINDOW_MS - 1
                keyed = [
                    item for item in self._keyed(await self._window(start, end)) if item[0] > last
                ]
                if keyed or end >= now:
                    break
                start = end + 1
            else:
                raise VenueUnavailable(
                    "the fills cursor is older than this connector reads forward in one call. "
                    "Reconcile with a cursor from a recent fills_since page."
                )
        page = keyed[: self._page_size]
        if not page:
            return FillsPage(fills=(), cursor=cursor)
        try:
            fills = tuple(parse_fill(row, self._core_id_for_fill(row)) for _, row in page)
        except ValueError:
            raise VenueUnavailable(
                "Bybit returned an execution this connector cannot read; no fill is skipped, so "
                "the call stops. Retry later or report the execution."
            ) from None
        exec_time, exec_id = page[-1][0]
        return FillsPage(fills=fills, cursor=fills_cursor(exec_time, exec_id))

    # ------------------------------------------------------------------ doctor

    async def doctor(self) -> list[Check]:
        """Clock skew, credentials, permissions, IP allowlist hint and the environment's host."""
        checks: list[Check] = [await self._doctor_clock()]
        proven = False
        auth_error: ConnectorError | None = None
        if not self.authenticated:
            checks.append(
                Check(
                    "credentials",
                    False,
                    "not authenticated",
                    "Run the credentials auth step with the API key and secret.",
                )
            )
        else:
            try:
                await self._wallet()
                proven = True
                checks.append(Check("credentials", True, "the key and secret are accepted"))
            except ConnectorError as exc:
                auth_error = exc
                checks.append(Check("credentials", False, exc.code, str(exc)))
        checks.append(
            Check(
                "permissions",
                False,
                "Read is proven by a signed wallet read; Orders (Trade) permission is not "
                "reported by the endpoints this connector calls"
                if proven
                else "not checked",
                "Give the key Orders (Trade) permission in the Bybit API page; the first order "
                "proves it."
                if proven
                else "Fix the credentials check first.",
            )
        )
        checks.append(self._allowlist_check(proven, auth_error))
        checks.append(self._environment_check())
        return checks

    async def _doctor_clock(self) -> Check:
        if not self.connected:
            return Check("clock_skew", False, "not connected", "Call connect() first.")
        try:
            await self._sync_clock(force=True)
        except ConnectorError as exc:
            return Check("clock_skew", False, exc.code, "Check the network and retry.")
        skew = self._offset_ms
        ok = abs(skew) <= _SKEW_LIMIT_MS
        detail = f"local clock is {skew:+d} ms from Bybit (signed requests are corrected by it)"
        fix = "" if ok else "Sync the system clock (NTP); Bybit refuses a request outside 5 s."
        return Check("clock_skew", ok, detail, fix)

    @staticmethod
    def _allowlist_check(proven: bool, error: ConnectorError | None) -> Check:
        if proven:
            return Check(
                "ip_allowlist",
                True,
                "a signed call from this machine succeeded (Bybit does not report the IP list)",
            )
        code = "" if error is None else str(error.details.get("venue_code") or "")
        if code in {str(item) for item in IP_ALLOWLIST_CODES}:
            return Check(
                "ip_allowlist",
                False,
                f"Bybit refused this machine's IP ({code})",
                "Add this machine's public IP to the API key's IP list in the Bybit API page, "
                "then authenticate again.",
            )
        return Check(
            "ip_allowlist",
            False,
            "not proven: no signed call succeeded",
            "Fix the credentials check first; if the key is IP-bound, add this machine's public "
            "IP to it (Bybit code 10010).",
        )

    def _environment_check(self) -> Check:
        """Report the host this account's requests go to."""
        host = hostname(self.resolve_base_url(self.environment))
        own = {item.lower() for item in self.hosts.get(self.environment, ())}
        ok = host in own
        return Check(
            "environment",
            ok,
            f"{self.environment.value} uses {host or 'no host'}",
            "" if ok else "Set base_url to a declared host of this environment.",
        )
