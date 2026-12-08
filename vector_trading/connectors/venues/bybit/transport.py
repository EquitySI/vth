"""The Bybit v5 HTTP layer under ``BybitBase``: connect, sign, send, decode, auth and the reads.

The query string is built once and sent as built; the JSON body is serialized once and sent as
those bytes; the signature covers exactly that text. Every request goes to a host of
``hosts[environment]`` and redirects are never followed. The key and secret live in two private
attributes, are used only to sign and never reach a log line, an error or a return value.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar, cast
from urllib.parse import urlencode

import httpx

from vector_trading.connectors.base import hostname
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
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
    Instrument,
    Quote,
)
from vector_trading.connectors.venues import VenueBase

from .codec import IP_ALLOWLIST_CODES, dt_to_ms
from .wire import (
    ERROR_TABLE,
    HOSTS,
    MARKERS,
    RECV_WINDOW,
    Context,
    Kind,
    auth_payload,
    is_duplicate_order,
    map_error,
    ms_to_dt,
    parse_balance,
    parse_instrument,
    parse_quote,
    parse_server_ms,
    ret_code,
    sign,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["FILL_PAGE", "BybitTransport", "DuplicateSent"]

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 15.0
_CLOCK_REFRESH = timedelta(minutes=30)
_INSTRUMENTS_TTL = timedelta(hours=1)
_SKEW_LIMIT_MS = 5_000
#: The largest ``execution/list`` page, and the default of the ``fills_page_size`` option.
FILL_PAGE = 100


class DuplicateSent(Exception):
    """Bybit said the ``orderLinkId`` is already in use."""


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def result_of(body: Mapping[str, Any]) -> Mapping[str, Any]:
    value = body.get("result")
    return cast("Mapping[str, Any]", value) if isinstance(value, dict) else {}


def rows_of(body: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """``result.list`` of a success body; a list item that is not an object is malformed."""
    rows = result_of(body).get("list")
    if rows is None:
        return []
    if not isinstance(rows, list) or any(not isinstance(item, dict) for item in rows):
        raise VenueUnavailable("Bybit answered with a malformed list. Retry later.")
    return cast("list[Mapping[str, Any]]", rows)


def next_cursor_of(body: Mapping[str, Any]) -> str | None:
    value = result_of(body).get("nextPageCursor")
    return value if isinstance(value, str) and value else None


class BybitTransport(VenueBase):
    """Transport, auth and the read endpoints of ``BybitBase``; never registered on its own."""

    #: C14: the complete host table and the marker data describe the venue, not a half.
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = HOSTS
    sandbox_headers: ClassVar[Mapping[str, str]] = MARKERS

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock)
        self._page_size = self._int_option("fills_page_size", FILL_PAGE, 1, FILL_PAGE)
        self._owns_http = False
        self._key: str | None = None
        self._secret: str | None = None
        self._offset_ms = 0
        self._synced_at: datetime | None = None
        self._instruments: dict[str, Instrument] = {}
        self._instruments_at: datetime | None = None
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
            request = http.build_request(
                method,
                url,
                headers=headers,
                content=payload.encode("utf-8") if body is not None else None,
            )
            self.require_sandbox_host(request)
            response = await http.send(request, follow_redirects=False)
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
                raise DuplicateSent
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
        for row in rows_of(data):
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
        row = next(
            (item for item in rows_of(data) if item.get("symbol") == instrument.symbol), None
        )
        if row is None:
            return None
        return parse_quote(row, at=stamp)

    # ------------------------------------------------------------------ account

    async def account(self) -> AccountSnapshot:
        """Cash in stablecoins, one position per held coin, equity from ``totalEquity`` (USD)."""
        self.require_authenticated()
        data = await self._wallet()
        rows = rows_of(data)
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
