"""The DNSE OpenAPI flow every half inherits: signing, the OTP trading token and STOCK orders.

Auth plan (Spec 33 D4):

1. ``credentials``: ``api_key`` + ``api_secret``. The connector signs ``GET /accounts``; a refusal
   is ``AuthFailed``. Nothing is sent to the user.
2. ``otp`` (challenge): ``otp_type`` (``email_otp`` | ``smart_otp``) and ``passcode``. Submitting
   ``email_otp`` with no passcode is the explicit "send me the code" action and the only place
   ``POST /registration/send-email-otp`` is called. Submitting a passcode calls
   ``POST /registration/trading-token``.
3. ``complete``: the ``tradingToken`` is held as a session value for 8 h. When it lapses the next
   operation raises ``AuthRequired`` naming the ``otp`` step; no OTP is ever sent on its own. The
   service stores it encrypted (``export_session``) and gives it to the next process
   (``restore_session``).

DNSE's sandbox has no market data: there, and only there, a 404 of ``/market/instruments`` and of
``/price/{symbol}/secdef`` says so, and a 404 of ``/executions`` says that it lists none
(NOTES.md, "The sandbox's own behaviour"). The rule reads the connector's environment.

Every request carries ``X-API-Key``, ``X-Aux-Date``, ``X-Signature`` and ``version``; order
writes add ``trading-token``. The signature rule and every parser live in :mod:`wire`; this module
holds only the flow (Spec 34, section 6), so a half overrides a method only where the venue
differs.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.utils import format_datetime, parsedate_to_datetime
from functools import lru_cache
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import quote, urlparse

import httpx

from vector_trading.connectors.base import check_constraints, no_client
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthKind,
    AuthStep,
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
    Quote,
    TimeInForce,
)
from vector_trading.connectors.reconcile_text import RECONCILE_WITH
from vector_trading.connectors.venues import VenueBase

from . import wire
from .wire import (
    ALGORITHM,
    DATE_HEADER,
    HOSTS,
    MARKERS,
    PRODUCTION_HOST,
    SANDBOX_HOST,
    Context,
    fills_cursor,
    is_otp_not_registered,
    is_rate_limited,
    map_error,
    parse_cursor,
    retry_after,
    sign,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "API_VERSION",
    "PRODUCTION_HOST",
    "SANDBOX_HOST",
    "DnseBase",
]

logger = logging.getLogger(__name__)

API_VERSION = "2026-07-23"

#: The two credential inputs; the sandbox and live halves declare them identically.
CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        placeholder="DNSE OpenAPI key",
        help="The API key DNSE issued for this environment (sandbox and production keys differ).",
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        help="The API secret paired with the key; it signs every request and is never sent.",
    ),
)

CREDENTIALS_STEP = AuthStep(
    id="credentials",
    kind=AuthKind.CREDENTIALS,
    title="DNSE API key",
    description="Enter the DNSE OpenAPI key and secret. The connector signs GET /accounts to "
    "check them; no code is sent.",
    fields=CREDENTIAL_FIELDS,
)

OTP_STEP = AuthStep(
    id="otp",
    kind=AuthKind.CHALLENGE,
    title="Trading OTP",
    description="Choose the second factor registered on the account. For email_otp, submit "
    "with no passcode to have DNSE email a code, then submit the code. For smart_otp, enter "
    "the code from the DNSE app. The code mints an 8-hour trading token.",
    fields=(
        FieldSpec(
            name="otp_type",
            label="OTP method",
            kind=FieldKind.SELECT,
            options=("email_otp", "smart_otp"),
            default="email_otp",
            help="email_otp: a code sent to the registered email, valid for 2 minutes. "
            "smart_otp: the DNSE app code, valid for 30 seconds.",
        ),
        FieldSpec(
            name="passcode",
            label="One-time code",
            kind=FieldKind.OTP,
            required=False,
            pattern=r"^[0-9]{6}$",
            placeholder="6 digits",
            help="Leave empty with email_otp to request the email; then enter the code.",
        ),
    ),
)

COMPLETE_STEP = AuthStep(
    id="complete",
    kind=AuthKind.COMPLETE,
    title="Trading token active",
    description="The trading token is held for 8 hours; after that the otp step is asked again.",
)

#: The trading token lives 8 hours (DNSE SDK README, "Trading Token").
TOKEN_TTL = timedelta(hours=8)
#: The window of the otp step: the 2 minutes an email OTP lasts, counted anew when the email is
#: requested. A smart OTP lasts 30 seconds from the moment the DNSE app shows it, which only DNSE
#: can check (NOTES.md, "Auth steps").
CHALLENGE_TTL = timedelta(minutes=2)
#: Default ``fills_since`` page size; ``options["fills_page_size"]`` overrides it.
FILLS_PAGE_SIZE = 50
_ORDERS_PAGE_SIZE = 100
_INSTRUMENTS_PAGE_SIZE = 100
#: More orders of one day than this are not read: the answer is taken for a damaged one.
_MAX_BOOK_PAGES = 100
#: DNSE's day, whose orders its order book lists.
_VENUE_ZONE = timezone(timedelta(hours=7))
#: DNSE refuses a signature whose date is further off, so a larger difference is no measurement.
_MAX_SKEW = timedelta(minutes=5)
_ORDER_ID = re.compile(r"[0-9A-Za-z_-]{1,64}")
_SYMBOL = re.compile(r"[A-Z0-9]{1,32}")


#: The price ``/ppse`` is asked at when the sandbox has no reference price: the request needs one,
#: and ``pp0Buy``, the only field read, is an amount of VND (NOTES.md, "Buying power").
_PPSE_PRICE = Decimal("23000")
_NO_MARKET_DATA = "the sandbox has no market data"
#: The shipped profiles of the three exchanges a DNSE stock can be listed on.
_STOCK_PROFILES = ("vn_stock_hose", "vn_stock_hnx", "vn_stock_upcom")
_STOCK_SYMBOL = re.compile(r"[A-Z0-9]{3}")


class MarketGap(NamedTuple):
    """Why a symbol has no market data here, and whether its price band is known all the same."""

    reason: str
    band_known: bool


class _NotOnSandbox(ConnectorConfigError):
    """A 404 of a read the sandbox does not serve; the same error as any 404 when not handled."""


@lru_cache(maxsize=1)
def _profile_rules() -> tuple[Decimal, Decimal]:
    """Tick and lot of the shipped Vietnamese stock profiles: the coarsest of the exchanges.

    Without market data the exchange of a symbol is unknown, and a multiple of the coarsest step is
    valid on each of them. A profile of the user never counts.
    """
    from vector_trading.services.profiles import BUILTIN_DIR, parse_profile

    found = [
        parse_profile((BUILTIN_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
        for name in _STOCK_PROFILES
    ]
    tick, lot = (
        max(Decimal(str(getattr(item, name))) for item in found)
        for name in ("tick_size", "lot_size")
    )
    return Decimal(f"{tick.normalize():f}"), Decimal(f"{lot.normalize():f}")


class DnseBase(VenueBase):
    """The DNSE OpenAPI flow both halves inherit; never registered on its own."""

    contract_revision = 2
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
        self._client: httpx.AsyncClient | None = http
        self._owns_client = http is None
        self._key: str | None = None
        self._secret: str | None = None
        self._account_no: str | None = None
        self._session: wire.TradingSession | None = None
        self._otp_unregistered: str | None = None
        self._otp_used: str | None = None
        self._last_skew: timedelta | None = None
        self._loan_packages: dict[str, str] = {}
        self._acks: dict[str, OrderAck] = {}
        self._content: dict[str, tuple[Any, ...]] = {}
        self._venue_ids: dict[str, str] = {}
        self._client_ids: dict[str, str] = {}
        self._remembered: dict[str, OrderRequest] = {}
        #: Symbols whose last ``/market/instruments`` read said that the sandbox lists none.
        self._unlisted: set[str] = set()

    # ---------------------------------------------------------------- plumbing

    @property
    def _account_key(self) -> str:
        return f"{self.id}:{self.config.account}"

    def _credentials(self) -> tuple[str, str]:
        key = self._key or self.config.fields.get("api_key")
        secret = self._secret or self.config.fields.get("api_secret")
        if not key or not secret:
            self.reset_pending()
            raise AuthRequired(self.next_step())
        return key, secret

    def _http_client(self) -> httpx.AsyncClient:
        self.require_connected()
        assert self._client is not None  # noqa: S101 - connect() sets it
        return self._client

    def _secrets(self) -> list[str]:
        values = [self._key, self._secret, *self.config.fields.values()]
        return [value for value in values if value]

    def _clean(self, value: Any) -> str | None:
        """One venue-controlled string, or ``None`` when it could echo a secret.

        ``code``, ``message`` and any echoed identifier pass through here exactly once, before
        a log call, an error message or ``details``. A value holding a credential, the API key
        or the live trading token is dropped, so the raw field never leaves the parser. A value
        that is itself a fragment of a credential (the contract's marker test does exactly that)
        is dropped too: a partial secret is still a secret.
        """
        if not isinstance(value, str) or not value:
            return None
        for secret in self._secrets():
            if secret in value:
                return None
            if len(value) >= 8 and value in secret:
                return None
        if self._session is not None and self._session.holds(value):
            return None
        return value[:300]

    async def _call(
        self,
        method: str,
        path: str,
        *,
        context: Context = Context.SIGNED_READ,
        params: Mapping[str, Any] | None = None,
        body: Any = None,
        trading: bool = False,
        missing_on_sandbox: bool = False,
    ) -> Any:
        """One signed request; returns the decoded body or raises a core error.

        ``missing_on_sandbox`` marks a read the sandbox does not serve: its 404 is then
        ``_NotOnSandbox``, on a ``SANDBOX`` account only and whatever the body holds.
        """
        key, secret = self._credentials()
        now = self.now()
        date_value = format_datetime(now, usegmt=True)
        nonce = uuid.uuid4().hex
        signature = sign(secret, method, path, date_value, nonce)
        session = self._require_token() if trading else None
        version: str = self.config.options.get("api_version", API_VERSION)
        extra = {
            "X-API-Key": key,
            DATE_HEADER: date_value,
            "X-Signature": (
                f'Signature keyId="{key}",algorithm="{ALGORITHM}",'
                f'headers="(request-target) {DATE_HEADER.lower()}",'
                f'signature="{signature}",nonce="{nonce}"'
            ),
            "version": version,
        }
        if session is not None:
            extra.update(session.header())
        headers = self.request_headers(extra)
        try:
            client = self._http_client()
            request = client.build_request(
                method,
                path,
                params={k: str(v) for k, v in (params or {}).items()},
                json=body,
                headers=headers,
            )
            self.require_sandbox_host(request)
            response = await client.send(request, follow_redirects=False)
        except httpx.TimeoutException:
            raise VenueUnavailable(
                f"DNSE timed out for account '{self._account_key}'; the outcome is unknown. "
                f"Reconcile at DNSE {RECONCILE_WITH}",
                retry_after=1.0,
            ) from None
        except httpx.TransportError:
            raise VenueUnavailable(
                f"DNSE could not be reached for account '{self._account_key}'; the outcome is "
                f"unknown. Check the network, then reconcile at DNSE {RECONCILE_WITH}",
                retry_after=1.0,
            ) from None
        self._note_clock(response, now)
        payload: Any = None
        if response.content:
            try:
                payload = wire.loads(response.content)
            except ValueError:
                payload = None
        if response.is_success:
            return payload
        raw_code = payload.get("code") if isinstance(payload, dict) else None
        raw_message = payload.get("message") if isinstance(payload, dict) else None
        # The only path out of the parser: both venue strings are scrubbed here, before the
        # log line, the OTP check and map_error() can see them.
        code = self._clean(raw_code)
        message = self._clean(raw_message)
        logger.info(
            "dnse %s %s failed: HTTP %s %s",
            method,
            context.value,
            response.status_code,
            code or "-",
        )
        limited = is_rate_limited(response.status_code, code)
        if trading and response.status_code in (401, 403) and not limited:
            # The venue no longer accepts the token: ask for the otp step, never resend an OTP.
            self._session = None
            self.set_pending(self._challenge())
            raise AuthRequired(
                self.next_step(),
                message="DNSE refused the trading token. Complete the otp step again, then "
                f"reconcile at DNSE {RECONCILE_WITH}",
            )
        if context is Context.TRADING_TOKEN and is_otp_not_registered(code, message):
            self._otp_unregistered = str(body.get("otpType")) if isinstance(body, dict) else "?"
        error = map_error(
            status=response.status_code,
            code=code,
            venue_message=message,
            context=context,
            account=self._account_key,
            retry=retry_after(response.headers, now),
        )
        if (
            missing_on_sandbox
            and response.status_code == 404
            and self.config.environment is Environment.SANDBOX
            and isinstance(error, ConnectorConfigError)
        ):
            raise _NotOnSandbox(str(error), details=error.details)
        raise error

    def _note_clock(self, response: httpx.Response, sent: datetime) -> None:
        raw = response.headers.get("date")
        if not raw:
            return
        try:
            self._last_skew = parsedate_to_datetime(raw) - sent
        except (TypeError, ValueError):
            self._last_skew = None

    def _challenge(self) -> AuthStep:
        return replace(OTP_STEP, expires_at=self.now() + CHALLENGE_TTL)

    def _require_token(self) -> wire.TradingSession:
        """The live trading token, or ``AuthRequired`` with the otp step (never an OTP send)."""
        session = self._session
        if session is not None and session.live(self.now()):
            return session
        self._session = None
        pending = self.next_step()
        if pending is None or pending.kind is AuthKind.COMPLETE:
            self.set_pending(self._challenge())
            logger.info("dnse account %s: trading token expired", self.config.account)
        raise AuthRequired(
            self.next_step(),
            message="the DNSE trading token expired after 8 hours. Complete the otp step, then "
            f"reconcile at DNSE {RECONCILE_WITH}",
        )

    def _require_session(self) -> None:
        """Connected, authenticated and holding a live trading token."""
        self.require_authenticated()
        self._require_token()

    def require_order_session(self) -> None:
        """The service's check before it reserves an order id: the one ``submit`` runs first."""
        self._require_session()

    # ---------------------------------------------------------------- the stored session

    def _key_mark(self) -> str:
        """A digest of the API key: a token serves only the key it was minted for."""
        key = self._key or self.config.fields.get("api_key") or ""
        return hashlib.sha256(key.encode()).hexdigest()

    def export_session(self) -> tuple[dict[str, str], datetime] | None:
        """The trading token and its expiry for the encrypted account document, or ``None``."""
        if self._session is None or not self.authenticated:
            return None
        values = {
            "token": self._session.export(),
            "key": self._key_mark(),
            "otp_type": self._otp_used or "",
        }
        return values, self._session.expires_at

    def restore_session(self, values: Mapping[str, Any], expires_at: datetime) -> bool:
        """Take the stored trading token; ``False``, and no token held, when it cannot be used.

        A token this connector already holds stays, expired or not: its own check then asks for
        the ``otp`` step. Another one is taken only while it is live, for no longer than a token
        lives, and for the API key it was minted with. Sends nothing.
        """
        self.require_connected()
        token, key = values.get("token"), values.get("key")
        if isinstance(token, str) and token and isinstance(key, str):
            same_key = hmac.compare_digest(key.encode(), self._key_mark().encode())
            held = self._session
            if held is not None and held.export() == token and same_key and self.authenticated:
                return True
            left = expires_at - self.now()
            if same_key and timedelta(0) < left <= TOKEN_TTL:
                self._session = wire.TradingSession(token, expires_at)
                self._otp_used = str(values.get("otp_type") or "") or None
                self._otp_unregistered = None
                self._mark_authenticated()
                return True
        self.drop_session()
        return False

    def drop_session(self) -> None:
        """Forget the trading token; a sign-in that is still going on is left alone."""
        self._session = None
        if self.authenticated:
            self.reset_pending()

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        """Take the orders other processes sent: client id -> (DNSE's order id, the order).

        DNSE's order body has no client id, so its order id is the only link. A name is used only
        while DNSE's order under that id is still the one that was sent (``_is_remembered``).
        """
        for client_order_id, (venue_order_id, request) in orders.items():
            if client_order_id in self._content:
                continue
            self._remembered[client_order_id] = request
            self._venue_ids[client_order_id] = venue_order_id
            self._client_ids[venue_order_id] = client_order_id

    def _is_remembered(self, client_order_id: str, state: OrderState) -> bool:
        """Whether ``state`` is the order that was sent under ``client_order_id``."""
        sent = self._remembered.get(client_order_id)
        return sent is None or (
            (state.symbol, state.side, state.qty, state.limit_price)
            == (sent.symbol, sent.side, sent.qty, sent.limit_price)
        )

    async def _account_no_or_fetch(self) -> str:
        if self._account_no is None:
            self._account_no = self._pick_account(await self._call("GET", "/accounts"))
        return self._account_no

    def _pick_account(self, payload: Any) -> str:
        accounts = payload.get("accounts") if isinstance(payload, dict) else None
        ids = [
            str(item["id"])
            for item in accounts or []
            if isinstance(item, dict) and item.get("id") is not None
        ]
        wanted: str | None = self.config.options.get("account_no")
        if wanted:
            if wanted not in ids:
                raise ConnectorConfigError(
                    f"option 'account_no' of account '{self._account_key}' is not a sub-account "
                    "of this API key. Use one of the ids listed by GET /accounts.",
                    field="account_no",
                )
            return wanted
        if not ids:
            raise ConnectorConfigError(
                f"the DNSE API key of account '{self._account_key}' lists no sub-account. "
                "Open a sub-account at DNSE first.",
                field="account_no",
            )
        return ids[0]

    # ---------------------------------------------------------------- lifecycle

    async def connect(self) -> None:
        """Take the HTTP client the core gave; idempotent. Sends nothing to DNSE (and never an
        OTP)."""
        if self._connected:
            return
        if self._client is None:
            raise no_client(self.id)
        self._mark_connected()
        logger.debug("connector %s account %s connected", self.id, self.config.account)

    async def close(self) -> None:
        """Close the client; the trading token is dropped with the session. Idempotent."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
        self._session = None
        self._key = None
        self._secret = None
        self._mark_disconnected()
        logger.debug("connector %s account %s closed", self.id, self.config.account)

    # ---------------------------------------------------------------- auth

    def _validate(self, step: AuthStep, inputs: Mapping[str, str]) -> dict[str, str]:
        if not isinstance(inputs, dict):
            raise ConnectorConfigError(
                f"auth step '{step.id}' takes a dict of field values.", field=step.id
            )
        known = {spec.name for spec in step.fields}
        for name in sorted(inputs):
            if name not in known:
                raise ConnectorConfigError(
                    f"auth step '{step.id}' has no field '{name}'. "
                    f"Send only: {', '.join(sorted(known))}.",
                    field=name,
                )
        values: dict[str, str] = {}
        for spec in step.fields:
            raw = inputs.get(spec.name)
            if raw is not None and not isinstance(raw, str):
                raise ConnectorConfigError(
                    f"field '{spec.name}' of step '{step.id}' must be a string.", field=spec.name
                )
            if not raw:
                if spec.required:
                    raise ConnectorConfigError(
                        f"auth step '{step.id}' needs the field '{spec.name}'.", field=spec.name
                    )
                continue
            if spec.kind is FieldKind.SELECT and raw not in spec.options:
                raise ConnectorConfigError(
                    f"field '{spec.name}' must be one of {', '.join(spec.options)}.",
                    field=spec.name,
                )
            if spec.pattern is not None and re.fullmatch(spec.pattern, raw) is None:
                raise ConnectorConfigError(
                    f"field '{spec.name}' of step '{step.id}' does not match its pattern.",
                    field=spec.name,
                )
            values[spec.name] = raw
        return values

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Advance credentials -> otp -> complete; return the next step or None."""
        self.require_connected()
        pending = self.next_step()
        if pending is None or pending.kind is AuthKind.COMPLETE:
            return None
        if pending.kind is AuthKind.CREDENTIALS:
            return await self._auth_credentials(inputs)
        return await self._auth_otp(pending, inputs)

    async def _auth_credentials(self, inputs: dict[str, str]) -> AuthStep:
        values = self._validate(CREDENTIALS_STEP, inputs)
        # A new credentials step starts the OTP evidence over: a token minted for the previous
        # key must not make doctor() (or the user) skip the new OTP challenge.
        self._otp_used = None
        self._otp_unregistered = None
        self._key, self._secret = values["api_key"], values["api_secret"]
        self._account_no = None
        try:
            payload = await self._call("GET", "/accounts", context=Context.CREDENTIALS)
        except ConnectorError:
            self._key = self._secret = None
            raise
        self._account_no = self._pick_account(payload)
        self._session = None
        challenge = self._challenge()
        self.set_pending(challenge)
        logger.info("dnse account %s: credentials accepted", self.config.account)
        return challenge

    async def _auth_otp(self, pending: AuthStep, inputs: dict[str, str]) -> AuthStep | None:
        values = self._validate(OTP_STEP, inputs)
        if pending.expires_at is not None and self.now() > pending.expires_at:
            self.reset_pending()
            raise ChallengeExpired(
                f"the otp step of account '{self._account_key}' expired. Start the "
                "authentication again from the credentials step."
            )
        otp_type = values["otp_type"]
        passcode = values.get("passcode")
        if not passcode:
            if otp_type != "email_otp":
                raise ConnectorConfigError(
                    "smart_otp needs the passcode shown in the DNSE app.", field="passcode"
                )
            await self._call("POST", "/registration/send-email-otp", context=Context.SEND_OTP)
            challenge = replace(
                self._challenge(),
                hint="DNSE emailed a code to the registered address. Submit it as passcode.",
            )
            self.set_pending(challenge)
            logger.info("dnse account %s: email OTP requested", self.config.account)
            return challenge
        payload = await self._call(
            "POST",
            "/registration/trading-token",
            context=Context.TRADING_TOKEN,
            body={"otpType": otp_type, "passcode": passcode},
        )
        token = payload.get("tradingToken") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise AuthFailed(
                f"DNSE returned no trading token for account '{self._account_key}'. "
                "Submit the otp step again."
            )
        self._session = wire.TradingSession(token, self.now() + TOKEN_TTL)
        self._otp_unregistered = None
        self._otp_used = otp_type
        self._mark_authenticated()
        logger.info("dnse account %s: trading token minted for 8 h", self.config.account)
        return None

    @property
    def session_expires_at(self) -> datetime | None:
        """When the trading token lapses; ``None`` without one. Never the token itself."""
        return None if self._session is None else self._session.expires_at

    async def refresh(self) -> bool:
        """DNSE publishes no non-interactive renewal; an OTP is not a refresh (Spec 33 C8)."""
        return False

    # ---------------------------------------------------------------- reads

    async def instruments(self) -> list[Instrument]:
        """Every HOSE/HNX/UPCoM stock DNSE lists, sorted by symbol.

        On a sandbox without market data this is an error that says so, never an empty list.
        """
        self.require_connected()
        try:
            return await self._instruments({"securityGroupId": "ST"})
        except _NotOnSandbox as missing:
            tick, lot = _profile_rules()
            raise ConnectorConfigError(
                f"account '{self._account_key}' has no list of instruments: {_NO_MARKET_DATA}. A "
                f"LIMIT order still works for any stock: tick {tick} VND and lot {lot} come from "
                "the shipped Vietnamese stock profiles.",
                field="instruments",
                details=missing.details,
            ) from None

    async def _instruments(self, query: dict[str, str]) -> list[Instrument]:
        found: dict[str, Instrument] = {}
        page = 1
        while True:
            payload = await self._call(
                "GET",
                "/market/instruments",
                params={**query, "limit": _INSTRUMENTS_PAGE_SIZE, "page": page},
                missing_on_sandbox=page == 1,
            )
            rows = payload.get("data") if isinstance(payload, dict) else None
            for row in rows or []:
                item = wire.instrument(row)
                if item is not None:
                    found[item.symbol] = item
            total = payload.get("total", 0) if isinstance(payload, dict) else 0
            if not rows or page * _INSTRUMENTS_PAGE_SIZE >= int(total):
                break
            page += 1
        return [found[symbol] for symbol in sorted(found)]

    async def _instrument(self, symbol: str) -> Instrument:
        self._unlisted.discard(symbol)
        try:
            listed = await self._instruments({"symbol": symbol})
        except _NotOnSandbox:
            self._unlisted.add(symbol)
            listed = [wire.unlisted(symbol, *_profile_rules())] if _is_stock(symbol) else []
        for item in listed:
            if item.symbol == symbol:
                return item
        raise ConnectorConfigError(
            f"instrument '{symbol}' is not a HOSE, HNX or UPCoM stock listed by DNSE. "
            "Call instruments() for the available symbols.",
            field="symbol",
        )

    async def instrument(self, symbol: str) -> Instrument:
        """One stock from the signed per-symbol ``/market/instruments`` read."""
        self.require_connected()
        return await self._instrument(symbol)

    async def constraints(self, symbol: str) -> Constraints:
        """Tick, lot and quantity limits of one stock (NOTES.md "Constraints")."""
        self.require_connected()
        return Constraints.from_instrument(await self._instrument(symbol))

    # ---------------------------------------------------------------- touch

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """The latest bid/ask depth from ``GET /price/{symbol}/quotes/latest`` (Spec 35 C20).

        A signed market-data read on the round-lot (G1) board: it needs the API key but not the
        trading token, so it is allowed while the OTP step is pending, like ``instruments()``.
        The venue's ``time`` is GMT+7 and becomes ``Quote.at``; ``at`` is the fallback when the
        row carries none. ``bid``/``offer`` prices are thousands of VND and
        :func:`wire.parse_quote` scales them to VND. A missing side is ``None``; an inverted or
        non-positive touch is returned unchanged and refused by the executor.
        """
        self.require_connected()
        stamp = at if at is not None else self.now()
        payload = await self._call(
            "GET",
            f"/price/{quote(symbol, safe='')}/quotes/latest",
            params={"boardId": "G1"},
        )
        return wire.parse_quote(symbol, payload, at=stamp)

    async def _band(self, symbol: str) -> wire.Band | None:
        payload = await self._call(
            "GET",
            f"/price/{quote(symbol, safe='')}/secdef",
            params={"boardId": "G1"},
            missing_on_sandbox=True,
        )
        return wire.Band.from_secdef(symbol, payload)

    async def market_gap(self, symbol: str) -> MarketGap | None:
        """What the service must know before it values an order: a sandbox without market data.

        ``None`` on ``LIVE``, without a read, and on a sandbox that serves both reads. It reads the
        price band; what ``/market/instruments`` said is known from ``constraints(symbol)``.
        """
        if self.config.environment is not Environment.SANDBOX:
            return None
        try:
            await self._band(symbol)
        except _NotOnSandbox:
            return MarketGap(_NO_MARKET_DATA, band_known=False)
        return MarketGap(_NO_MARKET_DATA, band_known=True) if symbol in self._unlisted else None

    async def _loan_package(self, account_no: str, symbol: str) -> str:
        """``options["loan_package_id"]``, else the symbol's cash package (``initialRate`` 1)."""
        configured: str | None = self.config.options.get("loan_package_id")
        if configured:
            if not configured.isdigit():
                raise ConnectorConfigError(
                    "option 'loan_package_id' must be the numeric id DNSE lists for the symbol.",
                    field="loan_package_id",
                )
            return configured
        if symbol in self._loan_packages:
            return self._loan_packages[symbol]
        payload = await self._call(
            "GET",
            f"/accounts/{account_no}/loan-packages",
            params={"marketType": "STOCK", "symbol": symbol},
        )
        packages = payload.get("loanPackages") if isinstance(payload, dict) else None
        for item in packages or []:
            if isinstance(item, dict) and wire.dec(item.get("initialRate"), "initialRate") == 1:
                self._loan_packages[symbol] = str(item["id"])
                return self._loan_packages[symbol]
        raise ConnectorConfigError(
            f"DNSE offers no cash loan package for '{symbol}' on account '{self._account_key}'. "
            "Set the account option 'loan_package_id' to the package to use.",
            field="loan_package_id",
        )

    async def account(self) -> AccountSnapshot:
        """Cash and equity in VND, buying power from ``ppse``, STOCK positions at DNSE's mark."""
        self._require_session()
        account_no = await self._account_no_or_fetch()
        balances = await self._call("GET", f"/accounts/{account_no}/balances")
        stock = balances.get("stock") if isinstance(balances, dict) else None
        if not isinstance(stock, dict):
            raise VenueUnavailable(
                f"DNSE returned no stock balance for account '{self._account_key}'. Retry later."
            )
        listed = await self._call(
            "GET", f"/accounts/{account_no}/positions", params={"marketType": "STOCK"}
        )
        try:
            read = [wire.position(row) for row in wire.position_rows(listed)]
        except ValueError as problem:
            raise VenueUnavailable(
                f"DNSE's holdings of account '{self._account_key}' cannot be read: {problem} "
                "Nothing is shown rather than a wrong holding. Retry later."
            ) from None
        positions = tuple(item for item in read if item is not None)
        buying_power = await self._buying_power(account_no)
        cash = wire.dec(stock.get("availableCash", 0), "availableCash")
        total_cash = wire.dec(stock.get("totalCash", 0), "totalCash")
        debt = wire.dec(stock.get("totalDebt", 0), "totalDebt")
        holdings = sum(
            (item.market_value for item in positions if item.market_value is not None),
            Decimal("0"),
        )
        unpriced = [item.symbol for item in positions if item.market_value is None]
        names = self._clean(", ".join(unpriced)) if unpriced else None
        if names:
            logger.warning(
                "dnse account %s: no market mark for %s; equity excludes it",
                self.config.account,
                names,
            )
        return AccountSnapshot(
            account_id=self._account_key,
            environment=self.config.environment,
            currency="VND",
            cash=cash,
            equity=total_cash + holdings - debt,
            buying_power=buying_power,
            positions=positions,
            at=self.now(),
        )

    async def _buying_power(self, account_no: str) -> Decimal:
        symbol = self.config.options.get("buying_power_symbol", "HPG")
        price: Decimal | None
        try:
            band = await self._band(symbol)
            price = None if band is None else band.reference
        except _NotOnSandbox:
            price = _PPSE_PRICE
        if price is None:
            raise ConnectorConfigError(
                f"DNSE has no security definition for the buying-power symbol '{symbol}'. "
                "Set the account option 'buying_power_symbol' to a listed stock.",
                field="buying_power_symbol",
            )
        payload = await self._call(
            "GET",
            f"/accounts/{account_no}/ppse",
            params={
                "marketType": "STOCK",
                "symbol": symbol,
                "price": price,
                "loanPackageId": await self._loan_package(account_no, symbol),
            },
        )
        if not isinstance(payload, dict) or "pp0Buy" not in payload:
            raise VenueUnavailable(
                f"DNSE returned no buying power for account '{self._account_key}'. Retry later."
            )
        return wire.dec(payload["pp0Buy"], "pp0Buy")

    # ---------------------------------------------------------------- orders

    def _client_id(self, venue_order_id: str) -> str:
        return self._client_ids.get(venue_order_id, f"dnse-{venue_order_id}")

    def _row_client_id(self, row: dict[str, Any]) -> str:
        """The client id of one order of the book, or ``dnse-<id>`` when it is not the one sent."""
        venue_order_id = str(row.get("id"))
        name = self._client_id(venue_order_id)
        if name in self._remembered and not self._is_remembered(
            name, wire.order_state(row, name, self._clean)
        ):
            return f"dnse-{venue_order_id}"
        return name

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Translate and send one LIMIT day order; repeats of an id never reach DNSE twice."""
        self._require_session()
        existing = self._content.get(order.client_order_id)
        if existing is not None:
            if existing == order.content_key():
                return replace(self._acks[order.client_order_id], duplicate=True)
            raise DuplicateOrder(
                f"client_order_id '{order.client_order_id}' was already used with different "
                "content. Use a new id for each intent.",
                client_order_id=order.client_order_id,
            )
        if order.type is not OrderType.LIMIT or order.tif is not TimeInForce.DAY:
            raise ConstraintViolation(
                f"order {order.client_order_id}: DNSE STOCK takes LIMIT day orders only here.",
                field="type",
                problems=[{"field": "type", "message": "only LIMIT orders with tif DAY."}],
            )
        check_constraints(await self._instrument(order.symbol), order)
        assert order.limit_price is not None  # noqa: S101 - check_constraints requires it
        try:
            band = await self._band(order.symbol)
        except _NotOnSandbox:
            band = None
            logger.info(
                "dnse account %s: price band not checked: %s", self.config.account, _NO_MARKET_DATA
            )
        if band is not None and band.halted:
            raise AccountHalted(
                f"DNSE reports '{order.symbol}' halted or suspended today. Nothing was sent.",
                reason="symbol_halted",
            )
        if band is not None and not band.contains(order.limit_price):
            raise OrderRejected(
                f"limit price {order.limit_price} for '{order.symbol}' is outside today's band "
                f"{band.floor}..{band.ceiling} VND. Nothing was sent.",
                venue_code=None,
                retryable=False,
                details={
                    "field": "limit_price",
                    "floor": str(band.floor),
                    "ceiling": str(band.ceiling),
                    "reference": str(band.reference),
                },
            )
        account_no = await self._account_no_or_fetch()
        body = {
            "symbol": order.symbol,
            "side": "NB" if order.side.value == "BUY" else "NS",
            "orderType": "LO",
            "price": order.limit_price,
            "quantity": int(order.qty),
            "loanPackageId": int(await self._loan_package(account_no, order.symbol)),
        }
        payload = await self._call(
            "POST",
            f"/accounts/{account_no}/orders",
            context=Context.SUBMIT,
            params={"marketType": "STOCK", "orderCategory": "NORMAL"},
            body=_jsonable(body),
            trading=True,
        )
        if not isinstance(payload, dict) or payload.get("id") in (None, ""):
            raise UnknownOrderState(
                f"DNSE accepted order '{order.client_order_id}' without an id. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=order.client_order_id,
            )
        venue_order_id = str(payload["id"])
        status = wire.map_status(payload.get("orderStatus"))
        ack = OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=venue_order_id,
            status=status,
            submitted_at=self.now(),
        )
        self._content[order.client_order_id] = order.content_key()
        self._acks[order.client_order_id] = ack
        self._venue_ids[order.client_order_id] = venue_order_id
        self._client_ids[venue_order_id] = order.client_order_id
        logger.info(
            "dnse account %s: order %s sent as %s",
            self.config.account,
            order.client_order_id,
            status.value,
        )
        return ack

    async def _order(self, account_no: str, venue_order_id: str) -> dict[str, Any]:
        payload = await self._call(
            "GET",
            f"/accounts/{account_no}/orders/{venue_order_id}",
            params={"marketType": "STOCK", "orderCategory": "NORMAL"},
        )
        if not isinstance(payload, dict):
            raise VenueUnavailable("DNSE returned no order detail. Retry later.")
        return payload

    async def cancel(self, client_order_id: str) -> None:
        """Cancel one open order that was sent from this home; an unknown or terminal id, and an
        order at DNSE that is not the one that was sent, are UnknownOrderState."""
        self._require_session()
        venue_order_id = self._venue_ids.get(client_order_id)
        # An id that DNSE gave again to a later order names that order, not this one.
        if venue_order_id is None or self._client_ids.get(venue_order_id) != client_order_id:
            raise UnknownOrderState(
                f"order '{client_order_id}' has no DNSE order id here. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
        account_no = await self._account_no_or_fetch()
        state = wire.order_state(
            await self._order(account_no, venue_order_id), client_order_id, self._clean
        )
        if state.venue_order_id != venue_order_id or not self._is_remembered(
            client_order_id, state
        ):
            raise UnknownOrderState(
                f"DNSE's order {venue_order_id} is not the order '{client_order_id}' that was "
                "sent. Nothing was cancelled. Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
        if state.status not in (
            OrderStatus.PENDING,
            OrderStatus.NEW,
            OrderStatus.PARTIALLY_FILLED,
        ):
            raise UnknownOrderState(
                f"order '{client_order_id}' is {state.status.value} at DNSE, not cancelable. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
        await self._call(
            "DELETE",
            f"/accounts/{account_no}/orders/{venue_order_id}",
            context=Context.CANCEL,
            params={"marketType": "STOCK", "orderCategory": "NORMAL"},
            trading=True,
        )
        logger.info("dnse account %s: cancel sent for %s", self.config.account, client_order_id)

    async def _order_book(self, *, whole: bool = False) -> list[dict[str, Any]]:
        """Today's NORMAL STOCK orders. With ``whole`` a page that cannot be read, a missing one
        and a changing list are errors, so that an order which is not listed is not there."""
        account_no = await self._account_no_or_fetch()
        rows: list[dict[str, Any]] = []
        page = 0
        while True:
            payload = await self._call(
                "GET",
                f"/accounts/{account_no}/orders",
                params={
                    "marketType": "STOCK",
                    "orderCategory": "NORMAL",
                    "pageIndex": page,
                    "pageSize": _ORDERS_PAGE_SIZE,
                },
            )
            if whole:
                _require_whole(payload, page, len(rows))
            listed = payload.get("orders") if isinstance(payload, dict) else None
            rows.extend(row for row in listed or [] if isinstance(row, dict))
            pages = int(payload.get("totalPages", 1)) if isinstance(payload, dict) else 1
            page += 1
            if not listed or page >= pages:
                return rows

    async def find_order(self, order: OrderRequest, sent_at: datetime) -> OrderState | None:
        """The order in today's order book, found by its content; ``None`` when it is not there.

        DNSE keeps no client id. An order that this home knows by DNSE's id is another one, and
        so is one of another symbol, side, quantity or price, or one that is older than the send.
        One that is left is the order. Two or more are ``ORDER_UNKNOWN``, reason ``ambiguous``. The
        book lists today only: for an order of an earlier day the reason is ``day_over``.
        """
        self._require_session()
        self._require_sent_today(order, sent_at)
        asked = self.now()
        rows = await self._order_book(whole=True)
        self._require_sent_today(order, sent_at)  # the book may have come after midnight
        oldest = sent_at + self._behind(self.now() - asked)
        found: list[OrderState] = []
        seen: set[str] = set()
        for row in rows:
            state = self._readable_order(row)
            if state.venue_order_id in seen:
                raise VenueUnavailable("DNSE's order book changed while it was read. Retry later.")
            seen.add(str(state.venue_order_id))
            if state.client_order_id == order.client_order_id:
                return state
            if state.client_order_id != f"dnse-{state.venue_order_id}":
                continue
            # A market order has no price, so it never equals one that was sent (LIMIT only).
            if (state.symbol, state.side, state.qty, state.limit_price) == (
                order.symbol,
                order.side,
                order.qty,
                order.limit_price,
            ) and self._created(row) >= oldest:
                found.append(state)
        if len(found) > 1:
            raise _unsettled(
                order,
                "ambiguous",
                f"is one of {len(found)} equal orders at DNSE, and DNSE keeps no client id to tell "
                "them apart",
            )
        return replace(found[0], client_order_id=order.client_order_id) if found else None

    def _require_sent_today(self, order: OrderRequest, sent_at: datetime) -> None:
        """``day_over`` for an order of an earlier day at DNSE, whose book lists today only."""
        today = self.now().astimezone(_VENUE_ZONE).date()
        sent = sent_at.astimezone(_VENUE_ZONE).date()
        if sent < today:
            raise _unsettled(
                order, "day_over", "is a day order of an earlier day, which DNSE no longer lists"
            )
        if sent > today:
            raise ConnectorConfigError(
                f"order '{order.client_order_id}' was sent on a later day than this machine's "
                "clock shows. Sync the clock.",
                field="clock",
            )

    def _behind(self, took: timedelta) -> timedelta:
        """How far DNSE's clock is behind this one, as zero or less. It stamps the orders, so an
        order sent now looks older by that much. ``took``, the time of the read, may be in the
        measurement; it is counted as part of the difference, so that the order is never missed."""
        skew = self._last_skew or timedelta(0)
        if abs(skew) > _MAX_SKEW:
            raise ConnectorConfigError(
                "this machine's clock and DNSE's differ by more than 5 minutes. Sync the clock.",
                field="clock",
            )
        return min(timedelta(0), skew - max(timedelta(0), took))

    def _readable_order(self, row: dict[str, Any]) -> OrderState:
        """One order of the book under the name this home knows it by; an error for a damaged
        one, which could be any order."""
        raw = row.get("id")
        try:
            if type(raw) not in (int, str) or _ORDER_ID.fullmatch(str(raw)) is None:
                raise ValueError("DNSE order id is not one.")
            if _SYMBOL.fullmatch(str(row.get("symbol"))) is None:
                raise ValueError("DNSE symbol is not one.")
            state = wire.order_state(row, self._row_client_id(row), self._clean)
            if not 0 <= state.filled_qty <= state.qty:
                raise ValueError("DNSE filled quantity is not part of the order's.")
        except (ArithmeticError, LookupError, TypeError, ValueError):
            raise _unreadable_book() from None
        return state

    @staticmethod
    def _created(row: dict[str, Any]) -> datetime:
        try:
            return wire.parse_time(row.get("createdDate"))
        except (ValueError, OverflowError):
            raise _unreadable_book() from None

    async def open_orders(self) -> list[OrderState]:
        """Today's NORMAL STOCK orders still open (UNKNOWN included), oldest first."""
        self._require_session()
        states = [
            wire.order_state(row, self._row_client_id(row), self._clean)
            for row in await self._order_book()
        ]
        open_states = [state for state in states if wire.is_open(state.status)]
        return sorted(open_states, key=lambda state: (state.updated_at, state.venue_order_id or ""))

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills of today's orders strictly after ``cursor`` (``dnse1|<at>|<fill id>``).

        A sandbox that lists no executions of an order gives its one fill from the order detail,
        once the order is final (``wire.order_fill``).
        """
        self._require_session()
        after: tuple[str, str] | None = None
        if cursor is not None:
            after = parse_cursor(cursor)
        account_no = await self._account_no_or_fetch()
        fills: list[Fill] = []
        for row in await self._order_book():
            if wire.dec(row.get("fillQuantity", 0), "fillQuantity") <= 0:
                continue
            venue_order_id = str(row.get("id"))
            client_order_id = self._row_client_id(row)
            try:
                payload = await self._call(
                    "GET",
                    f"/accounts/{account_no}/executions/{venue_order_id}",
                    params={"marketType": "STOCK", "orderCategory": "NORMAL"},
                    missing_on_sandbox=True,
                )
            except _NotOnSandbox:
                fill = await self._order_fill(account_no, venue_order_id, client_order_id)
                fills.extend([] if fill is None else [fill])
                continue
            if isinstance(payload, dict):
                fills.extend(wire.parse_fills(payload, client_order_id))
        ordered = sorted(fills, key=wire.fill_key)
        if after is not None:
            ordered = [fill for fill in ordered if wire.fill_key(fill) > after]
        page = ordered[: self._fills_page_size()]
        if not page:
            return FillsPage((), cursor)
        return FillsPage(tuple(page), fills_cursor(page[-1]))

    async def _order_fill(
        self, account_no: str, venue_order_id: str, client_order_id: str
    ) -> Fill | None:
        """The fill of a finished order from its own detail; an unreadable one is an error."""
        detail = await self._order(account_no, venue_order_id)
        try:
            return wire.order_fill(detail, venue_order_id, client_order_id)
        except ValueError as problem:
            raise VenueUnavailable(
                f"the fill of DNSE order {venue_order_id} cannot be read from its detail: "
                f"{problem} No number is guessed. Check the order at DNSE."
            ) from None

    def _fills_page_size(self) -> int:
        raw = self.config.options.get("fills_page_size")
        if raw is None:
            return FILLS_PAGE_SIZE
        if not raw.isdigit() or int(raw) < 1:
            raise ConnectorConfigError(
                "option 'fills_page_size' must be a positive integer.", field="fills_page_size"
            )
        return int(raw)

    # ---------------------------------------------------------------- doctor

    async def doctor(self) -> list[Check]:
        """Key presence, signature, OTP method, token expiry, clock, host. Never sends an OTP."""
        self.require_connected()
        account = self._account_key
        fix_auth = f"Run 'vth connectors auth {account}'."
        checks: list[Check] = []
        key = self._key or self.config.fields.get("api_key")
        secret = self._secret or self.config.fields.get("api_secret")
        signature_ok: bool | None = None
        signature_detail = "not checked: the API key or secret is missing"
        if key and secret:
            try:
                payload = await self._call("GET", "/accounts", context=Context.CREDENTIALS)
            except AuthFailed:
                signature_ok, signature_detail = False, "DNSE refused the key or signature"
            except ConnectorError as error:
                signature_ok, signature_detail = False, f"GET /accounts failed: {error.code}"
            else:
                signature_ok = True
                signature_detail = "DNSE accepted the signed GET /accounts"
                try:
                    self._account_no = self._pick_account(payload)
                except ConnectorConfigError as error:
                    # The key signed the request; the account option or the account list is wrong.
                    signature_detail += f"; {error}"
        checks.append(
            Check(
                name="credentials",
                ok=bool(key and secret) and signature_ok is True,
                detail=("api_key and api_secret are present; " if key and secret else "")
                + signature_detail,
                fix="Enter the API key and secret of this environment (sandbox and production keys "
                f"differ): {fix_auth}",
            )
        )
        checks.append(
            Check(
                name="permissions",
                ok=signature_ok is True and self._account_no is not None,
                detail="a DNSE sub-account is available for STOCK orders"
                if self._account_no is not None
                else "no sub-account resolved yet",
                fix="Check that the API key is enabled for trading at DNSE, or set the option "
                "'account_no'.",
            )
        )
        unregistered = self._otp_unregistered
        verified = self._otp_used
        if unregistered is not None:
            otp_ok = False
            otp_detail = f"DNSE said otpType '{unregistered}' is not registered for this account"
            if verified is not None:
                otp_detail += f"; '{verified}' minted a token earlier"
        elif verified is not None:
            otp_ok = True
            otp_detail = f"DNSE accepted otpType '{verified}' and minted a trading token"
        else:
            otp_ok = False
            otp_detail = "not checked: no OTP method has been submitted in this session"
        checks.append(
            Check(
                name="otp_method",
                ok=otp_ok,
                detail=otp_detail,
                fix="Submit the otp step with the method registered in the DNSE app "
                f"(email_otp or smart_otp), or register it there, then "
                f"{fix_auth[0].lower()}{fix_auth[1:]}",
            )
        )
        session = self._session
        now = self.now()
        if session is None:
            token_ok, token_detail = False, "no trading token in this session"
        elif session.live(now):
            left = int((session.expires_at - now).total_seconds() // 60)
            token_ok = True
            token_detail = f"trading token valid for {left} more minutes"
        else:
            token_ok, token_detail = False, "the trading token expired (8 h lifetime)"
        checks.append(
            Check(
                name="trading_token",
                ok=token_ok,
                detail=token_detail,
                fix=f"Complete the otp step: {fix_auth}",
            )
        )
        skew = self._last_skew
        if skew is None:
            clock_ok = False
            clock_detail = "not checked: no DNSE Date header has been seen"
            clock_fix = (
                "Make one signed request (login or retry doctor) so its Date header can be "
                "compared; sync the machine clock if it differs."
            )
        else:
            clock_ok = abs(skew) < timedelta(seconds=30)
            clock_detail = f"local clock differs from DNSE by {abs(skew).total_seconds():.0f} s"
            clock_fix = "Sync the machine clock (NTP); X-Aux-Date is signed."
        checks.append(
            Check(
                name="clock_skew",
                ok=clock_ok,
                detail=clock_detail,
                fix=clock_fix,
            )
        )
        checks.append(
            Check(
                name="ip_allowlist",
                ok=True,
                detail="DNSE OpenAPI documents no IP allowlist for API keys",
                fix="",
            )
        )
        host = (
            urlparse(self.resolve_base_url(self.config.environment) or "").hostname or ""
        ).lower()
        declared = {item.lower() for item in self.hosts.get(self.config.environment, ())}
        production = host in {item.lower() for item in self.hosts.get(Environment.LIVE, ())}
        checks.append(
            Check(
                name="host",
                ok=bool(host) and (not declared or host in declared),
                detail=f"{self.config.environment.value} uses {host} "
                f"({'production' if production else 'sandbox'})",
                fix=f"Use {SANDBOX_HOST} for SANDBOX and {PRODUCTION_HOST} for LIVE.",
            )
        )
        return checks


def _unsettled(order: OrderRequest, reason: str, what: str) -> UnknownOrderState:
    error = UnknownOrderState(
        f"order '{order.client_order_id}' {what}. Check the order list at DNSE.",
        client_order_id=order.client_order_id,
    )
    error.details["reason"] = reason
    return error


def _unreadable_book() -> VenueUnavailable:
    return VenueUnavailable("DNSE's order book cannot be read. Retry later.")


def _require_whole(payload: Any, page: int, before: int) -> None:
    """Refuse a page of the order book after which an order could be missing.

    ``before`` counts the orders of the earlier pages. DNSE says how many pages and orders there
    are; without the number of pages a full page may have a next one.
    """
    listed = payload.get("orders") if isinstance(payload, dict) else None
    if not isinstance(listed, list) or not all(isinstance(row, dict) for row in listed):
        raise _unreadable_book()
    pages = payload.get("totalPages", 1 if len(listed) < _ORDERS_PAGE_SIZE else None)
    if type(pages) is not int or not 0 <= pages <= _MAX_BOOK_PAGES:
        raise _unreadable_book()
    if page + 1 < pages:
        if not listed:
            raise _unreadable_book()
    elif payload.get("totalRecords", before + len(listed)) != before + len(listed):
        raise _unreadable_book()


def _is_stock(symbol: str) -> bool:
    """Whether ``symbol`` has the shape of a Vietnamese stock: three capitals or digits."""
    return _STOCK_SYMBOL.fullmatch(symbol) is not None


def _jsonable(body: dict[str, Any]) -> dict[str, Any]:
    """JSON-ready body: an integral Decimal price is an int, a fractional one a string-free number.

    DNSE takes ``price`` as a JSON number; httpx's encoder cannot write ``Decimal``.
    """
    out: dict[str, Any] = {}
    for name, value in body.items():
        if isinstance(value, Decimal):
            if value != value.to_integral_value():
                raise ConnectorConfigError(
                    f"DNSE takes whole-VND prices; {name} {value} has a fraction.", field=name
                )
            out[name] = int(value)
        else:
            out[name] = value
    return out
