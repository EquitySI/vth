"""DNSE: a used-up request limit is the rate-limit error, never a refused key (FINAL-53).

HTTP 429 and HTTP 403 with ``OA-401`` on a read, an order, a cancel and a sign-in, against DNSE's
mock. No network: ``DnseMock`` answers behind ``httpx.MockTransport``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorError,
    RateLimited,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import (
    ACCOUNT_NO,
    API_KEY,
    API_SECRET,
    OTP_CODE,
    TOKEN,
    DnseMock,
)
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST

KEYS = {"api_key": API_KEY, "api_secret": API_SECRET}
OTP = {"otp_type": "email_otp", "passcode": OTP_CODE}
ORDER = OrderRequest(
    client_order_id="c1",
    symbol="ACB",
    side=Side.BUY,
    type=OrderType.LIMIT,
    qty=Decimal("100"),
    limit_price=Decimal("1000000"),
)
RECONCILE = "reconcile at DNSE with open_orders and fills_since before using a new id."
HOURLY = "DNSE rate limit reached for account 'dnse-sandbox:main' (HTTP 429)."
DAILY = (
    "DNSE rate limit reached for account 'dnse-sandbox:main': the daily quota of this request is "
    "used up (HTTP 403, OA-401). The API key is not refused."
)
LIMITS = ["rate_limited", "quota_used_up"]
Work = Callable[[DnseSandbox, DnseMock], Awaitable[Any]]


def desk(work: Work, *, sign_in: bool = True) -> None:
    """Run ``work`` on a connected ``dnse-sandbox``, signed in unless ``sign_in`` is false."""

    async def run() -> None:
        mock = DnseMock()
        config = ConnectorConfig("dnse-sandbox", "main", Environment.SANDBOX, fields=KEYS)
        async with httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(mock.handler)
        ) as http:
            connector = DnseSandbox(config, http=http, clock=mock.clock)
            await connector.connect()
            if sign_in:
                await connector.auth(KEYS)
                await connector.auth(OTP)
            await work(connector, mock)

    asyncio.run(run())


async def limited(call: Awaitable[Any]) -> RateLimited:
    with pytest.raises(ConnectorError) as caught:
        await call
    error = caught.value
    assert type(error) is RateLimited, error
    assert (error.code, error.exit_code) == ("CONNECTOR_RATE_LIMITED", 5)
    return error


def writes(mock: DnseMock) -> list[str]:
    return [row.method for row in mock.requests if row.trading_token is not None]


@pytest.mark.parametrize(
    ("kind", "text", "details"),
    [
        ("rate_limited", f"{HOURLY} Wait 2 s and retry.", {"retry_after": 2.0}),
        ("quota_used_up", f"{DAILY} Wait until DNSE's 24 hours are over and retry.", {}),
    ],
)
def test_a_read_that_meets_a_limit(kind: str, text: str, details: dict[str, float]) -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        mock.limit_next("GET", kind)
        error = await limited(connector.account())
        assert (str(error), error.details) == (text, details)
        assert (await connector.account()).currency == "VND"

    desk(work)


@pytest.mark.parametrize(
    ("kind", "lead", "wait"),
    [
        ("rate_limited", HOURLY, "Wait 2 s"),
        ("quota_used_up", DAILY, "Wait until DNSE's 24 hours are over"),
    ],
)
def test_an_order_that_meets_a_limit_is_sent_once_and_the_next_needs_no_otp(
    kind: str, lead: str, wait: str, caplog: pytest.LogCaptureFixture
) -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        caplog.set_level(logging.DEBUG)
        mock.limit_next("POST", kind)
        error = await limited(connector.submit(ORDER))
        assert str(error) == (
            f"{lead} vth does not send the order again by itself. {wait}, then {RECONCILE}"
        )
        assert writes(mock) == ["POST"]
        assert mock.writes == 0

        ack = await connector.submit(ORDER)
        assert ack.duplicate is False
        assert writes(mock) == ["POST", "POST"]
        assert (mock.emails_sent, mock.tokens_minted) == (0, 1)
        ours = [row.getMessage() for row in caplog.records if row.name.startswith("vector_trading")]
        shown = "\n".join([*ours, str(error), repr(error.details)])
        assert "dnse POST submit failed" in shown
        for private in (API_KEY, API_SECRET, TOKEN, OTP_CODE, ACCOUNT_NO):
            assert private not in shown

    desk(work)


@pytest.mark.parametrize("kind", LIMITS)
def test_a_cancel_that_meets_a_limit_is_sent_once(kind: str) -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        await connector.submit(ORDER)
        mock.limit_next("DELETE", kind)
        error = await limited(connector.cancel("c1"))
        assert "vth does not send the cancel again by itself." in str(error)
        assert str(error).endswith("then look at open_orders and cancel again if the order is "
                                   "still open.")  # fmt: skip
        assert writes(mock) == ["POST", "DELETE"]
        assert [state.client_order_id for state in await connector.open_orders()] == ["c1"]
        await connector.cancel("c1")
        assert await connector.open_orders() == []

    desk(work)


@pytest.mark.parametrize("code", ["OA-403", "OA-4010", ""])
def test_a_403_with_another_code_is_still_a_refused_key(code: str) -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        mock.reject_next_order_with_code(code, status=403, message="Quota exceeded")
        with pytest.raises(AuthRequired) as refused:
            await connector.submit(ORDER)
        assert refused.value.details["step"]["id"] == "otp"
        assert connector.export_session() is None
        assert writes(mock) == ["POST"]

    desk(work)


@pytest.mark.parametrize("kind", LIMITS)
def test_a_sign_in_that_meets_a_limit_keeps_its_step(kind: str) -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        mock.limit_next("GET", kind)
        await limited(connector.auth(KEYS))
        await connector.auth(KEYS)
        for inputs in ({"otp_type": "email_otp"}, OTP):  # ask for the email, then send its code
            mock.limit_next("POST", kind)
            await limited(connector.auth(inputs))
        assert (mock.emails_sent, mock.tokens_minted) == (0, 0)
        assert await connector.auth(OTP) is None
        assert connector.authenticated

    desk(work, sign_in=False)


@pytest.mark.parametrize("kind", LIMITS)
def test_doctor_does_not_call_the_key_refused_at_a_limit(kind: str) -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        mock.limit_next("GET", kind)
        (credentials,) = [row for row in await connector.doctor() if row.name == "credentials"]
        assert credentials.ok is False
        assert credentials.detail.endswith("GET /accounts failed: CONNECTOR_RATE_LIMITED")

    desk(work)


def test_a_wrong_key_is_still_refused_on_a_read() -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        with pytest.raises(AuthFailed) as refused:
            await connector.auth({**KEYS, "api_secret": "wrong"})
        assert "refused the API key" in str(refused.value)

    desk(work, sign_in=False)


def test_the_quota_wait_is_the_time_dnse_names() -> None:
    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        reset = str(int(mock.clock().timestamp()) + 7200)

        def handler(request: httpx.Request) -> httpx.Response:
            body = {"status": "error", "message": "Quota exceeded", "code": "OA-401"}
            return httpx.Response(403, json=body, headers={"X-RateLimit-Reset": reset})

        config = ConnectorConfig("dnse-sandbox", "main", Environment.SANDBOX, fields=KEYS)
        async with httpx.AsyncClient(
            base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(handler)
        ) as http:
            told = DnseSandbox(config, http=http, clock=mock.clock)
            await told.connect()
            error = await limited(told.auth(KEYS))
        assert str(error) == f"{DAILY} Wait 7200 s and retry."
        assert error.details == {"retry_after": 7200.0}

    desk(work)


def test_the_otp_step_lasts_as_long_as_an_email_code() -> None:
    """DNSE: an email OTP lives 2 minutes, counted anew when the email is asked for."""

    async def work(connector: DnseSandbox, mock: DnseMock) -> None:
        start = mock.clock()
        step = await connector.auth(KEYS)
        assert step is not None and step.expires_at == start + timedelta(minutes=2)
        help_text = {spec.name: spec.help for spec in step.fields}["otp_type"]
        assert "valid for 2 minutes" in help_text and "valid for 30 seconds" in help_text

        mock.clock.advance(timedelta(seconds=90))
        step = await connector.auth({"otp_type": "email_otp"})
        assert step is not None and step.expires_at == start + timedelta(seconds=210)
        mock.clock.advance(timedelta(minutes=2, seconds=1))
        with pytest.raises(ChallengeExpired):
            await connector.auth(OTP)
        assert mock.tokens_minted == 0

    desk(work, sign_in=False)
