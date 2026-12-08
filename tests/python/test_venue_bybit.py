"""The core Bybit SANDBOX half: signing, statuses, errors, fixtures, the touch and the money rules.

Every test runs against ``BybitMock`` over ``httpx.MockTransport``; nothing here opens a socket.
The full contract suite runs over the same half in ``test_venue_halves.py``.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from vector_trading.connectors import registry
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.venues import split
from vector_trading.connectors.venues.bybit import wire
from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
from vector_trading.connectors.venues.bybit.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    BybitMock,
    fixture,
)

PACKAGE = Path(wire.__file__).parent
DEMO = "api-demo.bybit.com"
LIVE_HOST = "api.bybit.com"

#: The ``orderStatus`` words of the v5 enum page (read 2026-11-30), written out, not imported.
DOCUMENTED_STATUSES: dict[str, OrderStatus] = {
    "New": OrderStatus.NEW,
    "PartiallyFilled": OrderStatus.PARTIALLY_FILLED,
    "Untriggered": OrderStatus.PENDING,
    "Rejected": OrderStatus.REJECTED,
    "PartiallyFilledCanceled": OrderStatus.CANCELED,
    "Filled": OrderStatus.FILLED,
    "Cancelled": OrderStatus.CANCELED,
    "Triggered": OrderStatus.NEW,
    "Deactivated": OrderStatus.CANCELED,
}


def _config(**changes: Any) -> ConnectorConfig:
    config = ConnectorConfig(
        connector_id="bybit-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
    )
    return replace(config, **changes)


class Venue:
    """One connector over one mock, run on one event loop."""

    def __init__(
        self,
        mock: BybitMock | None = None,
        cls: type[BybitSandbox] = BybitSandbox,
        **changes: Any,
    ) -> None:
        self.mock = mock or BybitMock()
        self.loop = asyncio.new_event_loop()
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.mock.handler))
        self.connector = cls(_config(**changes), http=self.http, clock=self.mock.client_clock)

    def run(self, awaitable: Any) -> Any:
        return self.loop.run_until_complete(awaitable)

    def login(self) -> None:
        self.run(self.connector.connect())
        self.run(self.connector.auth({"api_key": API_KEY, "api_secret": API_SECRET}))

    def close(self) -> None:
        self.run(self.http.aclose())
        self.loop.close()

    def creates(self) -> list[Any]:
        return [item for item in self.mock.requests if item.path == "/v5/order/create"]


@pytest.fixture
def venue() -> Iterator[Venue]:
    built = Venue()
    built.login()
    yield built
    built.close()


def _order(
    client_order_id: str = "order-1",
    *,
    side: Side = Side.BUY,
    kind: OrderType = OrderType.LIMIT,
    qty: str = "0.005",
    price: str | None = "1000",
    tif: TimeInForce = TimeInForce.GTC,
) -> OrderRequest:
    return OrderRequest(
        client_order_id=client_order_id,
        symbol="BTCUSDT",
        side=side,
        type=kind,
        qty=Decimal(qty),
        limit_price=Decimal(price) if price is not None and kind is OrderType.LIMIT else None,
        tif=tif,
    )


# ---------------------------------------------------------------------- signing


def test_pre_sign_strings_match_the_documentation() -> None:
    """The Integration Guidance page's GET and POST "resulting string that needs to be signed"."""
    assert (
        wire.auth_payload(
            "1658384314791", "XXXXXXXXXX", "5000", "category=option&symbol=BTC-29JUL22-25000-C"
        )
        == "1658384314791XXXXXXXXXX5000category=option&symbol=BTC-29JUL22-25000-C"
    )
    assert (
        wire.auth_payload("1658385579423", "XXXXXXXXXX", "5000", '{"category": "option"}')
        == '1658385579423XXXXXXXXXX5000{"category": "option"}'
    )


def test_signature_against_an_independent_oracle() -> None:
    """Not a documentation vector: the page prints signatures but not the secret behind them.

    The expected values were computed outside this code with
    ``printf '%s' '<pre-sign string>' | openssl dgst -sha256 -hmac 'secret' -hex`` over the two
    documented pre-sign strings above.
    """
    assert (
        wire.sign("secret", "1658384314791XXXXXXXXXX5000category=option&symbol=BTC-29JUL22-25000-C")
        == "02e9182e346177050f199ce1e0703d738589e3763805ed71590ced65539a73a7"
    )
    assert (
        wire.sign("secret", '1658385579423XXXXXXXXXX5000{"category": "option"}')
        == "70b71239a836609988272df61d14ad05594dc2f475787edd2af7726a416933c5"
    )


def test_get_signature_covers_the_query_string_exactly_as_sent() -> None:
    """A cursor holding ``%`` and ``&`` is encoded once; the signed text is the received text."""
    venue = Venue(BybitMock(open_page=1))
    try:
        venue.login()
        for index in range(3):
            venue.run(venue.connector.submit(_order(f"page-{index}", qty=f"0.00{5 + index}")))
        assert len(venue.run(venue.connector.open_orders())) == 3
        pages = [
            item
            for item in venue.mock.requests
            if item.path == "/v5/order/realtime" and "orderLinkId" not in item.query
        ]
        assert [item.params.get("cursor") for item in pages] == [
            None,
            "page_args%3D1%26",
            "page_args%3D2%26",
        ]
        assert "cursor=page_args%253D1%2526" in pages[1].query
        for item in venue.mock.requests:
            if item.signature is None:
                continue
            signed = item.body if item.method == "POST" else item.query
            expected = wire.sign(
                API_SECRET, wire.auth_payload(item.timestamp or "", API_KEY, "5000", signed)
            )
            assert item.signature == expected
            assert item.recv_window == "5000"
    finally:
        venue.close()


def test_post_signature_covers_the_json_body_exactly_as_sent(venue: Venue) -> None:
    venue.run(venue.connector.submit(_order("body-1")))
    (create,) = venue.creates()
    assert create.body == (
        '{"category":"spot","symbol":"BTCUSDT","side":"Buy","orderType":"Limit","qty":"0.005",'
        '"price":"1000","timeInForce":"GTC","orderLinkId":"body-1","isLeverage":0,'
        '"orderFilter":"Order"}'
    )
    assert create.signature == wire.sign(
        API_SECRET, wire.auth_payload(create.timestamp or "", API_KEY, "5000", create.body)
    )


def test_a_tampered_body_fails_the_mock_signature_check(venue: Venue) -> None:
    """The mock really checks: a body changed after signing is refused as a bad signature."""
    original = venue.http._transport

    class Tamper(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v5/order/create":
                body = request.content.replace(b'"qty":"0.005"', b'"qty":"0.006"')
                request = httpx.Request(
                    request.method, request.url, headers=request.headers, content=body
                )
            return await original.handle_async_request(request)

    venue.http._transport = Tamper()
    error = venue.run(_raises(venue.connector.submit(_order("tamper-1")), AuthFailed))
    assert error.details["venue_code"] == "10004"


async def _raises(awaitable: Any, error: type[Exception]) -> Any:
    try:
        await awaitable
    except error as caught:
        return caught
    raise AssertionError(f"expected {error.__name__}")


# ---------------------------------------------------------------------- statuses


def test_status_map_covers_every_documented_order_status() -> None:
    assert dict(wire.STATUS_MAP) == DOCUMENTED_STATUSES
    for raw, expected in DOCUMENTED_STATUSES.items():
        assert wire.map_status(raw) is expected


@pytest.mark.parametrize(
    "raw",
    ["new", "FILLED", " Filled", "Filled ", "Canceled", "", None, 0, True, ["Filled"], "???"],
)
def test_an_unknown_status_is_unknown(raw: object) -> None:
    assert wire.map_status(raw) is OrderStatus.UNKNOWN


def test_quote_coin_market_rows_are_unknown_not_guessed() -> None:
    row = dict(fixture("open_orders")["response"]["body"]["result"]["list"][0])
    row.update(orderType="Market", marketUnit="quoteCoin", qty="200", cumExecQty="0.004")
    state = wire.parse_order_state(row)
    assert state.status is OrderStatus.UNKNOWN
    assert state.qty == Decimal("0.004")


# ---------------------------------------------------------------------- errors


@pytest.mark.parametrize(
    ("code", "context", "error"),
    [
        (10006, wire.Context.READ, RateLimited),
        (10006, wire.Context.SUBMIT, RateLimited),
        (10002, wire.Context.READ, ConnectorConfigError),
        (10003, wire.Context.AUTH, AuthFailed),
        (10004, wire.Context.SUBMIT, AuthFailed),
        (10010, wire.Context.AUTH, AuthFailed),
        (10027, wire.Context.SUBMIT, AccountHalted),
        (170131, wire.Context.SUBMIT, OrderRejected),
        (170136, wire.Context.SUBMIT, OrderRejected),
        (170157, wire.Context.SUBMIT, OrderRejected),
        (10001, wire.Context.SUBMIT, OrderRejected),
        (10016, wire.Context.READ, VenueUnavailable),
        (10016, wire.Context.SUBMIT, UnknownOrderState),
        (170146, wire.Context.SUBMIT, UnknownOrderState),
        (170035, wire.Context.SUBMIT, UnknownOrderState),
        (170213, wire.Context.CANCEL, UnknownOrderState),
        (110001, wire.Context.QUERY, UnknownOrderState),
        (170213, wire.Context.SUBMIT, UnknownOrderState),
        (170121, wire.Context.READ, ConnectorConfigError),
        (10028, wire.Context.READ, ConnectorConfigError),
    ],
)
def test_error_table(code: int, context: wire.Context, error: type[Exception]) -> None:
    mapped = wire.map_error(200, code, None, context)
    assert type(mapped) is error


@pytest.mark.parametrize("code", [99999, 0, 30208, 110072])
def test_an_unknown_code_on_a_write_is_never_a_refusal(code: int) -> None:
    for context in (wire.Context.SUBMIT, wire.Context.CANCEL):
        assert type(wire.map_error(200, code, None, context)) is UnknownOrderState
    assert type(wire.map_error(200, code, None, wire.Context.READ)) in (
        VenueUnavailable,
        ConnectorConfigError,
    )


@pytest.mark.parametrize("status", [301, 403, 404, 429, 500, 502])
def test_a_bodyless_http_failure_on_a_write_is_unknown(status: int) -> None:
    expected = RateLimited if status == 429 else UnknownOrderState
    assert type(wire.map_error(status, None, None, wire.Context.SUBMIT)) is expected


def test_every_error_fixture_maps_to_a_core_error() -> None:
    for name, entry in fixture("errors").items():
        if name == "source":
            continue
        code = wire.ret_code(entry["body"])
        assert code is not None and code != 0, name
        assert code in wire.ERROR_TABLE, name


def test_ret_code_refuses_non_integers() -> None:
    for raw in ("0", True, False, Decimal("0"), None, 0.0):
        assert wire.ret_code({"retCode": raw}) is None
    assert wire.ret_code({"retCode": 0}) == 0


# ---------------------------------------------------------------------- one create per id


def _flaky_create(venue: Venue, reply: Any) -> None:
    """Make the next create answer ``reply`` (a response) or raise it (an exception)."""
    original = venue.http._transport

    class Once(httpx.AsyncBaseTransport):
        used = False

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v5/order/create" and not Once.used:
                Once.used = True
                response = await original.handle_async_request(request)
                if isinstance(reply, Exception):
                    raise reply
                await response.aread()
                return reply  # type: ignore[no-any-return]
            return await original.handle_async_request(request)

    venue.http._transport = Once()


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ReadTimeout("timed out"),
        httpx.RemoteProtocolError("closed"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"retMsg": "OK", "result": {}}),
        httpx.Response(200, json={"retCode": "0", "result": {}}),
        httpx.Response(200, json={"retCode": 0, "result": {}}),
        httpx.Response(200, json={"retCode": 0, "result": {"orderId": "1", "orderLinkId": "x"}}),
        httpx.Response(200, json={"retCode": 99999, "retMsg": "new code"}),
        httpx.Response(200, json={"retCode": 170146, "retMsg": "Order creation timeout"}),
        httpx.Response(500, text="<html>"),
        httpx.Response(302, headers={"Location": f"https://{LIVE_HOST}/v5/order/create"}),
    ],
)
def test_an_unclear_create_is_unknown_and_never_sent_again(venue: Venue, reply: Any) -> None:
    _flaky_create(venue, reply)
    order = _order("once-1")
    first = venue.run(_raises(venue.connector.submit(order), UnknownOrderState))
    assert first.code == "ORDER_UNKNOWN"
    assert first.details["client_order_id"] == "once-1"
    again = venue.run(_raises(venue.connector.submit(order), UnknownOrderState))
    assert again.code == "ORDER_UNKNOWN"
    assert len(venue.creates()) == 1
    assert LIVE_HOST not in venue.mock.hosts


def test_the_client_order_id_goes_unchanged_in_order_link_id_once(venue: Venue) -> None:
    order = _order("bybit-main-1767225600-BTCUSDT-0")
    first = venue.run(venue.connector.submit(order))
    second = venue.run(venue.connector.submit(order))
    (create,) = venue.creates()
    assert create.payload["orderLinkId"] == "bybit-main-1767225600-BTCUSDT-0"
    assert first.duplicate is False and second.duplicate is True
    assert first.status is OrderStatus.PENDING
    assert first.venue_order_id is not None


@pytest.mark.parametrize(
    "client_order_id",
    ["a" * 37, "has space", "dot.id", "slash/id", "ünïcode", "colon:id", "_" + "a" * 29],
)
def test_an_id_bybit_cannot_take_is_refused_before_any_request(
    venue: Venue, client_order_id: str
) -> None:
    sent = len(venue.mock.requests)
    error = venue.run(_raises(venue.connector.submit(_order(client_order_id)), ConstraintViolation))
    assert error.code == "ORDER_CONSTRAINT"
    assert "36" in str(error)
    assert "<connector>-<account>-<bar_epoch>-<symbol>-<n>" in str(error)
    assert len(venue.mock.requests) == sent


# ---------------------------------------------------------------------- ids sent shortened

#: ``vth live run``'s id on a new sandbox account: 39 characters, over Bybit's 36.
LONG_ID = "bybit-sandbox-main-1796774400-BTCUSDT-1"
LONG_LINK = "_main-1796774400-BTCUSDT-1"
SECOND_ID = "bybit-sandbox-main-1796774400-BTCUSDT-2"
SECOND_LINK = "_main-1796774400-BTCUSDT-2"

_ID_TEXT = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-",
    max_size=60,
)
_CORE_IDS = st.one_of(
    _ID_TEXT,
    st.builds(
        lambda prefix, rest: (prefix + rest)[:60],
        st.sampled_from(["bybit-sandbox-", "bybit-", "_"]),
        _ID_TEXT,
    ),
)


@given(
    connector_id=st.sampled_from(["bybit-sandbox", "bybit"]),
    first=_CORE_IDS,
    second=_CORE_IDS,
)
def test_a_link_id_reads_back_to_its_one_core_id(
    connector_id: str, first: str, second: str
) -> None:
    links = [wire.order_link_id(connector_id, core_id) for core_id in (first, second)]
    for core_id, link in zip((first, second), links, strict=True):
        if link is None:
            continue
        assert wire.ORDER_LINK_ID_RE.fullmatch(link)
        assert wire.client_order_id_of(connector_id, link) == core_id
        # The one other id that could take this link is the link itself.
        if link != core_id:
            assert wire.order_link_id(connector_id, link) != link
    if first != second and links[0] is not None:
        assert links[0] != links[1]


def test_a_long_live_run_id_is_sent_once_under_a_short_link_id(venue: Venue) -> None:
    order = _order(LONG_ID)
    first = venue.run(venue.connector.submit(order))
    second = venue.run(venue.connector.submit(order))
    (create,) = venue.creates()
    assert create.payload["orderLinkId"] == LONG_LINK
    assert first.duplicate is False and second.duplicate is True
    assert first.client_order_id == second.client_order_id == LONG_ID
    venue.run(venue.connector.cancel(LONG_ID))
    (cancel,) = [item for item in venue.mock.requests if item.path == "/v5/order/cancel"]
    assert cancel.payload["orderLinkId"] == LONG_LINK


def test_an_account_made_before_the_split_keeps_its_link_id() -> None:
    legacy = split.legacy_class(BybitSandbox, "bybit")
    venue = Venue(cls=legacy, connector_id="bybit")
    try:
        venue.login()
        venue.run(venue.connector.submit(_order("bybit-main-1767225600-BTCUSDT-0")))
        (create,) = venue.creates()
        assert create.payload["orderLinkId"] == "bybit-main-1767225600-BTCUSDT-0"
    finally:
        venue.close()


def test_a_new_process_names_a_shortened_order_by_its_core_id() -> None:
    mock = BybitMock()
    first = Venue(mock)
    first.login()
    first.run(first.connector.submit(_order(LONG_ID)))
    first.run(first.connector.submit(_order(SECOND_ID)))
    first.close()
    venue = Venue(mock)
    try:
        venue.login()
        again = venue.run(venue.connector.submit(_order(LONG_ID)))
        assert again.duplicate is True and again.client_order_id == LONG_ID
        assert len(venue.creates()) == 2  # both from the first process
        names = [state.client_order_id for state in venue.run(venue.connector.open_orders())]
        assert names == [LONG_ID, SECOND_ID]
        mock.fill_one([LONG_LINK])
        page = venue.run(venue.connector.fills_since(None))
        assert [fill.client_order_id for fill in page.fills] == [LONG_ID]
        # This process never submitted the second id: the cancel finds it in the open orders.
        venue.run(venue.connector.cancel(SECOND_ID))
        (cancel,) = [item for item in mock.requests if item.path == "/v5/order/cancel"]
        assert cancel.payload["orderLinkId"] == SECOND_LINK
        assert venue.run(venue.connector.open_orders()) == []
    finally:
        venue.close()


def test_several_orders_under_one_link_id_are_named_by_the_core_id(venue: Venue) -> None:
    rows = [{"orderLinkId": LONG_LINK}, {"orderLinkId": LONG_LINK}]
    venue.mock.reply_next(
        httpx.Response(200, json={"retCode": 0, "result": {"list": rows}, "time": 1})
    )
    error = venue.run(_raises(venue.connector.submit(_order(LONG_ID)), UnknownOrderState))
    assert error.details["client_order_id"] == LONG_ID
    assert venue.creates() == []


def test_a_duplicate_answer_is_reconciled_without_a_second_create() -> None:
    mock = BybitMock()
    venue = Venue(mock)
    try:
        venue.login()
        other = Venue(mock)
        other.login()
        order = _order("race-1")
        other.run(other.connector.submit(order))
        # Hide the order from the first lookup only, so the create races into the duplicate.
        original = venue.http._transport

        class HideOnce(httpx.AsyncBaseTransport):
            hidden = False

            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                if request.url.path == "/v5/order/realtime" and not HideOnce.hidden:
                    HideOnce.hidden = True
                    await original.handle_async_request(request)
                    body = {"retCode": 0, "retMsg": "OK", "result": {"list": []}, "time": 1}
                    return httpx.Response(200, json=body)
                return await original.handle_async_request(request)

        venue.http._transport = HideOnce()
        ack = venue.run(venue.connector.submit(order))
        assert ack.duplicate is True
        # One create from each process reached the venue; only the first made an order.
        assert len(venue.creates()) == 2
        assert mock.writes == 1
        venue.run(venue.connector.submit(order))
        assert len(venue.creates()) == 2
        changed = replace(order, client_order_id="race-2")
        other.run(other.connector.submit(changed))
        venue.http._transport = HideOnce()
        HideOnce.hidden = False
        bigger = replace(changed, qty=Decimal("0.006"))
        venue.run(_raises(venue.connector.submit(bigger), DuplicateOrder))
        other.close()
    finally:
        venue.close()


def test_a_duplicate_answer_with_no_visible_order_is_unknown(venue: Venue) -> None:
    _flaky_create(venue, httpx.Response(200, json={"retCode": 170141, "retMsg": "dup"}))
    original = venue.http._transport

    class HideAll(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v5/order/realtime":
                return httpx.Response(200, json={"retCode": 0, "result": {"list": []}})
            return await original.handle_async_request(request)

    venue.http._transport = HideAll()
    error = venue.run(_raises(venue.connector.submit(_order("dup-1")), UnknownOrderState))
    assert error.code == "ORDER_UNKNOWN"
    venue.run(_raises(venue.connector.submit(_order("dup-1")), UnknownOrderState))
    assert len(venue.creates()) == 1


class _Gate(httpx.AsyncBaseTransport):
    """Counts create POSTs as they leave the client and yields before each request.

    The yield lets two coroutines interleave; with ``hold`` set, a create waits on ``release``
    before it reaches the venue, so it is in flight when the test acts.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport, *, hold: bool = False) -> None:
        self.inner = inner
        self.hold = hold
        self.posts = 0
        self.in_flight = asyncio.Event()
        self.release = asyncio.Event()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)
        if request.url.path == "/v5/order/create":
            self.posts += 1
            self.in_flight.set()
            if self.hold:
                await self.release.wait()
        return await self.inner.handle_async_request(request)


def test_a_create_cancelled_in_flight_is_never_sent_again(venue: Venue) -> None:
    gate = _Gate(venue.http._transport, hold=True)
    venue.http._transport = gate
    order = _order("cancelled-1")

    async def scenario() -> Exception:
        first = asyncio.create_task(venue.connector.submit(order))
        await gate.in_flight.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        gate.hold = False
        return await _raises(venue.connector.submit(order), UnknownOrderState)

    error = venue.run(scenario())
    assert error.code == "ORDER_UNKNOWN"
    assert gate.posts == 1


def test_two_submits_of_one_id_at_once_send_one_create(venue: Venue) -> None:
    gate = _Gate(venue.http._transport)
    venue.http._transport = gate
    order = _order("twice-1")

    async def scenario() -> list[Any]:
        return list(
            await asyncio.gather(
                venue.connector.submit(order),
                venue.connector.submit(order),
                return_exceptions=True,
            )
        )

    first, second = venue.run(scenario())
    assert gate.posts == 1
    assert first.client_order_id == "twice-1" and first.duplicate is False
    assert isinstance(second, UnknownOrderState)
    again = venue.run(venue.connector.submit(order))
    assert again.duplicate is True
    assert gate.posts == 1


def test_an_unexpected_error_in_flight_keeps_the_id_held(venue: Venue) -> None:
    original = venue.http._transport

    class Boom(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v5/order/create":
                raise RuntimeError("transport bug")
            return await original.handle_async_request(request)

    venue.http._transport = Boom()
    venue.run(_raises(venue.connector.submit(_order("boom-1")), RuntimeError))
    venue.http._transport = original
    venue.run(_raises(venue.connector.submit(_order("boom-1")), UnknownOrderState))
    assert venue.creates() == []


@pytest.mark.parametrize(
    ("kind", "error"), [("rejected", OrderRejected), ("halted", AccountHalted)]
)
def test_a_definitive_refusal_leaves_the_id_free(
    venue: Venue, kind: str, error: type[Exception]
) -> None:
    order = _order("refused-1")
    venue.mock.inject(kind)
    venue.run(_raises(venue.connector.submit(order), error))
    ack = venue.run(venue.connector.submit(order))
    assert ack.duplicate is False
    assert ack.venue_order_id is not None
    assert len(venue.creates()) == 2
    assert venue.mock.writes == 1


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ReadTimeout("timed out"),
        httpx.Response(200, json={"retCode": 99999}),
        httpx.Response(200, json={"retCode": 170147, "retMsg": "Order cancellation timeout"}),
        httpx.Response(200, json={"retCode": 0, "result": {}}),
        httpx.Response(200, text=""),
    ],
)
def test_an_unclear_cancel_is_unknown(venue: Venue, reply: Any) -> None:
    venue.run(venue.connector.submit(_order("cancel-x")))
    original = venue.http._transport

    class Once(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v5/order/cancel":
                if isinstance(reply, Exception):
                    raise reply
                return reply  # type: ignore[no-any-return]
            return await original.handle_async_request(request)

    venue.http._transport = Once()
    error = venue.run(_raises(venue.connector.cancel("cancel-x"), UnknownOrderState))
    assert error.details["client_order_id"] == "cancel-x"


# ---------------------------------------------------------------------- order bodies


@pytest.mark.parametrize(("side", "word"), [(Side.BUY, "Buy"), (Side.SELL, "Sell")])
def test_market_order_body_is_in_the_base_coin(venue: Venue, side: Side, word: str) -> None:
    """A spot market Buy's ``qty`` is quote by default; ``marketUnit=baseCoin`` makes it base."""
    order = _order(f"mkt-{word}", side=side, kind=OrderType.MARKET, qty="0.0050", price=None)
    venue.run(venue.connector.submit(order))
    (create,) = venue.creates()
    assert create.body == (
        '{"category":"spot","symbol":"BTCUSDT","side":"' + word + '","orderType":"Market",'
        '"qty":"0.005","marketUnit":"baseCoin","timeInForce":"IOC","orderLinkId":"mkt-'
        + word
        + '","isLeverage":0,"orderFilter":"Order"}'
    )
    fills = venue.run(venue.connector.fills_since(None)).fills
    assert [(fill.qty, fill.side) for fill in fills] == [(Decimal("0.005"), side)]


@pytest.mark.parametrize(
    ("tif", "word", "warned"),
    [
        (TimeInForce.GTC, "GTC", False),
        (TimeInForce.IOC, "IOC", False),
        (TimeInForce.FOK, "FOK", False),
        (TimeInForce.DAY, "GTC", True),
    ],
)
def test_limit_order_body(venue: Venue, tif: TimeInForce, word: str, warned: bool) -> None:
    ack = venue.run(venue.connector.submit(_order("lim-1", qty="0.0100", price="1E+3", tif=tif)))
    (create,) = venue.creates()
    assert create.payload == {
        "category": "spot",
        "symbol": "BTCUSDT",
        "side": "Buy",
        "orderType": "Limit",
        "qty": "0.01",
        "price": "1000",
        "timeInForce": word,
        "orderLinkId": "lim-1",
        "isLeverage": 0,
        "orderFilter": "Order",
    }
    assert bool(ack.warnings) is warned


def test_market_fok_and_reduce_only_are_refused_locally(venue: Venue) -> None:
    sent = len(venue.mock.requests)
    market_fok = _order("fok-1", kind=OrderType.MARKET, price=None, tif=TimeInForce.FOK)
    venue.run(_raises(venue.connector.submit(market_fok), ConstraintViolation))
    reduce = replace(_order("ro-1"), reduce_only=True)
    venue.run(_raises(venue.connector.submit(reduce), ConstraintViolation))
    assert len(venue.mock.requests) == sent


def test_no_float_reaches_the_wire_or_the_models() -> None:
    with pytest.raises(ValueError, match="decimal string"):
        wire.dec(0.1, "qty")
    with pytest.raises(ValueError, match="finite"):
        wire.dec("NaN", "qty")
    with pytest.raises(ValueError, match="finite"):
        wire.plain(Decimal("Infinity"))
    assert wire.plain(Decimal("1E+2")) == "100"
    assert wire.plain(Decimal("0.00010")) == "0.0001"


def test_a_json_number_in_a_balance_is_a_decimal(venue: Venue) -> None:
    body = json.loads(json.dumps(venue.mock.wallet_body))
    body["result"]["list"][0]["totalEquity"] = "__number__"
    text = json.dumps(body).replace('"__number__"', "0.1")
    venue.mock.reply_next(httpx.Response(200, text=text))
    snapshot = venue.run(venue.connector.account())
    assert snapshot.equity == Decimal("0.1")
    assert isinstance(snapshot.equity, Decimal)


# ---------------------------------------------------------------------- the sandbox host


@pytest.mark.parametrize(
    "base_url",
    [
        "https://api.bybit.com",
        "https://api.bybit.com/",
        "https://API.BYBIT.COM",
        "https://api.bytick.com",
        "https://api-testnet.bybit.com",
        "https://api-demo.bybit.com@api.bybit.com",
        "https://api-demo.bybit.com.evil.example",
    ],
)
def test_sandbox_refuses_every_other_host(base_url: str) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        BybitSandbox(_config(base_url=base_url))
    assert caught.value.details["field"] == "base_url"


def test_sandbox_refuses_plain_http() -> None:
    connector = BybitSandbox(_config(base_url="http://api-demo.bybit.com"))
    with pytest.raises(ConnectorConfigError):
        asyncio.run(connector.connect())


def test_sandbox_never_serves_a_live_account() -> None:
    with pytest.raises(ConnectorEnvironmentUnavailable):
        BybitSandbox(_config(environment=Environment.LIVE))
    with pytest.raises(ConnectorEnvironmentUnavailable):
        registry.resolve("bybit", Environment.LIVE)
    with pytest.raises(ConnectorEnvironmentUnavailable):
        registry.resolve("bybit-sandbox", Environment.LIVE)
    assert registry.resolve("bybit-sandbox", Environment.SANDBOX) is BybitSandbox


def test_a_subclass_pointing_sandbox_at_live_is_refused() -> None:
    rogue = type(
        "Rogue", (BybitSandbox,), {"base_urls": {Environment.SANDBOX: f"https://{LIVE_HOST}"}}
    )
    with pytest.raises(ConnectorConfigError):
        rogue(_config())


def test_every_request_goes_to_the_demo_host(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("BYBIT_BASE_URL", "VT_BYBIT_BASE_URL", "BYBIT_TESTNET", "BYBIT_DEMO"):
        monkeypatch.setenv(name, f"https://{LIVE_HOST}")
    venue = Venue()
    try:
        venue.login()
        connector = venue.connector
        venue.run(connector.instruments())
        venue.run(connector.account())
        venue.run(connector.quote("BTCUSDT"))
        venue.run(connector.submit(_order("host-1")))
        venue.run(connector.submit(_order("host-2", kind=OrderType.MARKET, price=None)))
        venue.run(connector.cancel("host-1"))
        venue.run(connector.open_orders())
        venue.run(connector.fills_since(None))
        venue.run(connector.doctor())
        assert venue.mock.hosts
        assert set(venue.mock.hosts) == {DEMO}
    finally:
        venue.close()


def test_a_redirect_is_never_followed() -> None:
    mock = BybitMock()
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.path == "/v5/account/wallet-balance" and len(seen) > 2:
            return httpx.Response(302, headers={"Location": f"https://{LIVE_HOST}/v5/x"})
        return mock.handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    connector = BybitSandbox(_config(), http=http, clock=mock.client_clock)

    async def scenario() -> None:
        await connector.connect()
        await connector.auth({"api_key": API_KEY, "api_secret": API_SECRET})
        with pytest.raises(VenueUnavailable):
            await connector.account()
        await http.aclose()

    asyncio.run(scenario())
    assert set(seen) == {DEMO}


# ---------------------------------------------------------------------- secrets and venue text


def test_secrets_never_reach_logs_errors_or_repr(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="vector_trading.connectors")
    venue = Venue()
    try:
        venue.run(venue.connector.connect())
        error = venue.run(
            _raises(
                venue.connector.auth({"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"}),
                AuthFailed,
            )
        )
        venue.login()
        venue.run(venue.connector.submit(_order("secret-1")))
        checks = venue.run(venue.connector.doctor())
        texts = [
            str(error),
            repr(error),
            json.dumps(error.to_dict()),
            repr(venue.connector),
            json.dumps([check.to_dict() for check in checks]),
            caplog.text,
        ]
        for text in texts:
            assert MARKER not in text
            assert API_SECRET not in text
    finally:
        venue.close()


def test_no_fixture_or_note_holds_a_credential() -> None:
    for path in sorted(PACKAGE.rglob("*")):
        if path.suffix not in {".json", ".md"}:
            continue
        text = path.read_text(encoding="utf-8")
        assert MARKER not in text, path


def test_hostile_venue_text_is_never_copied(venue: Venue, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="vector_trading.connectors")
    hostile = f"<script>\n{MARKER}\r\n\x1b[31m"
    venue.mock.ret_msg = hostile
    venue.mock.inject("rejected")
    rejected = venue.run(_raises(venue.connector.submit(_order("hostile-1")), OrderRejected))
    venue.mock.add_order(orderLinkId="hostile-2", rejectReason=hostile)
    states = venue.run(venue.connector.open_orders())
    reason = next(state.reject_reason for state in states if state.client_order_id == "hostile-2")
    assert reason is not None
    assert len(reason) <= 64
    assert reason.startswith("script")
    assert set(reason) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.:-")
    for text in (str(rejected), repr(rejected), json.dumps(rejected.to_dict()), caplog.text):
        assert MARKER not in text
        assert "<script>" not in text


def test_a_malformed_row_stops_the_read_rather_than_hiding_it(venue: Venue) -> None:
    venue.mock.add_order(orderLinkId="bad id!")
    venue.run(_raises(venue.connector.open_orders(), VenueUnavailable))
    bad = {"retCode": 0, "result": {"list": [{"execId": "x", "execTime": "not-a-time"}]}}
    venue.mock.reply_next(httpx.Response(200, json=bad))
    venue.run(_raises(venue.connector.fills_since(None), VenueUnavailable))


# ---------------------------------------------------------------------- fixtures


def test_instruments_fixture_and_lot_size_constraints() -> None:
    rows = fixture("instruments")["response"]["body"]["result"]["list"]
    parsed = [wire.parse_instrument(row) for row in rows]
    kept = [item for item in parsed if item is not None]
    assert [item.symbol for item in kept] == ["BTCUSDT", "ETHUSDT"]
    btc = kept[0]
    assert (btc.base, btc.quote) == ("BTC", "USDT")
    assert btc.tick_size == Decimal("0.1")
    assert btc.step_size == Decimal("0.000001")
    assert btc.min_qty == Decimal("0.000011")
    assert btc.min_notional == Decimal("5")
    assert btc.max_qty == Decimal("41.5")
    suspended = dict(rows[0], status="PreLaunch")
    assert wire.parse_instrument(suspended) is None


def test_constraints_come_from_the_instrument(venue: Venue) -> None:
    constraints = venue.run(venue.connector.constraints("BTCUSDT"))
    assert constraints.to_dict()["tick_size"] == "0.1"
    venue.run(
        _raises(venue.connector.submit(_order("tick-1", price="1000.05")), ConstraintViolation)
    )
    venue.run(
        _raises(venue.connector.submit(_order("step-1", qty="0.0050001")), ConstraintViolation)
    )
    assert venue.creates() == []


def test_time_fixture() -> None:
    body = fixture("time")["response"]["body"]
    assert wire.parse_server_ms(body) == 1688639403423
    assert wire.parse_server_ms({"result": {"timeSecond": "1688639403"}}) == 1688639403000
    with pytest.raises(ValueError, match="timeSecond"):
        wire.parse_server_ms({"result": {"timeSecond": 1.5}})


def test_the_touch_uses_the_response_time(venue: Venue) -> None:
    reading = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
    quote = venue.run(venue.connector.quote("BTCUSDT", at=reading))
    assert quote is not None
    assert (quote.bid, quote.bid_size) == (Decimal("20517.96"), Decimal("2"))
    assert (quote.ask, quote.ask_size) == (Decimal("20527.77"), Decimal("1.862172"))
    assert quote.at == wire.ms_to_dt(1673859087947)
    row = fixture("tickers")["response"]["body"]["result"]["list"][0]
    assert wire.parse_quote(dict(row, bid1Price=""), at=reading) is None


def test_wallet_fixture(venue: Venue) -> None:
    snapshot = venue.run(venue.connector.account())
    assert snapshot.currency == "USD"
    assert snapshot.equity == Decimal("30052.59")
    assert snapshot.cash == Decimal("20052.5")
    assert snapshot.buying_power == Decimal("18552.5")
    positions = {item.symbol: item for item in snapshot.positions}
    assert positions["BTC"].qty == Decimal("0.5")
    assert positions["BTC"].market_value == Decimal("10000")
    assert positions["BTC"].market_price == Decimal("20000")
    assert positions["ETH"].market_value is None
    assert positions["ETH"].market_price is None
    assert any("ETH" in note for note in venue.connector.last_account_warnings)
    assert snapshot.at == wire.ms_to_dt(1690872862481)


def test_open_orders_fixture() -> None:
    rows = fixture("open_orders")["response"]["body"]["result"]["list"]
    first, second = (wire.parse_order_state(row) for row in rows)
    assert (first.client_order_id, first.venue_order_id) == ("spot-test-01", "1321003749386327552")
    assert (first.status, first.qty, first.filled_qty) == (
        OrderStatus.NEW,
        Decimal("0.10"),
        Decimal("0.00"),
    )
    assert first.limit_price == Decimal("1600.0")
    assert first.avg_fill_price is None
    assert first.reject_reason is None
    assert (second.status, second.side, second.filled_qty) == (
        OrderStatus.PARTIALLY_FILLED,
        Side.SELL,
        Decimal("0.05"),
    )
    assert second.avg_fill_price == Decimal("1600")


def test_executions_fixture_and_pinned_cursor(venue: Venue) -> None:
    rows = fixture("executions")["response"]["body"]["result"]["list"]
    buy = wire.parse_fill(rows[1], "spot-test-04")
    assert (buy.fill_id, buy.qty, buy.price) == (
        "e0cbe81d-0f18-5866-9415-cf319b5dab3b",
        Decimal("0.1"),
        Decimal("1190.15"),
    )
    assert (buy.fee, buy.fee_currency) == (Decimal("0.00006"), "BTC")
    sell = wire.parse_fill(rows[0], "spot-test-02")
    assert (sell.fee, sell.fee_currency, sell.side) == (Decimal("-0.016"), "USDT", Side.SELL)
    with pytest.raises(ValueError, match="feeCurrency"):
        wire.parse_fill(dict(rows[0], feeCurrency=""), "x")

    venue.mock.server_ms = 1672282722500
    venue.mock.use_fills(rows)
    venue.connector._page_size = 1
    page1 = venue.run(venue.connector.fills_since(None))
    assert [fill.client_order_id for fill in page1.fills] == ["spot-test-04"]
    assert page1.cursor == "bybit1:1672282722429:e0cbe81d-0f18-5866-9415-cf319b5dab3b"
    page2 = venue.run(venue.connector.fills_since(page1.cursor))
    assert [fill.client_order_id for fill in page2.fills] == ["spot-test-02"]
    assert page2.cursor == "bybit1:1672282722430:e0cbe81d-0f18-5866-9415-cf319b5dab3c"
    empty = venue.run(venue.connector.fills_since(page2.cursor))
    assert (empty.fills, empty.cursor) == ((), page2.cursor)
    for foreign in ("okx1:1:2", "bybit1:1:has space", "bybit1:x:1", ""):
        venue.run(_raises(venue.connector.fills_since(foreign), ConnectorConfigError))


def test_fills_walk_forward_over_seven_day_windows(venue: Venue) -> None:
    rows = fixture("executions")["response"]["body"]["result"]["list"]
    late = dict(rows[0], execTime=str(1672282722430 + 20 * 24 * 60 * 60 * 1000), execId="late-1")
    venue.mock.use_fills([rows[1], late])
    venue.mock.server_ms = int(late["execTime"]) + 1
    cursor = wire.fills_cursor(1672282722429, "e0cbe81d-0f18-5866-9415-cf319b5dab3b")
    page = venue.run(venue.connector.fills_since(cursor))
    assert [fill.fill_id for fill in page.fills] == ["late-1"]
    windows = [
        (int(item.params["startTime"]), int(item.params["endTime"]))
        for item in venue.mock.requests
        if item.path == "/v5/execution/list" and "startTime" in item.params
    ]
    assert len(windows) == 3
    assert all(end - start <= 7 * 24 * 60 * 60 * 1000 for start, end in windows)
    assert all(later[0] == earlier[1] + 1 for earlier, later in itertools.pairwise(windows))


def test_place_and_cancel_fixtures_round_trip(venue: Venue) -> None:
    place = fixture("place_order")
    assert json.loads(place["request"]["body"])["orderLinkId"] == "spot-test-01"
    assert place["response"]["body"]["result"]["orderLinkId"] == "spot-test-01"
    venue.run(venue.connector.submit(_order("spot-test-01", qty="0.1", price="15600")))
    (create,) = venue.creates()
    assert create.body == place["request"]["body"]
    venue.run(venue.connector.cancel("spot-test-01"))
    (cancel,) = [item for item in venue.mock.requests if item.path == "/v5/order/cancel"]
    assert cancel.body == fixture("cancel_order")["request"]["body"]


def test_doctor_names_every_check(venue: Venue) -> None:
    checks = {check.name: check for check in venue.run(venue.connector.doctor())}
    assert {"clock_skew", "credentials", "permissions", "ip_allowlist", "environment"} <= set(
        checks
    )
    assert checks["credentials"].ok and checks["environment"].ok
    assert checks["permissions"].ok is False
    assert DEMO in checks["environment"].detail


def test_clock_offset_corrects_a_slow_machine() -> None:
    venue = Venue(BybitMock(clock_behind_ms=60_000))
    try:
        venue.login()
        venue.run(venue.connector.account())
    finally:
        venue.close()


# ------------------------------------------------------------- text for SANDBOX and LIVE
# The LIVE half carries this descriptor unchanged, so every string a user is shown must give the
# right key for each environment and never say LIVE is not served.

_KEY_PAGE = "https://www.bybit.com/app/user/api-management"


def _descriptor_texts() -> dict[str, str]:
    (step,) = BybitSandbox.auth_steps
    help_by_field = {field.name: field.help for field in BybitSandbox.fields}
    return {
        "description": BybitSandbox.description,
        "api_key help": help_by_field["api_key"],
        "credentials step": step.description,
        "notes": BybitSandbox.capabilities.notes,
    }


@pytest.mark.parametrize("name", ["description", "api_key help", "credentials step", "notes"])
def test_descriptor_text_names_each_environment(name: str) -> None:
    text = _descriptor_texts()[name]
    assert "SANDBOX" in text and "LIVE" in text
    assert "not served" not in text
    assert "does not work" not in text


def test_key_help_says_which_key_each_environment_takes() -> None:
    text = _descriptor_texts()["api_key help"]
    assert "Demo Trading" in text
    assert "mainnet" in text
    assert _KEY_PAGE in text
    assert "Read and Orders" in text


def test_auth_step_names_both_keys() -> None:
    text = _descriptor_texts()["credentials step"]
    assert "Demo Trading key for SANDBOX" in text
    assert "mainnet key for LIVE" in text


def test_notes_give_both_hosts_without_refusing_live() -> None:
    text = _descriptor_texts()["notes"]
    assert "https://api-demo.bybit.com" in text
    assert "LIVE is Bybit mainnet on https://api.bybit.com" in text


@pytest.mark.parametrize("code", [10003, 10004, 10007, 33004, -2015])
def test_a_rejected_key_names_the_key_of_each_environment(code: int) -> None:
    error = wire.map_error(200, code, None, wire.Context.READ)
    assert type(error) is AuthFailed
    text = str(error)
    assert "Demo Trading key for SANDBOX" in text
    assert "mainnet key for LIVE" in text
    assert "A SANDBOX account needs" not in text


@pytest.mark.parametrize("code", [10028, 100028])
def test_an_account_type_refusal_is_right_for_both_environments(code: int) -> None:
    error = wire.map_error(200, code, None, wire.Context.READ)
    assert type(error) is ConnectorConfigError
    text = str(error)
    assert "unified trading account (UTA)" in text
    assert "SANDBOX and LIVE" in text
    assert "Demo trading needs" not in text
