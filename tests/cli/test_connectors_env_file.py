"""The terminal walk of ``connectors auth dnse-sandbox``: the optional one-time code is asked for.

No test reaches a venue: the sign-ins run against ``DnseMock`` behind ``httpx.MockTransport``, and
the code typed is the mock's own.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from tests.cli.conftest import Out
from vector_trading.cli.commands import connectors as cli
from vector_trading.connectors.models import ConnectorConfig
from vector_trading.connectors.venues.dnse import testing as dnse_testing
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST

Pbt = Callable[..., Out]


def document(out: Out) -> dict[str, Any]:
    body = json.loads(out.stdout.splitlines()[-1])
    assert isinstance(body, dict)
    return body


def ok(out: Out) -> dict[str, Any]:
    body = document(out)
    assert out.code == 0 and body["ok"] is True, out.stdout + out.stderr
    data = body["data"]
    assert isinstance(data, dict)
    return data


class NowClock(dnse_testing.MockClock):
    """The venue mock reads the same time as the service, which stamps the pending step."""

    def __call__(self) -> datetime:
        return datetime.now(UTC)


@pytest.fixture
def dnse_venue(monkeypatch: pytest.MonkeyPatch) -> dnse_testing.DnseMock:
    """Core's ``DnseSandbox`` itself, its HTTP client answering from ``DnseMock``."""
    mock = dnse_testing.DnseMock(NowClock())
    built = DnseSandbox.__init__

    def on_mock(self: DnseSandbox, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        kwargs["http"] = httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(mock.handler)
        )
        built(self, config, **kwargs)

    monkeypatch.setattr(DnseSandbox, "__init__", on_mock)
    return mock


def test_the_terminal_walk_asks_for_the_optional_dnse_code(
    pbt: Pbt, dnse_venue: dnse_testing.DnseMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pre-existing bug: the walk asked only the OTP method, so it emailed a code each round.

    An empty code asks DNSE to email one; the code typed next mints the token. The requests are
    the ones a fields file sends: the email request, then the token request with the code.
    """
    args = ("connectors", "add", "dnse-sandbox", "--account", "demo", "--env", "sandbox")
    keys = json.dumps({"api_key": dnse_testing.API_KEY, "api_secret": dnse_testing.API_SECRET})
    ok(pbt(*args, "--fields-file", "-", "--json", input=keys))
    monkeypatch.setattr(cli, "_can_prompt", lambda env: True)
    answers = f"email_otp\n\nemail_otp\n{dnse_testing.OTP_CODE}\n"
    out = pbt("connectors", "auth", "dnse-sandbox:demo", "--json", input=answers)
    assert document(out)["data"]["authenticated"] is True, out.stdout + out.stderr
    assert (dnse_venue.emails_sent, dnse_venue.tokens_minted) == (1, 1)
    assert set(dnse_venue.hosts) == {SANDBOX_HOST}
    assert dnse_testing.OTP_CODE not in out.stdout + out.stderr


def test_on_a_pipe_the_dnse_code_stays_optional(
    pbt: Pbt, dnse_venue: dnse_testing.DnseMock
) -> None:
    args = ("connectors", "add", "dnse-sandbox", "--account", "demo", "--env", "sandbox")
    keys = json.dumps({"api_key": dnse_testing.API_KEY, "api_secret": dnse_testing.API_SECRET})
    ok(pbt(*args, "--fields-file", "-", "--json", input=keys))
    assert ok(pbt("connectors", "auth", "dnse-sandbox:demo", "--json"))["step"]["id"] == "otp"
    out = pbt("connectors", "auth", "dnse-sandbox:demo", "--json")
    error = document(out)["error"]
    assert error["details"]["missing"] == ["otp_type"], error
    assert dnse_venue.emails_sent == 0
