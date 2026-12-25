"""The connector error table of Spec 33, rooted at ``VectorTradingError``.

Every error has a stable ``code`` for JSON and an ``exit_code`` for the CLI. Messages say what is
wrong and what to do, and never contain a credential value: venue adapters choose the text, and the
contract suite checks it with a marker string.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final

from vector_trading.errors import VectorTradingError

__all__ = [
    "ORDERS_REFUSED",
    "AccountHalted",
    "AuthFailed",
    "AuthRequired",
    "CallerGone",
    "ChallengeExpired",
    "ConnectorConfigError",
    "ConnectorEnvironmentUnavailable",
    "ConnectorError",
    "ConnectorNotFound",
    "ConstraintViolation",
    "DuplicateOrder",
    "OrderRejected",
    "RateLimited",
    "UnknownOrderState",
    "VenueUnavailable",
]


#: ``details.reason`` of an ``AccountHalted`` for a connector that may not order (Spec 33, 14.11).
ORDERS_REFUSED: Final = "orders_refused"


class ConnectorError(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """Base class of every connector error; never raised directly by a connector.

    ``details`` holds JSON-native values only (str, int, float, bool, None, list, dict).
    """

    code: ClassVar[str] = "CONNECTOR_ERROR"
    exit_code: ClassVar[int] = 1

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details: dict[str, Any] = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        """The ``error`` object of a ``--json`` document."""
        return {
            "code": self.code,
            "message": str(self),
            "exit_code": self.exit_code,
            "details": self.details,
        }


class ConnectorNotFound(ConnectorError):
    """The registry has no connector with this id; the message lists the known ids."""

    code = "CONNECTOR_NOT_FOUND"

    def __init__(self, connector_id: str, known: tuple[str, ...] | list[str] = ()) -> None:
        known_ids = tuple(sorted(set(known)))
        self.connector_id = connector_id
        shown = ", ".join(known_ids) if known_ids else "none"
        super().__init__(
            f"connector '{connector_id}' is not registered. Known connectors: {shown}. "
            "Install a connector package or set VT_CONNECTORS=module:Class.",
            details={"connector_id": connector_id, "known": list(known_ids)},
        )


def _install_for(connector_id: str, environment: str) -> str | None:
    """The distribution that ships the missing half, from the ``venues`` data table.

    The import is deferred because ``venues`` imports ``base``, which imports this module;
    nothing is imported from the distribution itself, so the hint names it when it is absent.
    """
    from vector_trading.connectors.venues import install_for

    return install_for(connector_id, environment)


def _use_instead(connector_id: str, environment: str) -> str | None:
    """The connector to use instead, or ``None`` where the generic hint stands.

    For ``SANDBOX`` there is always an answer, and it never names a ``LIVE`` account (Spec 34,
    section 5). The import is deferred because ``split`` imports ``base``, which imports this
    module.
    """
    from vector_trading.connectors.venues import KNOWN_LIVE, split

    if environment == "SANDBOX":
        sandbox = split.LEGACY_SANDBOX.get(connector_id)
        if sandbox is not None:
            return f"For a test account use '{sandbox}'."
        if connector_id in KNOWN_LIVE:
            return "This venue has no sandbox connector."
        return "Install a package that ships a SANDBOX half."
    venue = split.VENUE_OF.get(connector_id)
    if environment == "LIVE" and venue is not None:
        return f"For a live account use '{venue}'."
    return None


class ConnectorEnvironmentUnavailable(ConnectorError):
    """The id exists but no class serves this environment: the half is not installed (C16).

    ``details`` is the same wherever the error is raised by the registry, ``get``, the service
    or the ``Connector`` constructor: ``connector_id``, ``environment``, ``served`` (the sorted
    environments the id does serve) and ``install`` (the distribution that ships the missing
    half, or ``None``). ``first_clause`` lets the constructor fence say *which class* refused
    while keeping every detail identical.
    """

    code = "CONNECTOR_ENVIRONMENT_UNAVAILABLE"

    def __init__(
        self,
        connector_id: str,
        environment: str,
        *,
        served: tuple[str, ...] | list[str],
        first_clause: str | None = None,
    ) -> None:
        environment = str(environment)
        listed = sorted({str(item) for item in served})
        install = _install_for(connector_id, environment)
        shown = ", ".join(listed) if listed else "none"
        use = _use_instead(connector_id, environment)
        if use is not None:
            hint = use
        elif not listed:
            hint = f"Install a package that ships a {environment} half."
        elif install is not None:
            hint = f"Install '{install}' for {environment} or add a {listed[0]} account."
        else:
            hint = (
                f"Add a {listed[0]} account or install a package that ships a {environment} half."
            )
        lead = first_clause or f"connector '{connector_id}' has no {environment} half"
        super().__init__(
            f"{lead}. It serves {shown}. {hint}",
            details={
                "connector_id": connector_id,
                "environment": environment,
                "served": listed,
                "install": install,
            },
        )


class ConnectorConfigError(ConnectorError):
    """A bad account, environment or field, including a broken plugin entry point."""

    code = "CONNECTOR_CONFIG"

    def __init__(
        self, message: str, *, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        merged = dict(details or {})
        if field is not None:
            merged["field"] = field
        self.field = field
        super().__init__(message, details=merged)


class AuthRequired(ConnectorError):
    """An operation needs authentication; ``details.step`` is the descriptor to render next."""

    code = "CONNECTOR_AUTH_REQUIRED"

    def __init__(self, step: Any | None = None, *, message: str | None = None) -> None:
        details: dict[str, Any] = {}
        if step is not None:
            details["step"] = step.to_dict() if hasattr(step, "to_dict") else dict(step)
        super().__init__(
            message
            or "authentication is required. Complete the next auth step, then retry the operation.",
            details=details,
        )


class AuthFailed(ConnectorError):
    """The venue rejected credentials or a challenge answer; the text is secret-free."""

    code = "CONNECTOR_AUTH_FAILED"


class ChallengeExpired(ConnectorError):
    """The pending challenge is too old; the user starts the step again."""

    code = "CONNECTOR_CHALLENGE_EXPIRED"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            message or "the authentication challenge expired. Start the authentication step again."
        )


class RateLimited(ConnectorError):
    """The venue asked for a slower rate; ``details.retry_after`` is seconds."""

    code = "CONNECTOR_RATE_LIMITED"
    exit_code = 5

    def __init__(self, message: str | None = None, *, retry_after: float | None = None) -> None:
        details = {} if retry_after is None else {"retry_after": retry_after}
        super().__init__(
            message or "the venue rate limit was reached. Wait retry_after seconds and retry.",
            details=details,
        )


class OrderRejected(ConnectorError):
    """The venue refused the order; ``details.venue_code`` is the venue's own code."""

    code = "ORDER_REJECTED"

    def __init__(
        self,
        message: str,
        *,
        venue_code: str | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        merged = dict(details or {})
        if venue_code is not None:
            merged["venue_code"] = venue_code
        merged["retryable"] = retryable
        super().__init__(message, details=merged)


class DuplicateOrder(ConnectorError):
    """A ``client_order_id`` was reused with different content; choose a new id per intent."""

    code = "ORDER_DUPLICATE"

    def __init__(self, message: str, *, client_order_id: str | None = None) -> None:
        details = {} if client_order_id is None else {"client_order_id": client_order_id}
        super().__init__(message, details=details)


class ConstraintViolation(ConnectorError):
    """A request violates normalized instrument constraints before any network call.

    ``problems`` is ``[{"field": ..., "message": ...}]`` and is also ``details["problems"]``;
    both are JSON-native (lists and dicts of strings), never tuples.
    """

    code = "ORDER_CONSTRAINT"

    def __init__(
        self,
        message: str,
        *,
        field: str | None = None,
        problems: list[dict[str, str]] | None = None,
    ) -> None:
        listed = [
            {"field": str(problem["field"]), "message": str(problem["message"])}
            for problem in (problems or [])
        ]
        self.field = field
        super().__init__(message, details={"problems": listed})
        self.problems: list[dict[str, str]] = listed


class AccountHalted(ConnectorError):
    """Submit is stopped by the live guard or the account halt file."""

    code = "CONNECTOR_HALTED"

    def __init__(self, message: str, *, reason: str | None = None) -> None:
        super().__init__(message, details={} if reason is None else {"reason": reason})


class VenueUnavailable(ConnectorError):
    """A transport error, a 5xx response or a timeout; retry after ``details.retry_after``."""

    code = "VENUE_UNAVAILABLE"
    exit_code = 5

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(
            message, details={} if retry_after is None else {"retry_after": retry_after}
        )


class UnknownOrderState(ConnectorError):
    """The venue did not say; reconcile with ``open_orders`` and ``fills_since``, never guess."""

    code = "ORDER_UNKNOWN"
    exit_code = 5

    def __init__(self, message: str, *, client_order_id: str | None = None) -> None:
        super().__init__(
            message,
            details={} if client_order_id is None else {"client_order_id": client_order_id},
        )


class CallerGone(ConnectorError):
    """The caller of a submit disconnected before the order was sent; nothing was sent."""

    code = "CANCELLED"
    exit_code = 4

    def __init__(self, message: str, *, client_order_id: str) -> None:
        super().__init__(message, details={"client_order_id": client_order_id})
