"""The OKX v5 spot flow every half inherits: connect, auth, read, submit, cancel and doctor.

The connector maps, signs and translates. It does not round, cap, halt or decide whether an order
is allowed (core owns that, C7); the one local check is the core ``check_constraints`` helper,
which the contract requires before a write. The mapping itself lives in :mod:`wire`; this module
holds only the flow (Spec 34, section 6), so a half overrides a method only where the venue
differs.

Secrets are inputs: the key, secret and passphrase arrive in ``auth()``, live in three private
attributes and are used only to sign. They are never logged, returned or placed in an exception
message, and no URL, query string, request body or venue ``msg`` is logged or put in an error
either.

Environment split (C9/C13): both production and demo REST use ``https://openapi.okx.com``; the
``x-simulated-trading: 1`` header selects demo trading. The base class declares the shared host
through ``hosts`` and the marker through ``sandbox_headers``, builds every request header through
``request_headers()``, refuses a SANDBOX config on the shared host without the marker, and refuses
a LIVE request that carries it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlencode

import httpx

from vector_trading.connectors.base import check_constraints, hostname, no_client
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
    HOSTS,
    IP_ALLOWLIST_CODES,
    MARKERS,
    TIF_ORD_TYPE,
    Context,
    auth_payload,
    dec,
    dt_to_ms,
    fills_cursor,
    is_duplicate_order,
    iso_millis,
    map_error,
    map_status,
    ms_to_dt,
    parse_balance,
    parse_cursor,
    parse_fill,
    parse_instrument,
    parse_order_state,
    parse_quote,
    plain,
    sign,
    venue_client_order_id,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["OkxBase"]

logger = logging.getLogger(__name__)

_OPEN = {OrderStatus.PENDING, OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED, OrderStatus.UNKNOWN}
_CLOCK_REFRESH = timedelta(minutes=30)
_INSTRUMENTS_TTL = timedelta(hours=1)
_SKEW_LIMIT_MS = 30_000
_MAX_PAGE = 100
_MAX_ORDER_PAGES = 50
_MAX_FILL_PAGES = 100


@dataclass(frozen=True)
class _Record:
    """What one accepted submit left behind: enough to replay it and to cancel it."""

    content: tuple[Any, ...]
    ack: OrderAck
    symbol: str
    venue_id: str


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _msg(body: Mapping[str, Any]) -> str | None:
    value = body.get("msg")
    return value if isinstance(value, str) else None


class OkxBase(VenueBase):
    """The OKX v5 spot flow both halves inherit; never registered on its own."""

    contract_revision = 2
    #: ``remember_orders`` needs the core's ids alone: see ``_name``.
    names_by_client_id = True
    #: Complete host table and markers, shared by both halves (C14); a half never narrows them.
    hosts = HOSTS
    sandbox_headers = MARKERS

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock)
        self._page_size = self._int_option("fills_page_size", _MAX_PAGE, 1, _MAX_PAGE)
        self._owns_http = http is None
        self._key: str | None = None
        self._secret: str | None = None
        self._passphrase: str | None = None
        self._offset_ms = 0
        self._synced_at: datetime | None = None
        self._instruments: dict[str, Instrument] = {}
        self._instruments_at: datetime | None = None
        self._records: dict[str, _Record] = {}
        #: The id at OKX -> the core's id, but for the ids that two core ids share.
        self._reverse: dict[str, str] = {}
        self._shared_ids: set[str] = set()
        self._order_ids: dict[tuple[str, str], str] = {}
        self._symbols_seen: set[str] = set()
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

    async def connect(self) -> None:
        """Take the HTTP client the core gave; no network call."""
        if self._connected:
            return
        base = self.resolve_base_url(self.environment) or ""
        if self.environment is Environment.LIVE and not base.startswith("https://"):
            raise ConnectorConfigError(
                "a LIVE OKX account needs an https base_url.", field="base_url"
            )
        if self._http is None:
            raise no_client(self.id)
        self._mark_connected()

    async def close(self) -> None:
        """Drop the session: credentials, clock and, if we created it, the HTTP client."""
        if self._owns_http and self._http is not None:
            await self._http.aclose()
            self._http = None
        self._key = None
        self._secret = None
        self._passphrase = None
        self._synced_at = None
        self._mark_disconnected()

    # ------------------------------------------------------------------ HTTP

    def _timestamp(self) -> str:
        return iso_millis(self.now() + timedelta(milliseconds=self._offset_ms))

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
        """One request; signed calls carry the four OKX headers.

        Every request, signed or public, is built through ``request_headers()`` so the C13
        sandbox markers are added on one path and cannot be forgotten by an endpoint.
        """
        http = self._http
        if http is None or not self._connected:
            self.require_connected()
            raise VenueUnavailable("connector is closed. Call connect() first.")
        base = self.resolve_base_url(self.environment)
        if not base:
            raise ConnectorConfigError(
                "base_url is empty. Leave it null to use the OKX default.", field="base_url"
            )
        query = urlencode(list((params or {}).items()))
        request_path = f"{path}?{query}" if query else path
        extra: dict[str, str] = {"Accept": "application/json"}
        payload = (
            json.dumps(body, separators=(",", ":"), ensure_ascii=True) if body is not None else ""
        )
        if signed:
            if self._key is None or self._secret is None or self._passphrase is None:
                raise ConnectorConfigError(
                    "no OKX credentials are loaded. Complete the credentials auth step first."
                )
            if sync_clock:
                await self._sync_clock()
            stamp = self._timestamp()
            extra["OK-ACCESS-KEY"] = self._key
            extra["OK-ACCESS-PASSPHRASE"] = self._passphrase
            extra["OK-ACCESS-TIMESTAMP"] = stamp
            extra["OK-ACCESS-SIGN"] = sign(
                self._secret, auth_payload(stamp, method, request_path, payload)
            )
            if body is not None:
                extra["Content-Type"] = "application/json"
        headers = self.request_headers(extra)
        try:
            request = http.build_request(
                method,
                f"{base}{request_path}",
                headers=headers,
                content=payload.encode("utf-8"),
            )
            self.require_sandbox_host(request)
            response = await http.send(request, follow_redirects=False)
        except httpx.HTTPError as exc:
            kind = type(exc).__name__
            logger.warning("okx %s %s failed: %s", method, path, kind)
            if context in (Context.SUBMIT, Context.CANCEL):
                raise UnknownOrderState(
                    f"the connection to OKX failed ({kind}) before the order request was "
                    "confirmed; it may have executed. Reconcile with open_orders and fills_since."
                ) from None
            raise VenueUnavailable(
                f"could not reach OKX ({kind}). Check the network and retry."
            ) from None
        logger.debug("okx %s %s -> %s", method, path, response.status_code)
        return self._decode(response, context)

    def _decode(self, response: httpx.Response, context: Context) -> dict[str, Any]:
        body: dict[str, Any] | None = None
        try:
            parsed = json.loads(response.text, parse_float=Decimal)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            body = cast("dict[str, Any]", parsed)
        if body is not None:
            raw_code = body.get("code")
            code = None if raw_code in (None, "", 0, "0") else str(raw_code)
            if code is not None or response.status_code >= 400:
                if code is not None and is_duplicate_order(code) and context is Context.SUBMIT:
                    raise _DuplicateSent
                if code == "50102":
                    self._synced_at = None  # measure the offset again on the next signed call
                raise map_error(
                    response.status_code, code, _msg(body), _retry_after(response), context
                )
            return body
        if response.status_code >= 400:
            raise map_error(response.status_code, None, None, _retry_after(response), context)
        if context in (Context.SUBMIT, Context.CANCEL):
            raise UnknownOrderState(
                "OKX answered the order request with an unreadable body; it may have executed. "
                "Reconcile with open_orders and fills_since."
            )
        raise VenueUnavailable("OKX answered with an unreadable body. Retry later.")

    async def _sync_clock(self, *, force: bool = False) -> None:
        """Measure ``server - local`` from ``GET /api/v5/public/time`` every 30 minutes."""
        now = self.now()
        if not force and self._synced_at is not None and now - self._synced_at < _CLOCK_REFRESH:
            return
        sent = dt_to_ms(now)
        try:
            data = await self._send("GET", "/api/v5/public/time", signed=False, sync_clock=False)
            received = dt_to_ms(self.now())
            rows = data.get("data")
            if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
                raise VenueUnavailable("OKX returned no server time. Retry later.")
            server = int(rows[0]["ts"])
        except (VenueUnavailable, KeyError, TypeError, ValueError):
            if self._synced_at is not None:
                logger.warning("okx clock sync failed; keeping the last measured offset")
                return
            raise VenueUnavailable("could not read OKX server time. Retry later.") from None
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

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Verify the key, secret and passphrase with ``GET /api/v5/account/balance``."""
        self.require_connected()
        if self._authenticated:
            return None
        values = self._validate(inputs)
        self._key = values["api_key"]
        self._secret = values["api_secret"]
        self._passphrase = values["passphrase"]
        try:
            await self._send("GET", "/api/v5/account/balance", signed=True, context=Context.AUTH)
        except ConnectorError:
            self._key = None
            self._secret = None
            self._passphrase = None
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
        data = await self._send("GET", "/api/v5/public/instruments", {"instType": "SPOT"})
        rows = data.get("data")
        found: dict[str, Instrument] = {}
        skipped = 0
        if isinstance(rows, list):
            for item in rows:
                if not isinstance(item, dict):
                    skipped += 1
                    continue
                instrument = parse_instrument(item)
                if instrument is None:
                    skipped += 1
                else:
                    found[instrument.symbol] = instrument
        logger.debug("okx instruments: %d tradable, %d skipped", len(found), skipped)
        self._instruments = found
        self._instruments_at = now
        return found

    async def instruments(self) -> list[Instrument]:
        """Every live spot instrument with a usable tick and lot, sorted by symbol."""
        self.require_connected()
        return [item for _, item in sorted((await self._instrument_map()).items())]

    async def _instrument(self, symbol: str) -> Instrument:
        found = (await self._instrument_map()).get(symbol)
        if found is None:
            raise ConnectorConfigError(
                f"symbol '{symbol}' is not a tradable OKX spot instrument. "
                "Use a symbol from instruments().",
                field="symbol",
            )
        return found

    async def instrument(self, symbol: str) -> Instrument:
        """One symbol from the cached ``public/instruments`` read; unknown is a config error."""
        self.require_connected()
        return await self._instrument(symbol)

    async def constraints(self, symbol: str) -> Constraints:
        """The normalized constraints of one symbol (from ``public/instruments``, cached 1 h)."""
        self.require_connected()
        return Constraints.from_instrument(await self._instrument(symbol))

    # ------------------------------------------------------------------ touch

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """The top of book from ``GET /api/v5/market/ticker`` (Spec 35 C20).

        A public read, so it needs no key and never writes; it still goes through
        ``request_headers()`` so a SANDBOX request carries the demo marker (C13). ``bidPx``,
        ``bidSz``, ``askPx`` and ``askSz`` are level one and ``ts`` is the venue's millisecond
        stamp, which becomes ``Quote.at``; ``at`` is only the fallback. A missing or empty side
        is ``None``; a published zero or inverted touch is returned unchanged and refused by the
        executor.
        """
        self.require_connected()
        instrument = await self._instrument(symbol)
        data = await self._send("GET", "/api/v5/market/ticker", {"instId": instrument.symbol})
        rows = data.get("data")
        if not isinstance(rows, list):
            return None
        row = next(
            (
                item
                for item in rows
                if isinstance(item, dict) and item.get("instId") == instrument.symbol
            ),
            None,
        )
        if row is None:
            return None
        return parse_quote(row, at=at if at is not None else self.now())

    # ------------------------------------------------------------------ account

    async def account(self) -> AccountSnapshot:
        """Cash in stablecoins, one position per held currency, equity from ``totalEq``.

        OKX's account is multi-currency; ``totalEq`` is denominated in USD and is the authoritative
        equity. A non-stable currency with no ``eqUsd`` value keeps its quantity and serializes
        ``market_price``/``market_value`` as null, named in ``last_account_warnings``; nothing is
        valued by guess.
        """
        self.require_authenticated()
        data = await self._send("GET", "/api/v5/account/balance", signed=True)
        rows = data.get("data")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise VenueUnavailable("OKX returned no balance row. Retry later.")
        book = parse_balance(rows[0], self.now())
        self.last_account_warnings = book.warnings
        if book.warnings:
            logger.warning("okx account: %d balances have no USD mark", len(book.warnings))
        return AccountSnapshot(
            account_id=f"{self.id}:{self.config.account}",
            environment=self.environment,
            currency=book.currency,
            cash=book.cash,
            equity=book.equity,
            buying_power=book.buying_power,
            positions=book.positions,
            at=book.at,
        )

    # ------------------------------------------------------------------ orders

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        """Take the orders of this home, whichever process sent them, by their core ids."""
        for core_id in orders:
            self._name(core_id)

    def _name(self, core_id: str) -> None:
        """Let the id that OKX got for ``core_id`` stand for it (``venue_client_order_id``).

        When two core ids share one id at OKX, no answer tells them apart: that id then stays as
        OKX gives it, in whatever order the two came.
        """
        venue_id = venue_client_order_id(core_id)
        known = self._reverse.setdefault(venue_id, core_id)
        if known != core_id and venue_id not in self._shared_ids:
            self._shared_ids.add(venue_id)
            logger.warning("okx: two orders share one id at the venue; it is shown as it is")

    def _core_id(self, venue_id: str) -> str:
        if venue_id in self._shared_ids:
            return venue_id
        return self._reverse.get(venue_id, venue_id)

    def _core_id_for_fill(self, row: Mapping[str, Any]) -> str:
        venue_cid = str(row.get("clOrdId") or "")
        if venue_cid.strip():
            return self._core_id(venue_cid)
        symbol = str(row.get("instId") or "")
        ord_id = str(row.get("ordId") or "")
        return self._order_ids.get((symbol, ord_id), ord_id)

    def _remember(self, core_id: str, symbol: str, ord_id: str | None) -> None:
        self._name(core_id)
        self._symbols_seen.add(symbol)
        if ord_id:
            self._order_ids[(symbol, ord_id)] = core_id

    @staticmethod
    def _same_content(order: OrderRequest, row: Mapping[str, Any]) -> bool:
        if str(row.get("instId")) != order.symbol:
            return False
        if str(row.get("side")).lower() != order.side.value.lower():
            return False
        if str(row.get("tdMode")) != "cash":
            return False
        try:
            quantity = dec(row.get("sz"), "sz")
        except ValueError:
            return False
        if quantity != order.qty:
            return False
        raw_type = str(row.get("ordType") or "")
        if order.type is OrderType.MARKET:
            # The connector always sends tgtCcy=base_ccy for a market order, so sz is a base
            # quantity. An order without that marker has different sz semantics.
            return raw_type == "market" and str(row.get("tgtCcy") or "") == "base_ccy"
        if order.type is OrderType.LIMIT:
            if raw_type != TIF_ORD_TYPE[order.tif] or order.limit_price is None:
                return False
            try:
                price = dec(row.get("px"), "px")
            except ValueError:
                return False
            return bool(price == order.limit_price)
        return False

    def _ack_from(
        self,
        order: OrderRequest,
        row: Mapping[str, Any],
        *,
        duplicate: bool,
        warnings: tuple[str, ...] = (),
    ) -> OrderAck:
        raw_state = str(row.get("state") or "")
        status = map_status(raw_state) if raw_state else OrderStatus.NEW
        moment = row.get("ts") or row.get("cTime") or row.get("uTime")
        submitted = ms_to_dt(moment) if moment not in (None, "") else self.now()
        venue_id = str(row.get("ordId") or "") or None
        return OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=venue_id,
            status=status,
            submitted_at=submitted,
            warnings=tuple(warnings),
            duplicate=duplicate,
        )

    async def _find_existing(self, symbol: str, venue_id: str) -> Mapping[str, Any] | None:
        """The venue's order for this id in any state, or ``None`` when it never existed."""
        try:
            data = await self._send(
                "GET",
                "/api/v5/trade/order",
                {"instId": symbol, "clOrdId": venue_id},
                signed=True,
                context=Context.QUERY,
            )
        except UnknownOrderState:
            return None
        rows = data.get("data")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            return None
        return cast("Mapping[str, Any]", rows[0])

    def _ord_type(self, order: OrderRequest) -> str:
        if order.type is OrderType.MARKET:
            if order.tif is TimeInForce.FOK:
                raise ConstraintViolation(
                    "an OKX spot market order cannot be fill-or-kill.",
                    problems=[
                        {
                            "field": "tif",
                            "message": "use a LIMIT order with tif FOK, or a MARKET order "
                            "with tif IOC/DAY/GTC.",
                        }
                    ],
                )
            return "market"
        if order.limit_price is None:
            raise ConstraintViolation(
                "a LIMIT order needs a limit_price.",
                problems=[{"field": "limit_price", "message": "a LIMIT order needs a price."}],
            )
        return TIF_ORD_TYPE[order.tif]

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Send a ``MARKET`` or ``LIMIT`` order, idempotent on ``client_order_id`` (D9).

        OKX accepts a repeated ``clOrdId`` only while the earlier order is still open, and a new
        process cannot rely on memory, so before the first write the venue is asked for that id.
        An order that exists is returned as a duplicate (same content) or refused as
        ``ORDER_DUPLICATE`` (different content).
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
        if order.reduce_only:
            raise ConstraintViolation(
                "reduce_only is not available on OKX spot.",
                problems=[{"field": "reduce_only", "message": "OKX spot has no reduce-only."}],
            )
        instrument = await self._instrument(order.symbol)
        check_constraints(instrument, order)
        ord_type = self._ord_type(order)
        venue_id = venue_client_order_id(order.client_order_id)
        existing = await self._find_existing(order.symbol, venue_id)
        duplicate = existing is not None
        if existing is not None:
            if not self._same_content(order, existing):
                raise DuplicateOrder(
                    f"client_order_id '{order.client_order_id}' already exists at OKX with "
                    "different content. Choose a new id for a new intent.",
                    client_order_id=order.client_order_id,
                )
            ack = self._ack_from(order, existing, duplicate=False)
        else:
            try:
                ack = await self._place(order, venue_id, ord_type)
            except _DuplicateSent:
                existing = await self._find_existing(order.symbol, venue_id)
                if existing is None:
                    raise UnknownOrderState(
                        "OKX says the order id is in use but returns no such order. "
                        "Reconcile with open_orders before retrying.",
                        client_order_id=order.client_order_id,
                    ) from None
                if not self._same_content(order, existing):
                    raise DuplicateOrder(
                        f"client_order_id '{order.client_order_id}' already exists at OKX with "
                        "different content. Choose a new id for a new intent.",
                        client_order_id=order.client_order_id,
                    ) from None
                ack = self._ack_from(order, existing, duplicate=False)
                duplicate = True
        self._records[order.client_order_id] = _Record(
            order.content_key(), ack, order.symbol, venue_id
        )
        self._remember(order.client_order_id, order.symbol, ack.venue_order_id)
        return replace(ack, duplicate=duplicate)

    async def _place(self, order: OrderRequest, venue_id: str, ord_type: str) -> OrderAck:
        body: dict[str, Any] = {
            "instId": order.symbol,
            "tdMode": "cash",
            "clOrdId": venue_id,
            "side": order.side.value.lower(),
            "ordType": ord_type,
            "sz": plain(order.qty),
        }
        warnings: list[str] = []
        if order.type is OrderType.LIMIT:
            if order.limit_price is None:
                raise ConstraintViolation(
                    "a LIMIT order needs a limit_price.",
                    problems=[{"field": "limit_price", "message": "a LIMIT order needs a price."}],
                )
            body["px"] = plain(order.limit_price)
            if order.tif is TimeInForce.DAY:
                warnings.append("tif DAY sent as GTC: OKX spot has no day order")
        else:
            # sz is always the base quantity in this connector; the venue's buy default is
            # quote_ccy. banAmend refuses a silent size reduction instead of changing the order
            # the caller asked for. The Place order table types it Boolean, so it is a JSON
            # boolean here, never the string "true".
            body["tgtCcy"] = "base_ccy"
            body["banAmend"] = True
        data = await self._send(
            "POST", "/api/v5/trade/order", body=body, signed=True, context=Context.SUBMIT
        )
        rows = data.get("data")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise UnknownOrderState(
                "OKX accepted the order request but returned no order row; it may have executed. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=order.client_order_id,
            )
        row = cast("Mapping[str, Any]", rows[0])
        s_code = str(row.get("sCode") or "0")
        if s_code not in ("", "0"):
            if is_duplicate_order(s_code):
                raise _DuplicateSent
            raise map_error(200, s_code, _s_msg(row), None, Context.SUBMIT) from None
        venue_id_result = str(row.get("ordId") or "")
        if not venue_id_result:
            raise UnknownOrderState(
                "OKX accepted the order but returned no ordId; it may have executed. Reconcile "
                "with open_orders and fills_since.",
                client_order_id=order.client_order_id,
            )
        ack = self._ack_from(order, row, duplicate=False, warnings=tuple(warnings))
        return replace(ack, venue_order_id=venue_id_result)

    async def cancel(self, client_order_id: str) -> None:
        """Cancel an open order; a closed, canceled or never-sent id is ``ORDER_UNKNOWN``."""
        self.require_authenticated()
        record = self._records.get(client_order_id)
        if record is not None:
            symbol, venue_id = record.symbol, record.venue_id
        else:
            venue_id = venue_client_order_id(client_order_id)
            match = next(
                (
                    row
                    for row in await self._open_rows()
                    if str(row.get("clOrdId") or "") == venue_id
                ),
                None,
            )
            if match is None:
                raise UnknownOrderState(
                    "no open OKX order has that client_order_id. It is closed or was never sent; "
                    "reconcile with open_orders and fills_since.",
                    client_order_id=client_order_id,
                )
            symbol = str(match.get("instId") or "")
        try:
            data = await self._send(
                "POST",
                "/api/v5/trade/cancel-order",
                body={"instId": symbol, "clOrdId": venue_id},
                signed=True,
                context=Context.CANCEL,
            )
        except UnknownOrderState as exc:
            exc.details.setdefault("client_order_id", client_order_id)
            raise
        rows = data.get("data")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise UnknownOrderState(
                "OKX did not confirm the cancel; round-trip it with open_orders before retrying.",
                client_order_id=client_order_id,
            )
        row = cast("Mapping[str, Any]", rows[0])
        s_code = str(row.get("sCode") or "0")
        if s_code not in ("", "0"):
            error = map_error(200, s_code, _s_msg(row), None, Context.CANCEL)
            if isinstance(error, UnknownOrderState):
                error.details.setdefault("client_order_id", client_order_id)
            raise error

    async def _open_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        after: str | None = None
        for _ in range(_MAX_ORDER_PAGES):
            params = {"instType": "SPOT", "limit": str(_MAX_PAGE)}
            if after is not None:
                params["after"] = after
            data = await self._send("GET", "/api/v5/trade/orders-pending", params, signed=True)
            page = [item for item in data.get("data") or [] if isinstance(item, dict)]
            rows.extend(cast("list[dict[str, Any]]", page))
            if len(page) < _MAX_PAGE:
                break
            oldest = min(page, key=lambda item: int(item.get("ordId") or 0))
            next_after = str(oldest.get("ordId") or "")
            if not next_after or next_after == after:
                break
            after = next_after
        else:
            raise VenueUnavailable(
                "OKX returned more open orders than this connector pages in one call. Cancel "
                "some orders or query a single instrument, then retry."
            )
        return rows

    @staticmethod
    def _order_sort_key(state: OrderState) -> tuple[int, str, str]:
        raw = state.venue_order_id or ""
        return (int(raw) if raw.isdigit() else 0, raw, state.symbol)

    async def open_orders(self) -> list[OrderState]:
        """Orders still open at OKX, ordered by venue order id.

        ``orders-pending`` returns ``live`` and ``partially_filled``; a status word this connector
        does not know maps to ``UNKNOWN`` and stays visible for reconciliation.
        """
        self.require_authenticated()
        states: list[OrderState] = []
        for row in await self._open_rows():
            state = parse_order_state(row, self._core_id)
            if state.status in _OPEN:
                states.append(state)
                if state.venue_order_id:
                    self._order_ids[(state.symbol, state.venue_order_id)] = state.client_order_id
        return sorted(states, key=self._order_sort_key)

    # ------------------------------------------------------------------ fills

    @staticmethod
    def _fill_key(row: Mapping[str, Any]) -> tuple[int, int]:
        return (int(row.get("ts") or 0), int(row.get("billId") or 0))

    async def _fill_rows(self, last: tuple[int, int] | None) -> list[dict[str, Any]]:
        """Every fill page back to ``last`` (or the oldest retained), newest first internally."""
        unique: dict[int, dict[str, Any]] = {}
        after: str | None = None
        for _ in range(_MAX_FILL_PAGES):
            params = {"instType": "SPOT", "limit": str(_MAX_PAGE)}
            if after is not None:
                params["after"] = after
            data = await self._send("GET", "/api/v5/trade/fills-history", params, signed=True)
            page = [
                item
                for item in data.get("data") or []
                if isinstance(item, dict) and str(item.get("instType")) == "SPOT"
            ]
            if not page:
                break
            for item in page:
                bill_id = str(item.get("billId") or "")
                if bill_id:
                    unique[int(bill_id)] = cast("dict[str, Any]", item)
            oldest = min(page, key=self._fill_key)
            if last is not None and self._fill_key(oldest)[0] < last[0]:
                break
            if len(page) < _MAX_PAGE:
                break
            next_after = str(oldest.get("billId") or "")
            if not next_after or next_after == after:
                break
            after = next_after
        else:
            raise VenueUnavailable(
                "OKX fills history is larger than this connector pages in one call. Reconcile "
                "with a cursor from a recent fills_since page."
            )
        return sorted(unique.values(), key=self._fill_key)

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills strictly after ``cursor``, oldest first, at most ``fills_page_size`` per page.

        ``fills-history`` is newest-first and cursorless by page, so the connector walks backwards
        with ``after`` until it reaches the cursor (or the oldest retained fill), then returns the
        oldest page. The cursor is ``okx1:<ts>:<billId>``, the position after the last returned
        fill. A page with no fills echoes the input cursor.
        """
        self.require_authenticated()
        last = parse_cursor(cursor) if cursor is not None else None
        rows = await self._fill_rows(last)
        if last is not None:
            rows = [row for row in rows if self._fill_key(row) > last]
        page = rows[: self._page_size]
        if not page:
            return FillsPage(fills=(), cursor=cursor)
        new_cursor = fills_cursor(*self._fill_key(page[-1]))
        fills = tuple(parse_fill(row, self._core_id_for_fill(row)) for row in page)
        if not all(n.is_finite() for fill in fills for n in (fill.qty, fill.price, fill.fee)):
            raise VenueUnavailable(
                "OKX returned a fill whose amount is not a number; no fill is skipped, so the call "
                "stops. Retry later or report the fill."
            )
        return FillsPage(fills=fills, cursor=new_cursor)

    # ------------------------------------------------------------------ doctor

    async def doctor(self) -> list[Check]:
        """Credentials, permissions, clock skew, IP allowlist hint and demo-vs-live host."""
        checks: list[Check] = [await self._doctor_clock()]
        data: Mapping[str, Any] | None = None
        auth_error: ConnectorError | None = None
        if not self.authenticated:
            checks.append(
                Check(
                    "credentials",
                    False,
                    "not authenticated",
                    "Run the credentials auth step with the API key, secret and passphrase.",
                )
            )
        else:
            try:
                data = await self._send("GET", "/api/v5/account/config", signed=True)
                checks.append(
                    Check("credentials", True, "the key, secret and passphrase are accepted")
                )
            except ConnectorError as exc:
                auth_error = exc
                checks.append(Check("credentials", False, exc.code, str(exc)))
        checks.append(self._permission_check(data))
        checks.append(self._allowlist_check(data, auth_error))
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
        detail = f"local clock is {skew:+d} ms from OKX (signed requests are corrected by it)"
        fix = "" if ok else "Sync the system clock (NTP); OKX rejects a skew above 30 seconds."
        return Check("clock_skew", ok, detail, fix)

    @staticmethod
    def _permission_check(data: Mapping[str, Any] | None) -> Check:
        if data is None:
            return Check("permissions", False, "not checked", "Fix the credentials check first.")
        rows = data.get("data")
        row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
        raw = str(row.get("perm") or "")
        permissions = {part.strip() for part in raw.split(",") if part.strip()}
        trade = "trade" in permissions
        return Check(
            "permissions",
            trade,
            f"perm={raw or 'unreported'}",
            "" if trade else "Enable Trade permission on the API key in OKX API management.",
        )

    @staticmethod
    def _allowlist_check(data: Mapping[str, Any] | None, error: ConnectorError | None) -> Check:
        if data is not None:
            return Check(
                "ip_allowlist",
                True,
                "a signed call from this machine succeeded (OKX does not report the allowlist)",
            )
        code = "" if error is None else str(error.details.get("venue_code") or "")
        if code in IP_ALLOWLIST_CODES:
            return Check(
                "ip_allowlist",
                False,
                f"OKX refused this machine's IP ({code})",
                "Add this machine's public IP to the API key's allowlist in the OKX API "
                "management page, then authenticate again.",
            )
        return Check(
            "ip_allowlist",
            False,
            "not proven: a signed call was refused",
            "Fix the credentials check first; if the key is IP-restricted, add this machine's "
            "public IP to its allowlist (OKX code 50110).",
        )

    def _environment_check(self) -> Check:
        """Report the C13 host and marker state for this account."""
        host = hostname(self.resolve_base_url(self.environment))
        own = {item.lower() for item in self.hosts.get(self.environment, ())}
        live_hosts = {item.lower() for item in self.hosts.get(Environment.LIVE, ())}
        declared = {name.lower(): value for name, value in self.sandbox_headers.items()}
        sent = {name.lower(): value for name, value in self.request_headers().items()}
        shared = host is not None and host in live_hosts
        if self.environment is Environment.SANDBOX:
            marked = all(sent.get(name) == value for name, value in declared.items())
            ok = host in own and (not shared or marked)
            suffix = " with the sandbox marker" if shared else ""
            detail = f"SANDBOX uses {host or 'no host'}{suffix}"
        else:
            leaked = any(name in sent for name in declared)
            ok = host in own and not leaked
            detail = f"LIVE uses {host or 'no host'} without the sandbox marker"
        return Check(
            "environment",
            ok,
            detail,
            ""
            if ok
            else (
                "Set base_url to a declared host; a SANDBOX request on a shared host needs the "
                "marker, and a LIVE request must not carry it."
            ),
        )


def _s_msg(row: Mapping[str, Any]) -> str | None:
    value = row.get("sMsg")
    return value if isinstance(value, str) else None


class _DuplicateSent(Exception):
    """OKX said the ``clOrdId`` already exists."""
