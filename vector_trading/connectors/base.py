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
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlparse

from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorConfigError,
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
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import httpx

__all__ = ["Connector", "check_constraints"]

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Wall-clock UTC for connectors built without an injected clock."""
    return datetime.now(UTC)


def check_constraints(instrument: Instrument, request: OrderRequest) -> None:
    """Raise ``ConstraintViolation`` if the request breaks any normalized instrument rule.

    This is the only local order check a connector performs. Risk limits stay in the Rust core;
    a connector never owns one (Spec 33, D2/D10).
    """
    problems = Constraints.from_instrument(instrument).ok(request)
    if not problems:
        return
    listed = [item for problem in problems for item in problem.problems]
    summary = "; ".join(item["message"] for item in listed)
    raise ConstraintViolation(
        f"order {request.client_order_id} for {instrument.symbol} is rejected locally: {summary}. "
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

    #: Hostnames the venue uses for real money. A connector declaring ``LIVE`` lists them; a
    #: ``SANDBOX`` config that resolves to one is ``CONNECTOR_CONFIG`` (Spec 33, C9).
    production_hosts: ClassVar[tuple[str, ...]] = ()

    #: Default base URL per environment, used by ``resolve_base_url`` when the config has none.
    base_urls: ClassVar[Mapping[Environment, str]] = {}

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
            allowed = ", ".join(item.value for item in self.capabilities.environments)
            raise ConnectorConfigError(
                f"environment {config.environment.value} is not supported by connector "
                f"'{self.id}'. Choose one of {allowed}.",
                field="environment",
            )
        self.config = config
        resolved = self.resolve_base_url(config.environment)
        host = urlparse(resolved).hostname if resolved else None
        if (
            config.environment is Environment.SANDBOX
            and host is not None
            and host.lower() in {item.lower() for item in self.production_hosts}
        ):
            raise ConnectorConfigError(
                f"account '{self.id}:{config.account}' is SANDBOX but resolves to the production "
                f"host '{host}'. Use the venue test host or a LIVE account.",
                field="base_url",
            )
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

        A venue with several hosts overrides this; the constructor checks the result against
        ``production_hosts`` for a ``SANDBOX`` account.
        """
        return self.config.base_url or self.base_urls.get(environment)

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

    @abstractmethod
    async def doctor(self) -> list[Check]:
        """Check credentials, permissions, clock skew and IP allowlist."""
