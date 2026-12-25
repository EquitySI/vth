"""The sandbox proof of the four built venues (Spec 33 section 14.3 step 1, D-110).

One scenario per ``<venue>-sandbox`` connector, through ``ConnectorService`` in a temporary home:
authentication, account, instruments, quote, one LIMIT order that cannot fill, open orders, its
cancel, a repeat of the same id and ``fills_since``. It runs here on each venue's recorded
answers through ``httpx.MockTransport``, with every connection refused. A person runs it against
the sandboxes with ``-m "network and live"`` (``docs/sandbox_proof.md``); no other selection and
no CI job runs that part.

Both runs pass the same ``Fence``: https to the venue's one sandbox host (with the demo marker on
OKX), at most one order, that order a BUY LIMIT at the planned price, and no other write but its
cancel and DNSE's two sign-in calls. Nothing printed holds a key, a token, an account number or a
venue order id: logging is off, assertions are not used on venue data and errors are shown as
their code and a few named details.
"""

from __future__ import annotations

import asyncio
import contextlib
import getpass
import json
import logging
import os
import re
import socket
import sys
import tempfile
import uuid
import warnings
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qsl

import httpx
import pytest

from vector_trading.connectors import valuation
from vector_trading.connectors.base import Connector, hostname
from vector_trading.connectors.credentials import env_field_overrides
from vector_trading.connectors.demo_guard import ORDER_ROWS, Right
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import (
    Capabilities,
    Environment,
    OrderRequest,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService, utc_now
from vector_trading.connectors.venues.binance import testing as binance_mock
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
from vector_trading.connectors.venues.bybit import testing as bybit_mock
from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
from vector_trading.connectors.venues.dnse import testing as dnse_mock
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.okx import testing as okx_mock
from vector_trading.connectors.venues.okx.sandbox import OkxSandbox

ACCOUNT = "proof"
NO_KEYS = "no sandbox keys"
OPT_IN = ("network and live", "live and network")
#: The order rests at least this far below the bid.
MIN_DISTANCE = Decimal("0.10")
POLLS = 10
STEPS = [
    "authentication",
    "account",
    "instruments",
    "quote",
    "order",
    "open orders",
    "cancel",
    "open orders after the cancel",
    "repeat",
    "fills",
]


# ---------------------------------------------------------------------------- the venues


@dataclass(frozen=True)
class Wire:
    """A venue's order requests: written here, apart from the connector, as the fence reads them."""

    create: tuple[str, str]
    cancel: tuple[str, str]
    #: Every order endpoint, as a masked path; a repeated id must reach none.
    orders: str
    #: Where a create request carries the order: ``query`` or ``json``.
    carrier: str
    #: The keys of symbol, side, type, price and quantity, then the words for BUY and LIMIT.
    keys: tuple[str, str, str, str, str]
    words: tuple[str, str]
    #: Writes of the sign-in, each allowed once.
    sign_in: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Venue:
    connector: type[Connector]
    host: str
    symbol: str
    currency: str
    #: The account's own caps: the service refuses a larger order.
    max_value: Decimal
    aim_value: Decimal
    distance: Decimal
    tif: TimeInForce
    wire: Wire
    marker: Mapping[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.connector.id.removesuffix("-sandbox").upper()


def _crypto(connector: type[Connector], host: str, symbol: str, wire: Wire, **extra: Any) -> Venue:
    return Venue(
        connector,
        host,
        symbol,
        "USDT",
        max_value=Decimal("100"),
        aim_value=Decimal("10"),
        distance=Decimal("0.20"),
        tif=TimeInForce.GTC,
        wire=wire,
        **extra,
    )


VENUES: dict[str, Venue] = {
    venue.connector.id: venue
    for venue in (
        _crypto(
            BinanceSandbox,
            "testnet.binance.vision",
            "BTCUSDT",
            Wire(
                create=("POST", r"/api/v3/order"),
                cancel=("DELETE", r"/api/v3/order"),
                orders=r"/api/v3/(order|openOrders)",
                carrier="query",
                keys=("symbol", "side", "type", "price", "quantity"),
                words=("BUY", "LIMIT"),
            ),
        ),
        _crypto(
            OkxSandbox,
            "openapi.okx.com",
            "BTC-USDT",
            Wire(
                create=("POST", r"/api/v5/trade/order"),
                cancel=("POST", r"/api/v5/trade/cancel-order"),
                orders=r"/api/v5/trade/(order|cancel-order|orders-pending)",
                carrier="json",
                keys=("instId", "side", "ordType", "px", "sz"),
                words=("buy", "limit"),
            ),
            marker={"x-simulated-trading": "1"},
        ),
        _crypto(
            BybitSandbox,
            "api-demo.bybit.com",
            "BTCUSDT",
            Wire(
                create=("POST", r"/v5/order/create"),
                cancel=("POST", r"/v5/order/cancel"),
                orders=r"/v5/order/.*",
                carrier="json",
                keys=("symbol", "side", "orderType", "price", "qty"),
                words=("Buy", "Limit"),
            ),
        ),
        Venue(
            DnseSandbox,
            "sb-openapi.dnse.com.vn",
            # UPCoM, whose daily band leaves room for the distance; HOSE's 7 % does not.
            "VGI",
            "VND",
            max_value=Decimal("20000000"),
            aim_value=Decimal("0"),
            distance=MIN_DISTANCE,
            tif=TimeInForce.DAY,
            wire=Wire(
                create=("POST", r"/accounts/[^/]+/orders"),
                cancel=("DELETE", r"/accounts/[^/]+/orders/[^/]+"),
                orders=r"/accounts/\{id\}/(orders|executions)(/\{id\})?",
                carrier="json",
                keys=("symbol", "side", "orderType", "price", "quantity"),
                words=("NB", "LO"),
                sign_in=(
                    ("POST", r"/registration/send-email-otp"),
                    ("POST", r"/registration/trading-token"),
                ),
            ),
        ),
    )
}


# ---------------------------------------------------------------------------- safety


class ProofFailed(Exception):
    """A step did not hold; the message is safe to print."""


class FenceError(RuntimeError):
    """A request the proof must not send; it never leaves."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise ProofFailed(message)


def masked(path: str) -> str:
    """``path`` without its account and order ids."""
    return re.sub(r"/(accounts|orders|executions)/[^/]+", r"/\1/{id}", path)


class Fence:
    """What may leave the process during one proof, checked on every request."""

    def __init__(self, venue: Venue) -> None:
        self.venue = venue
        self.order: OrderRequest | None = None
        self.creates = 0
        self.refusals: list[str] = []
        self.requests: list[tuple[str, str, int | None]] = []
        self._signed_in: set[tuple[str, str]] = set()

    def _refuse(self, why: str) -> None:
        self.refusals.append(why)
        raise FenceError(why)

    def check(self, request: httpx.Request) -> None:
        url = request.url
        venue = self.venue
        if url.scheme != "https" or url.host != venue.host or url.port not in (None, 443):
            self._refuse("a host that is not the venue's sandbox host")
        if any(request.headers.get(name) != value for name, value in venue.marker.items()):
            self._refuse("no sandbox marker header")
        if request.method == "GET":
            return

        def matches(rule: tuple[str, str]) -> bool:
            return request.method == rule[0] and re.fullmatch(rule[1], url.path) is not None

        if matches(venue.wire.create):
            if self.creates:
                self._refuse("a second order")
            if not self._is_planned(request):
                self._refuse("an order that is not the planned BUY LIMIT")
            self.creates += 1
            return
        if matches(venue.wire.cancel):
            return
        for rule in venue.wire.sign_in:
            if matches(rule) and rule not in self._signed_in:
                self._signed_in.add(rule)
                return
        self._refuse("a write the proof does not make")

    def _is_planned(self, request: httpx.Request) -> bool:
        order = self.order
        wire = self.venue.wire
        if order is None:
            return False
        try:
            if wire.carrier == "query":
                sent = dict(parse_qsl(request.url.query.decode()))
            else:
                sent = json.loads(request.content, parse_float=Decimal)
            symbol, side, kind, price, qty = (sent[key] for key in wire.keys)
            return (
                (symbol, side, kind) == (order.symbol, *wire.words)
                and Decimal(str(price)) == order.limit_price
                and Decimal(str(qty)) == order.qty
            )
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return False


@contextlib.contextmanager
def fenced(fence: Fence, answer: httpx.MockTransport | None) -> Iterator[None]:
    """Put ``fence`` in front of every connector's transport; ``answer`` replaces the network."""
    real = httpx.AsyncHTTPTransport.handle_async_request

    async def handle(transport: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        fence.check(request)
        status: int | None = None
        try:
            if answer is None:
                response = await real(transport, request)
            else:
                response = await answer.handle_async_request(request)
            status = response.status_code
            return response
        finally:
            fence.requests.append((request.method, masked(request.url.path), status))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
        yield


@contextlib.contextmanager
def quiet_logs() -> Iterator[None]:
    """No log record at all: a request URL holds account numbers and order ids."""
    before = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(before)


_SHOWN = ("guard", "field", "reason", "venue_code", "cause", "floor", "ceiling", "reference")


def describe(error: BaseException) -> str:
    """An error without its message, which may repeat what the venue said."""
    if isinstance(error, ProofFailed):
        return str(error)
    if not isinstance(error, ConnectorError):
        return type(error).__name__
    shown = [
        f"{name}={value}"
        for name in _SHOWN
        if isinstance(value := error.details.get(name), str)
        and re.fullmatch(r"-?[A-Za-z0-9_.]{1,20}", value)
        and not re.search(r"\d{7}", value)
    ]
    shown += [f"problem={item.get('field')}" for item in error.details.get("problems", [])]
    return " ".join([error.code, *shown])


# ---------------------------------------------------------------------------- the scenario


def opted_in(markexpr: str, environ: Mapping[str, str]) -> bool:
    """Only the documented selection runs the real part, and never in CI.

    ``make check`` selects ``not slow and not serial``, which would otherwise take these tests
    along on a machine whose shell holds sandbox keys.
    """
    return " ".join(markexpr.split()) in OPT_IN and not environ.get("CI")


def sandbox_keys(venue: Venue, environ: Mapping[str, str]) -> dict[str, str] | None:
    """The ``VT_CONNECTORS_<ID>_<FIELD>`` values, or ``None`` unless every field has one."""
    names = [spec.name for spec in venue.connector.fields]
    found = env_field_overrides(environ, venue.connector.id, names)
    return found if len(found) == len(names) else None


def setting(venue: Venue, environ: Mapping[str, str], name: str, default: str) -> str:
    return environ.get(f"VT_SANDBOX_PROOF_{venue.name}_{name}") or default


def require_sandbox(venue: Venue) -> None:
    """Refuse a connector that could serve anything but this venue's sandbox."""
    cls = venue.connector
    require(
        cls.id.endswith("-sandbox")
        and cls.capabilities.environments == (Environment.SANDBOX,)
        and hostname(cls.base_urls.get(Environment.SANDBOX)) == venue.host,
        f"'{cls.id}' is not a sandbox-only connector of {venue.host}; nothing was sent",
    )


def _to_unit(value: Decimal, unit: Decimal, rounding: str) -> Decimal:
    return (value / unit).to_integral_value(rounding=rounding) * unit


def plan_order(venue: Venue, instrument: Mapping[str, Any], touch: Quote) -> OrderRequest:
    """The smallest BUY LIMIT far enough below the bid that it cannot fill."""
    price = _to_unit(
        touch.bid * (1 - venue.distance), Decimal(instrument["tick_size"]), ROUND_FLOOR
    )
    require(
        0 < price <= touch.bid * (1 - MIN_DISTANCE) and price < touch.ask,
        "no price rests far enough below the bid; nothing was sent",
    )
    step = Decimal(instrument["step_size"])
    aim = max(venue.aim_value, 2 * Decimal(instrument["min_notional"]))
    qty = max(
        _to_unit(aim / price, step, ROUND_CEILING),
        _to_unit(Decimal(instrument["min_qty"]), step, ROUND_CEILING),
    )
    require(
        qty * price <= venue.max_value,
        f"the smallest order is worth more than {venue.max_value} {venue.currency}; "
        "nothing was sent",
    )
    return OrderRequest(
        client_order_id=f"vtproof{uuid.uuid4().hex[:12]}",
        symbol=str(instrument["symbol"]),
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=price,
        tif=venue.tif,
    )


@dataclass
class Report:
    fence: Fence
    steps: list[str] = field(default_factory=list)
    home: Path | None = None
    touch: Quote | None = None
    #: The order is shown gone from the venue's open orders.
    gone: bool = False
    #: What the repeat of the id sent.
    repeated: list[tuple[str, str, int | None]] = field(default_factory=list)

    @property
    def step(self) -> str:
        return self.steps[-1] if self.steps else "setup"

    def requests(self) -> str:
        lines = [f"  {m} {path} -> {status}" for m, path, status in self.fence.requests[-12:]]
        return "\n".join(["last requests:", *lines])


@dataclass(frozen=True)
class Run:
    """What differs between the sandbox run and the offline one."""

    passcode: Callable[[], str]
    clock: Callable[[], datetime] = utc_now
    pause: Callable[[float], Awaitable[None]] = asyncio.sleep
    answer: httpx.MockTransport | None = None


async def _sign_in(
    service: ConnectorService,
    target: str,
    venue: Venue,
    environ: Mapping[str, str],
    passcode: Callable[[], str],
) -> None:
    result = await service.auth(target)
    if result["step"] is not None and result["step"]["id"] == "otp":
        otp_type = setting(venue, environ, "OTP_TYPE", "email_otp")
        require(otp_type in ("email_otp", "smart_otp"), "OTP_TYPE is email_otp or smart_otp")
        if otp_type == "email_otp":
            await service.auth(target, {"otp_type": otp_type})
        result = await service.auth(target, {"otp_type": otp_type, "passcode": passcode()})
    require(result["authenticated"], "authentication did not complete")


def _resembles(state: Mapping[str, Any], order: OrderRequest) -> bool:
    """An open order that could be this one: DNSE keeps no client id past a lost answer."""
    return (
        state["symbol"] == order.symbol
        and state["side"] == order.side.value
        and state["limit_price"] is not None
        and Decimal(state["limit_price"]) == order.limit_price
        and Decimal(state["qty"]) == order.qty
    )


async def _open_orders_show(
    service: ConnectorService,
    target: str,
    order: OrderRequest,
    pause: Callable[[float], Awaitable[None]],
    *,
    resting: bool,
) -> bool:
    """Poll until the open orders list the order (``resting``) or nothing that could be it."""
    for _ in range(POLLS):
        states = await service.open_orders(target)
        listed = any(
            state["client_order_id"] == order.client_order_id
            or (not resting and _resembles(state, order))
            for state in states
        )
        if listed is resting:
            return True
        await pause(1.0)
    return False


async def _clean_up(
    service: ConnectorService,
    target: str,
    order: OrderRequest,
    pause: Callable[[float], Awaitable[None]],
) -> tuple[bool, str]:
    """Cancel after a failure. ``True`` only for a confirmed cancel that open orders agree with."""
    cancelled = False
    with contextlib.suppress(Exception):
        await service.cancel(target, order.client_order_id)
        cancelled = True
    gone = False
    with contextlib.suppress(Exception):
        gone = await _open_orders_show(service, target, order, pause, resting=False)
    if cancelled and gone:
        return True, "The cleanup left no such order open."
    named = (
        f"{order.side.value} {order.qty} {order.symbol} at {order.limit_price}, "
        f"client_order_id {order.client_order_id}"
    )
    if gone:
        # A venue may list a new order late, so an empty list alone proves nothing.
        return False, (
            "The cancel was not confirmed, though open_orders lists no such order. "
            f"Check the venue's sandbox for: {named}."
        )
    return False, f"AN ORDER MAY STILL BE OPEN. Cancel it by hand in the venue's sandbox: {named}."


async def _steps(
    service: ConnectorService,
    venue: Venue,
    environ: Mapping[str, str],
    run: Run,
    report: Report,
) -> None:
    connector_id = venue.connector.id
    target = f"{connector_id}:{ACCOUNT}"
    fence = report.fence

    report.steps.append("authentication")
    added = service.add_account(
        target,
        environment=Environment.SANDBOX,
        max_order_value=venue.max_value,
        max_orders_per_day=1,
        max_notional_per_day=venue.max_value,
        caps_currency=venue.currency,
    )
    require(added["environment"] == "SANDBOX", "the account is not a SANDBOX account")
    await _sign_in(service, target, venue, environ, run.passcode)
    stored = service.store.load(connector_id, ACCOUNT)
    require(stored is not None and not stored.fields, "a key was written to the account file")
    if ORDER_ROWS[connector_id].right is Right.AFTER_ENABLE:
        service.enable_live(
            target,
            max_order_value=venue.max_value,
            max_orders_per_day=1,
            max_notional_per_day=venue.max_value,
            caps_currency=venue.currency,
        )

    report.steps.append("account")
    snapshot = await service.account_snapshot(target)
    require(snapshot["environment"] == "SANDBOX", "the account answer is not SANDBOX")

    report.steps.append("instruments")
    symbol = setting(venue, environ, "SYMBOL", venue.symbol)
    rows = await service.instruments(target)
    instrument = next((row for row in rows if row["symbol"] == symbol), None)
    require(instrument is not None, f"instruments do not list {symbol}")
    require(instrument["quote"] == venue.currency, f"{symbol} is not quoted in {venue.currency}")

    report.steps.append("quote")
    touch = await service.quote(target, symbol, at=run.clock())
    problem = valuation.touch_problem(touch, symbol=symbol, now=run.clock())
    require(touch is not None and problem is None, f"no usable touch for {symbol}: {problem}")
    report.touch = touch

    report.steps.append("order")
    order = fence.order = plan_order(venue, instrument, touch)
    sent = await service.submit(target, order, dry_run=False)
    require(sent["environment"] == "SANDBOX", "the order was not a SANDBOX order")
    require(sent["ack"]["duplicate"] is False, "the first send answered as a duplicate")

    report.steps.append("open orders")
    require(
        await _open_orders_show(service, target, order, run.pause, resting=True),
        "open_orders does not list the order",
    )
    report.steps.append("cancel")
    await service.cancel(target, order.client_order_id)
    report.steps.append("open orders after the cancel")
    require(
        await _open_orders_show(service, target, order, run.pause, resting=False),
        "open_orders still lists the cancelled order",
    )
    report.gone = True

    report.steps.append("repeat")
    before = len(fence.requests)
    repeat = await service.submit(target, order, dry_run=False)
    require(repeat["ack"]["duplicate"] is True, "a repeat of the id was not a duplicate")
    report.repeated = fence.requests[before:]
    require(
        not any(re.fullmatch(venue.wire.orders, path) for _, path, _ in report.repeated),
        "the repeat made an order request to the venue",
    )

    report.steps.append("fills")
    page = await service.fills(target, None)
    after = await service.fills(target, page["cursor"])
    require(
        all(f["client_order_id"] != order.client_order_id for f in page["fills"] + after["fills"]),
        "the order that cannot fill has a fill",
    )
    require(not fence.refusals, "the fence refused a request")


async def _session(
    venue: Venue,
    environ: Mapping[str, str],
    keys: dict[str, str],
    run: Run,
    report: Report,
    home: Path,
) -> None:
    connector_id = venue.connector.id
    async with ConnectorService(
        home,
        clock=run.clock,
        overrides={connector_id: keys},
        connectors={connector_id: venue.connector},
        order_proof=lambda connector_id, cls: None,
    ) as service:
        try:
            await _steps(service, venue, environ, run, report)
        except BaseException as error:
            clean, note = True, ""
            order = report.fence.order
            if order is not None and report.fence.creates and not report.gone:
                target = f"{connector_id}:{ACCOUNT}"
                clean, note = await _clean_up(service, target, order, run.pause)
            if clean and not isinstance(error, Exception):
                raise
            refused = "".join(f" Refused: {why}." for why in report.fence.refusals)
            raise ProofFailed(
                f"step '{report.step}': {describe(error)}.{refused} {note}\n{report.requests()}"
            ) from None


def run_proof(venue: Venue, environ: Mapping[str, str], run: Run) -> Report:
    """The scenario in a temporary home that is removed afterwards, with its journals."""
    require_sandbox(venue)
    keys = sandbox_keys(venue, environ)
    require(keys is not None, NO_KEYS)
    report = Report(Fence(venue))
    with (
        quiet_logs(),
        fenced(report.fence, run.answer),
        tempfile.TemporaryDirectory(prefix="vt-sandbox-proof-") as home,
    ):
        report.home = Path(home)
        asyncio.run(_session(venue, environ, keys, run, report, report.home))
    return report


def ask_passcode() -> str:
    """The one-time code from the terminal, never echoed (getpass reads past pytest)."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("DNSE one-time code (6 digits): ").strip()


# ---------------------------------------------------------------------------- no socket


class NoSocket(RuntimeError):
    """A connection or name lookup was attempted in an offline test."""


class Guard:
    """Refuses every connection and name lookup of this process while ``active``.

    An audit hook sees the C calls themselves, so no library can open a socket around it. It
    cannot be removed once added, hence the flag.
    """

    EVENTS: ClassVar = (
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
        "socket.sendmsg",
    )

    def __init__(self) -> None:
        self.active = False
        self.installed = False
        self.attempts: list[str] = []

    def hook(self, event: str, args: tuple[Any, ...]) -> None:
        if self.active and event in self.EVENTS:
            self.attempts.append(event)
            raise NoSocket(f"{event} refused: this test opens no socket")


GUARD = Guard()


@pytest.fixture(autouse=True)
def no_socket() -> Iterator[Guard]:
    if not GUARD.installed:
        sys.addaudithook(GUARD.hook)
        GUARD.installed = True
    GUARD.attempts.clear()
    GUARD.active = True
    try:
        yield GUARD
    finally:
        GUARD.active = False
    if GUARD.attempts:
        pytest.fail(f"a connection was attempted: {GUARD.attempts}")


# ---------------------------------------------------------------------------- the sandbox run


@pytest.mark.network
@pytest.mark.live
@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_sandbox_venue(connector_id: str, request: pytest.FixtureRequest, no_socket: Guard) -> None:
    if not opted_in(request.config.option.markexpr, os.environ):
        pytest.skip('run by hand with -m "network and live", never in CI')
    venue = VENUES[connector_id]
    if sandbox_keys(venue, os.environ) is None:
        pytest.skip(NO_KEYS)
    no_socket.active = False
    try:
        report = run_proof(venue, os.environ, Run(passcode=ask_passcode))
    except Exception as error:
        pytest.fail(f"{connector_id}: {describe(error)}", pytrace=False)
    print(f"{connector_id}: passed: {', '.join(report.steps)}")


# ---------------------------------------------------------------------------- recorded answers


class DnseRecorded(dnse_mock.DnseMock):
    """DNSE's recorded answers, with a band around the recorded touch.

    The recorded security definition (about 1,000,000 VND) does not belong to the recorded
    quote (about 24,550 VND), so an order near that quote would be outside the band.
    """

    def _secdef_reply(self, symbol: str) -> httpx.Response:
        if symbol != "ACB":
            return super()._secdef_reply(symbol)
        row = dict(dnse_mock.fixture("secdef")["response"]["body"][0])
        row.update(basicPrice=24.5, ceilingPrice=28.1, floorPrice=20.9)
        return self._reply(200, [row])


class BybitRecorded(bybit_mock.BybitMock):
    """Bybit's recorded answers, with the touch dated now: its recorded time is months older
    than the recorded server time, and a stale touch stops the proof."""

    def _ticker_reply(self, params: dict[str, str]) -> httpx.Response:
        body = super()._ticker_reply(params).json()
        return httpx.Response(200, json={**body, "time": self.server_ms})


#: Venue order ids start here, so a test can tell one from a price or a time.
ORDER_ID = 987654321000


@dataclass
class Recorded:
    mock: Any
    environ: dict[str, str]
    run: Run


async def _no_pause(seconds: float) -> None:
    return None


def _environ(connector_id: str, **values: str) -> dict[str, str]:
    prefix = f"VT_CONNECTORS_{connector_id.upper().replace('-', '_')}_"
    return {prefix + name.upper(): value for name, value in values.items()}


def recorded(
    connector_id: str, mock: Any = None, around: Callable[..., Any] | None = None
) -> Recorded:
    """The venue's recorded answers; ``around`` wraps its handler to inject a failure."""
    if connector_id == "binance-sandbox":
        mock = mock or binance_mock.BinanceMock()
        environ = _environ(
            connector_id, api_key=binance_mock.API_KEY, api_secret=binance_mock.API_SECRET
        )
        clock = mock.client_clock
    elif connector_id == "okx-sandbox":
        mock = mock or okx_mock.OkxMock()
        environ = _environ(
            connector_id,
            api_key=okx_mock.API_KEY,
            api_secret=okx_mock.API_SECRET,
            passphrase=okx_mock.PASSPHRASE,
        )
        clock = mock.client_clock
    elif connector_id == "bybit-sandbox":
        mock = mock or BybitRecorded()
        environ = _environ(
            connector_id, api_key=bybit_mock.API_KEY, api_secret=bybit_mock.API_SECRET
        )
        clock = mock.client_clock
    else:
        mock = mock or DnseRecorded()
        environ = _environ(connector_id, api_key=dnse_mock.API_KEY, api_secret=dnse_mock.API_SECRET)
        environ["VT_SANDBOX_PROOF_DNSE_SYMBOL"] = "ACB"
        clock = mock.clock
    mock._next_order = ORDER_ID
    handler = mock.handler if around is None else around(mock.handler)
    run = Run(
        passcode=lambda: dnse_mock.OTP_CODE,
        clock=clock,
        pause=_no_pause,
        answer=httpx.MockTransport(handler),
    )
    return Recorded(mock, environ, run)


@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_proof_on_recorded_answers(connector_id: str) -> None:
    case = recorded(connector_id)
    venue = VENUES[connector_id]

    report = run_proof(venue, case.environ, case.run)

    assert report.steps == STEPS
    assert report.fence.refusals == []
    assert report.fence.creates == 1
    assert case.mock.writes == 2  # the order and its cancel
    order = report.fence.order
    assert order is not None and report.touch is not None
    assert (order.side, order.type) == (Side.BUY, OrderType.LIMIT)
    assert order.limit_price <= report.touch.bid * Decimal("0.9")
    assert order.limit_price * order.qty <= venue.max_value
    # A repeat is answered from the journal. DNSE caches no instrument list, so the service's
    # own checks before that answer read it again (constraints, quote currency) and the
    # price band, which says whether this sandbox has market data.
    listed = ("GET", "/market/instruments", 200)
    reads = [listed, listed, ("GET", "/price/ACB/secdef", 200)]
    assert report.repeated == (reads if connector_id == "dnse-sandbox" else [])
    assert report.home is not None and not report.home.exists()


def test_dnse_signs_in_with_a_smart_otp_without_an_email() -> None:
    case = recorded("dnse-sandbox", DnseRecorded(registered_otp=("smart_otp",)))
    case.environ["VT_SANDBOX_PROOF_DNSE_OTP_TYPE"] = "smart_otp"
    run_proof(VENUES["dnse-sandbox"], case.environ, case.run)
    assert case.mock.emails_sent == 0
    assert case.mock.tokens_minted == 1


def test_a_price_band_without_room_stops_before_any_order() -> None:
    """The recorded band: the order is refused by the connector and the distance is kept."""
    case = recorded("dnse-sandbox", dnse_mock.DnseMock())
    with pytest.raises(ProofFailed, match="step 'order': ORDER_REJECTED"):
        run_proof(VENUES["dnse-sandbox"], case.environ, case.run)
    assert case.mock.writes == 0


def _fail_once_after_the_order(
    venue: Venue, wanted: tuple[str, str], failure: Callable[[httpx.Request], httpx.Response]
) -> Callable[..., Any]:
    """Fail the first ``wanted`` request that follows the order's create request."""

    def around(handler: Callable[..., Any]) -> Callable[..., Any]:
        seen = {"created": False, "failed": False}

        def handle(request: httpx.Request) -> httpx.Response:
            def matches(rule: tuple[str, str]) -> bool:
                path = request.url.path
                return request.method == rule[0] and re.fullmatch(rule[1], path) is not None

            if seen["created"] and not seen["failed"] and matches(wanted):
                seen["failed"] = True
                return failure(request)
            response = handler(request)
            seen["created"] = seen["created"] or matches(venue.wire.create)
            return response

        return handle

    return around


def _unavailable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, json={})


@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_a_failed_step_still_cancels_the_order(connector_id: str) -> None:
    venue = VENUES[connector_id]
    listing = ("GET", r"/api/v3/openOrders|/api/v5/trade/orders-pending|.*/orders|.*/realtime")
    case = recorded(connector_id, around=_fail_once_after_the_order(venue, listing, _unavailable))

    with pytest.raises(ProofFailed) as failure:
        run_proof(venue, case.environ, case.run)

    assert "step 'open orders'" in str(failure.value)
    assert "The cleanup left no such order open." in str(failure.value)
    assert case.mock.writes == 2


@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_a_lost_answer_to_the_order_is_cancelled_or_reported(connector_id: str) -> None:
    """The venue takes the order and the answer never arrives."""
    venue = VENUES[connector_id]

    def around(handler: Callable[..., Any]) -> Callable[..., Any]:
        def handle(request: httpx.Request) -> httpx.Response:
            response = handler(request)
            create = venue.wire.create
            if request.method == create[0] and re.fullmatch(create[1], request.url.path):
                raise httpx.ReadTimeout("lost", request=request)
            return response

        return handle

    case = recorded(connector_id, around=around)

    with pytest.raises(ProofFailed) as failure:
        run_proof(venue, case.environ, case.run)

    message = str(failure.value)
    if connector_id == "dnse-sandbox":
        # DNSE's order carries no client id: the order cannot be proven, so it is not touched.
        assert "AN ORDER MAY STILL BE OPEN" in message
        assert case.mock.writes == 1
    else:
        assert "The cleanup left no such order open." in message
        assert case.mock.writes == 2


@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_a_cancel_that_fails_says_what_to_cancel_by_hand(connector_id: str) -> None:
    venue = VENUES[connector_id]

    def around(handler: Callable[..., Any]) -> Callable[..., Any]:
        def handle(request: httpx.Request) -> httpx.Response:
            cancel = venue.wire.cancel
            if request.method == cancel[0] and re.fullmatch(cancel[1], request.url.path):
                return _unavailable(request)
            return handler(request)

        return handle

    case = recorded(connector_id, around=around)

    with pytest.raises(ProofFailed) as failure:
        run_proof(venue, case.environ, case.run)

    assert "step 'cancel'" in str(failure.value)
    assert "AN ORDER MAY STILL BE OPEN" in str(failure.value)
    assert "client_order_id vtproof" in str(failure.value)


def test_an_interrupt_after_the_order_cancels_it() -> None:
    async def interrupted(seconds: float) -> None:
        task = asyncio.current_task()
        assert task is not None
        task.cancel()  # what asyncio.run does on the first Ctrl+C
        await asyncio.sleep(0)

    def around(handler: Callable[..., Any]) -> Callable[..., Any]:
        def handle(request: httpx.Request) -> httpx.Response:
            # The first listing is empty, so the proof pauses and is interrupted there.
            if request.url.path == "/api/v3/openOrders" and case.mock.writes == 1:
                return httpx.Response(200, json=[])
            return handler(request)

        return handle

    case = recorded("binance-sandbox", around=around)
    run = replace(case.run, pause=interrupted)

    with pytest.raises(asyncio.CancelledError):
        run_proof(VENUES["binance-sandbox"], case.environ, run)

    assert case.mock.writes == 2


SECRETS = (
    binance_mock.API_KEY,
    binance_mock.API_SECRET,
    binance_mock.ConnectorContract.secret_marker,
    okx_mock.PASSPHRASE,
    dnse_mock.TOKEN,
    dnse_mock.OTP_CODE,
    dnse_mock.ACCOUNT_NO,
    str(ORDER_ID)[:9],
    "signature",
)


@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_nothing_printed_names_a_key_an_account_or_a_venue_order(
    connector_id: str, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """A passing run and a refused order whose venue message repeats the secrets."""
    caplog.set_level(logging.DEBUG)
    venue = VENUES[connector_id]
    case = recorded(connector_id)
    report = run_proof(venue, case.environ, case.run)

    def around(handler: Callable[..., Any]) -> Callable[..., Any]:
        def handle(request: httpx.Request) -> httpx.Response:
            create = venue.wire.create
            if request.method == create[0] and re.fullmatch(create[1], request.url.path):
                echo = " ".join(SECRETS)
                return httpx.Response(
                    400, json={"code": echo, "msg": echo, "retMsg": echo, "message": echo}
                )
            return handler(request)

        return handle

    case = recorded(connector_id, around=around)
    with pytest.raises(ProofFailed) as failure:
        run_proof(venue, case.environ, case.run)

    output = capsys.readouterr()
    printed = "\n".join(
        [str(failure.value), report.requests(), output.out, output.err, caplog.text]
    )
    assert "step 'order'" in printed
    assert "The cancel was not confirmed" in printed
    for secret in SECRETS:
        assert secret not in printed


#: A planned order for the fence's own tests.
PLANNED = OrderRequest(
    client_order_id="planned",
    symbol="BTCUSDT",
    side=Side.BUY,
    type=OrderType.LIMIT,
    qty=Decimal("1"),
    limit_price=Decimal("1"),
)


@pytest.mark.parametrize(
    ("connector_id", "method", "url", "why"),
    [
        ("binance-sandbox", "GET", "https://api.binance.com/api/v3/time", "sandbox host"),
        ("binance-sandbox", "GET", "http://testnet.binance.vision/api/v3/time", "sandbox host"),
        ("bybit-sandbox", "GET", "https://api.bybit.com/v5/market/time", "sandbox host"),
        ("dnse-sandbox", "GET", "https://openapi.dnse.com.vn/accounts", "sandbox host"),
        ("dnse-sandbox", "GET", "https://openapi-uat.dnse.com.vn/accounts", "sandbox host"),
        ("dnse-sandbox", "GET", "https://ws-sb-openapi.dnse.com.vn/accounts", "sandbox host"),
        ("okx-sandbox", "GET", "https://openapi.okx.com/api/v5/public/time", "marker"),
        (
            "binance-sandbox",
            "POST",
            "https://testnet.binance.vision/sapi/v1/capital/withdraw/apply",
            "a write",
        ),
        (
            "binance-sandbox",
            "POST",
            "https://testnet.binance.vision/api/v3/order?symbol=BTCUSDT&side=BUY&type=MARKET"
            "&price=1&quantity=1",
            "not the planned",
        ),
    ],
)
def test_the_fence_stops(connector_id: str, method: str, url: str, why: str) -> None:
    fence = Fence(VENUES[connector_id])
    fence.order = PLANNED
    with pytest.raises(FenceError, match=why):
        fence.check(httpx.Request(method, url))


def test_the_fence_passes_the_planned_order_once() -> None:
    fence = Fence(VENUES["binance-sandbox"])
    url = (
        "https://testnet.binance.vision/api/v3/order?symbol=BTCUSDT&side=BUY&type=LIMIT"
        "&price=1&quantity=1"
    )
    with pytest.raises(FenceError, match="not the planned"):
        fence.check(httpx.Request("POST", url))  # nothing is planned yet
    fence.order = PLANNED
    fence.check(httpx.Request("POST", url))
    with pytest.raises(FenceError, match="a second order"):
        fence.check(httpx.Request("POST", url))


def test_a_live_connector_is_refused_before_anything() -> None:
    class Live(BinanceSandbox):
        capabilities: ClassVar[Capabilities] = replace(
            BinanceSandbox.capabilities, environments=(Environment.LIVE,)
        )

    venue = replace(VENUES["binance-sandbox"], connector=Live)
    case = recorded("binance-sandbox")
    with pytest.raises(ProofFailed, match="not a sandbox-only connector"):
        run_proof(venue, case.environ, case.run)
    assert case.mock.requests == []


def test_only_the_documented_selection_runs_the_sandboxes() -> None:
    assert opted_in("network and live", {})
    assert opted_in("live  and network", {})
    for expression in ("", "not slow", "not slow and not serial", "network", "not network"):
        assert not opted_in(expression, {})
    assert not opted_in("network and live", {"CI": "true"})


@pytest.mark.parametrize("connector_id", sorted(VENUES))
def test_every_field_is_needed_from_the_connectors_own_variables(connector_id: str) -> None:
    venue = VENUES[connector_id]
    environ = recorded(connector_id).environ
    assert sandbox_keys(venue, environ) is not None
    assert sandbox_keys(venue, {}) is None
    secret = next(name for name in environ if name.endswith("_API_SECRET"))
    assert sandbox_keys(venue, {**environ, secret: ""}) is None
    # The variables of an account made before the sandbox connectors are not read.
    legacy = {name.replace("_SANDBOX_", "_"): value for name, value in environ.items()}
    assert sandbox_keys(venue, legacy) is None


def test_the_guard_stops_a_connection_before_it_leaves(no_socket: Guard) -> None:
    """Addresses that reach nobody even without the guard (RFC 5737 and RFC 2606)."""

    async def stream() -> None:
        await asyncio.open_connection("192.0.2.1", 9)

    async def over_httpx() -> None:
        async with httpx.AsyncClient() as client:
            await client.get("https://guard.invalid/")

    with socket.socket() as raw, pytest.raises(NoSocket):
        raw.connect(("192.0.2.1", 9))
    with pytest.raises(NoSocket):
        socket.getaddrinfo("guard.invalid", 443)
    with pytest.raises(NoSocket):
        asyncio.run(stream())
    with pytest.raises(NoSocket):
        asyncio.run(over_httpx())
    assert len(no_socket.attempts) == 4
    no_socket.attempts.clear()
