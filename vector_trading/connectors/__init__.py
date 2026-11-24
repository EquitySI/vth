"""The connector contract of Spec 33: models, errors, protocol, registry and the fake venues.

A venue package imports ``Connector`` and the models, registers its class, and ships the
descriptor documents. Nothing here talks to a network; the fake connectors exist for CI and for
the clients to develop against.
"""

from vector_trading.connectors import errors as errors
from vector_trading.connectors import models as models
from vector_trading.connectors.base import Connector, check_constraints
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
    ConnectorNotFound,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector, FakeOtpConnector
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
    Side,
    TimeInForce,
)
from vector_trading.connectors.registry import (
    describe_all,
    discover,
    get,
    register,
    register_all,
)

__all__ = [
    "AccountHalted",
    "AccountSnapshot",
    "AuthFailed",
    "AuthKind",
    "AuthRequired",
    "AuthStep",
    "Capabilities",
    "ChallengeExpired",
    "Check",
    "Connector",
    "ConnectorConfig",
    "ConnectorConfigError",
    "ConnectorError",
    "ConnectorNotFound",
    "ConstraintViolation",
    "Constraints",
    "DuplicateOrder",
    "Environment",
    "FakeConnector",
    "FakeOtpConnector",
    "FieldKind",
    "FieldSpec",
    "Fill",
    "FillsPage",
    "Instrument",
    "OrderAck",
    "OrderRejected",
    "OrderRequest",
    "OrderState",
    "OrderStatus",
    "OrderType",
    "Position",
    "RateLimited",
    "Side",
    "TimeInForce",
    "UnknownOrderState",
    "VenueUnavailable",
    "check_constraints",
    "describe_all",
    "discover",
    "errors",
    "get",
    "models",
    "register",
    "register_all",
]
