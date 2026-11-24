"""Deterministic in-memory connectors that prove the connector contract in CI.

``FakeConnector`` authenticates with one credentials step. ``FakeOtpConnector`` adds an ``otp``
challenge step with a fixed code. Both keep their account, orders and fills in memory, make no
network call, and never sleep longer than ``asyncio.sleep(0)``.

The fakes do not enforce the live guard (``live_enabled``, ``max_order_value``): the guard lives
in the connector service, never in a connector (Spec 33 D8, C12).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlparse

from vector_trading.connectors.base import Connector, check_constraints
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthKind,
    AuthStep,
    Capabilities,
    Check,
    ConnectorConfig,
    Constraints,
    Environment,
    FieldKind,
    FieldSpec,
    Fill,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    TimeInForce,
)
from vector_trading.connectors.registry import register

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    import httpx

__all__ = [
    "OTP_CODE",
    "PRODUCTION_HOST",
    "SANDBOX_HOST",
    "FakeConnector",
    "FakeOtpConnector",
    "FakeTransport",
]

logger = logging.getLogger(__name__)

#: The only accepted one-time code. Deterministic on purpose: no clock race, no randomness.
OTP_CODE = "123456"

#: The host a live fake account would use; the sandbox base URL must differ from it.
PRODUCTION_HOST = "production.fake.invalid"

SANDBOX_HOST = "sandbox.fake.invalid"
SANDBOX_BASE_URL = f"https://{SANDBOX_HOST}"
PRODUCTION_BASE_URL = f"https://{PRODUCTION_HOST}"

#: Venue status words the fake speaks, and what each normalizes to. Anything else is UNKNOWN.
VENUE_STATUSES: dict[str, OrderStatus] = {
    "pending": OrderStatus.PENDING,
    "new": OrderStatus.NEW,
    "partial": OrderStatus.PARTIALLY_FILLED,
    "filled": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELED,
    "rejected": OrderStatus.REJECTED,
    "expired": OrderStatus.EXPIRED,
    "???": OrderStatus.UNKNOWN,
}

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        placeholder="sandbox key",
        help="The API key of the fake account; any non-empty value is accepted.",
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="Any non-empty value is accepted, except 'wrong' for error-path tests.",
    ),
)

_CREDENTIAL_STEP = AuthStep(
    id="credentials",
    kind=AuthKind.CREDENTIALS,
    title="API credentials",
    description="Enter the fake account API key and secret.",
    fields=_CREDENTIAL_FIELDS,
)

_AUTH_FIELDS = (
    FieldSpec(
        name="otp",
        label="One-time code",
        kind=FieldKind.OTP,
        required=True,
        pattern=r"^[0-9]{6}$",
        placeholder="123456",
        help="The code from the authenticator or message; 123456 in tests.",
    ),
)

_OTP_STEP = AuthStep(
    id="otp",
    kind=AuthKind.CHALLENGE,
    title="One-time code",
    description="Enter the six-digit code to finish signing in.",
    fields=_AUTH_FIELDS,
    hint="Use 123456 for the fake connector.",
)

_COMPLETE_STEP = AuthStep(
    id="complete",
    kind=AuthKind.COMPLETE,
    title="Connected",
    description="The fake session is authenticated; no further input is needed.",
)

_CAPABILITIES = Capabilities(
    markets=("spot",),
    order_types=(OrderType.MARKET, OrderType.LIMIT),
    tifs=(TimeInForce.DAY, TimeInForce.IOC, TimeInForce.FOK, TimeInForce.GTC),
    environments=(Environment.SANDBOX, Environment.LIVE),
    supports_cancel=True,
    supports_partial_fill=False,
    supports_stream=False,
    instrument_source="static",
    notes="Deterministic in-memory venue for tests and CI; it never makes a network call.",
)

_INSTRUMENTS = (
    Instrument(
        symbol="BTCUSDT",
        base="BTC",
        quote="USDT",
        kind="spot",
        market="spot",
        tick_size=Decimal("0.01"),
        step_size=Decimal("0.001"),
        min_qty=Decimal("0.001"),
        max_qty=Decimal("1000"),
        min_notional=Decimal("10"),
    ),
    Instrument(
        symbol="ETHUSDT",
        base="ETH",
        quote="USDT",
        kind="spot",
        market="spot",
        tick_size=Decimal("0.01"),
        step_size=Decimal("0.01"),
        min_qty=Decimal("0.01"),
        max_qty=Decimal("10000"),
        min_notional=Decimal("10"),
    ),
)

_MARK_PRICES = {"BTCUSDT": Decimal("31000"), "ETHUSDT": Decimal("2000")}

_POSITIONS = (
    Position(
        symbol="BTCUSDT",
        qty=Decimal("0.5"),
        avg_price=Decimal("30000"),
        market_price=Decimal("31000"),
        market_value=Decimal("15500"),
    ),
    Position(
        symbol="ETHUSDT",
        qty=Decimal("2"),
        avg_price=Decimal("1900"),
        market_price=Decimal("2000"),
        market_value=Decimal("4000"),
    ),
)

_CASH = Decimal("100000")
_EQUITY = _CASH + sum((position.market_value for position in _POSITIONS), Decimal("0"))
_FEE_RATE = Decimal("0.001")
_FILLS_PAGE_SIZE = 2
#: ``UNKNOWN`` stays visible in ``open_orders`` so a caller can reconcile it, never guess it.
_OPEN_STATUSES = (
    OrderStatus.PENDING,
    OrderStatus.NEW,
    OrderStatus.PARTIALLY_FILLED,
    OrderStatus.UNKNOWN,
)
_CANCELABLE = (OrderStatus.PENDING, OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED)


class FakeTransport:
    """The recording in-memory "wire" of a fake connector, as the contract suite sees it.

    It counts venue writes, records the host every request would reach, and offers the failure
    and status hooks a real venue's mock transport would offer through ``ContractTransport``.
    """

    venue_statuses: ClassVar[dict[str, OrderStatus]] = VENUE_STATUSES

    def __init__(self, owner: _FakeBase) -> None:
        self._owner = owner
        self.writes = 0
        self.hosts: list[str] = []
        self._failure: ConnectorError | None = None

    def inject(self, kind: str) -> None:
        """Make the next operation fail the venue way: ``rate_limited``, ``unavailable``,
        ``rejected`` or ``halted``."""
        errors: dict[str, ConnectorError] = {
            "rate_limited": RateLimited(retry_after=2.0),
            "unavailable": VenueUnavailable("the fake venue is unavailable. Retry later."),
            "rejected": OrderRejected(
                "the fake venue rejected the order.", venue_code="F-100", retryable=False
            ),
            "halted": AccountHalted("the fake venue halted the account.", reason="venue_halt"),
        }
        if kind not in errors:
            raise ValueError(f"unknown failure kind '{kind}'.")
        self._failure = errors[kind]

    def fail_with(self, error: ConnectorError) -> None:
        """Make the next operation raise ``error``."""
        if not isinstance(error, ConnectorError):
            raise TypeError("fail_with takes a ConnectorError.")
        self._failure = error

    def take_failure(self) -> ConnectorError | None:
        """Pop the pending injected failure."""
        error, self._failure = self._failure, None
        return error

    def expire_challenge(self) -> None:
        """Expire the pending OTP challenge."""
        self._owner._expire_challenge()

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the venue's own status word for one order; the connector must normalize it."""
        self._owner._force_status(client_order_id, raw)


class _FakeBase(Connector):
    """Shared in-memory account, order book and fill log; subclasses supply the auth plan."""

    production_hosts: ClassVar[tuple[str, ...]] = (PRODUCTION_HOST,)

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock)
        self._orders: dict[str, OrderState] = {}
        self._acks: dict[str, OrderAck] = {}
        self._content: dict[str, tuple[Any, ...]] = {}
        self._fills: list[Fill] = []
        self._sequence = 0
        self.transport = FakeTransport(self)

    def resolve_base_url(self, environment: Environment) -> str | None:
        """Sandbox and live talk to different (fake) hosts; an explicit ``base_url`` wins."""
        if self.config.base_url:
            return self.config.base_url
        return PRODUCTION_BASE_URL if environment is Environment.LIVE else SANDBOX_BASE_URL

    def _request(self, method: str, path: str) -> None:
        """Record the request this operation would send; writes are the non-GET ones."""
        base = self.resolve_base_url(self.config.environment) or ""
        self.transport.hosts.append(urlparse(base).hostname or "")
        if method != "GET":
            self.transport.writes += 1
        logger.debug("fake venue %s %s", method, path)

    # ---------------------------------------------------------------- test hooks

    def reset(self) -> None:
        """Return to the just-constructed state; the contract suite calls this before a test."""
        self._orders.clear()
        self._acks.clear()
        self._content.clear()
        self._fills.clear()
        self._sequence = 0
        self.transport = FakeTransport(self)
        self._mark_disconnected()

    def fail_next(self, error: ConnectorError) -> None:
        """Raise ``error`` from the next public operation; for error-mapping tests."""
        self.transport.fail_with(error)

    def _expire_challenge(self) -> None:
        pending = self.next_step()
        if pending is not None and pending.expires_at is not None:
            self.set_pending(replace(pending, expires_at=self.now() - timedelta(seconds=1)))

    def _force_status(self, client_order_id: str, raw: str) -> None:
        state = self._orders.get(client_order_id)
        if state is None:
            raise UnknownOrderState(
                f"order '{client_order_id}' is not known to connector '{self.id}'.",
                client_order_id=client_order_id,
            )
        status = VENUE_STATUSES.get(raw, OrderStatus.UNKNOWN)
        self._orders[client_order_id] = replace(state, status=status, updated_at=self.now())

    # ---------------------------------------------------------------- internals

    def _maybe_fail(self) -> None:
        error = self.transport.take_failure()
        if error is not None:
            raise error

    def _validate_fields(self, step: AuthStep, inputs: dict[str, str]) -> dict[str, str]:
        if not isinstance(inputs, dict):
            raise ConnectorConfigError(
                f"auth step '{step.id}' takes a dict of field values. "
                "Pass the fields shown by the step descriptor."
            )
        known = {spec.name for spec in step.fields}
        for key in sorted(inputs):
            if key not in known:
                raise ConnectorConfigError(
                    f"auth step '{step.id}' has no field '{key}'. "
                    f"Send only: {', '.join(sorted(known)) or 'nothing'}.",
                    field=key,
                )
        values: dict[str, str] = {}
        missing: list[str] = []
        for spec in step.fields:
            raw = inputs.get(spec.name)
            if raw is None or not isinstance(raw, str) or not raw:
                if spec.required:
                    missing.append(spec.name)
                continue
            if spec.kind is FieldKind.SELECT and raw not in spec.options:
                raise ConnectorConfigError(
                    f"field '{spec.name}' must be one of {', '.join(spec.options)}, got '{raw}'. "
                    "Use one of the options in the step descriptor.",
                    field=spec.name,
                )
            values[spec.name] = raw
        if missing:
            raise ConnectorConfigError(
                f"auth step '{step.id}' is missing required field(s): {', '.join(missing)}. "
                "Provide them with --field name=value.",
                field=missing[0],
            )
        return values

    def _check_credentials(self, inputs: dict[str, str]) -> None:
        values = self._validate_fields(_CREDENTIAL_STEP, inputs)
        if values.get("api_secret") == "wrong":
            raise AuthFailed(
                f"the venue rejected the API secret for account '{self.id}:{self.config.account}'. "
                "Check the secret and run the auth step again."
            )

    def _instrument(self, symbol: str) -> Instrument:
        for instrument in _INSTRUMENTS:
            if instrument.symbol == symbol:
                return instrument
        raise ConnectorConfigError(
            f"instrument '{symbol}' is not listed by connector '{self.id}'. "
            "Call instruments() for the available symbols.",
            field="symbol",
        )

    # ---------------------------------------------------------------- lifecycle

    async def connect(self) -> None:
        """Open the in-memory session; idempotent and I/O free."""
        self._maybe_fail()
        await asyncio.sleep(0)
        self._mark_connected()
        logger.debug("connector %s account %s connected", self.id, self.config.account)

    async def close(self) -> None:
        """Close the in-memory session; idempotent and I/O free."""
        self._maybe_fail()
        await asyncio.sleep(0)
        self._mark_disconnected()
        logger.debug("connector %s account %s closed", self.id, self.config.account)

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Complete the single credentials step and return None."""
        self._maybe_fail()
        self.require_connected()
        if self._authenticated:
            return None
        self._check_credentials(inputs)
        self._mark_authenticated()
        logger.debug("connector %s account %s authenticated", self.id, self.config.account)
        return None

    async def instruments(self) -> list[Instrument]:
        """Return the fixed instrument list; no authentication is needed."""
        self._maybe_fail()
        self.require_connected()
        return list(_INSTRUMENTS)

    async def constraints(self, symbol: str) -> Constraints:
        """Return the normalized constraints of one fixed instrument."""
        self._maybe_fail()
        self.require_connected()
        return Constraints.from_instrument(self._instrument(symbol))

    async def account(self) -> AccountSnapshot:
        """Return the deterministic snapshot; authentication is required."""
        self._maybe_fail()
        self.require_authenticated()
        self._request("GET", "/account")
        return AccountSnapshot(
            account_id=f"{self.id}:{self.config.account}",
            environment=self.config.environment,
            currency="USDT",
            cash=_CASH,
            equity=_EQUITY,
            buying_power=_CASH,
            positions=_POSITIONS,
            at=self.now(),
        )

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Submit idempotently; market orders fill immediately and limit orders stay open."""
        self._maybe_fail()
        self.require_authenticated()
        existing = self._content.get(order.client_order_id)
        if existing is not None:
            if existing == order.content_key():
                return replace(self._acks[order.client_order_id], duplicate=True)
            raise DuplicateOrder(
                f"client_order_id '{order.client_order_id}' was already used with different "
                "content. Use a new id for each intent.",
                client_order_id=order.client_order_id,
            )
        instrument = self._instrument(order.symbol)
        check_constraints(instrument, order)
        self._request("POST", "/orders")

        self._sequence += 1
        at = self.now()
        order_id = f"{self.id}-{self._sequence:06d}"
        if order.type is OrderType.MARKET:
            price = _MARK_PRICES[order.symbol]
            status = OrderStatus.FILLED
            filled_qty = order.qty
            avg_fill_price: Decimal | None = price
            self._fills.append(
                Fill(
                    fill_id=f"{self.id}-fill-{self._sequence:06d}",
                    client_order_id=order.client_order_id,
                    symbol=order.symbol,
                    side=order.side,
                    qty=order.qty,
                    price=price,
                    fee=order.qty * price * _FEE_RATE,
                    fee_currency=instrument.quote,
                    at=at,
                )
            )
        else:
            status = OrderStatus.NEW
            filled_qty = Decimal("0")
            avg_fill_price = None

        state = OrderState(
            client_order_id=order.client_order_id,
            venue_order_id=order_id,
            symbol=order.symbol,
            side=order.side,
            type=order.type,
            qty=order.qty,
            filled_qty=filled_qty,
            avg_fill_price=avg_fill_price,
            limit_price=order.limit_price,
            status=status,
            updated_at=at,
        )
        ack = OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=order_id,
            status=status,
            submitted_at=at,
        )
        self._content[order.client_order_id] = order.content_key()
        self._orders[order.client_order_id] = state
        self._acks[order.client_order_id] = ack
        logger.debug(
            "connector %s account %s accepted order %s as %s",
            self.id,
            self.config.account,
            order.client_order_id,
            status.value,
        )
        return ack

    async def cancel(self, client_order_id: str) -> None:
        """Cancel one open order; a terminal or unknown id is ``UnknownOrderState``."""
        self._maybe_fail()
        self.require_authenticated()
        state = self._orders.get(client_order_id)
        if state is not None and state.status in _CANCELABLE:
            self._request("DELETE", "/orders")
        if state is None:
            raise UnknownOrderState(
                f"order '{client_order_id}' is not known to connector '{self.id}'. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
        if state.status not in _CANCELABLE:
            raise UnknownOrderState(
                f"order '{client_order_id}' is {state.status.value}, not cancelable. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
        self._orders[client_order_id] = replace(
            state, status=OrderStatus.CANCELED, updated_at=self.now()
        )

    async def open_orders(self) -> list[OrderState]:
        """Return the open orders ordered by update time and client order id."""
        self._maybe_fail()
        self.require_authenticated()
        self._request("GET", "/orders")
        open_states = [state for state in self._orders.values() if state.status in _OPEN_STATUSES]
        return sorted(open_states, key=lambda state: (state.updated_at, state.client_order_id))

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills strictly after ``cursor``; the cursor is the count of fills already consumed.

        A page with fills carries the new position; a page without fills echoes ``cursor``.
        """
        self._maybe_fail()
        self.require_authenticated()
        self._request("GET", "/fills")
        start = 0
        if cursor is not None:
            try:
                start = int(cursor)
            except ValueError as exc:
                raise ConnectorConfigError(
                    "fills cursor is not one this connector issued. "
                    "Pass the cursor from the previous page.",
                    field="cursor",
                ) from exc
            if start < 0 or start > len(self._fills) or str(start) != cursor:
                raise ConnectorConfigError(
                    f"fills cursor '{cursor}' is not one connector '{self.id}' issued. "
                    "Pass the cursor from the previous page.",
                    field="cursor",
                )
        end = min(start + _FILLS_PAGE_SIZE, len(self._fills))
        if end == start:
            return FillsPage((), cursor)
        return FillsPage(tuple(self._fills[start:end]), str(end))

    async def doctor(self) -> list[Check]:
        """Return the four Spec 33 checks without touching the network."""
        self._maybe_fail()
        self.require_connected()
        authed = self._authenticated
        return [
            Check(
                name="credentials",
                ok=authed,
                detail="credentials are present and accepted"
                if authed
                else "no authenticated session",
                fix="" if authed else f"Run 'pbt connectors auth {self.id}:{self.config.account}'.",
            ),
            Check(
                name="permissions",
                ok=True,
                detail="the fake account allows order entry",
                fix="",
            ),
            Check(
                name="clock_skew",
                ok=True,
                detail="the injected clock is used for every timestamp",
                fix="",
            ),
            Check(
                name="ip_allowlist",
                ok=True,
                detail="the fake connector makes no network call, so no allowlist applies",
                fix="",
            ),
        ]


@register
class FakeConnector(_FakeBase):
    """A credential-only in-memory venue: one ``credentials`` step, then authenticated."""

    id = "fake"
    name = "Fake connector"
    version = "1.0.0"
    description = "Deterministic in-memory venue for contract tests and CI; no network."
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (_CREDENTIAL_STEP,)
    capabilities: ClassVar[Capabilities] = _CAPABILITIES
    production_hosts: ClassVar[tuple[str, ...]] = (PRODUCTION_HOST,)


@register
class FakeOtpConnector(_FakeBase):
    """An in-memory venue with ``credentials`` -> ``otp`` challenge -> ``complete``."""

    id = "fake-otp"
    name = "Fake OTP connector"
    version = "1.0.0"
    description = "Deterministic in-memory venue with a one-time-code step; no network."
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (_CREDENTIAL_STEP, _OTP_STEP, _COMPLETE_STEP)
    capabilities: ClassVar[Capabilities] = _CAPABILITIES
    production_hosts: ClassVar[tuple[str, ...]] = (PRODUCTION_HOST,)

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Ask for credentials, then the fixed OTP, then return None."""
        self._maybe_fail()
        self.require_connected()
        if self._authenticated:
            return None
        pending = self.next_step()
        if pending is None or pending.id == _CREDENTIAL_STEP.id:
            self._check_credentials(inputs)
            challenge = replace(_OTP_STEP, expires_at=self.now() + timedelta(minutes=5))
            self.set_pending(challenge)
            return challenge
        values = self._validate_fields(pending, inputs)
        if pending.expires_at is not None and self.now() > pending.expires_at:
            self.reset_pending()
            raise ChallengeExpired(
                f"the one-time code for account '{self.id}:{self.config.account}' expired. "
                "Start the authentication step again."
            )
        if values.get("otp") != OTP_CODE:
            raise AuthFailed(
                f"the one-time code for account '{self.id}:{self.config.account}' was rejected. "
                "Request a new code and try again."
            )
        self._mark_authenticated()
        logger.debug("connector %s account %s authenticated", self.id, self.config.account)
        return None
