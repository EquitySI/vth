"""Every http client ``vth`` builds reaches only the hosts of its job, and every redirect hop is
checked: an unlisted host and a move from https to http are refused before the hop is sent
(Spec 41 section 5.2).

Requests are served by ``httpx.MockTransport``; nothing here reaches a network.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from vector_trading.cli.commands import data_markets
from vector_trading.errors import DataError
from vector_trading.services import updater
from vector_trading.services.sources import Http, get_source
from vector_trading.services.sources.base import Source
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource
from vector_trading.services.sources.http import RELEASE_CHECK_HOSTS

BINANCE = frozenset({"data-api.binance.vision", "fapi.binance.com"})
DNSE = frozenset({"api.dnse.com.vn", "datafeed-krx.dnse.com.vn"})


class Hops:
    """A transport that answers each URL in ``moves`` with a 302 to its target and anything
    else with ``{"ok": true}``, and records every URL it was sent."""

    def __init__(self, moves: dict[str, str] | None = None) -> None:
        self.moves = moves or {}
        self.sent: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.sent.append(url)
        if url in self.moves:
            return httpx.Response(302, headers={"Location": self.moves[url]})
        return httpx.Response(200, json={"ok": True})

    def http(self) -> Http:
        return Http(httpx.MockTransport(self), retries=0, sleep=lambda s: None)


class NoHosts(Source):
    id = "no-hosts"
    name = "No hosts"


# -- a source that names no hosts -----------------------------------------------------------------


def test_a_source_whose_class_names_no_hosts_reaches_none() -> None:
    hops = Hops()
    source = NoHosts(hops.http())
    assert NoHosts.hosts is None
    assert source.http.hosts == frozenset()
    with pytest.raises(DataError, match=r"source 'no-hosts' asked for api\.example\.com.*no host"):
        source.http.get_json("https://api.example.com/bars")
    assert hops.sent == []


def test_synthetic_names_no_hosts_and_reaches_none() -> None:
    assert get_source("synthetic").http.hosts == frozenset()


# -- redirects ------------------------------------------------------------------------------------


def test_a_redirect_from_https_to_http_is_refused_and_sends_nothing_to_the_target() -> None:
    hops = Hops({"https://a.example/x": "http://a.example/y"})
    client = hops.http().bound("here", ("a.example",), 0.0)
    with pytest.raises(DataError, match=r"a\.example redirected to http://a\.example.*left https"):
        client.get_json("https://a.example/x")
    assert hops.sent == ["https://a.example/x"]


def test_an_unbound_client_refuses_a_redirect_from_https_to_http_too() -> None:
    hops = Hops({"https://a.example/x": "http://b.example/y"})
    with pytest.raises(DataError, match="left https"):
        hops.http().get_json("https://a.example/x")
    assert hops.sent == ["https://a.example/x"]


def test_a_later_hop_from_https_to_http_is_refused() -> None:
    hops = Hops(
        {"http://a.example/x": "https://a.example/y", "https://a.example/y": "http://a.example/z"}
    )
    client = hops.http().bound("here", ("a.example",), 0.0)
    with pytest.raises(DataError, match="left https"):
        client.get_json("http://a.example/x")
    assert hops.sent == ["http://a.example/x", "https://a.example/y"]


def test_a_redirect_to_a_host_the_client_does_not_name_is_refused_before_it_is_sent() -> None:
    hops = Hops({"https://a.example/x": "https://other.example/y"})
    client = hops.http().bound("here", ("a.example",), 0.0)
    with pytest.raises(DataError, match=r"source 'here' asked for other\.example"):
        client.get_json("https://a.example/x")
    assert hops.sent == ["https://a.example/x"]


def test_a_redirect_between_listed_hosts_over_https_is_followed() -> None:
    hops = Hops({"https://a.example/x": "https://b.example/y"})
    client = hops.http().bound("here", ("a.example", "b.example"), 0.0)
    assert client.get_json("https://a.example/x") == {"ok": True}
    assert hops.sent == ["https://a.example/x", "https://b.example/y"]


def test_a_redirect_from_http_to_http_on_a_listed_host_is_followed() -> None:
    hops = Hops({"http://a.example/x": "http://a.example/y"})
    client = hops.http().bound("here", ("a.example",), 0.0)
    assert client.get_json("http://a.example/x") == {"ok": True}
    assert hops.sent == ["http://a.example/x", "http://a.example/y"]


# -- each client of vth and its hosts -------------------------------------------------------------


@pytest.fixture
def release_clients(monkeypatch: pytest.MonkeyPatch) -> list[frozenset[str] | None]:
    """The hosts of every client the release check reads with; it reads nothing."""
    seen: list[frozenset[str] | None] = []

    def newest(http: Http, include_prerelease: bool) -> dict[str, Any] | None:
        seen.append(http.hosts)
        return None

    monkeypatch.setattr(updater, "_newest_release", newest)
    return seen


def test_the_release_check_is_bound_to_api_github_com_only(
    release_clients: list[frozenset[str] | None],
) -> None:
    assert RELEASE_CHECK_HOSTS == ("api.github.com",)
    updater.check_update(force=True)
    updater.check_update(Hops().http(), force=True)
    wide = Hops().http().bound("wide", ("api.github.com", "other.example"), 0.0)
    updater.check_update(wide, force=True)
    assert release_clients == [frozenset({"api.github.com"})] * 3


@pytest.mark.parametrize(
    ("market", "hosts"),
    [
        ("binance_spot", BINANCE),
        ("binance_perp", BINANCE),
        ("dnse_stock", DNSE),
        ("dnse_futures", DNSE),
    ],
)
def test_the_market_client_is_bound_to_the_hosts_of_the_source_that_ranks_it(
    market: str, hosts: frozenset[str]
) -> None:
    assert data_markets._for(Http(), market).hosts == hosts


def test_a_market_of_a_source_that_is_not_installed_reaches_no_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vector_trading.services import sources

    monkeypatch.setattr(sources, "SOURCES", {})
    assert data_markets._for(Http(), "binance_spot").hosts == frozenset()


def test_binance_rank_binds_the_client_it_receives_to_its_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(BinanceSource, "_info", {})
    ticker = "https://data-api.binance.vision/api/v3/ticker/24hr"
    hops = Hops({ticker: "https://api.dnse.com.vn/elsewhere"})  # a host of another source
    source = BinanceSource(Http())
    received = hops.http()
    assert received.hosts is None
    with pytest.raises(DataError, match=r"source 'binance' asked for api\.dnse\.com\.vn"):
        source.rank(source.market("spot-usdt"), received)
    assert source.http.hosts == BINANCE and source.http is not received
    assert hops.sent == ["https://data-api.binance.vision/api/v3/exchangeInfo", ticker]


def test_dnse_rank_binds_the_client_it_receives_to_its_class() -> None:
    source = DnseSource(Http())
    received = Hops().http()
    assert [r.symbol for r in source.rank(source.market("futures"), received)]
    assert source.http.hosts == DNSE
    assert source.http is not received
