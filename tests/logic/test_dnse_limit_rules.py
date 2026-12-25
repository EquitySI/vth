"""The rules of FINAL-53 on the real code: a limit of DNSE is no refused key, and no order goes twice.

``DNS-R1``: an order or a cancel that DNSE refuses for a limit is requested once. ``DNS-R2``: such an
answer keeps the trading token; only a refused key on an order or a cancel drops it. ``DNS-R3``: an
answer is the rate-limit error for HTTP 429 and for HTTP 403 with ``OA-401``, and for no other.

The venue is the repository's DNSE mock behind ``httpx.MockTransport``: no test opens a socket. What
reached it is counted there, so "sent once" is a fact about the wire. The stories of R1 and R2 are
few, so every one runs; the answers of R3 are drawn.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ConnectorError,
    RateLimited,
    UnknownOrderState,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import (
    ACCOUNT_NO,
    API_KEY,
    API_SECRET,
    OTP_CODE,
    TOKEN,
    DnseMock,
)
from vector_trading.connectors.venues.dnse.wire import SANDBOX_HOST, Context, map_error

TARGET = "dnse-sandbox:main"
KEYS = {"api_key": API_KEY, "api_secret": API_SECRET}
OTP = {"otp_type": "email_otp", "passcode": OTP_CODE}
ORDERS = f"/accounts/{ACCOUNT_NO}/orders"


class Answer(NamedTuple):
    """What DNSE says to one request instead of serving it."""

    status: int
    body: dict[str, Any]


RATE = Answer(429, {"error": "Rate Limit Exceeded"})
QUOTA = Answer(403, {"status": "error", "message": "Quota exceeded", "code": "OA-401"})
FORBIDDEN = Answer(403, {"status": 403, "message": "Forbidden", "code": "OA-403"})
NO_CODE = Answer(403, {"message": "Forbidden"})
UNAUTHORIZED = Answer(401, {"status": 401, "message": "Unauthorized", "code": "OA-401"})
LIMITS = (RATE, QUOTA)
REFUSED_KEY = (FORBIDDEN, NO_CODE, UNAUTHORIZED)


class Venue:
    """The DNSE mock, a refusal for the next request of one method, and the writes that reached it."""

    def __init__(self) -> None:
        self.mock = DnseMock()
        self.refusal: tuple[str, Answer] | None = None
        self.writes: list[tuple[str, str | None]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("POST", ORDERS) or request.method == "DELETE":
            self.writes.append((request.method, request.headers.get("trading-token")))
        if self.refusal is not None and self.refusal[0] == request.method:
            (_, answer), self.refusal = self.refusal, None
            return httpx.Response(answer.status, json=answer.body)
        return self.mock.handler(request)

    def connector_class(self) -> type[DnseSandbox]:
        venue = self

        class OnMock(DnseSandbox):
            def __init__(self, config: Any, http: Any = None, clock: Any = None) -> None:
                client = httpx.AsyncClient(
                    base_url=f"https://{SANDBOX_HOST}", transport=httpx.MockTransport(venue.handle)
                )
                super().__init__(config, http=client, clock=clock)

        return OnMock


def an_order(client_order_id: str) -> OrderRequest:
    return OrderRequest(
        client_order_id=client_order_id,
        symbol="ACB",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("100"),
        limit_price=Decimal("1000000"),
    )


# -- DNS-R1 and DNS-R2, every story of two calls ---------------------------------------------------

#: The call, and the method of the request that DNSE refuses in it. ``GET``: a read of the call.
CALLS = (("submit", "POST"), ("submit", "GET"), ("cancel", "DELETE"), ("account", "GET"))


async def a_story(steps: tuple[tuple[tuple[str, str], Answer], ...]) -> None:
    """Sign in once, let two orders rest, make the calls of ``steps``, then one more order."""
    venue = Venue()
    config = ConnectorConfig("dnse-sandbox", "main", Environment.SANDBOX, fields=KEYS)
    connector = venue.connector_class()(config, clock=venue.mock.clock)
    await connector.connect()
    await connector.auth(KEYS)
    await connector.auth(OTP)
    for number in range(len(steps)):
        await connector.submit(an_order(f"rests-{number}"))
    signed_in = True
    for number, ((call, method), answer) in enumerate(steps):
        venue.refusal, venue.writes = (method, answer), []
        made: Awaitable[Any]
        if call == "submit":
            made = connector.submit(an_order(f"c{number}"))
        elif call == "cancel":
            made = connector.cancel(f"rests-{number}")
        else:
            made = connector.account()
        with pytest.raises(ConnectorError) as raised:
            await made
        is_write = method != "GET"
        if not signed_in:
            assert type(raised.value) is AuthRequired
            assert venue.writes == []
        else:
            # DNS-R1: once, whatever the answer; not at all when a read before it was refused.
            assert venue.writes == [(method, TOKEN)] * is_write
            if answer in LIMITS:
                assert type(raised.value) is RateLimited
            else:
                assert type(raised.value) is (AuthRequired if is_write else AuthFailed)
            signed_in = answer in LIMITS or not is_write
        # DNS-R2: the token is there exactly while no order or cancel met a refused key.
        assert (connector.export_session() is not None) is signed_in
    venue.refusal, venue.writes = None, []
    if signed_in:
        await connector.submit(an_order("last"))
        assert venue.writes == [("POST", TOKEN)]
    else:
        with pytest.raises(AuthRequired):
            await connector.submit(an_order("last"))
        assert venue.writes == []
    assert (venue.mock.emails_sent, venue.mock.tokens_minted) == (0, 1)
    await connector.close()


STEPS = tuple(itertools.product(CALLS, LIMITS + REFUSED_KEY))


def test_dns_r1_r2_every_story_of_two_calls() -> None:
    async def run() -> None:
        for story in itertools.product(STEPS, repeat=2):
            await a_story(story)

    asyncio.run(run())


# -- DNS-R1 and DNS-R2 through the connector service ------------------------------------------------


@pytest.mark.parametrize("answer", LIMITS, ids=("429", "403-OA-401"))
@pytest.mark.parametrize("call", ["submit", "cancel"])
def test_dns_r1_r2_the_service_sends_nothing_again_and_keeps_the_session(
    tmp_path: Path, call: str, answer: Answer
) -> None:
    """Each call is a service of its own, as each ``vth`` command is: only the home is shared."""
    venue = Venue()

    def process(work: Callable[[ConnectorService], Awaitable[Any]]) -> Any:
        async def run() -> Any:
            async with ConnectorService(
                tmp_path,
                clock=venue.mock.clock,
                connectors={"dnse-sandbox": venue.connector_class()},
                order_proof=lambda connector_id, cls: None,
            ) as service:
                return await work(service)

        return asyncio.run(run())

    async def sign_in(service: ConnectorService) -> None:
        service.add_account(
            TARGET, environment="sandbox", fields=KEYS, max_order_value="100000000",
            caps_currency="VND",
        )  # fmt: skip
        await service.auth(TARGET)
        await service.auth(TARGET, OTP)

    def submit(client_order_id: str) -> Any:
        order = an_order(client_order_id)
        return process(lambda service: service.submit(TARGET, order, dry_run=False))

    process(sign_in)
    submit("rests")
    method = "POST" if call == "submit" else "DELETE"
    venue.refusal, venue.writes = (method, answer), []
    made = {
        "submit": lambda: submit("c1"),
        "cancel": lambda: process(lambda service: service.cancel(TARGET, "rests")),
    }
    with pytest.raises(RateLimited):
        made[call]()
    assert venue.writes == [(method, TOKEN)]

    if call == "submit":
        with pytest.raises(UnknownOrderState):  # the id is used up: a person reconciles first
            submit("c1")
        assert venue.writes == [("POST", TOKEN)]
    venue.writes = []
    submit("c2")
    assert venue.writes == [("POST", TOKEN)]
    assert (venue.mock.emails_sent, venue.mock.tokens_minted) == (0, 1)


# -- DNS-R3 -----------------------------------------------------------------------------------------

STATUSES = (400, 401, 402, 403, 404, 408, 409, 418, 422, 428, 429, 430, 500, 502, 503)
CODES = (
    None, "OA-401", "OA-009", "OA-100", "OA-003", "OA-403", "OA-429", "oa-401", "OA-401 ", "OA-4010",
    "401", "429", "RATE_LIMIT", "UNAUTHORIZED",
)  # fmt: skip
MESSAGES = (None, "Quota exceeded", "Rate Limit Exceeded", "otpType is not registered", "x")


class Refused(NamedTuple):
    status: int
    code: str | None
    message: str | None
    context: Context
    retry: float


def a_refusal(draw: Drawn) -> Refused:
    # Half of the cases stand at the edge: a 403 or a 401, with any code.
    status = draw.choice(STATUSES) if draw.randint(0, 1) else draw.choice((401, 403))
    return Refused(
        status,
        draw.choice(CODES),
        draw.choice(MESSAGES),
        draw.choice(tuple(Context)),
        draw.choice((1.0, 1.5, 2.0, 60.0, 3600.0, 86400.0)),
    )


@every(
    drawn(a_refusal),
    Refused(429, None, "Rate Limit Exceeded", Context.SUBMIT, 1.0),
    Refused(403, "OA-401", "Quota exceeded", Context.SUBMIT, 1.0),
    Refused(403, "OA-403", "Quota exceeded", Context.SUBMIT, 1.0),
    Refused(401, "OA-401", "Quota exceeded", Context.SUBMIT, 1.0),
)
def test_dns_r3_only_the_two_answers_of_a_limit_are_the_rate_limit_error(case: Refused) -> None:
    error = map_error(
        status=case.status,
        code=case.code,
        venue_message=case.message,
        context=case.context,
        account=TARGET,
        retry=case.retry,
    )
    limit = case.status == 429 or (case.status == 403 and case.code == "OA-401")
    assert (type(error) is RateLimited) is limit
    if limit:
        # A quota without a time from DNSE names none; every other wait is the one DNSE asked for.
        known = case.status == 429 or case.retry > 1.0
        assert error.details == ({"retry_after": case.retry} if known else {})
        again = "does not send the" in str(error)
        assert again is (case.context in (Context.SUBMIT, Context.CANCEL))
    elif case.status in (401, 403) and case.code != "OA-009":
        assert type(error) is AuthFailed
