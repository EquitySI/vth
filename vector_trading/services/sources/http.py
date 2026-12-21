"""The HTTP layer shared by every source (Spec 27 section 3, Spec 41 section 5.2).

``Http`` retries, spaces requests and checks cancel. A source binds it to its class
(:meth:`Http.bound`): the bound client spaces that source's requests by the source's
``min_delay`` and refuses any host the class does not name, also as the target of a redirect; a
class that names no hosts reaches none. A client ``vth`` builds with no source is bound to the
hosts of its job (``RELEASE_CHECK_HOSTS``). No redirect takes a request from https to plain
http.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Callable, Iterable
from typing import Any

from vector_trading.errors import DataError
from vector_trading.lazy import httpx
from vector_trading.product import PUBLIC_REPOSITORY
from vector_trading.version import __version__

USER_AGENT = f"vth/{__version__} (research; +https://github.com/{PUBLIC_REPOSITORY})"

#: How many redirects one request follows, as httpx does by default.
MAX_REDIRECTS = 20

#: The hosts the release check reaches (``updater.check_update``): GitHub's API only.
RELEASE_CHECK_HOSTS = ("api.github.com",)


class NotFound(DataError):  # type: ignore[misc]
    """The vendor does not know the symbol (HTTP 404)."""

    def __init__(self, url: str) -> None:
        super().__init__(f"{url} was not found.")


class Http:
    """A small client: retries 429 and 5xx with exponential back-off, honours ``Retry-After``,
    spaces requests, and lets a job's cancel token interrupt between requests. It may reach any
    host until a source binds it to its class (:meth:`bound`)."""

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        min_delay: float = 0.0,
        retries: int = 4,
        cancel: Any = None,
        log: Callable[[str], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=False,  # followed by _send, which checks each target's host
        )
        self._min_delay = self._own_delay = min_delay
        self._retries = retries
        self._cancel = cancel
        self._log = log or (lambda message: None)
        self._sleep = sleep
        self._hosts: frozenset[str] | None = None
        self._owner = ""
        #: when the last request of each source left (``""``: an unbound client); shared by
        #: every client bound from this one, so legs of one source share one pace
        self._clocks: dict[str, float] = {}

    def bound(self, source_id: str, hosts: Iterable[str] | None, min_delay: float) -> Http:
        """This client for the source ``source_id``: the same connection, cancel token and log,
        its requests spaced by at least ``min_delay`` from that source's previous request, and
        only ``hosts`` reachable (``None``: any host)."""
        view = copy.copy(self)
        view._min_delay = max(self._own_delay, min_delay)
        view._hosts = _named(hosts)
        view._owner = source_id
        return view

    @property
    def hosts(self) -> frozenset[str] | None:
        """The hosts this client may reach; ``None`` when it may reach any."""
        return self._hosts

    def _check_host(self, url: httpx.URL) -> None:
        if self._hosts is not None and url.host not in self._hosts:
            named = ", ".join(sorted(self._hosts)) or "no host"
            raise DataError(
                f"source '{self._owner}' asked for {url.host or url}, a host it does not name "
                f"({named}). Add the host to the class's hosts if the source needs it."
            )

    def _check_redirect(self, source: httpx.URL, target: httpx.URL) -> None:
        if source.scheme == "https" and target.scheme != "https":
            raise DataError(
                f"{source.host} redirected to {target.scheme}://{target.host}: the redirect left "
                "https, so it is not followed."
            )
        self._check_host(target)

    def _send(self, method: str, url: str, params: Any, json_body: Any) -> httpx.Response:
        """One request, following redirects only to hosts this client may reach and never from
        https to another scheme; a refused redirect sends nothing to its target."""
        request = self._client.build_request(method, url, params=params, json=json_body)
        self._check_host(request.url)
        response = self._client.send(request)
        for _ in range(MAX_REDIRECTS):
            target = response.next_request
            if target is None:
                return response
            response.close()
            self._check_redirect(response.request.url, target.url)
            response = self._client.send(target)
        if response.next_request is None:
            return response
        raise DataError(f"{request.url.host} redirected more than {MAX_REDIRECTS} times.")

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
        stop_retry: Callable[[httpx.Response], bool] | None = None,
        min_delay: float = 0.0,
        rate_limit_delay: float = 0.0,
    ) -> Any:
        """Send an HTTP request and decode JSON; raises ``DataError`` when it keeps failing."""
        for attempt in range(self._retries + 1):
            if self._cancel is not None:
                self._cancel.check()
            last = self._clocks.get(self._owner, 0.0)
            wait = max(self._min_delay, min_delay) - (time.monotonic() - last)
            if wait > 0:
                self._sleep(wait)
            self._clocks[self._owner] = time.monotonic()
            try:
                response = self._send(method, url, params, json_body)
            except httpx.TransportError as exc:
                if attempt == self._retries:
                    raise DataError(
                        f"cannot reach {httpx.URL(url).host}: {exc}. Check the network and retry."
                    ) from exc
                self._pause(attempt, None, f"network error ({type(exc).__name__})")
                continue
            if response.status_code in retry_statuses and not (stop_retry and stop_retry(response)):
                if attempt == self._retries:
                    hint = (
                        "Wait a few minutes (rate limit) and retry."
                        if response.status_code == 429
                        else "The server returned a temporary error; retry later."
                    )
                    raise DataError(
                        f"{httpx.URL(url).host} answered {response.status_code} "
                        f"{self._retries + 1} times. {hint}"
                    )
                self._pause(
                    attempt,
                    response.headers.get("Retry-After"),
                    f"HTTP {response.status_code}",
                    rate_limit_delay * 2**attempt if response.status_code == 429 else 0.0,
                )
                continue
            if response.status_code == 404:
                raise NotFound(url)
            if response.status_code >= 400:
                raise DataError(
                    f"{httpx.URL(url).host} answered {response.status_code}: {response.text[:200]}"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise DataError(
                    f"{httpx.URL(url).host} returned something that is not JSON."
                ) from exc
        raise DataError("unreachable")  # pragma: no cover

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        min_delay: float = 0.0,
        rate_limit_delay: float = 0.0,
    ) -> Any:
        """GET and decode JSON; raises ``DataError`` with the vendor's status when it keeps failing.

        A vendor with a strict limit sets ``min_delay`` (spacing for this request, even on a client
        shared with other sources) and ``rate_limit_delay`` (the first pause after a 429, doubled
        on each retry).
        """
        return self._request_json(
            "GET", url, params=params, min_delay=min_delay, rate_limit_delay=rate_limit_delay
        )

    def post_json(
        self,
        url: str,
        body: Any = None,
        *,
        params: dict[str, Any] | None = None,
        retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
        stop_retry: Callable[[httpx.Response], bool] | None = None,
    ) -> Any:
        """POST JSON and decode JSON; raises ``DataError`` with the vendor's status on failure."""
        return self._request_json(
            "POST",
            url,
            params=params,
            json_body=body,
            retry_statuses=retry_statuses,
            stop_retry=stop_retry,
        )

    def _pause(
        self, attempt: int, retry_after: str | None, reason: str, at_least: float = 0.0
    ) -> None:
        try:
            delay = float(retry_after) if retry_after else 0.0
        except ValueError:
            delay = 0.0
        delay = min(max(delay, 0.5 * 2**attempt, at_least), 30.0)
        self._log(f"{reason}; retrying in {delay:.1f}s")
        self._sleep(delay)

    def close(self) -> None:
        self._client.close()


def _named(hosts: Iterable[str] | None) -> frozenset[str] | None:
    if hosts is None:
        return None
    if isinstance(hosts, str):
        hosts = (hosts,)
    return frozenset(host.strip().lower() for host in hosts)
