"""The ``Connector`` protocol shared by every venue, plus the local constraint helper.

A connector declares its credential fields, its authentication plan, its capabilities and its
descriptors as class attributes, and implements the async operations against one
``ConnectorConfig``. Spec 33 is the normative description; this module is the single Python base
class the contract suite tests.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlparse

from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConstraintViolation,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthStep,
    Capabilities,
    Check,
    ConnectorConfig,
    Constraints,
    Environment,
    FieldSpec,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    Quote,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    import httpx

__all__ = [
    "CONTRACT_REVISION",
    "MIN_CONTRACT_REVISION",
    "Connector",
    "check_constraints",
    "normalize_base_url",
    "one_sentence",
]

#: The connector contract this core implements (Spec 34, C18). A class declares the revision it
#: was written against; ``1`` is a whole connector (one class per id), ``2`` is the half model
#: with the ``(id, Environment)`` registry key and the named environment fence.
CONTRACT_REVISION = 2

#: The oldest revision this core still accepts; raising it needs a CCR.
MIN_CONTRACT_REVISION = 1

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Wall-clock UTC for connectors built without an injected clock."""
    return datetime.now(UTC)


def no_client(connector_id: str) -> ConnectorConfigError:
    """The error of a venue connector that was built without the core's HTTP client.

    A connector opens none of its own: the core creates the client, which holds the connector to
    its hosts and, without the order right, to ``GET`` (Spec 33 section 14.11).
    """
    return ConnectorConfigError(
        f"connector '{connector_id}' was given no HTTP client. Open the account through "
        "ConnectorService, or pass http= in a test."
    )


def hostname(url: str | None) -> str | None:
    """The lower-case host of ``url``, or ``None``; the one normalization the host checks use."""
    host = urlparse(url or "").hostname
    return host.lower() if host else None


def normalize_base_url(url: str | None) -> str | None:
    """``url`` without trailing slashes; ``None`` stays ``None`` (Spec 33, C9).

    Every connector joins the base URL with a path that starts with ``/``, so a base ending in
    ``/`` produced ``//api/v3/time`` and a signature over that path failed. Only trailing
    slashes are removed: the scheme, the host's case, the port and any base path keep their
    exact text, and a scheme-only value (``https://``) keeps its separator.
    """
    if url is None:
        return None
    scheme, separator, rest = url.partition("://")
    if not separator:
        return url.rstrip("/") or url
    trimmed = rest.rstrip("/")
    return f"{scheme}://{trimmed}" if trimmed else f"{scheme}://"


def one_sentence(problems: Iterable[Mapping[str, Any]]) -> str:
    """The messages of ``problems`` with one full stop, at the end."""
    return "; ".join(str(item["message"]).rstrip(". ") for item in problems) + "."


def check_constraints(
    instrument: Instrument,
    request: OrderRequest,
    reference_price: Decimal | None = None,
) -> tuple[str, ...]:
    """Raise ``ConstraintViolation`` if the request breaks any normalized instrument rule.

    This is the only local order check a connector performs. Risk limits stay in the Rust core;
    a connector never owns one (Spec 33, D2/D10).

    ``reference_price`` values a ``MARKET`` order's ``min_notional`` check because a market
    order has no limit price. It is a ``Decimal`` or ``None``; a float is refused. Without it
    the notional check is *not applicable*: it is named in the returned tuple (for example
    ``("min_notional",)``) and is never reported as satisfied.
    """
    if reference_price is not None and not isinstance(reference_price, Decimal):
        raise TypeError(
            "reference_price must be a Decimal or None, got "
            f"{type(reference_price).__name__}; floats are rejected."
        )
    constraints = Constraints.from_instrument(instrument)
    problems = constraints.ok(request, market_price=reference_price)
    if not problems:
        return constraints.not_applicable(request, market_price=reference_price)
    listed = [item for problem in problems for item in problem.problems]
    raise ConstraintViolation(
        f"order {request.client_order_id} for {instrument.symbol} is rejected locally: "
        f"{one_sentence(listed)} "
        "Fix the request or fetch the instrument constraints again.",
        problems=listed,
    )


class Connector(ABC):
    """One normalized venue adapter for one account.

    Subclasses set the class attributes below and implement every abstract coroutine. Venue
    failures become classes from ``vector_trading.connectors.errors``; the contract suite proves
    the mapping. Instances are owned by one caller and are not thread-safe.
    """

    id: ClassVar[str]
    name: ClassVar[str]
    version: ClassVar[str]
    description: ClassVar[str]
    fields: ClassVar[tuple[FieldSpec, ...]]
    auth_steps: ClassVar[tuple[AuthStep, ...]]
    capabilities: ClassVar[Capabilities]

    #: The connector contract the class was written against (Spec 34, C18); omitted means 1.
    #: The registry refuses a class above ``CONTRACT_REVISION`` or below
    #: ``MIN_CONTRACT_REVISION`` at registration, using this integer only: core never imports
    #: the distribution to learn a version.
    contract_revision: ClassVar[int] = 1

    #: Hosts each environment talks to, lower case (Spec 33, C9/C13). The same host in both
    #: tuples means the venue runs its sandbox on the production host: a ``SANDBOX`` account is
    #: then told apart only by ``sandbox_headers``.
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {}

    #: Exact request headers that make a ``SANDBOX`` request distinct when its host is also a
    #: production host (OKX: ``{"x-simulated-trading": "1"}``). Empty for a distinct sandbox
    #: host (Spec 33, C13).
    sandbox_headers: ClassVar[Mapping[str, str]] = {}

    #: Default base URL per environment, used by ``resolve_base_url`` when the config has none.
    base_urls: ClassVar[Mapping[Environment, str]] = {}

    #: The WebSocket hosts of each environment, lower case; the package's manifest names them too.
    #: A connector that streams (``Capabilities.supports_stream``, ``connectors.stream``) is
    #: connected to these and to nothing else (Spec 33 section 14.12).
    stream_hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {}

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(config, ConnectorConfig):
            raise TypeError("config must be a ConnectorConfig.")
        if not isinstance(getattr(type(self), "capabilities", None), Capabilities):
            raise ConnectorConfigError(
                f"connector '{type(self).__name__}' declares no Capabilities. "
                "Set the capabilities class attribute on the connector."
            )
        if config.connector_id != self.id:
            raise ConnectorConfigError(
                f"config is for connector '{config.connector_id}' but this is '{self.id}'. "
                "Build the config with the connector id you are opening."
            )
        if config.environment not in self.capabilities.environments:
            served = [item.value for item in self.capabilities.environments]
            raise ConnectorEnvironmentUnavailable(
                self.id,
                config.environment.value,
                served=served,
                first_clause=(
                    f"connector '{self.id}' class {type(self).__module__}."
                    f"{type(self).__qualname__} has no {config.environment.value} half"
                ),
            )
        self.config = config
        host = hostname(self.resolve_base_url(config.environment))
        self._sandbox_markers = self._markers_for(config.environment, host)
        self._check_host(config, host)
        self._http = http
        self._clock = clock or utc_now
        self._connected = False
        self._authenticated = False
        self._pending: AuthStep | None = self.auth_steps[0] if self.auth_steps else None
        logger.debug(
            "connector %s account %s environment %s initialised",
            self.id,
            self.config.account,
            self.config.environment.value,
        )

    # ---------------------------------------------------------------- state

    @property
    def account_name(self) -> str:
        """The bare account name; the addressable unit is ``<connector>:<account>``."""
        return self.config.account

    @property
    def environment(self) -> Environment:
        """The environment this account was opened in."""
        return self.config.environment

    @property
    def connected(self) -> bool:
        """Whether ``connect()`` succeeded and ``close()`` has not run since."""
        return self._connected

    @property
    def authenticated(self) -> bool:
        """Whether the authentication step machine reached its terminal state."""
        return self._authenticated

    def resolve_base_url(self, environment: Environment) -> str | None:
        """The base URL used for ``environment``: the config's own, else the class default.

        The value is normalized by core (trailing slashes removed) so a connector joins request
        paths with one slash, never ``//`` (Spec 33, C9). A venue with several hosts overrides
        this; the constructor checks the result against ``hosts`` and, for a sandbox on a shared
        host, against ``sandbox_headers`` (C13).
        """
        return normalize_base_url(self.config.base_url or self.base_urls.get(environment))

    def request_headers(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        """The headers of one request: ``extra`` plus the active sandbox markers, last.

        Every request the connector sends — auth, instruments, account, submit, cancel, open
        orders, fills — must be built through this function so no endpoint can forget the markers
        of a sandbox that shares the production host (Spec 33, C13). Connectors pass their own
        per-request and authentication headers as ``extra``; a half may override this method when
        the venue needs more (Spec 34, section 6), but C13 still applies: an override that drops a
        declared marker fails behaviour 22, and the constructor's marker check is no substitute
        for that test.
        """
        headers = dict(extra or {})
        headers.update(self._sandbox_markers)
        return headers

    @classmethod
    def _hosts_for(cls, environment: Environment) -> frozenset[str]:
        """The declared hosts of ``environment``, lower case."""
        return frozenset(item.lower() for item in cls.hosts.get(environment, ()))

    @classmethod
    def _markers_for(cls, environment: Environment, host: str | None) -> dict[str, str]:
        """The marker headers a request to ``host`` must carry: only a SANDBOX request on a
        host that also serves ``LIVE`` (C13)."""
        if environment is not Environment.SANDBOX or host is None:
            return {}
        if host not in cls._hosts_for(Environment.LIVE):
            return {}
        return dict(cls.sandbox_headers)

    def _check_host(self, config: ConnectorConfig, host: str | None) -> None:
        """Refuse a base URL outside its environment, and any marker violation (C9, C13)."""
        environment = config.environment
        allowed = type(self)._hosts_for(environment)
        if host is not None and allowed and host not in allowed:
            raise ConnectorConfigError(
                f"account '{self.id}:{config.account}' is {environment.value} but resolves to "
                f"'{host}', which is not a {environment.value} host of connector '{self.id}'. "
                f"Use one of: {', '.join(sorted(allowed))}.",
                field="base_url",
            )
        if environment is Environment.SANDBOX:
            shared = host is not None and host in type(self)._hosts_for(Environment.LIVE)
            if not shared:
                return
            if not self.sandbox_headers:
                raise ConnectorConfigError(
                    f"connector '{self.id}' runs its sandbox on the production host '{host}' but "
                    "declares no sandbox marker headers. Declare sandbox_headers so the venue can "
                    "tell a SANDBOX request from a LIVE one (Spec 33, C13)."
                )
            sent = self.request_headers()
            missing = [
                name for name, value in self.sandbox_headers.items() if sent.get(name) != value
            ]
            if missing:
                raise ConnectorConfigError(
                    f"connector '{self.id}' does not send the sandbox marker header(s) "
                    f"{', '.join(sorted(missing))} to the shared host '{host}'. Build every "
                    "request through request_headers() (Spec 33, C13)."
                )
            return
        if not self.sandbox_headers:
            return
        present = {name.lower() for name in self.request_headers()}
        leaked = sorted(name for name in self.sandbox_headers if name.lower() in present)
        if leaked:
            raise ConnectorConfigError(
                f"a LIVE request of connector '{self.id}' carries the sandbox marker header(s) "
                f"{', '.join(leaked)}. A sandbox marker must never reach a live request "
                "(Spec 33, C13)."
            )

    def _mark_connected(self) -> None:
        """Record a successful ``connect()``; for subclasses only."""
        self._connected = True

    def _mark_disconnected(self) -> None:
        """Record a closed transport; the session is dropped and authentication restarts."""
        self._connected = False
        self._authenticated = False
        self._pending = self.auth_steps[0] if self.auth_steps else None

    def _mark_authenticated(self) -> None:
        """Record a completed authentication plan; nothing is pending any more."""
        self._authenticated = True
        self._pending = None

    def set_pending(self, step: AuthStep) -> None:
        """Record the step the caller must complete next (a challenge with its expiry)."""
        self._authenticated = False
        self._pending = step

    def reset_pending(self) -> None:
        """Forget a half-done plan, for example an expired challenge: start at the first step."""
        self._authenticated = False
        self._pending = self.auth_steps[0] if self.auth_steps else None

    def next_step(self) -> AuthStep | None:
        """The pending step, or ``None`` once authenticated."""
        return None if self._authenticated else self._pending

    def require_connected(self) -> None:
        """Raise ``VenueUnavailable`` when an operation runs before ``connect()``."""
        if not self._connected:
            raise VenueUnavailable(
                f"connector '{self.id}' is not connected. Call connect() before using the account."
            )

    def require_authenticated(self) -> None:
        """Raise ``AuthRequired`` with the next descriptor when the session is not authenticated."""
        self.require_connected()
        if self._authenticated:
            return
        raise AuthRequired(self.next_step())

    def now(self) -> datetime:
        """The injected clock value; models validate that it is aware UTC."""
        return self._clock()

    # ---------------------------------------------------------------- descriptors

    @classmethod
    def describe_class(cls) -> dict[str, Any]:
        """The connector document used by ``describe_all()`` and the API; contains no values."""
        return {
            "id": cls.id,
            "name": cls.name,
            "version": cls.version,
            "description": cls.description,
            "fields": [item.to_dict() for item in cls.fields],
            "auth_steps": [item.to_dict() for item in cls.auth_steps],
            "capabilities": cls.capabilities.to_dict(),
        }

    def describe(self) -> dict[str, Any]:
        """The instance-level connector document; identical to ``describe_class()``."""
        return type(self).describe_class()

    def to_dict(self) -> dict[str, Any]:
        """Alias of ``describe()`` for error and API serialization."""
        return self.describe()

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__} id={self.id!r} account={self.account_name!r} "
            f"environment={self.environment.value}>"
        )

    # ---------------------------------------------------------------- operations

    @abstractmethod
    async def connect(self) -> None:
        """Open the transport and any venue session; idempotent."""

    @abstractmethod
    async def close(self) -> None:
        """Close the transport; idempotent."""

    @abstractmethod
    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Advance the authentication plan; return the next step, or None when complete."""

    async def refresh(self) -> bool:
        """Renew a stored session without a human step; ``False`` when the venue cannot (C8).

        It never replays an interactive step: an OTP is not a refresh.
        """
        return False

    @abstractmethod
    async def instruments(self) -> list[Instrument]:
        """Return every tradable instrument with normalized constraints."""

    @abstractmethod
    async def constraints(self, symbol: str) -> Constraints:
        """Return the constraints of one symbol; unknown symbols are ``ConnectorConfigError``."""

    async def instrument(self, symbol: str) -> Instrument:
        """Return the instrument of one symbol; an unknown symbol is ``ConnectorConfigError``.

        The service reads ``quote`` from it to check the account's caps currency (Spec 33 D8).
        This default looks the symbol up in ``instruments()``; a venue with a per-symbol read
        overrides it. It reads only, and behaviour 30 proves it agrees with ``instruments()``.
        """
        for item in await self.instruments():
            if item.symbol == symbol:
                return item
        raise ConnectorConfigError(
            f"symbol '{symbol}' is not an instrument of connector '{self.id}'. "
            "Use a symbol from instruments().",
            field="symbol",
        )

    @abstractmethod
    async def account(self) -> AccountSnapshot:
        """Return cash, equity, buying power and positions."""

    @abstractmethod
    async def submit(self, order: OrderRequest) -> OrderAck:
        """Submit idempotently on ``client_order_id``; duplicates return the existing ack."""

    @abstractmethod
    async def cancel(self, client_order_id: str) -> None:
        """Cancel an open order; a non-open or unknown id is ``UnknownOrderState``."""

    @abstractmethod
    async def open_orders(self) -> list[OrderState]:
        """Return the orders still open at the venue, in a deterministic order."""

    @abstractmethod
    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Return the next page of fills after ``cursor``; None starts at the oldest."""

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """Return the venue's touch (Spec 35 C20), or ``None`` when it has none.

        This is not abstract: a venue with no touch leaves ``Capabilities.supports_quote``
        false and inherits this ``None``. A venue whose flag is true implements it and returns
        a ``Quote``; the contract suite's behaviour 29 proves the shape.

        ``at`` is the snapshot reading the caller is building. A venue that reads a fresh
        touch stamps it at ``at``; a cached or venue-timestamped touch keeps its own older
        ``at`` so the executor's ``max_quote_age`` can refuse it as stale. A quote after ``at``
        is refused by ``Snapshot``.
        """
        return None

    @abstractmethod
    async def doctor(self) -> list[Check]:
        """Check credentials, permissions, clock skew and IP allowlist."""
