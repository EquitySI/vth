"""The host fence of a sandbox connector (Spec 34, section 12.5, rule 2).

One function that ``VenueBase`` binds as a method. It lives apart from the venue vocabulary, which
imports nothing outside ``vector_trading``, and it defines no class, so no base order or venue
scan changes with it.
"""

from __future__ import annotations

from vector_trading.connectors.base import Connector, hostname
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import Environment
from vector_trading.lazy import httpx

__all__ = ["require_sandbox_host"]


def require_sandbox_host(self: Connector, request: httpx.Request) -> None:
    """Refuse a ``SANDBOX`` request that could reach a real account, before any socket.

    Every request a base builds passes here right before it is sent, so the check sees the URL
    and headers that would leave: ``https``, a host of ``hosts[SANDBOX]``, and, on a host that
    also serves ``LIVE``, every sandbox marker. The caller sends the same ``request`` without
    following redirects. A ``LIVE`` connection is not this rule's subject; its guard is the
    service's (Spec 33, D8).
    """
    if self.environment is not Environment.SANDBOX:
        return
    url = request.url
    # The parser that will open the socket and the one the constructor used must agree.
    host = url.host.lower()
    refused = url.scheme != "https" or host != hostname(str(url))
    refused = refused or host not in self._hosts_for(Environment.SANDBOX)
    if not refused and host in self._hosts_for(Environment.LIVE):
        markers = self.sandbox_headers
        refused = not markers or any(
            request.headers.get(name) != value for name, value in markers.items()
        )
    if refused:
        raise ConnectorConfigError(
            f"refusing to send a sandbox request of connector '{self.id}' to '{host}': only its "
            "sandbox hosts over https, with the sandbox marker on a shared host, are allowed. "
            "Nothing was sent.",
            field="base_url",
        )
