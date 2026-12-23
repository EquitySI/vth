"""Demo-only mode: every venue call goes to a Binance or DNSE demo endpoint, or none.

With ``VT_DEMO_ONLY=1`` (``Settings.demo_only``) the connector service calls
``require_demo_endpoint`` before it builds a connector, before ``connect()``, before every
submit, right before the send and before every cancel, and gives each connector an HTTP client
whose transport (``DemoTransport``) refuses any request that is not ``https`` to the one host of
its connector. A refusal is ``AccountHalted`` with ``details.reason = "demo_only"`` and
``details.guard = "demo_endpoint"`` (``CONNECTOR_HALTED``, exit 1), raised before any socket
opens.

The allowlist is two constants: ``DEMO_ENDPOINTS`` (``https``, every request) and
``DEMO_STREAM_ENDPOINTS`` (``wss``, a WebSocket). No environment variable, account field, option
or base URL can add to them: the environment only turns the mode on. Each id is served by exactly
one class, the one core ships (``_DEMO_CLASSES``), so a class registered through
``VT_CONNECTORS`` or an entry point under a demo id is refused, whatever its ``__module__`` says.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from types import MappingProxyType, TracebackType
from typing import TYPE_CHECKING, Any, Final, cast
from urllib.parse import urlsplit

from vector_trading.connectors.base import normalize_base_url
from vector_trading.connectors.errors import AccountHalted
from vector_trading.connectors.models import Environment
from vector_trading.lazy import httpx

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector

__all__ = [
    "DEMO_ENDPOINTS",
    "DEMO_STREAM_ENDPOINTS",
    "DemoTransport",
    "demo_client",
    "demo_refusal",
    "require_demo_class",
    "require_demo_connector",
    "require_demo_endpoint",
    "require_demo_stream_url",
    "require_demo_url",
]

#: The only endpoints demo-only mode lets a request reach: connector id -> host. Fixed in code.
DEMO_ENDPOINTS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "binance-demo": "demo-api.binance.com",
        "binance-sandbox": "testnet.binance.vision",
        "dnse-sandbox": "sb-openapi.dnse.com.vn",
    }
)

#: The only WebSocket hosts demo-only mode allows: connector id -> host. Fixed in code. A host here
#: takes no ``https`` request and a host of ``DEMO_ENDPOINTS`` takes no WebSocket. No connector
#: opens a WebSocket yet; one that does must pass its URL to ``require_demo_stream_url`` first.
DEMO_STREAM_ENDPOINTS: Final[Mapping[str, str]] = MappingProxyType(
    {"dnse-sandbox": "ws-sb-openapi.dnse.com.vn"}
)

#: The class that serves each demo id: its module and name. Compared by identity.
_DEMO_CLASSES: Final[Mapping[str, tuple[str, str]]] = MappingProxyType(
    {
        "binance-demo": ("vector_trading.connectors.venues.binance.demo", "BinanceDemo"),
        "binance-sandbox": ("vector_trading.connectors.venues.binance.sandbox", "BinanceSandbox"),
        "dnse-sandbox": ("vector_trading.connectors.venues.dnse.sandbox", "DnseSandbox"),
    }
)

_VENUES_PACKAGE: Final = "vector_trading.connectors.venues."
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


def _class_problem(connector_id: str, cls: object) -> str | None:
    """Why ``cls`` is not core's class for ``connector_id``, or ``None``."""
    expected = _DEMO_CLASSES.get(connector_id)
    if expected is None:
        return "it is not on the demo allowlist"
    if getattr(cls, "id", None) != connector_id:
        return f"its class serves '{getattr(cls, 'id', None)}'"
    capabilities = getattr(cls, "capabilities", None)
    environments = tuple(getattr(capabilities, "environments", ()) or ())
    if environments != (Environment.SANDBOX,):
        return "its class does not serve SANDBOX only"
    module_name, class_name = expected
    module = str(getattr(cls, "__module__", ""))
    if not module.startswith(_VENUES_PACKAGE):
        return f"its class comes from '{module}', not from core's venue package"
    try:
        shipped = getattr(importlib.import_module(module_name), class_name, None)
    except ImportError:
        shipped = None
    if shipped is None or cls is not shipped:
        return "its class is not the one core ships for it"
    return None


def require_demo_class(connector_id: str, environment: Environment, cls: object) -> None:
    """Raise the demo refusal unless the account and its class are a demo connector's."""
    if environment is not Environment.SANDBOX:
        raise demo_refusal(connector_id, f"the account is {Environment(environment).value}")
    problem = _class_problem(connector_id, cls)
    if problem is not None:
        raise demo_refusal(connector_id, problem)


def require_demo_endpoint(
    connector_id: str, environment: Environment, cls: object, base_url: str | None
) -> None:
    """Prove ``(connector_id, environment, cls, base_url)`` is a demo endpoint, or refuse.

    1. ``environment`` is ``SANDBOX`` and ``connector_id`` is in ``DEMO_ENDPOINTS``;
    2. the class declares only ``SANDBOX``;
    3. the class is core's own, from ``vector_trading.connectors.venues``;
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


def require_demo_connector(connector_id: str, connector: Connector) -> None:
    """``require_demo_endpoint`` on a built connector: its class, environment and resolved URL."""
    environment = connector.environment
    require_demo_class(connector_id, environment, type(connector))
    require_demo_url(connector_id, connector.resolve_base_url(environment))


class DemoTransport:
    """An ``httpx`` transport that sends only to the demo host of one connector.

    Every request, redirects included (each is a new request), is checked before it reaches
    ``inner``: a request that is not ``https`` to the allowlisted host on port 443 raises the
    demo refusal and nothing is sent.
    """

    def __init__(self, connector_id: str, inner: httpx.AsyncBaseTransport | None = None) -> None:
        if connector_id not in DEMO_ENDPOINTS:
            raise demo_refusal(connector_id, "it is not on the demo allowlist")
        self.connector_id = connector_id
        self._inner = inner if inner is not None else httpx.AsyncHTTPTransport(retries=2)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        require_demo_url(self.connector_id, request.url)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def __aenter__(self) -> DemoTransport:
        await self._inner.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None = None,
        exc: BaseException | None = None,
        tb: TracebackType | None = None,
    ) -> None:
        await self._inner.__aexit__(exc_type, exc, tb)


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
