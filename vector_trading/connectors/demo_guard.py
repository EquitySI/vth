"""Who may order, and demo-only mode: the core decides, whatever a connector says of itself.

``ORDER_ROWS`` names each connector that may place an order, the package that ships it and its
right. ``require_order_right`` is the one check of submit, cancel and enable (Spec 33 section
14.11), and ``account_client`` is the HTTP client every connector gets: a connector without the
right reads its own hosts with ``GET``, one with it sends to its row's or its class's hosts, and
none follows a redirect. While a connector checks an order or a cancel before it is sent
(``only_reads``), its client sends ``GET`` only, whatever its right is.

Demo-only mode: every venue call goes to a Binance or DNSE demo endpoint, or none.

With ``VT_DEMO_ONLY=1`` (``Settings.demo_only``) the connector service calls
``require_demo_endpoint`` before it builds a connector, before ``connect()``, before every
submit, right before the send and before every cancel, and gives each connector an HTTP client
whose transport (``DemoTransport``) refuses any request that is not ``https`` to the one host of
its connector. A refusal is ``AccountHalted`` with ``details.reason = "demo_only"`` and
``details.guard = "demo_endpoint"`` (``CONNECTOR_HALTED``, exit 1), raised before any socket
opens.

The allowlist is two constants: ``DEMO_ENDPOINTS`` (``https``, every request) and
``DEMO_STREAM_ENDPOINTS`` (``wss``, a WebSocket). No environment variable, account field, option
or base URL can add to them: the environment only turns the mode on. Each id is served by the class
its row's package ships, proved by its install (``install_proof``), or by nobody: core ships the
fakes only (``_CORE_CLASSES``), so any other class registered under a demo id is refused, whatever
its ``__module__`` says.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType, TracebackType
from typing import TYPE_CHECKING, Any, Final, cast
from urllib.parse import urlsplit

from vector_trading.connectors import install_proof
from vector_trading.connectors.base import normalize_base_url
from vector_trading.connectors.errors import ORDERS_REFUSED, AccountHalted
from vector_trading.connectors.models import Environment
from vector_trading.lazy import httpx

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector

__all__ = [
    "DEMO_ENDPOINTS",
    "DEMO_STREAM_ENDPOINTS",
    "ORDER_ROWS",
    "ClientRule",
    "DemoTransport",
    "HostTransport",
    "OrderProof",
    "OrderRight",
    "OrderRow",
    "Right",
    "account_client",
    "client_rule",
    "demo_client",
    "demo_refusal",
    "only_reads",
    "order_row",
    "proof_problem",
    "require_demo_class",
    "require_demo_connector",
    "require_demo_endpoint",
    "require_demo_stream_url",
    "require_demo_url",
    "require_order_right",
]


class Right(StrEnum):
    """What an account of a connector may do besides reading."""

    #: Orders go to the row's one demo host.
    DEMO = "demo"
    #: Orders go to the hosts of the class once a person ran ``vth connectors enable``.
    AFTER_ENABLE = "after enable"
    #: The fakes: the order book is in memory and no request leaves.
    IN_MEMORY = "in memory"


@dataclass(frozen=True)
class OrderRow:
    """One line of the table: the package that ships the connector (``None``: only the core), its
    right and the one environment it serves (``None``: both, a fake)."""

    package: str | None
    right: Right
    environment: Environment | None


#: A test's stand-in for ``proof_problem``: why the class does not serve the id, or ``None``.
OrderProof = Callable[[str, type], "str | None"]

_LIVE_PACKAGE: Final = "vector-trading-connectors"

#: The only connectors that may place, cancel or enable an order. Fixed in code: no setting,
#: environment variable, account field, option or plugin adds a row.
ORDER_ROWS: Final[Mapping[str, OrderRow]] = MappingProxyType(
    {
        "binance-demo": OrderRow("equitysi.binance-demo", Right.DEMO, Environment.SANDBOX),
        "binance-sandbox": OrderRow("equitysi.binance-demo", Right.DEMO, Environment.SANDBOX),
        "dnse-sandbox": OrderRow("equitysi.dnse-sandbox", Right.DEMO, Environment.SANDBOX),
        "dnse-lightspeed-api-v2-sandbox": OrderRow(
            "kimnt93.dnse-lightspeed-api-v2", Right.DEMO, Environment.SANDBOX
        ),
        "okx-sandbox": OrderRow("equitysi.okx-sandbox", Right.AFTER_ENABLE, Environment.SANDBOX),
        "bybit-sandbox": OrderRow(
            "equitysi.bybit-sandbox", Right.AFTER_ENABLE, Environment.SANDBOX
        ),
        "binance": OrderRow(_LIVE_PACKAGE, Right.AFTER_ENABLE, Environment.LIVE),
        "okx": OrderRow(_LIVE_PACKAGE, Right.AFTER_ENABLE, Environment.LIVE),
        "bybit": OrderRow(_LIVE_PACKAGE, Right.AFTER_ENABLE, Environment.LIVE),
        "dnse": OrderRow(_LIVE_PACKAGE, Right.AFTER_ENABLE, Environment.LIVE),
        "ssi": OrderRow(_LIVE_PACKAGE, Right.AFTER_ENABLE, Environment.LIVE),
        "equitysi-demo-connector": OrderRow(
            "equitysi.demo-connector", Right.AFTER_ENABLE, Environment.LIVE
        ),
        "fake": OrderRow(None, Right.IN_MEMORY, None),
        "fake-shared": OrderRow(None, Right.IN_MEMORY, None),
        "fake-otp": OrderRow(None, Right.IN_MEMORY, None),
    }
)

#: The only endpoints demo-only mode lets a request reach: connector id -> host. Fixed in code.
DEMO_ENDPOINTS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "binance-demo": "demo-api.binance.com",
        "binance-sandbox": "testnet.binance.vision",
        "dnse-lightspeed-api-v2-sandbox": "sb-openapi.dnse.com.vn",
        "dnse-sandbox": "sb-openapi.dnse.com.vn",
    }
)

#: The only WebSocket hosts demo-only mode allows: connector id -> host. Fixed in code. A host here
#: takes no ``https`` request and a host of ``DEMO_ENDPOINTS`` takes no WebSocket. No connector
#: opens a WebSocket itself: the core opens the stream of a connector that offers one
#: (``connectors/stream.py``), after ``require_demo_stream_url`` passed its URL.
DEMO_STREAM_ENDPOINTS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "dnse-lightspeed-api-v2-sandbox": "ws-sb-openapi.dnse.com.vn",
        "dnse-sandbox": "ws-sb-openapi.dnse.com.vn",
    }
)

#: The class the core ships for an id, a fake: its module and name. Compared by identity.
_CORE_CLASSES: Final[Mapping[str, tuple[str, str]]] = MappingProxyType(
    {
        "fake": ("vector_trading.connectors.fake", "FakeConnector"),
        "fake-otp": ("vector_trading.connectors.fake", "FakeOtpConnector"),
        "fake-shared": ("vector_trading.connectors.fake", "FakeSharedHostConnector"),
    }
)

_HTTPS_PORT: Final = 443
_TIMEOUT_SECONDS: Final = 30.0
_READ_TIMEOUT_SECONDS: Final = 60.0


def demo_refusal(connector_id: str, why: str) -> AccountHalted:
    """The refusal of demo-only mode: ``CONNECTOR_HALTED``, reason ``demo_only``."""
    error = AccountHalted(
        f"demo-only mode (VT_DEMO_ONLY) refuses connector '{connector_id}': {why}. Only "
        f"{_allowed_text()} are allowed. Nothing was sent.",
        reason="demo_only",
    )
    error.details["guard"] = "demo_endpoint"
    return error


def _allowed_text() -> str:
    *first, last = (
        f"{name} at https://{host}"
        + (f" (wss://{DEMO_STREAM_ENDPOINTS[name]})" if name in DEMO_STREAM_ENDPOINTS else "")
        for name, host in sorted(DEMO_ENDPOINTS.items())
    )
    return f"{', '.join(first)} and {last}"


def _url_problem(
    connector_id: str,
    url: object,
    scheme: str = "https",
    endpoints: Mapping[str, str] = DEMO_ENDPOINTS,
) -> str | None:
    """Why ``url`` is not the ``endpoints`` entry of ``connector_id``, or ``None``.

    The URL must be ``scheme`` (``https`` or ``wss``), carry no user information, use port 443
    (written or not) and name exactly the allowlisted host; only the letter case of the host may
    differ. ``httpx``, which opens the socket, and ``urllib`` must both read it that way.
    """
    allowed = endpoints.get(connector_id)
    if allowed is None:
        return "it is not on the demo allowlist"
    text = str(url) if url is not None else ""
    if not text:
        return "it has no base URL"
    try:
        parsed = url if isinstance(url, httpx.URL) else httpx.URL(text)
        split = urlsplit(text)
        split_port = split.port
    except (ValueError, TypeError, httpx.InvalidURL):
        return "its URL cannot be read"
    if parsed.scheme != scheme or split.scheme.lower() != scheme:
        return f"its URL is not {scheme} (scheme '{parsed.scheme}')"
    if parsed.userinfo or split.username is not None or split.password is not None:
        return "its URL carries user information"
    if parsed.port not in (None, _HTTPS_PORT) or split_port not in (None, _HTTPS_PORT):
        return f"its URL uses port {parsed.port if parsed.port is not None else split_port}"
    host = parsed.raw_host.decode("ascii", "replace").lower()
    if host != allowed or (split.hostname or "") != allowed:
        return f"its URL names host '{host}', not {allowed}"
    return None


def require_demo_url(connector_id: str, url: object) -> None:
    """Raise the demo refusal unless ``url`` is the demo endpoint of ``connector_id``."""
    problem = _url_problem(connector_id, url)
    if problem is not None:
        raise demo_refusal(connector_id, problem)


def require_demo_stream_url(connector_id: str, url: object) -> None:
    """Raise the demo refusal unless ``url`` is the demo WebSocket of ``connector_id``.

    The rules of ``require_demo_url`` with ``wss`` for ``https``, on ``DEMO_STREAM_ENDPOINTS``.
    Call it before the socket opens.
    """
    problem = _url_problem(connector_id, url, "wss", DEMO_STREAM_ENDPOINTS)
    if problem is not None:
        raise demo_refusal(connector_id, problem)


def _is_core_class(connector_id: str, cls: object) -> bool:
    """Whether ``cls`` is the very class the core ships for ``connector_id``."""
    named = _CORE_CLASSES.get(connector_id)
    if named is None:
        return False
    try:
        shipped = getattr(importlib.import_module(named[0]), named[1], None)
    except ImportError:
        return False
    return shipped is not None and cls is shipped


def proof_problem(connector_id: str, cls: type) -> str | None:
    """Why ``cls`` is not proved to be the class that may serve ``connector_id``, or ``None``.

    A fake is proved by identity; any other class by the install of the row's package.
    """
    row = ORDER_ROWS.get(connector_id)
    if row is None:
        return "it has no row in the order table"
    if _is_core_class(connector_id, cls):
        return None
    if row.package is None:
        return "its class is not the one core ships for it"
    return install_proof.problem(cls, row.package)


def _class_problem(connector_id: str, cls: object, proof: OrderProof) -> str | None:
    """Why ``cls`` is not the proved demo class of ``connector_id``, or ``None``."""
    if connector_id not in DEMO_ENDPOINTS:
        return "it is not on the demo allowlist"
    if not isinstance(cls, type) or getattr(cls, "id", None) != connector_id:
        return f"its class serves '{getattr(cls, 'id', None)}'"
    if _environments(cls) != (Environment.SANDBOX,):
        return "its class does not serve SANDBOX only"
    return proof(connector_id, cls)


def _environments(cls: object) -> tuple[Environment, ...]:
    capabilities = getattr(cls, "capabilities", None)
    return tuple(getattr(capabilities, "environments", ()) or ())


def require_demo_class(
    connector_id: str,
    environment: Environment,
    cls: object,
    proof: OrderProof = proof_problem,
) -> None:
    """Raise the demo refusal unless the account and its class are a demo connector's."""
    if environment is not Environment.SANDBOX:
        raise demo_refusal(connector_id, f"the account is {Environment(environment).value}")
    problem = _class_problem(connector_id, cls, proof)
    if problem is not None:
        raise demo_refusal(connector_id, problem)


def require_demo_endpoint(
    connector_id: str, environment: Environment, cls: object, base_url: str | None
) -> None:
    """Prove ``(connector_id, environment, cls, base_url)`` is a demo endpoint, or refuse.

    1. ``environment`` is ``SANDBOX`` and ``connector_id`` is in ``DEMO_ENDPOINTS``;
    2. the class declares only ``SANDBOX``;
    3. the class is the one the row's package ships, proved by its install;
    4. ``base_url`` is ``https``, has no user information, port 443 or none, and its host, lower
       case, is the allowlisted host (a trailing dot is another host).

    Any other value raises ``AccountHalted`` (reason ``demo_only``, guard ``demo_endpoint``).
    """
    require_demo_class(connector_id, environment, cls)
    require_demo_url(connector_id, base_url)


def class_base_url(cls: type[Connector], environment: Environment) -> str | None:
    """The base URL a class uses for ``environment`` when the config names none."""
    urls = getattr(cls, "base_urls", None) or {}
    return normalize_base_url(urls.get(environment))


def require_demo_connector(
    connector_id: str, connector: Connector, proof: OrderProof = proof_problem
) -> None:
    """``require_demo_endpoint`` on a built connector: its class, environment and resolved URL."""
    environment = connector.environment
    require_demo_class(connector_id, environment, type(connector), proof)
    require_demo_url(connector_id, connector.resolve_base_url(environment))


# ------------------------------------------------------------------------------- the order right


@dataclass(frozen=True)
class OrderRight:
    """The proved right of an account to order: which right, and the hosts it may send to."""

    connector_id: str
    right: Right
    hosts: tuple[str, ...]

    @property
    def needs_enable(self) -> bool:
        """Whether an order also needs ``live_enabled``, in either environment."""
        return self.right is Right.AFTER_ENABLE


def _right_refusal(text: str) -> AccountHalted:
    error = AccountHalted(text, reason=ORDERS_REFUSED)
    error.details["guard"] = "order_right"
    return error


def _reads_only(connector_id: str, environment: Environment) -> AccountHalted:
    kind = "live" if environment is Environment.LIVE else "test"
    return _right_refusal(
        f"The connector '{connector_id}' reads the {kind} account only. Nothing was sent. Use the "
        "broker's own app to place or cancel an order."
    )


def _not_proved(connector_id: str, row: OrderRow, why: str) -> AccountHalted:
    fix = (
        f" Install the official package with 'vth plugins install {row.package}'."
        if row.package is not None
        else ""
    )
    return _right_refusal(
        f"The connector '{connector_id}' reads the account only: {why}. Nothing was sent.{fix}"
    )


def order_row(connector_id: str, environment: Environment, cls: object) -> tuple[str, object]:
    """The id and the class whose row decides: those given, or a venue's sandbox connector for an
    account from before the split (``split.legacy_class``, Spec 34 section 12.4)."""
    from vector_trading.connectors.venues import split

    sandbox = split.LEGACY_SANDBOX.get(connector_id)
    if environment is Environment.SANDBOX and sandbox is not None and isinstance(cls, type):
        shipped = cls.__bases__[0]
        if (
            getattr(shipped, "id", None) == sandbox
            and split.legacy_class(cast("type[Connector]", shipped), connector_id) is cls
        ):
            return sandbox, shipped
    return connector_id, cls


def _class_hosts(cls: object, environment: Environment) -> tuple[str, ...]:
    hosts = getattr(cls, "hosts", None) or {}
    return tuple(sorted({str(host).lower() for host in hosts.get(environment, ())}))


def _host_problem(url: object, hosts: tuple[str, ...]) -> str | None:
    """``_url_problem`` against several hosts: why ``url`` is not https to one of them."""
    problems = [_url_problem("", url, "https", {"": host}) for host in hosts]
    if not problems:
        return "its class declares no host"
    return None if None in problems else problems[0]


def _proved_row(
    connector_id: str, environment: Environment, cls: object, proof: OrderProof
) -> OrderRow:
    """The row of an id whose class may use it, or the refusal."""
    row = ORDER_ROWS.get(connector_id)
    capabilities = getattr(cls, "capabilities", None)
    if row is None or getattr(capabilities, "supports_orders", True) is not True:
        raise _reads_only(connector_id, environment)
    if not isinstance(cls, type) or getattr(cls, "id", None) != connector_id:
        raise _not_proved(connector_id, row, "its class serves another connector")
    why = proof(connector_id, cls)
    if why is not None:
        raise _not_proved(connector_id, row, why)
    return row


def require_order_right(
    connector_id: str,
    environment: Environment,
    cls: object,
    base_url: str | None,
    *,
    proof: OrderProof = proof_problem,
) -> OrderRight:
    """The right of an account to submit, cancel or be enabled, or ``AccountHalted``.

    1. The id has a row in ``ORDER_ROWS`` and the class does not set ``supports_orders`` false.
    2. The class is the core's own for a fake, or the one of the row's package, proved by its
       install (``proof``; a test may pass its own, nothing else does).
    3. "demo": ``require_demo_endpoint`` holds too, in demo-only mode and outside it, and raises
       its own refusal. "after enable": the class serves the row's one environment, and
       ``base_url`` is ``https``, port 443, on a host the class declares for it.

    The refusal is ``CONNECTOR_HALTED``, reason ``orders_refused``, guard ``order_right``. The
    check reads this machine only. An account from before the split has the right of its venue's
    sandbox connector.
    """
    row_id, row_class = order_row(connector_id, environment, cls)
    row = _proved_row(row_id, environment, row_class, proof)
    if row.right is Right.IN_MEMORY:
        return OrderRight(connector_id, row.right, ())
    if row.right is Right.DEMO:
        require_demo_class(row_id, environment, row_class, proof)
        require_demo_url(row_id, base_url)
        return OrderRight(connector_id, row.right, (DEMO_ENDPOINTS[row_id],))
    if environment is not row.environment or _environments(row_class) != (row.environment,):
        assert row.environment is not None  # noqa: S101 - only a fake's row serves both
        why = f"the account is {environment.value} and it orders on {row.environment.value}"
        raise _not_proved(connector_id, row, why)
    hosts = _class_hosts(row_class, environment)
    problem = _host_problem(base_url, hosts)
    if problem is not None:
        raise _not_proved(connector_id, row, problem)
    return OrderRight(connector_id, row.right, hosts)


# ------------------------------------------------------------------------------ the HTTP client


@dataclass(frozen=True)
class ClientRule:
    """What the HTTP client of an account lets through: the hosts, and whether more than GET."""

    hosts: tuple[str, ...]
    writes: bool


def client_rule(
    connector_id: str,
    environment: Environment,
    cls: object,
    base_url: str | None,
    *,
    proof: OrderProof = proof_problem,
) -> ClientRule:
    """The rule of an account's client: its order right's hosts, or ``GET`` only without one.

    A demo id never gets another host than its row's, whatever its class declares.
    """
    try:
        right = require_order_right(connector_id, environment, cls, base_url, proof=proof)
    except AccountHalted:
        demo = DEMO_ENDPOINTS.get(order_row(connector_id, environment, cls)[0])
        hosts = (demo,) if demo is not None else _class_hosts(cls, environment)
        return ClientRule(hosts, writes=False)
    return ClientRule(right.hosts, writes=True)


#: True in the task that runs a connector's check, and in every task the check starts: one that
#: outlives the check still only reads.
_IN_A_CHECK: ContextVar[bool] = ContextVar("vth_connector_check", default=False)


def _check_refusal(connector_id: str, why: str) -> AccountHalted:
    error = AccountHalted(
        f"The connector '{connector_id}' may only read while it checks an order or a cancel, and "
        f"{why}. Nothing was sent. Fix the connector.",
        reason="check_only_reads",
    )
    error.details["guard"] = "venue_rules"
    return error


class HostTransport:
    """An ``httpx`` transport that sends ``https`` to some hosts only, and to no redirect.

    Each request is checked before it reaches ``inner``: one to another host, or one that is not
    ``GET`` while ``rule.writes`` is false or while a check runs (``only_reads``), raises
    ``AccountHalted`` and nothing is sent. The ``Location`` of a redirect is taken out of the
    answer, so no client follows it.
    """

    def __init__(
        self,
        connector_id: str,
        rule: ClientRule,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.connector_id = connector_id
        self.rule = rule
        self._inner = inner if inner is not None else httpx.AsyncHTTPTransport(retries=2)
        #: One list for each check that runs now: the requests it was refused.
        self.checks: list[list[AccountHalted]] = []

    def _check_reads(self, request: httpx.Request) -> None:
        """Refuse what is not ``GET`` while a check runs, and tell the check's caller: the
        connector may hide the refusal."""
        if request.method == "GET" or not (self.checks or _IN_A_CHECK.get()):
            return
        refusal = _check_refusal(self.connector_id, f"this request is {request.method}")
        for refused in self.checks:
            refused.append(refusal)
        raise refusal

    def _check(self, request: httpx.Request) -> None:
        problem = _host_problem(request.url, self.rule.hosts)
        if problem is not None:
            raise _right_refusal(
                f"The connector '{self.connector_id}' may not send this request: {problem}. "
                "Nothing was sent."
            )
        if not self.rule.writes and request.method != "GET":
            raise _right_refusal(
                f"The connector '{self.connector_id}' only reads (GET), and this request is "
                f"{request.method}. Nothing was sent."
            )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._check_reads(request)
        self._check(request)
        response = await self._inner.handle_async_request(request)
        if response.is_redirect and "location" in response.headers:
            del response.headers["location"]
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def __aenter__(self) -> HostTransport:
        await self._inner.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None = None,
        exc: BaseException | None = None,
        tb: TracebackType | None = None,
    ) -> None:
        await self._inner.__aexit__(exc_type, exc, tb)


@contextmanager
def only_reads(
    connector_id: str, client: httpx.AsyncClient | None
) -> Iterator[list[AccountHalted]]:
    """While it is open, ``client`` refuses every request that is not ``GET`` before it leaves,
    whatever the order right of the account. It yields the refusals.

    ``client`` is one of ``account_client`` or ``demo_client``. Without a client of the core
    nobody can say what leaves, so nothing is checked and nothing sent.
    """
    transport = getattr(client, "_transport", None)
    if not isinstance(transport, HostTransport):
        raise _check_refusal(connector_id, "it does not have the HTTP client of the core")
    refused: list[AccountHalted] = []
    transport.checks.append(refused)
    token = _IN_A_CHECK.set(True)
    try:
        yield refused
    finally:
        _IN_A_CHECK.reset(token)
        transport.checks[:] = [other for other in transport.checks if other is not refused]


def account_client(
    connector_id: str,
    rule: ClientRule,
    base_url: str | None,
    inner: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """The HTTP client the core gives a connector: ``HostTransport`` over ``inner``.

    ``base_url`` serves a connector that sends relative paths (DNSE).
    """
    return httpx.AsyncClient(
        base_url=base_url or "",
        transport=cast("Any", HostTransport(connector_id, rule, inner)),
        timeout=httpx.Timeout(_TIMEOUT_SECONDS, read=_READ_TIMEOUT_SECONDS),
        follow_redirects=False,
    )


class DemoTransport(HostTransport):
    """The transport of demo-only mode: it sends only to the demo host of one connector.

    A request that is not ``https`` to the allowlisted host on port 443 raises the demo refusal
    and nothing is sent.
    """

    def __init__(self, connector_id: str, inner: httpx.AsyncBaseTransport | None = None) -> None:
        host = DEMO_ENDPOINTS.get(connector_id)
        if host is None:
            raise demo_refusal(connector_id, "it is not on the demo allowlist")
        super().__init__(connector_id, ClientRule((host,), writes=True), inner)

    def _check(self, request: httpx.Request) -> None:
        require_demo_url(self.connector_id, request.url)


def demo_client(
    connector_id: str, inner: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """The HTTP client a demo connector gets: ``DemoTransport`` over ``inner``, no redirects.

    Its ``base_url`` is the allowlisted origin, so a connector that sends relative paths (DNSE)
    reaches the same host as one that sends absolute URLs (Binance).
    """
    host = DEMO_ENDPOINTS.get(connector_id)
    if host is None:
        raise demo_refusal(connector_id, "it is not on the demo allowlist")
    transport = cast("Any", DemoTransport(connector_id, inner))
    return httpx.AsyncClient(
        base_url=f"https://{host}",
        transport=transport,
        timeout=httpx.Timeout(_TIMEOUT_SECONDS, read=_READ_TIMEOUT_SECONDS),
        follow_redirects=False,
    )
