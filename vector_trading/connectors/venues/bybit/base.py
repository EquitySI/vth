"""The Bybit v5 spot flow every half inherits: submit, cancel, open orders and fills.

Spec 34, section 6: this class holds the **flow**. It extends ``BybitTransport``
(:mod:`transport`: HTTP, auth, the reads and ``doctor``). The mapping — ``sign``, every
``parse_*``, ``map_status``, ``map_error`` / ``ERROR_TABLE`` and the fills cursor — lives in
:mod:`wire` and is never redefined here. The connector maps, signs and translates; it does not
round, cap, halt or decide whether an order is allowed (core owns that, C7). The one local check
is the core ``check_constraints`` helper before a write.

Money-path rules this flow keeps:

- A ``client_order_id`` goes to Bybit as ``orderLinkId``, unchanged or shortened when it does
  not fit (``wire.order_link_id``), and every read names it by the core id again. One connector
  instance sends at most one create request per id: the id is held from before the create is
  awaited until a clear answer, so a concurrent, cancelled or failed call cannot send a second
  one; only a documented refusal frees it. A timeout, a lost connection, an unreadable answer or
  an undocumented ``retCode`` on a create or cancel is ``ORDER_UNKNOWN``; nothing here retries a
  write. Across processes, the core send journal (Spec 33 section 5.6) hands an id out once.
- The signature covers exactly the bytes sent: the query string is built once and sent as built,
  the JSON body is serialized once and sent as those bytes.
- Every request goes to a host of ``hosts[environment]``: the URL is checked before it is sent,
  and redirects are never followed, so a SANDBOX account can reach only ``api-demo.bybit.com``.

Secrets are inputs: the key and secret arrive in ``auth()``, live in two private attributes and
are used only to sign. They are never logged, returned or placed in an exception message, and no
URL, query string, request body or venue ``retMsg`` is logged or put in an error either.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from vector_trading.connectors.base import check_constraints
from vector_trading.connectors.errors import (
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    TimeInForce,
)

from .codec import dt_to_ms
from .transport import (
    FILL_PAGE,
    BybitTransport,
    DuplicateSent,
    next_cursor_of,
    result_of,
    rows_of,
)
from .wire import (
    HOSTS,
    MARKERS,
    ORDER_LINK_ID_RE,
    Context,
    client_order_id_of,
    dec,
    fill_key,
    fills_cursor,
    ms_to_dt,
    order_link_id,
    parse_cursor,
    parse_fill,
    parse_order_state,
    plain,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


__all__ = ["BybitBase"]

logger = logging.getLogger(__name__)

_OPEN = {OrderStatus.PENDING, OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED, OrderStatus.UNKNOWN}
_ORDER_PAGE = 50
_MAX_ORDER_PAGES = 50
_MAXFILL_PAGES = 100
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


class BybitBase(BybitTransport):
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
        self._records: dict[str, _Record] = {}
        #: Ids with a create in flight or one that ended unclear: never sent again from here.
        self._unsettled: set[str] = set()
        self._order_ids: dict[tuple[str, str], str] = {}

    # ------------------------------------------------------------------ orders

    def _core_id_for_fill(self, row: Mapping[str, Any]) -> str:
        link = row.get("orderLinkId")
        if isinstance(link, str) and link and ORDER_LINK_ID_RE.fullmatch(link):
            return client_order_id_of(self.config.connector_id, link)
        symbol = str(row.get("symbol") or "")
        order_id = str(row.get("orderId") or "")
        return self._order_ids.get((symbol, order_id), order_id)

    def _link_id(self, order: OrderRequest) -> str:
        """The ``orderLinkId`` of the core id; none is a refusal before any request."""
        connector_id = self.config.connector_id
        link = order_link_id(connector_id, order.client_order_id)
        if link is None:
            raise ConstraintViolation(
                "Bybit takes an orderLinkId of 1 to 36 letters, digits, '-' or '_'. An id "
                "<connector>-<account>-<bar_epoch>-<symbol>-<n> too long for that goes without "
                f"'{connector_id}-', as '_' and the rest; this client_order_id fits in neither "
                "form.",
                problems=[
                    {
                        "field": "client_order_id",
                        "message": "use 1 to 36 characters from A-Z, a-z, 0-9, '-' and '_', or "
                        f"at most 35 after '{connector_id}-'.",
                    }
                ],
            )
        return link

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
        matches = [row for row in rows_of(data) if row.get("orderLinkId") == link]
        if len(matches) > 1:
            raise UnknownOrderState(
                "Bybit reports several orders under one orderLinkId. Reconcile with open_orders "
                "and fills_since.",
                client_order_id=client_order_id_of(self.config.connector_id, link),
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

    async def instrument(self, symbol: str) -> Instrument:
        """One symbol from the cached ``instruments-info`` read; unknown is a config error."""
        self.require_connected()
        return await self._instrument(symbol)

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Send a ``MARKET`` or ``LIMIT`` spot order, idempotent on ``client_order_id`` (D9).

        The id goes to Bybit as ``orderLinkId`` (``_link_id``), in at most one ``POST
        /v5/order/create`` from this instance unless a documented refusal freed it. Before it,
        the venue is asked for that id: an order it still shows is returned as a duplicate (same
        content) or refused as ``ORDER_DUPLICATE`` (different content). Any unclear answer, a
        cancellation or an unexpected error is ``ORDER_UNKNOWN`` for every later call; the create
        is never repeated.
        """
        self.require_authenticated()
        seen = self._seen(order)
        if seen is not None:
            return seen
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
        # No await between this check and the mark below: a concurrent call for the same id
        # stops here, and only one call can reach the create.
        seen = self._seen(order)
        if seen is not None:
            return seen
        duplicate = existing is not None
        if existing is not None:
            ack = self._reconcile(order, existing)
        else:
            self._unsettled.add(order.client_order_id)
            ack, duplicate = await self._create_once(order, link)
            self._unsettled.discard(order.client_order_id)
        self._records[order.client_order_id] = _Record(order.content_key(), ack, order.symbol)
        if ack.venue_order_id:
            self._order_ids[(order.symbol, ack.venue_order_id)] = order.client_order_id
        return replace(ack, duplicate=duplicate)

    def _seen(self, order: OrderRequest) -> OrderAck | None:
        """The replayed ack of an id this instance placed, or the refusal of one it holds."""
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
                f"client_order_id '{order.client_order_id}' has a create in flight, or one that "
                "ended without a clear answer; it is not sent again. Reconcile with open_orders "
                "and fills_since.",
                client_order_id=order.client_order_id,
            )
        return None

    async def _create_once(self, order: OrderRequest, link: str) -> tuple[OrderAck, bool]:
        """The one create of a marked id, and whether the ack is a reconciled duplicate.

        The caller marked the id in ``_unsettled`` before this awaits. Only a documented refusal
        (a ``ConnectorError`` other than ``UnknownOrderState``: the order was not placed) clears
        the mark here, so the id may be sent again; every other exit keeps it, cancellation and
        unexpected exceptions included, and a later call for the id raises ``ORDER_UNKNOWN``.
        """
        try:
            return await self._create(order, link), False
        except UnknownOrderState as exc:
            exc.details.setdefault("client_order_id", order.client_order_id)
            raise
        except DuplicateSent:
            existing = await self._find_existing(link)
            if existing is None:
                raise UnknownOrderState(
                    "Bybit says the orderLinkId is in use but shows no such order. Reconcile "
                    "with open_orders and fills_since before sending this intent under a new id.",
                    client_order_id=order.client_order_id,
                ) from None
            return self._reconcile(order, existing), True
        except ConnectorError:
            self._unsettled.discard(order.client_order_id)
            raise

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
        result = result_of(data)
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
            link = order_link_id(self.config.connector_id, client_order_id)
        else:
            match = next(
                (
                    row
                    for row in await self._openrows_of()
                    if client_order_id_of(
                        self.config.connector_id, str(row.get("orderLinkId") or "")
                    )
                    == client_order_id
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
            link = match.get("orderLinkId")
        try:
            data = await self._send(
                "POST",
                "/v5/order/cancel",
                body={"category": "spot", "symbol": symbol, "orderLinkId": link},
                signed=True,
                context=Context.CANCEL,
            )
        except UnknownOrderState as exc:
            exc.details.setdefault("client_order_id", client_order_id)
            raise
        if result_of(data).get("orderLinkId") != link:
            raise UnknownOrderState(
                "Bybit did not confirm the cancel for this id; check open_orders before retrying.",
                client_order_id=client_order_id,
            )

    async def _openrows_of(self) -> list[Mapping[str, Any]]:
        rows: list[Mapping[str, Any]] = []
        cursor: str | None = None
        for _ in range(_MAX_ORDER_PAGES):
            params = {"category": "spot", "openOnly": "0", "limit": str(_ORDER_PAGE)}
            if cursor is not None:
                params["cursor"] = cursor
            data = await self._send("GET", "/v5/order/realtime", params, signed=True)
            page = rows_of(data)
            rows.extend(page)
            next_cursor = next_cursor_of(data)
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
        read_back = partial(client_order_id_of, self.config.connector_id)
        for row in await self._openrows_of():
            try:
                state = parse_order_state(row, read_back)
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
        for _ in range(_MAXFILL_PAGES):
            params = {"category": "spot", "limit": str(FILL_PAGE)}
            if start is not None and end is not None:
                params["startTime"] = str(start)
                params["endTime"] = str(end)
            if cursor is not None:
                params["cursor"] = cursor
            data = await self._send("GET", "/v5/execution/list", params, signed=True)
            page = rows_of(data)
            rows.extend(page)
            next_cursor = next_cursor_of(data)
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
