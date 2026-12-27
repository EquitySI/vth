"""Deterministic in-memory connectors that prove the connector contract in CI.

``FakeConnector`` authenticates with one credentials step. ``FakeOtpConnector`` adds an ``otp``
challenge step with a fixed code. Both keep their account, orders and fills in memory, make no
network call, and sleep only with ``asyncio.sleep(0)``. With a store root they also keep the order
book and the authenticated flag in ``<root>/<stem>.fake.json`` (``account_files.account_stem``),
written with ``atomic_write`` under a per-account lock; credential values never go there.

``FakeNoIdEchoConnector`` is the same venue without a venue order id: it binds a submitted
``client_order_id`` to an order only when the attributes it echoes identify exactly one, and it
reports ``UNKNOWN`` otherwise (Spec 33 D9). It is the contract suite's attribution fixture and is
not registered as a discoverable connector.

Every fake accepts an ``echo_secret`` keyword: the venue then echoes one fixed marker
(``ECHO_SECRET_MARKER``, not a credential) in its rejection message and code, every venue order id,
the ack warnings and every fill id, the way a real venue echoes a bearer token (Spec 33 D7). Every
venue string goes through this module's parse boundary — ``_sanitize`` masks every known credential
and session value, then bounds the string to one line — before it reaches a model, ``details``, a
log call or an exception. The contract suite's behaviour 26 proves it.

Every fake also has the words of an event stream (Spec 33 section 14.12), on hosts under
``.invalid``: a test gives ``connectors.stream`` its own socket.

The fakes do not enforce the live guard (``live_enabled``, ``max_order_value``): the guard lives
in the connector service, never in a connector (Spec 33 D8, C12).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlparse

from vector_trading.connectors.account_files import account_file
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
    SECRET_MASK,
    AccountChanged,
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
    OrdersChanged,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    QuoteChanged,
    RulesChanged,
    StreamAnswer,
    StreamFault,
    TimeInForce,
    TradingRules,
)
from vector_trading.connectors.registry import register
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    import httpx

__all__ = [
    "ECHO_SECRET_MARKER",
    "OTP_CODE",
    "PRODUCTION_HOST",
    "SANDBOX_HOST",
    "FakeConnector",
    "FakeNoIdEchoConnector",
    "FakeOtpConnector",
    "FakeSharedHostConnector",
    "FakeTransport",
]

logger = logging.getLogger(__name__)

#: The only accepted one-time code. Deterministic on purpose: no clock race, no randomness.
OTP_CODE = "123456"

#: What every venue string echoes in ``echo_secret`` mode, standing in for a bearer token. A fixed
#: string, never a credential: the probe is deterministic and there is nothing sensitive to leak.
ECHO_SECRET_MARKER = "VENUE-ECHO-9f4c2a"  # noqa: S105 - a fixed test marker, not a credential

#: The shape a venue error code may have after masking; anything else becomes ``UNKNOWN``.
_VENUE_CODE = re.compile(r"^[A-Z][A-Z0-9_-]{0,31}$")

#: The host a live fake account would use; the sandbox base URL of the plain fakes differs.
PRODUCTION_HOST = "production.fake.invalid"

SANDBOX_HOST = "sandbox.fake.invalid"
SANDBOX_BASE_URL = f"https://{SANDBOX_HOST}"
PRODUCTION_BASE_URL = f"https://{PRODUCTION_HOST}"

#: Where the fake's event stream would be; a name under ``.invalid`` never resolves.
SANDBOX_STREAM_HOST = f"stream.{SANDBOX_HOST}"
PRODUCTION_STREAM_HOST = f"stream.{PRODUCTION_HOST}"

#: The marker the shared-host fake sends on every sandbox request (the OKX shape).
SHARED_MARKER_HEADER = "x-fake-sandbox"
SHARED_MARKER_VALUE = "1"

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
    supports_stream=True,
    supports_quote=True,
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


def _marked_value(position: Position) -> Decimal:
    """The fake's positions are always marked; equity never guesses a null mark as zero."""
    if position.market_value is None:
        raise ValueError(f"the fake position '{position.symbol}' has no market_value.")
    return position.market_value


_EQUITY = _CASH + sum((_marked_value(position) for position in _POSITIONS), Decimal("0"))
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

#: The fake order-book document version; a file with another version is refused, never guessed.
_STORE_VERSION = 1
_STORE_SUFFIX = ".fake.json"
_STORE_LOCK_TIMEOUT_SECONDS = 5.0
_STORE_LOCK_POLL_SECONDS = 0.01


class _Unset:
    """Marker type: the caller did not choose a root, so ``$VT_HOME`` decides."""


_UNSET = _Unset()


def _store_root() -> Path | None:
    """``$VT_HOME/connectors`` (matching the credential store), or ``None`` when unset.

    ``ConnectorService`` builds a connector from its ``ConnectorConfig`` alone, so the fake
    resolves the application home itself. An explicit ``root`` argument wins over this.
    """
    # Test-only connector and no service ``state_dir`` seam yet (CON-09), so this one lookup bends
    # Spec 19's "environment is read only in the CLI" rule; the explicit ``root`` argument is the
    # clean path when a caller has one.
    home = os.environ.get("VT_HOME", "").strip()
    return None if not home else Path(home).resolve() / "connectors"


def _decimal_from(value: Any) -> Decimal:
    """Parse a persisted decimal string; the store never writes a JSON float."""
    if not isinstance(value, str):
        raise ValueError("a persisted decimal must be a string")
    return Decimal(value)


def _optional_decimal_from(value: Any) -> Decimal | None:
    return None if value is None else _decimal_from(value)


def _time_from(value: Any) -> datetime:
    """Parse the persisted ``...Z`` timestamp as an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("a persisted timestamp must be a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("a persisted timestamp must carry a timezone")
    return parsed.astimezone(UTC)


def _request_from(raw: dict[str, Any]) -> OrderRequest:
    return OrderRequest(
        client_order_id=raw["client_order_id"],
        symbol=raw["symbol"],
        side=raw["side"],
        type=raw["type"],
        qty=_decimal_from(raw["qty"]),
        limit_price=_optional_decimal_from(raw["limit_price"]),
        tif=raw["tif"],
        reduce_only=bool(raw["reduce_only"]),
        note=raw.get("note", ""),
    )


def _state_from(raw: dict[str, Any]) -> OrderState:
    return OrderState(
        client_order_id=raw["client_order_id"],
        venue_order_id=raw["venue_order_id"],
        symbol=raw["symbol"],
        side=raw["side"],
        type=raw["type"],
        qty=_decimal_from(raw["qty"]),
        filled_qty=_decimal_from(raw["filled_qty"]),
        avg_fill_price=_optional_decimal_from(raw["avg_fill_price"]),
        limit_price=_optional_decimal_from(raw["limit_price"]),
        status=raw["status"],
        updated_at=_time_from(raw["updated_at"]),
        reject_reason=raw.get("reject_reason"),
    )


def _ack_from(raw: dict[str, Any]) -> OrderAck:
    return OrderAck(
        client_order_id=raw["client_order_id"],
        venue_order_id=raw["venue_order_id"],
        status=raw["status"],
        submitted_at=_time_from(raw["submitted_at"]),
        warnings=tuple(raw.get("warnings", ())),
        duplicate=bool(raw.get("duplicate", False)),
    )


def _fill_from(raw: dict[str, Any]) -> Fill:
    return Fill(
        fill_id=raw["fill_id"],
        client_order_id=raw["client_order_id"],
        symbol=raw["symbol"],
        side=raw["side"],
        qty=_decimal_from(raw["qty"]),
        price=_decimal_from(raw["price"]),
        fee=_decimal_from(raw["fee"]),
        fee_currency=raw["fee_currency"],
        at=_time_from(raw["at"]),
    )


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
        self.headers: list[dict[str, str]] = []
        self._failure: ConnectorError | None = None

    def inject(self, kind: str) -> None:
        """Make the next operation fail the venue way: ``rate_limited``, ``unavailable``,
        ``rejected`` or ``halted``."""
        errors: dict[str, ConnectorError] = {
            "rate_limited": RateLimited(retry_after=2.0),
            "unavailable": VenueUnavailable("the fake venue is unavailable. Retry later."),
            "rejected": self._owner._rejected_error(),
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

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill one of these orders at the venue and return which; the connector is not told."""
        return self._owner._fill_one(client_order_ids)


class _FakeBase(Connector):
    """Shared account, order book and fill log (memory, or a file store); subclasses add auth."""

    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.SANDBOX: (SANDBOX_HOST,),
        Environment.LIVE: (PRODUCTION_HOST,),
    }
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.SANDBOX: SANDBOX_BASE_URL,
        Environment.LIVE: PRODUCTION_BASE_URL,
    }
    stream_hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.SANDBOX: (SANDBOX_STREAM_HOST,),
        Environment.LIVE: (PRODUCTION_STREAM_HOST,),
    }
    #: Whether the venue echoes its own order id in the ack and in every order read (D9). A venue
    #: that does not is bound by the attributes it does echo, and only when that match is unique.
    echoes_venue_order_id: ClassVar[bool] = True

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
        *,
        root: Path | str | _Unset | None = _UNSET,
        echo_secret: bool = False,
    ) -> None:
        """Build the fake; ``root`` is the directory holding ``<stem>.fake.json``.

        Left unset, the root is ``$VT_HOME/connectors`` when ``VT_HOME`` is set and the account
        is in memory otherwise; ``root=None`` always keeps it in memory. ``echo_secret`` is the
        D7 fixture: the venue echoes ``ECHO_SECRET_MARKER`` in every string it supplies, and the
        parse boundary below masks it before anything is stored, logged or raised.
        """
        super().__init__(config, http, clock)
        self._echo_secret = echo_secret
        self._echo_token = ECHO_SECRET_MARKER if echo_secret else ""
        self._orders: dict[str, OrderState] = {}
        self._acks: dict[str, OrderAck] = {}
        self._content: dict[str, OrderRequest] = {}
        self._fills: list[Fill] = []
        self._sequence = 0
        self._hellos = 0
        if isinstance(root, _Unset):
            root = _store_root()
        self._store_path = (
            None
            if root is None
            else account_file(Path(root), self.id, self.config.account, _STORE_SUFFIX)
        )
        self._lock_path = (
            None
            if self._store_path is None
            else self._store_path.with_name(f"{self._store_path.name}.lock")
        )
        self.transport = FakeTransport(self)
        self._restore()

    @property
    def store_path(self) -> Path | None:
        """The JSON order book of this account, or ``None`` when the fake is in memory."""
        return self._store_path

    # ---------------------------------------------------------------- parse boundary (D7)

    def _secrets(self) -> tuple[str, ...]:
        """Every value the fake must never emit: its session echo token and the credentials.

        A one- or two-character config value is skipped: masking it would rewrite ordinary text
        without hiding a plausible secret, and every real credential and the echo marker are
        longer than that.
        """
        values = [self._echo_token, *self.config.fields.values()]
        return tuple(value for value in values if len(value) >= 4)

    def _sanitize(self, text: str, *, limit: int = 300) -> str:
        """Mask every known secret, collapse to one line and bound the length.

        This is the one gate every venue-supplied string passes before it reaches a model,
        ``details``, a log call or an exception (Spec 33 D7). Masking is substring based, so a
        token echoed inside a message, an id or a code never survives.
        """
        cleaned = text
        for secret in self._secrets():
            cleaned = cleaned.replace(secret, SECRET_MASK)
        return " ".join(cleaned.split())[:limit]

    def _venue_message(self, raw: str) -> str:
        """A venue message (or warning) through the parse boundary; logged only once sanitized."""
        cleaned = self._sanitize(raw)
        logger.debug("fake venue response: %s", cleaned)
        return cleaned

    def _venue_id(self, raw: str) -> str:
        """A venue order or fill id through the parse boundary: masked and single-line."""
        return self._sanitize(raw, limit=64)

    def _venue_code(self, raw: str) -> str:
        """A venue error code through the parse boundary and a safe shape.

        A code that still fails the shape after masking is ``UNKNOWN``: a venue code that carried
        a credential fragment must never reach ``details.venue_code`` as the raw string (D7).
        """
        cleaned = self._sanitize(raw, limit=32)
        return cleaned if _VENUE_CODE.match(cleaned) else OrderStatus.UNKNOWN.value

    def _sanitize_state(self, state: OrderState) -> OrderState:
        """Every venue-supplied string of one order, sanitized at the read boundary."""
        return replace(
            state,
            venue_order_id=(
                None if state.venue_order_id is None else self._venue_id(state.venue_order_id)
            ),
            reject_reason=(
                None if state.reject_reason is None else self._venue_message(state.reject_reason)
            ),
        )

    def _sanitize_fill(self, fill: Fill) -> Fill:
        """Every venue-supplied string of one fill, sanitized at the read boundary."""
        return replace(
            fill,
            fill_id=self._venue_id(fill.fill_id),
            fee_currency=self._venue_code(fill.fee_currency),
        )

    def _sanitize_ack(self, ack: OrderAck) -> OrderAck:
        """Every venue-supplied string of one ack, sanitized before it is stored or returned."""
        return replace(
            ack,
            venue_order_id=(
                None if ack.venue_order_id is None else self._venue_id(ack.venue_order_id)
            ),
            warnings=tuple(self._venue_message(warning) for warning in ack.warnings),
        )

    def _venue_order_id(self, order_id: str) -> str:
        """The venue's order id as it leaves the parse boundary.

        With ``echo_secret`` on, the raw id carries the marker the way a venue echoes its session
        token; sanitizing it leaves a distinct, usable id behind the mask.
        """
        raw = f"{self._echo_token}:{order_id}" if self._echo_secret else order_id
        return self._venue_id(raw)

    def _venue_fill_id(self, fill_id: str) -> str:
        """The venue's fill id as it leaves the parse boundary, with the same echo rule."""
        raw = f"{self._echo_token}:{fill_id}" if self._echo_secret else fill_id
        return self._venue_id(raw)

    def _rejected_error(self) -> OrderRejected:
        """The venue's refusal through the parse boundary: message and code both echo a string."""
        if not self._echo_secret:
            return OrderRejected(
                "the fake venue rejected the order.", venue_code="F-100", retryable=False
            )
        return OrderRejected(
            self._venue_message(
                f"the fake venue rejected the order: bearer {self._echo_token} is not permitted"
            ),
            venue_code=self._venue_code(self._echo_token),
            retryable=False,
        )

    def _request(self, method: str, path: str) -> None:
        """Record the request this operation would send; writes are the non-GET ones."""
        base = self.resolve_base_url(self.config.environment) or ""
        self.transport.hosts.append(urlparse(base).hostname or "")
        self.transport.headers.append(self.request_headers())
        if method != "GET":
            self.transport.writes += 1
        logger.debug("fake venue %s %s", method, path)

    # ---------------------------------------------------------------- store

    def _document(self) -> dict[str, Any]:
        """The order-book document; it holds no credential, session token or secret."""
        return {
            "version": _STORE_VERSION,
            "connector": self.id,
            "account": self.config.account,
            "authenticated": self._authenticated,
            "sequence": self._sequence,
            "requests": {key: request.to_dict() for key, request in sorted(self._content.items())},
            "orders": {key: state.to_dict() for key, state in sorted(self._orders.items())},
            "acks": {key: ack.to_dict() for key, ack in sorted(self._acks.items())},
            "fills": [fill.to_dict() for fill in self._fills],
        }

    def _restore(self) -> None:
        """Reload the order book and the session flag from disk; no-op without a root."""
        path = self._store_path
        if path is None or not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise VenueUnavailable(
                f"the fake venue store '{path}' cannot be read. Retry later."
            ) from exc
        except ValueError as exc:
            raise ConnectorConfigError(
                f"the fake venue store '{path}' is not JSON. Delete it to start over.",
                field="store",
            ) from exc
        try:
            if not isinstance(raw, dict) or raw.get("version") != _STORE_VERSION:
                raise ValueError("the version is not supported")
            if raw.get("connector") != self.id or raw.get("account") != self.config.account:
                raise ValueError("the file belongs to another account")
            requests = raw["requests"]
            orders = raw["orders"]
            acks = raw["acks"]
            fills = raw["fills"]
            authenticated = raw["authenticated"]
            sequence = raw["sequence"]
            if not all(isinstance(item, dict) for item in (requests, orders, acks)):
                raise ValueError("a map is not an object")
            if not isinstance(fills, list) or not isinstance(authenticated, bool):
                raise ValueError("fills or authenticated is malformed")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
                raise ValueError("sequence is malformed")
            parsed_requests = {key: _request_from(value) for key, value in requests.items()}
            parsed_orders = {
                key: self._sanitize_state(_state_from(value)) for key, value in orders.items()
            }
            parsed_acks = {key: self._sanitize_ack(_ack_from(value)) for key, value in acks.items()}
            parsed_fills = [self._sanitize_fill(_fill_from(value)) for value in fills]
            for key, request in parsed_requests.items():
                if request.client_order_id != key:
                    raise ValueError("a request key does not match its id")
            for key, state in parsed_orders.items():
                if state.client_order_id != key:
                    raise ValueError("an order key does not match its id")
            for key, ack in parsed_acks.items():
                if ack.client_order_id != key:
                    raise ValueError("an ack key does not match its id")
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ConnectorConfigError(
                f"the fake venue store '{path}' is malformed. Delete it to start over.",
                field="store",
            ) from exc
        self._content = parsed_requests
        self._orders = parsed_orders
        self._acks = parsed_acks
        self._fills = parsed_fills
        self._sequence = sequence
        self._authenticated = authenticated
        self._pending = None if authenticated else (self.auth_steps[0] if self.auth_steps else None)

    def _save(self) -> None:
        """Atomically replace the order book; no-op without a root."""
        path = self._store_path
        if path is None:
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                path.parent.chmod(0o700)
        document = json.dumps(self._document(), sort_keys=True, separators=(",", ":"))
        atomic_write(path, (document + "\n").encode("utf-8"))

    @contextlib.contextmanager
    def _store_lock(self) -> Iterator[None]:
        """Serialize one account's read-modify-write across processes; no-op without a root."""
        path = self._lock_path
        if path is None:
            yield
            return
        lock = FileLock(path)
        deadline = time.monotonic() + _STORE_LOCK_TIMEOUT_SECONDS
        while not lock.try_acquire():
            if time.monotonic() >= deadline:
                raise VenueUnavailable(
                    f"the fake venue store of '{self.id}:{self.config.account}' is busy. "
                    "Retry later."
                )
            time.sleep(_STORE_LOCK_POLL_SECONDS)
        try:
            yield
        finally:
            lock.release()

    def _mark_authenticated(self) -> None:
        """Record the session in memory and, under the store lock, on disk."""
        super()._mark_authenticated()
        if self._store_path is None:
            return
        with self._store_lock():
            self._restore()
            self._authenticated = True
            self._pending = None
            self._save()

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
        self._restore()

    def fail_next(self, error: ConnectorError) -> None:
        """Raise ``error`` from the next public operation; for error-mapping tests."""
        self.transport.fail_with(error)

    def _expire_challenge(self) -> None:
        pending = self.next_step()
        if pending is not None and pending.expires_at is not None:
            self.set_pending(replace(pending, expires_at=self.now() - timedelta(seconds=1)))

    def _force_status(self, client_order_id: str, raw: str) -> None:
        with self._store_lock():
            self._restore()
            state = self._orders.get(client_order_id)
            if state is None:
                raise UnknownOrderState(
                    f"order '{client_order_id}' is not known to connector '{self.id}'.",
                    client_order_id=client_order_id,
                )
            status = VENUE_STATUSES.get(raw, OrderStatus.UNKNOWN)
            reason = state.reject_reason
            if self._echo_secret and status is OrderStatus.UNKNOWN:
                reason = self._venue_message(
                    f"the fake venue could not read order {client_order_id} under session "
                    f"{self._echo_token}."
                )
            self._orders[client_order_id] = self._sanitize_state(
                replace(state, status=status, updated_at=self.now(), reject_reason=reason)
            )
            self._save()

    def _fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill one of these orders at the venue and return it; an id-less venue hides which.

        The venue's own book knows the rows; the connector only ever reads attributes back, so
        the probe can fill one of two indistinguishable orders without telling it which.
        """
        with self._store_lock():
            self._restore()
            self.require_authenticated()
            for client_order_id in client_order_ids:
                state = self._orders.get(client_order_id)
                if state is None or state.status not in _CANCELABLE:
                    continue
                price = state.limit_price
                if price is None:
                    price = _MARK_PRICES[state.symbol]
                self._sequence += 1
                at = self.now()
                self._fills.append(
                    Fill(
                        fill_id=self._venue_fill_id(f"{self.id}-fill-{self._sequence:06d}"),
                        client_order_id=client_order_id,
                        symbol=state.symbol,
                        side=state.side,
                        qty=state.qty,
                        price=price,
                        fee=state.qty * price * _FEE_RATE,
                        fee_currency=self._instrument(state.symbol).quote,
                        at=at,
                    )
                )
                self._orders[client_order_id] = replace(
                    state,
                    filled_qty=state.qty,
                    avg_fill_price=price,
                    status=OrderStatus.FILLED,
                    updated_at=at,
                )
                self._save()
                return client_order_id
        raise UnknownOrderState(
            f"none of {', '.join(client_order_ids)} is open at connector '{self.id}'. "
            "Reconcile with open_orders before the next call."
        )

    # ---------------------------------------------------------------- attribution (D9)

    @staticmethod
    def _attribute_key(request: OrderRequest) -> tuple[Any, ...]:
        """Every attribute the venue repeats back: the only key an id-less venue can match on."""
        return (
            request.symbol,
            request.side,
            request.type,
            request.qty,
            request.limit_price,
            request.tif,
            request.reduce_only,
        )

    def _candidates(self, client_order_id: str) -> list[str]:
        """The client ids whose submitted orders this venue cannot tell apart, sorted."""
        request = self._content.get(client_order_id)
        if request is None:
            return []
        key = self._attribute_key(request)
        return sorted(
            other
            for other, submitted in self._content.items()
            if self._attribute_key(submitted) == key
        )

    def _ambiguous(self, client_order_id: str) -> bool:
        """Whether the venue's evidence matches several orders, so it can bind none (D9)."""
        return not self.echoes_venue_order_id and len(self._candidates(client_order_id)) > 1

    def _visible_state(self, state: OrderState) -> OrderState:
        """What the connector can prove about one order; ``UNKNOWN`` when it cannot."""
        if self.echoes_venue_order_id:
            visible = state
        elif self._ambiguous(state.client_order_id):
            visible = replace(state, venue_order_id=None, status=OrderStatus.UNKNOWN)
        else:
            visible = replace(state, venue_order_id=None)
        return self._sanitize_state(visible)

    def _visible_fills(self) -> list[Fill]:
        """The fills that name exactly one submitted order; an ambiguous fill is withheld."""
        if self.echoes_venue_order_id:
            fills = list(self._fills)
        else:
            fills = [fill for fill in self._fills if not self._ambiguous(fill.client_order_id)]
        return [self._sanitize_fill(fill) for fill in fills]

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
        self._request("GET", "/session")
        self._mark_authenticated()
        logger.debug("connector %s account %s authenticated", self.id, self.config.account)
        return None

    async def instruments(self) -> list[Instrument]:
        """Return the fixed instrument list; no authentication is needed."""
        self._maybe_fail()
        self.require_connected()
        self._request("GET", "/instruments")
        return list(_INSTRUMENTS)

    async def instrument(self, symbol: str) -> Instrument:
        """Return one fixed instrument; an unknown symbol is a config error."""
        self._maybe_fail()
        self.require_connected()
        return self._instrument(symbol)

    async def constraints(self, symbol: str) -> Constraints:
        """Return the normalized constraints of one fixed instrument."""
        self._maybe_fail()
        self.require_connected()
        return Constraints.from_instrument(self._instrument(symbol))

    async def account(self) -> AccountSnapshot:
        """Return the deterministic snapshot; authentication is required."""
        self._maybe_fail()
        self._restore()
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
        with self._store_lock():
            self._restore()
            return self._submit_locked(order)

    def _submit_locked(self, order: OrderRequest) -> OrderAck:
        """Check the stored id and append the order; the caller holds the store lock."""
        self.require_authenticated()
        existing = self._content.get(order.client_order_id)
        if existing is not None:
            if existing.content_key() == order.content_key():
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
        venue_order_id = self._venue_order_id(order_id) if self.echoes_venue_order_id else None
        if order.type is OrderType.MARKET:
            price = _MARK_PRICES[order.symbol]
            status = OrderStatus.FILLED
            filled_qty = order.qty
            avg_fill_price: Decimal | None = price
            self._fills.append(
                Fill(
                    fill_id=self._venue_fill_id(f"{self.id}-fill-{self._sequence:06d}"),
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
            venue_order_id=venue_order_id,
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
        warnings = (
            (
                self._venue_message(
                    f"the venue echoed {self._echo_token} for {order.client_order_id}"
                ),
            )
            if self._echo_secret
            else ()
        )
        ack = OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=venue_order_id,
            status=status,
            submitted_at=at,
            warnings=warnings,
        )
        self._content[order.client_order_id] = order
        self._orders[order.client_order_id] = self._sanitize_state(state)
        self._acks[order.client_order_id] = self._sanitize_ack(ack)
        self._save()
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
        with self._store_lock():
            self._restore()
            self._cancel_locked(client_order_id)

    def _cancel_locked(self, client_order_id: str) -> None:
        """Cancel one stored order; the caller holds the store lock."""
        self.require_authenticated()
        state = self._orders.get(client_order_id)
        if state is not None and self._ambiguous(client_order_id):
            candidates = self._candidates(client_order_id)
            error = UnknownOrderState(
                f"client_order_id '{client_order_id}' matches {len(candidates)} submitted orders "
                "and the venue echoes no id to tell them apart. Reconcile with open_orders and "
                "fills_since; no cancel was sent.",
                client_order_id=client_order_id,
            )
            error.details["candidates"] = candidates
            raise error
        if state is not None and state.status in _CANCELABLE:
            self._request("DELETE", "/orders")
        if state is None:
            message = (
                self._venue_message(
                    f"the fake venue does not know order {client_order_id} under session "
                    f"{self._echo_token}."
                )
                if self._echo_secret
                else f"order '{client_order_id}' is not known to connector '{self.id}'."
            )
            raise UnknownOrderState(
                f"{message} Reconcile with open_orders and fills_since.",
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
        self._save()

    async def open_orders(self) -> list[OrderState]:
        """Return the open orders ordered by update time and client order id."""
        self._maybe_fail()
        self._restore()
        self.require_authenticated()
        self._request("GET", "/orders")
        visible = [self._visible_state(state) for state in self._orders.values()]
        open_states = [state for state in visible if state.status in _OPEN_STATUSES]
        return sorted(open_states, key=lambda state: (state.updated_at, state.client_order_id))

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills strictly after ``cursor``; the cursor is the count of fills already consumed.

        A page with fills carries the new position; a page without fills echoes ``cursor``.
        A fill whose attributes match several submitted orders is withheld: the connector
        cannot name the ``client_order_id`` it belongs to, so it never guesses one (D9).
        """
        self._maybe_fail()
        self._restore()
        self.require_authenticated()
        self._request("GET", "/fills")
        fills = self._visible_fills()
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
            if start < 0 or start > len(fills) or str(start) != cursor:
                raise ConnectorConfigError(
                    f"fills cursor '{cursor}' is not one connector '{self.id}' issued. "
                    "Pass the cursor from the previous page.",
                    field="cursor",
                )
        end = min(start + _FILLS_PAGE_SIZE, len(fills))
        if end == start:
            return FillsPage((), cursor)
        return FillsPage(tuple(fills[start:end]), str(end))

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """A deterministic touch around the mark: five ticks either side, 1.0 size each.

        The fake proves ``best-bid-ask`` without a venue; the core venues answer their own
        published touch (Spec 35 section 9). It is an authenticated read and never a write.
        A fresh read is stamped at the caller's snapshot reading ``at``, never at a second
        clock read that would be milliseconds later.
        """
        self._maybe_fail()
        self._restore()
        self.require_authenticated()
        instrument = self._instrument(symbol)
        self._request("GET", "/quote")
        mark = _MARK_PRICES[symbol]
        spread = instrument.tick_size * 5
        return Quote(
            symbol=self._sanitize(symbol, limit=32),
            bid=mark - spread,
            ask=mark + spread,
            bid_size=Decimal("1"),
            ask_size=Decimal("1"),
            at=at if at is not None else self.now(),
        )

    # ---------------------------------------------------------------- the stream (section 14.12)

    def stream_url(self) -> str:
        """The address of the fake's event stream."""
        return f"wss://{type(self).stream_hosts[self.environment][0]}/v1/events"

    def stream_hello(self, now: datetime) -> list[str]:
        """The sign-in of one connection; its nonce is a new one every time."""
        self._hellos += 1
        nonce = f"{int(now.timestamp() * 1000)}-{self._hellos}"
        return [json.dumps({"op": "auth", "at": now.isoformat(), "nonce": nonce})]

    def stream_subscribe(self, symbols: Sequence[str]) -> list[str]:
        """One message for the account's events, and one for the symbols, if any."""
        asked: list[dict[str, Any]] = [{"op": "subscribe", "channels": ["orders", "account"]}]
        if symbols:
            asked.append({"op": "subscribe", "channels": ["quotes"], "symbols": list(symbols)})
        return [json.dumps(item) for item in asked]

    def stream_read(self, message: str | bytes) -> StreamAnswer:
        """What one message of the fake venue means; the quantity of an order event is not read."""
        said = json.loads(message)
        kind = said["type"]
        if kind == "welcome":
            return StreamAnswer(signed_in=True)
        if kind == "refused":
            return StreamAnswer(fault=StreamFault.SIGN_IN_REFUSED)
        if kind == "error":
            return StreamAnswer(fault=StreamFault.VENUE_ERROR)
        if kind == "ping":
            return StreamAnswer(reply=(json.dumps({"op": "pong", "id": said["id"]}),))
        if kind == "order":
            return StreamAnswer(events=(OrdersChanged(),))
        if kind == "account":
            return StreamAnswer(events=(AccountChanged(),))
        if kind == "quote":
            quote = Quote(
                symbol=self._instrument(said["symbol"]).symbol,
                bid=Decimal(said["bid"]),
                ask=Decimal(said["ask"]),
                bid_size=Decimal(said["bid_size"]),
                ask_size=Decimal(said["ask_size"]),
                at=self.now(),
            )
            return StreamAnswer(events=(QuoteChanged(quote),))
        if kind == "rules":
            rules = TradingRules(
                symbol=self._instrument(said["symbol"]).symbol,
                floor=Decimal(said["floor"]),
                ceiling=Decimal(said["ceiling"]),
                halted=said["halted"],
            )
            return StreamAnswer(events=(RulesChanged(rules),))
        if kind == "subscribed":
            return StreamAnswer()
        raise ValueError("a message of another kind")

    async def doctor(self) -> list[Check]:
        """Return the four Spec 33 checks without touching the network."""
        self._maybe_fail()
        self._restore()
        self.require_connected()
        authed = self._authenticated
        return [
            Check(
                name="credentials",
                ok=authed,
                detail="credentials are present and accepted"
                if authed
                else "no authenticated session",
                fix="" if authed else f"Run 'vth connectors auth {self.id}:{self.config.account}'.",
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


@register
class FakeSharedHostConnector(FakeConnector):
    """A demo venue that runs its sandbox on the production host behind a marker header.

    This is the OKX shape of Spec 33 C13: ``SANDBOX`` and ``LIVE`` share one host, so every
    sandbox request must carry ``x-fake-sandbox: 1`` and every live request must not.
    """

    id = "fake-shared"
    name = "Fake shared-host connector"
    version = "1.0.0"
    description = "In-memory venue whose demo trading shares the production host; no network."
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.SANDBOX: (PRODUCTION_HOST,),
        Environment.LIVE: (PRODUCTION_HOST,),
    }
    sandbox_headers: ClassVar[Mapping[str, str]] = {
        SHARED_MARKER_HEADER: SHARED_MARKER_VALUE,
    }
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.SANDBOX: PRODUCTION_BASE_URL,
        Environment.LIVE: PRODUCTION_BASE_URL,
    }


class FakeNoIdEchoConnector(FakeConnector):
    """A venue that never echoes its own order id: the shape Spec 33 D9 must handle.

    It binds a ``client_order_id`` to an order only when the attributes it echoes identify
    exactly one submitted order; two indistinguishable orders stay ``UNKNOWN`` and cannot be
    cancelled or guessed. It is the contract suite's attribution fixture and is not registered:
    it exists to exercise the ambiguous path without a venue.
    """

    id = "fake-no-echo"
    name = "Fake no-echo connector"
    version = "1.0.0"
    description = "In-memory venue that echoes no order id, for the attribution contract."
    echoes_venue_order_id: ClassVar[bool] = False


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
