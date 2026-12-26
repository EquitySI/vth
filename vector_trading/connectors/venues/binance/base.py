"""The Binance spot flow every half inherits: connect, auth, read, submit, cancel and doctor.

This class maps, signs and translates. It does not round, cap, halt or decide whether an order is
allowed (core owns that, C7); the one local check is the core ``check_constraints`` helper, which
the contract requires before a write. The mapping itself lives in :mod:`wire`; this module holds
only the flow (Spec 34, section 6), so a half overrides a method only where the venue differs.

Secrets are inputs: the key and secret arrive in ``auth()``, live in two private attributes and are
used only to sign. They are never logged, returned or placed in an exception message, and no URL,
query string or venue ``msg`` is logged or put in an error either.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlparse

import httpx

from vector_trading.connectors.base import (
    check_constraints,
    no_client,
)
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
    Fill,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    TimeInForce,
)
from vector_trading.connectors.venues import VenueBase

from .wire import (
    HOSTS,
    MARKERS,
    TIF_MAP,
    Context,
    dec,
    fills_cursor,
    is_duplicate_order,
    map_error,
    map_status,
    ms_to_dt,
    parse_fill,
    parse_fills_cursor,
    parse_instrument,
    parse_order_state,
    parse_quote,
    plain,
    sign,
    to_ms,
    venue_client_order_id,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["BinanceBase"]

logger = logging.getLogger(__name__)

_OPEN = {OrderStatus.PENDING, OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED, OrderStatus.UNKNOWN}
_SYMBOL_LIST = re.compile(r"^[A-Z0-9]{1,20}(?:,[A-Z0-9]{1,20})*$")
_CLOCK_REFRESH = timedelta(minutes=30)
#: The offset of one measurement is wrong by at most half its round trip. Binance takes a timestamp
#: at most 1 s ahead of its clock: 750 ms leaves 250 ms for rounding and 30 minutes of drift.
_CLOCK_ROUND_TRIP_MS = 1500
_CLOCK_ATTEMPTS = 3
_INSTRUMENTS_TTL = timedelta(hours=1)
_MAX_RECV_WINDOW_MS = 60_000
_MAX_PAGE = 1000
_DEFAULT_SKEW_LIMIT_MS = 1000
_ACCOUNT_QUERY = {"omitZeroBalances": "true"}
#: "Unknown order sent." and "Order does not exist.". ``-2026`` is neither: that order was there.
_NO_SUCH_ORDER = frozenset({"-2011", "-2013"})


@dataclass(frozen=True)
class _Record:
    """What one accepted submit left behind: enough to replay it and to cancel it."""

    content: tuple[Any, ...]
    ack: OrderAck
    symbol: str
    venue_id: str


def _json(text: str) -> Any:
    """Parse a body with exact decimals: a JSON number can never become a ``float``."""
    return json.loads(text, parse_float=Decimal)


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


_SIGNATURE_QUERY = re.compile(r"[&?]signature=[^&\s\"]+")


class _StripSignatures(logging.Filter):
    """Remove the ``signature`` query value from a record's text.

    ``httpx`` logs every request URL at INFO with its query string. A signature authorises one
    request inside ``recv_window``, so it is credential material and never belongs in a log. Only
    arguments that carry a ``signature=`` are rewritten; nothing else is hidden.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not isinstance(record.args, tuple):
            return True
        changed = False
        args: list[Any] = []
        for item in record.args:
            text = str(item)
            cleaned = _SIGNATURE_QUERY.sub("", text) if "signature=" in text else text
            if cleaned != text:
                item = cleaned
                changed = True
            args.append(item)
        if changed:
            record.args = tuple(args)
        return True


def _install_log_guard() -> None:
    """Install the signature filter on ``httpx`` once per process."""
    http_logger = logging.getLogger("httpx")
    if not any(isinstance(item, _StripSignatures) for item in http_logger.filters):
        http_logger.addFilter(_StripSignatures())


class BinanceBase(VenueBase):
    """The Binance spot flow both halves inherit; never registered on its own."""

    #: Declared here because the base assigns it in ``__init__``; keeps mypy precise.
    _http: httpx.AsyncClient | None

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
        options = self.config.options
        self._quote_asset = options.get("quote_asset", "USDT").strip().upper() or "USDT"
        self._recv_window = self._int_option("recv_window_ms", 5000, 1, _MAX_RECV_WINDOW_MS)
        self._page_size = self._int_option("fills_page_size", 500, 1, _MAX_PAGE)
        listed = options.get("symbols", "").replace(" ", "").upper()
        if listed and not _SYMBOL_LIST.fullmatch(listed):
            raise ConnectorConfigError(
                "option 'symbols' must be a comma list such as BTCUSDT,ETHUSDT.",
                field="symbols",
            )
        self._option_symbols = tuple(item for item in listed.split(",") if item)
        self._owns_http = http is None
        self._key: str | None = None
        self._secret: str | None = None
        self._offset_ms = 0
        self._synced_at: datetime | None = None
        self._instruments: dict[str, Instrument] = {}
        self._instruments_at: datetime | None = None
        self._records: dict[str, _Record] = {}
        #: The id at Binance -> the core's id, but for the ids that two core ids share.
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
        _install_log_guard()
        if self._http is None:
            raise no_client(self.id)
        self._mark_connected()

    async def close(self) -> None:
        """Drop the session: credentials, caches and, if we created it, the HTTP client."""
        if self._owns_http and self._http is not None:
            await self._http.aclose()
            self._http = None
        self._key = None
        self._secret = None
        self._synced_at = None
        self._mark_disconnected()

    # ------------------------------------------------------------------ HTTP

    async def _send(
        self,
        method: str,
        path: str,
        params: Mapping[str, str] | None = None,
        *,
        signed: bool = False,
        context: Context = Context.READ,
    ) -> Any:
        """One request; a signed read that gets ``-1021`` measures the clock and is sent once more.

        Only a ``GET`` is ever sent again. An order or a cancel leaves at most once, also after a
        ``-1021``: the next signed call measures the clock.
        """
        try:
            return await self._send_once(method, path, params, signed=signed, context=context)
        except ConnectorConfigError as exc:
            late = exc.details.get("venue_code") == "-1021"
            if not (late and signed and method == "GET"):
                raise
        logger.warning("binance %s %s: timestamp refused, measuring the clock again", method, path)
        return await self._send_once(method, path, params, signed=signed, context=context)

    async def _send_once(
        self,
        method: str,
        path: str,
        params: Mapping[str, str] | None,
        *,
        signed: bool,
        context: Context,
    ) -> Any:
        """One request. Signed calls carry ``timestamp``, ``recvWindow`` and ``signature``."""
        http = self._http
        if http is None or not self._connected:
            self.require_connected()
            raise VenueUnavailable("connector is closed. Call connect() first.")
        base = (self.resolve_base_url(self.environment) or "").rstrip("/")
        items: list[tuple[str, str]] = list((params or {}).items())
        extra: dict[str, str] = {}
        if signed:
            assert self._key is not None  # noqa: S101 - callers check authentication first
            await self._sync_clock()
            items.append(("recvWindow", str(self._recv_window)))
            items.append(("timestamp", str(to_ms(self.now()) + self._offset_ms)))
            extra["X-MBX-APIKEY"] = self._key
        headers = self.request_headers(extra)
        query = "&".join(f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in items)
        if signed:
            assert self._secret is not None  # noqa: S101 - callers check authentication first
            query = f"{query}&signature={sign(self._secret, query)}"
        url = f"{base}{path}?{query}" if query else f"{base}{path}"
        write = context in (Context.SUBMIT, Context.CANCEL)
        try:
            request = http.build_request(method, url, headers=headers)
            self.require_sandbox_host(request)
            response = await http.send(request, follow_redirects=False)
        except httpx.HTTPError as exc:
            kind = type(exc).__name__
            logger.warning("binance %s %s failed: %s", method, path, kind)
            if write:
                raise UnknownOrderState(
                    f"the connection to Binance failed ({kind}) before the order request was "
                    "confirmed; it may have executed. Reconcile with open_orders and fills_since."
                ) from None
            raise VenueUnavailable(
                f"could not reach Binance ({kind}). Check the network and retry."
            ) from None
        logger.debug("binance %s %s -> %s", method, path, response.status_code)
        return self._decode(response, context)

    def _decode(self, response: httpx.Response, context: Context) -> Any:
        body: Any = None
        try:
            body = _json(response.text)
        except ValueError:
            body = None
        if response.status_code >= 400:
            code: int | None = None
            message: str | None = None
            if isinstance(body, dict):
                raw_code = body.get("code")
                code = int(raw_code) if isinstance(raw_code, (int, Decimal)) else None
                raw_msg = body.get("msg")
                message = raw_msg if isinstance(raw_msg, str) else None
            error = map_error(response.status_code, code, message, _retry_after(response), context)
            if context is Context.SUBMIT and is_duplicate_order(code, message):
                raise _DuplicateSent from None
            if code == -1021:
                self._synced_at = None  # measure the offset again on the next signed call
            if context is Context.QUERY and isinstance(error, UnknownOrderState):
                error.details["venue_code"] = str(code)
            raise error
        if body is None:
            if context in (Context.SUBMIT, Context.CANCEL):
                raise UnknownOrderState(
                    "Binance answered the order request with an unreadable body; it may have "
                    "executed. Reconcile with open_orders and fills_since."
                )
            raise VenueUnavailable("Binance answered with an unreadable body. Retry later.")
        return body

    async def _sync_clock(self, *, force: bool = False) -> None:
        """Measure ``serverTime - local`` from ``GET /api/v3/time``; refresh every 30 minutes.

        A measurement counts only when its round trip is short enough. When none of three counts,
        ``VENUE_UNAVAILABLE`` is raised and the earlier offset stays as it was: good until it is 30
        minutes old, or until a ``-1021`` shows that it is wrong.
        """
        now = self.now()
        if not force and self._synced_at is not None and now - self._synced_at < _CLOCK_REFRESH:
            return
        for _ in range(_CLOCK_ATTEMPTS):
            sent = to_ms(self.now())
            data = await self._send("GET", "/api/v3/time")
            answered = self.now()
            received = to_ms(answered)
            # Below zero: this machine's clock was set back in between.
            if 0 <= received - sent <= _CLOCK_ROUND_TRIP_MS:
                self._offset_ms = int(data["serverTime"]) - (sent + received) // 2
                self._synced_at = answered
                return
            logger.warning("binance clock: a time request took %d ms, not used", received - sent)
        raise VenueUnavailable(
            "Binance's clock could not be measured: none of three time requests came back within "
            f"{_CLOCK_ROUND_TRIP_MS} ms, so no request can be signed. Check the network and retry."
        )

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
                    f"auth step '{step.id}' needs the field '{spec.name}'.", field=spec.name
                )
            values[spec.name] = raw.strip()
        return values

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Verify the key and secret with ``GET /api/v3/account``; the plan has one step."""
        self.require_connected()
        if self._authenticated:
            return None
        values = self._validate(inputs)
        self._key, self._secret = values["api_key"], values["api_secret"]
        try:
            await self._send(
                "GET",
                "/api/v3/account",
                _ACCOUNT_QUERY,
                signed=True,
                context=Context.AUTH,
            )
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
        data = await self._send("GET", "/api/v3/exchangeInfo", {"permissions": "SPOT"})
        found: dict[str, Instrument] = {}
        skipped = 0
        for item in data.get("symbols", []):
            instrument = parse_instrument(item)
            if instrument is None:
                skipped += 1
            else:
                found[instrument.symbol] = instrument
        logger.debug("binance exchangeInfo: %d instruments, %d skipped", len(found), skipped)
        self._instruments = found
        self._instruments_at = now
        return found

    async def instruments(self) -> list[Instrument]:
        """Every ``TRADING`` spot symbol with a usable tick and step, sorted by symbol."""
        self.require_connected()
        return [item for _, item in sorted((await self._instrument_map()).items())]

    async def _instrument(self, symbol: str) -> Instrument:
        found = (await self._instrument_map()).get(symbol)
        if found is None:
            raise ConnectorConfigError(
                f"symbol '{symbol}' is not a tradable Binance spot instrument. "
                "Use a symbol from instruments().",
                field="symbol",
            )
        return found

    async def instrument(self, symbol: str) -> Instrument:
        """One symbol from the cached ``exchangeInfo`` read; unknown is a config error."""
        self.require_connected()
        return await self._instrument(symbol)

    async def constraints(self, symbol: str) -> Constraints:
        """The normalized constraints of one symbol (from ``exchangeInfo``, cached 1 h)."""
        self.require_connected()
        return Constraints.from_instrument(await self._instrument(symbol))

    # ------------------------------------------------------------------ account

    async def account(self) -> AccountSnapshot:
        """Cash in the quote asset, one position per priced base asset, equity at the marks.

        A held asset with no ``<asset><quote>`` mark is left out of ``positions`` and ``equity``
        and named in ``last_account_warnings``; nothing is valued by guess.
        """
        self.require_authenticated()
        data = await self._send("GET", "/api/v3/account", _ACCOUNT_QUERY, signed=True)
        totals: dict[str, tuple[Decimal, Decimal]] = {}
        for row in data.get("balances", []):
            free, locked = dec(row["free"], "free"), dec(row["locked"], "locked")
            if free + locked > 0:
                totals[str(row["asset"])] = (free, locked)
        free_quote, locked_quote = totals.pop(self._quote_asset, (Decimal(0), Decimal(0)))
        cash = free_quote + locked_quote
        marks: dict[str, Decimal] = {}
        if totals:
            for row in await self._send("GET", "/api/v3/ticker/price"):
                marks[str(row["symbol"])] = dec(row["price"], "price")
        positions: list[Position] = []
        unpriced: list[str] = []
        equity = cash
        for asset in sorted(totals):
            quantity = sum(totals[asset], Decimal(0))
            pair = f"{asset}{self._quote_asset}"
            mark = marks.get(pair)
            if mark is None:
                unpriced.append(asset)
                continue
            value = quantity * mark
            # Binance reports no cost basis for spot balances; avg_price repeats the mark.
            positions.append(Position(pair, quantity, mark, mark, value))
            equity += value
        self.last_account_warnings = tuple(
            f"no {self._quote_asset} mark for {asset}: left out of positions and equity"
            for asset in unpriced
        )
        if unpriced:
            logger.warning("binance account: %d held assets have no mark price", len(unpriced))
        return AccountSnapshot(
            account_id=f"{self.id}:{self.config.account}",
            environment=self.environment,
            currency=self._quote_asset,
            cash=cash,
            equity=equity,
            buying_power=free_quote,
            positions=tuple(positions),
            at=self.now(),
        )

    # ------------------------------------------------------------------ touch

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """The best bid and ask from ``GET /api/v3/ticker/bookTicker`` (Spec 35 C20).

        A public read, so it needs no key and never writes. ``bookTicker`` carries no timestamp:
        a fresh touch is stamped at the caller's snapshot reading ``at``, or at the connector
        clock when it read for no instant. A missing or empty side is ``None``; a published zero
        or inverted touch is returned unchanged and refused by the executor.
        """
        self.require_connected()
        instrument = await self._instrument(symbol)
        data = await self._send("GET", "/api/v3/ticker/bookTicker", {"symbol": instrument.symbol})
        if not isinstance(data, dict):
            return None
        return parse_quote(data, at=at if at is not None else self.now())

    # ------------------------------------------------------------------ orders

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        """Take the orders of this home, whichever process sent them, by their core ids.

        Only names are learned. A symbol is not: ``fills_since`` asks for the same symbols as
        before, so no request is added.
        """
        for core_id in orders:
            self._name(core_id)

    def _name(self, core_id: str) -> None:
        """Let the id that Binance got for ``core_id`` stand for it (``venue_client_order_id``).

        When two core ids share one id at Binance, no answer tells them apart: that id then stays
        as Binance gives it, in whatever order the two came.
        """
        venue_id = venue_client_order_id(core_id)
        known = self._reverse.setdefault(venue_id, core_id)
        if known != core_id and venue_id not in self._shared_ids:
            self._shared_ids.add(venue_id)
            logger.warning("binance: two orders share one id at the venue; it is shown as it is")

    def _remember(self, core_id: str, symbol: str) -> None:
        self._name(core_id)
        self._symbols_seen.add(symbol)

    def _core_id(self, venue_id: str) -> str:
        if venue_id in self._shared_ids:
            return venue_id
        return self._reverse.get(venue_id, venue_id)

    def _id_of(self, client_id: str, order_id: str) -> str:
        """The core's id of the order that Binance calls ``client_id``, or ``client_id`` when this
        home does not know it; Binance's number of the order when it has no client id."""
        return self._core_id(client_id) if client_id.strip() else order_id

    @staticmethod
    def _same_content(order: OrderRequest, venue: Mapping[str, Any]) -> bool:
        if (
            str(venue.get("symbol")) != order.symbol
            or str(venue.get("side")) != order.side.value
            or dec(venue.get("origQty"), "origQty") != order.qty
        ):
            return False
        if order.type is OrderType.LIMIT:
            return (
                "LIMIT" in str(venue.get("type"))
                and dec(venue.get("price"), "price") == order.limit_price
                and str(venue.get("timeInForce")) == TIF_MAP[order.tif]
            )
        return str(venue.get("type")) == "MARKET"

    def _ack_from(
        self, order: OrderRequest, venue: Mapping[str, Any], *, duplicate: bool
    ) -> OrderAck:
        moment = venue.get("transactTime", venue.get("updateTime", venue.get("time", 0)))
        return OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=str(venue["orderId"]),
            status=map_status(venue.get("status")),
            submitted_at=ms_to_dt(moment),
            warnings=(),
            duplicate=duplicate,
        )

    async def _find_existing(self, symbol: str, venue_id: str) -> Mapping[str, Any] | None:
        """The venue's order for this id in any state, or ``None`` when it never existed."""
        try:
            found = await self._send(
                "GET",
                "/api/v3/order",
                {"symbol": symbol, "origClientOrderId": venue_id},
                signed=True,
                context=Context.QUERY,
            )
        except UnknownOrderState:
            return None
        return found if isinstance(found, dict) else None

    async def find_order(self, order: OrderRequest, sent_at: datetime) -> OrderState | None:
        """The order under its client order id, in any state; ``None`` when Binance has none.

        One ``GET /api/v3/order``. Only Binance's own "no such order" is ``None``; an answer that
        cannot be read is an error, and an order of other content under the id is
        ``ORDER_UNKNOWN``. ``sent_at`` is not needed: the id names the order.
        """
        self.require_authenticated()
        venue_id = venue_client_order_id(order.client_order_id)
        try:
            found = await self._send(
                "GET",
                "/api/v3/order",
                {"symbol": order.symbol, "origClientOrderId": venue_id},
                signed=True,
                context=Context.QUERY,
            )
        except UnknownOrderState as gone:
            if gone.details.get("venue_code") in _NO_SUCH_ORDER:
                return None
            raise _unsettled(
                order, "archived", "was at Binance once, and Binance no longer shows what it did"
            ) from None
        try:
            state = parse_order_state(found, lambda _: order.client_order_id)
            if (
                type(found["orderId"]) is not int
                or found["clientOrderId"] != venue_id
                or not all(
                    number is None or number.is_finite()
                    for number in (
                        state.qty,
                        state.filled_qty,
                        state.avg_fill_price,
                        state.limit_price,
                    )
                )
                or not 0 <= state.filled_qty <= state.qty
            ):
                raise ValueError("not the order that was asked for")
            same = self._same_content(order, found)
        except (ArithmeticError, LookupError, TypeError, ValueError, OSError):
            raise VenueUnavailable(
                "Binance's answer about the order cannot be read. Retry later."
            ) from None
        if not same:
            raise _unsettled(order, "other_order", "names an order of other content at Binance")
        return state

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Send a ``MARKET`` or ``LIMIT`` order, idempotent on ``client_order_id`` (D9).

        Binance accepts a repeated ``newClientOrderId`` once the earlier order is filled, so before
        a first write the venue is asked for that id; an order that exists is returned as a
        duplicate (same content) or refused as ``ORDER_DUPLICATE`` (different content).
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
                "reduce_only is not available on Binance spot.",
                problems=[{"field": "reduce_only", "message": "Binance spot has no reduce-only."}],
            )
        check_constraints(await self._instrument(order.symbol), order)

        venue_id = venue_client_order_id(order.client_order_id)
        existing = await self._find_existing(order.symbol, venue_id)
        if existing is None:
            try:
                ack = await self._place(order, venue_id)
            except _DuplicateSent:
                existing = await self._find_existing(order.symbol, venue_id)
                if existing is None:
                    raise UnknownOrderState(
                        "Binance says the order id is in use but returns no such order. "
                        "Reconcile with open_orders before retrying.",
                        client_order_id=order.client_order_id,
                    ) from None
        if existing is not None:
            if not self._same_content(order, existing):
                raise DuplicateOrder(
                    f"client_order_id '{order.client_order_id}' already exists at Binance with "
                    "different content. Choose a new id for a new intent.",
                    client_order_id=order.client_order_id,
                )
            ack = self._ack_from(order, existing, duplicate=False)
        self._records[order.client_order_id] = _Record(
            order.content_key(), ack, order.symbol, venue_id
        )
        self._remember(order.client_order_id, order.symbol)
        self._order_ids[(order.symbol, str(ack.venue_order_id))] = venue_id
        return replace(ack, duplicate=existing is not None)

    async def _place(self, order: OrderRequest, venue_id: str) -> OrderAck:
        params: dict[str, str] = {
            "symbol": order.symbol,
            "side": order.side.value,
            "type": order.type.value,
            "quantity": plain(order.qty),
            "newClientOrderId": venue_id,
            "newOrderRespType": "FULL",
        }
        warnings: list[str] = []
        if order.type is OrderType.LIMIT:
            if order.limit_price is None:
                raise ConstraintViolation(
                    "a LIMIT order needs a limit_price.",
                    problems=[{"field": "limit_price", "message": "a LIMIT order needs a price."}],
                )
            params["price"] = plain(order.limit_price)
            params["timeInForce"] = TIF_MAP[order.tif]
            if order.tif is TimeInForce.DAY:
                warnings.append("tif DAY sent as GTC: Binance spot has no day order")
        sent = await self._send(
            "POST", "/api/v3/order", params, signed=True, context=Context.SUBMIT
        )
        ack = self._ack_from(order, sent, duplicate=False)
        return replace(ack, warnings=tuple(warnings))

    async def cancel(self, client_order_id: str) -> None:
        """Cancel an open order; a closed, canceled or never-sent id is ``ORDER_UNKNOWN``."""
        self.require_authenticated()
        record = self._records.get(client_order_id)
        if record is not None:
            symbol, venue_id = record.symbol, record.venue_id
        else:
            venue_id = venue_client_order_id(client_order_id)
            match = next(
                (row for row in await self._open_rows() if str(row["clientOrderId"]) == venue_id),
                None,
            )
            if match is None:
                raise UnknownOrderState(
                    "no open Binance order has that client_order_id. It is closed or was never "
                    "sent; reconcile with open_orders and fills_since.",
                    client_order_id=client_order_id,
                )
            symbol = str(match["symbol"])
        try:
            await self._send(
                "DELETE",
                "/api/v3/order",
                {"symbol": symbol, "origClientOrderId": venue_id},
                signed=True,
                context=Context.CANCEL,
            )
        except UnknownOrderState as exc:
            exc.details.setdefault("client_order_id", client_order_id)
            raise

    async def _open_rows(self) -> list[Mapping[str, Any]]:
        data = await self._send("GET", "/api/v3/openOrders", signed=True)
        return [row for row in data if isinstance(row, dict)]

    async def open_orders(self) -> list[OrderState]:
        """Orders still open at the venue, ordered by venue order id.

        Open means ``NEW``, ``PENDING_NEW``, ``PARTIALLY_FILLED`` or a status word this connector
        does not know (``UNKNOWN`` stays visible for reconciliation).
        """
        self.require_authenticated()
        rows = sorted(
            await self._open_rows(), key=lambda row: (int(row["orderId"]), str(row["symbol"]))
        )
        states: list[OrderState] = []
        for row in rows:
            client_id, order_id = str(row.get("clientOrderId") or ""), str(row["orderId"])
            state = parse_order_state({**row, "clientOrderId": self._id_of(client_id, order_id)})
            if state.status in _OPEN:
                states.append(state)
                self._order_ids[(state.symbol, order_id)] = client_id
        return states

    # ------------------------------------------------------------------ fills

    def _parse_cursor(self, cursor: str | None) -> dict[str, int]:
        if cursor is None:
            return {}
        assert self._secret is not None  # noqa: S101 - fills_since requires authentication
        return parse_fills_cursor(self._secret, self.config.account, cursor)

    def _format_cursor(self, positions: Mapping[str, int]) -> str:
        assert self._secret is not None  # noqa: S101 - fills_since requires authentication
        return fills_cursor(self._secret, self.config.account, positions)

    async def _held_symbols(self) -> set[str]:
        """Pairs ``<held asset><quote>`` that are instruments, so a new process finds fills."""
        data = await self._send(
            "GET",
            "/api/v3/account",
            _ACCOUNT_QUERY,
            signed=True,
        )
        known = await self._instrument_map()
        pairs = {f"{row['asset']}{self._quote_asset}" for row in data.get("balances", [])}
        return {pair for pair in pairs if pair in known}

    async def _client_id_of(self, symbol: str, order_id: str) -> str:
        client_id = self._order_ids.get((symbol, order_id))
        if client_id is None:
            try:
                found = await self._send(
                    "GET",
                    "/api/v3/order",
                    {"symbol": symbol, "orderId": order_id},
                    signed=True,
                    context=Context.QUERY,
                )
            except UnknownOrderState:
                # Binance archives old orders; the fill is real but its client id is gone.
                return order_id
            client_id = str(found.get("clientOrderId") or "")
            self._order_ids[(symbol, order_id)] = client_id
        return self._id_of(client_id, order_id)

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills strictly after ``cursor``, oldest first, at most ``fills_page_size`` per page.

        ``myTrades`` needs a symbol, so the cursor holds the last trade id per symbol
        (``bn1:BTCUSDT=123,ETHUSDT=45:<64 hex>``). The trailing MAC is HMAC-SHA256 over the
        payload with a key derived from the API secret and the account name; a cursor from another
        account, secret or process without those credentials is refused. Symbols polled: the
        ``symbols`` option, symbols traded in this session, symbols in the cursor and held assets
        paired with the quote asset. A trade that is listed twice, or again after ``cursor``, is one
        fill, and one with an amount that is no number stops the call: no fill is skipped.
        """
        self.require_authenticated()
        last = self._parse_cursor(cursor)
        symbols = set(self._option_symbols) | self._symbols_seen | set(last)
        symbols |= await self._held_symbols()
        trades: dict[tuple[str, int], Mapping[str, Any]] = {}
        for symbol in sorted(symbols):
            rows = await self._send(
                "GET",
                "/api/v3/myTrades",
                {
                    "symbol": symbol,
                    "fromId": str(last.get(symbol, -1) + 1),
                    "limit": str(self._page_size),
                },
                signed=True,
            )
            for row in rows:
                if int(row["id"]) > last.get(symbol, -1):
                    trades[symbol, int(row["id"])] = row
        ordered = sorted(trades.items(), key=lambda item: (int(item[1]["time"]), *item[0]))
        page = ordered[: self._page_size]
        if not page:
            return FillsPage(fills=(), cursor=cursor)
        positions = dict(last)
        fills: list[Fill] = []
        for (symbol, trade_id), row in page:
            client_id = await self._client_id_of(symbol, str(row["orderId"]))
            fill = parse_fill(row, client_id)
            if not all(amount.is_finite() for amount in (fill.qty, fill.price, fill.fee)):
                raise VenueUnavailable(
                    "Binance returned a trade whose amount is not a number; no fill is skipped, so "
                    "the call stops. Retry later or report the trade."
                )
            fills.append(fill)
            positions[symbol] = max(positions.get(symbol, -1), trade_id)
        return FillsPage(fills=tuple(fills), cursor=self._format_cursor(positions))

    # ------------------------------------------------------------------ doctor

    async def doctor(self) -> list[Check]:
        """Credentials, permissions, clock skew, allowlist hint, host match, unpriced balances."""
        checks: list[Check] = []
        self.last_account_warnings = ()
        await self._doctor_clock(checks)
        data: Mapping[str, Any] | None = None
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
                data = await self._send("GET", "/api/v3/account", _ACCOUNT_QUERY, signed=True)
                checks.append(Check("credentials", True, "the key and secret are accepted"))
            except ConnectorError as exc:
                checks.append(Check("credentials", False, exc.code, "See the error code."))
        checks.append(self._permission_check(data))
        checks.append(self._allowlist_check(data))
        checks.append(self._host_check())
        if data is not None:
            self.last_account_warnings = ()
            try:
                await self.account()
                checks.append(
                    Check("account", True, f"balances read and valued in {self._quote_asset}")
                )
            except ConnectorError as exc:
                checks.append(
                    Check("account", False, exc.code, "Fix the account call before trading.")
                )
        if self.last_account_warnings:
            count = len(self.last_account_warnings)
            checks.append(
                Check(
                    "marks",
                    False,
                    f"{count} held assets have no {self._quote_asset} mark",
                    "Those assets are left out of equity; convert them or set quote_asset.",
                )
            )
        return checks

    async def _doctor_clock(self, checks: list[Check]) -> None:
        try:
            await self._sync_clock(force=True)
        except ConnectorError as exc:
            checks.append(Check("clock_skew", False, exc.code, "Check the network and retry."))
            return
        skew = self._offset_ms
        checks.append(
            Check(
                "clock_skew",
                abs(skew) <= _DEFAULT_SKEW_LIMIT_MS,
                f"local clock is {skew:+d} ms from Binance (requests are corrected by this)",
                "" if abs(skew) <= _DEFAULT_SKEW_LIMIT_MS else "Sync the system clock (NTP).",
            )
        )

    @staticmethod
    def _permission_check(data: Mapping[str, Any] | None) -> Check:
        if data is None:
            return Check("permissions", False, "not checked", "Fix the credentials check first.")
        can_trade = data.get("canTrade")
        kinds = data.get("permissions")
        # An absent or empty permissions list does not say the key lacks SPOT; canTrade does.
        spot = isinstance(kinds, list) and "SPOT" in kinds
        unreported = kinds is None or kinds == []
        ok = can_trade is True and (spot or unreported)
        spot_text = "unreported" if unreported else str(spot)
        return Check(
            "permissions",
            ok,
            f"canTrade={can_trade}, spot_permission={spot_text}",
            "" if ok else "Enable Spot trading on the key (API Management) and retry.",
        )

    def _allowlist_check(self, data: Mapping[str, Any] | None) -> Check:
        if data is None:
            return Check(
                "ip_allowlist",
                False,
                "the key was refused",
                "If the key is restricted, add this machine's public IP to its allowlist; "
                "Binance reports a blocked IP as an invalid key (-2015).",
            )
        return Check(
            "ip_allowlist",
            True,
            "a signed call from this machine succeeded (Binance does not report the allowlist)",
        )

    def _host_check(self) -> Check:
        base = self.resolve_base_url(self.environment) or ""
        host = (urlparse(base).hostname or "").rstrip(".").lower()
        declared = {item.lower() for item in self.hosts.get(self.environment, ())}
        ok = bool(host) and host in declared
        fix = "" if ok else f"Use a declared host: {', '.join(sorted(declared))}."
        return Check(
            "host_match",
            ok,
            f"{self.environment.value} account uses {host or 'no host'}",
            fix,
        )


def _unsettled(order: OrderRequest, reason: str, what: str) -> UnknownOrderState:
    error = UnknownOrderState(
        f"order '{order.client_order_id}' {what}. Check the order list at Binance.",
        client_order_id=order.client_order_id,
    )
    error.details["reason"] = reason
    return error


class _DuplicateSent(Exception):
    """Binance said the ``newClientOrderId`` is already in use (``-2010``)."""
